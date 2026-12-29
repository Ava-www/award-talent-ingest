#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自包含硬指标核验核心（纯 Python 标准库，不依赖 lxml、curl 或任何本地网站项目）。
支持：
- 有 OpenAlex API Key（参数 / 环境变量 OPENALEX_API_KEY / 本机项目接口配置.json）自动使用；无 Key 走公共接口并自动退避限流。
- 磁盘缓存 HTTP JSON 响应；在 ChatGPT 等禁 Python 联网的沙箱里，自动产出需抓取的 URL 清单（missing_urls.txt），
  由 Agent 用自带网页工具抓取 JSON 存入缓存目录后重跑即可，不阻塞流程。
- 严格防同名：ORCID 官方 personal-details 嵌套姓名核对；OpenAlex 代表作逐篇调单篇 DOI 验证作者 ID 在 authorships 中。
"""
import datetime
import hashlib
import json
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BROWSER_UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36'

COUNTRY_ISO = {
    '美国': 'US', 'USA': 'US', 'United States': 'US', '美利坚合众国': 'US',
    '英国': 'GB', 'UK': 'GB', 'United Kingdom': 'GB', '英格兰': 'GB', '苏格兰': 'GB',
    '法国': 'FR', 'France': 'FR', '加拿大': 'CA', 'Canada': 'CA', '德国': 'DE', 'Germany': 'DE',
    '奥地利': 'AT', 'Austria': 'AT', '瑞士': 'CH', 'Switzerland': 'CH', '瑞典': 'SE', 'Sweden': 'SE',
    '挪威': 'NO', 'Norway': 'NO', '丹麦': 'DK', 'Denmark': 'DK', '芬兰': 'FI', 'Finland': 'FI',
    '荷兰': 'NL', 'Netherlands': 'NL', '比利时': 'BE', 'Belgium': 'BE', '意大利': 'IT', 'Italy': 'IT',
    '西班牙': 'ES', 'Spain': 'ES', '葡萄牙': 'PT', 'Portugal': 'PT', '俄罗斯': 'RU', '苏联': 'RU', 'Russia': 'RU',
    '日本': 'JP', 'Japan': 'JP', '中国': 'CN', 'China': 'CN', '印度': 'IN', 'India': 'IN',
    '以色列': 'IL', 'Israel': 'IL', '澳大利亚': 'AU', '澳洲': 'AU', 'Australia': 'AU',
    '新西兰': 'NZ', 'New Zealand': 'NZ', '波兰': 'PL', 'Poland': 'PL', '匈牙利': 'HU', 'Hungary': 'HU',
    '阿根廷': 'AR', 'Argentina': 'AR', '巴西': 'BR', 'Brazil': 'BR', '墨西哥': 'MX', 'Mexico': 'MX',
    '爱尔兰': 'IE', 'Ireland': 'IE', '希腊': 'GR', 'Greece': 'GR', '土耳其': 'TR', 'Turkey': 'TR',
    '埃及': 'EG', 'Egypt': 'EG', '南非': 'ZA', 'South Africa': 'ZA', '越南': 'VN', 'Vietnam': 'VN',
    '韩国': 'KR', 'South Korea': 'KR', '捷克': 'CZ', 'Czech Republic': 'CZ',
    '白俄罗斯': 'BY', 'Belarus': 'BY', '乌克兰': 'UA', 'Ukraine': 'UA', '罗马尼亚': 'RO', 'Romania': 'RO',
}

US_STATES = {
    'AL': 'Alabama', 'AK': 'Alaska', 'AZ': 'Arizona', 'AR': 'Arkansas', 'CA': 'California', 'CO': 'Colorado',
    'CT': 'Connecticut', 'DE': 'Delaware', 'FL': 'Florida', 'GA': 'Georgia', 'HI': 'Hawaii', 'ID': 'Idaho',
    'IL': 'Illinois', 'IN': 'Indiana', 'IA': 'Iowa', 'KS': 'Kansas', 'KY': 'Kentucky', 'LA': 'Louisiana',
    'ME': 'Maine', 'MD': 'Maryland', 'MA': 'Massachusetts', 'MI': 'Michigan', 'MN': 'Minnesota', 'MS': 'Mississippi',
    'MO': 'Missouri', 'MT': 'Montana', 'NE': 'Nebraska', 'NV': 'Nevada', 'NH': 'New Hampshire', 'NJ': 'New Jersey',
    'NM': 'New Mexico', 'NY': 'New York', 'NC': 'North Carolina', 'ND': 'North Dakota', 'OH': 'Ohio', 'OK': 'Oklahoma',
    'OR': 'Oregon', 'PA': 'Pennsylvania', 'RI': 'Rhode Island', 'SC': 'South Carolina', 'SD': 'South Dakota',
    'TN': 'Tennessee', 'TX': 'Texas', 'UT': 'Utah', 'VT': 'Vermont', 'VA': 'Virginia', 'WA': 'Washington',
    'WV': 'West Virginia', 'WI': 'Wisconsin', 'WY': 'Wyoming', 'DC': 'District of Columbia',
}

GENERIC_ORG_WORDS = {
    'group', 'sciences', 'college', 'labs', 'center', 'laboratory', 'research', 'centre', 'institute', 'faculty',
    'laboratories', 'academy', 'national', 'clare', 'hospital', 'school', 'foundation', 'council', 'international',
    'lab', 'institution', 'university', 'department',
}

_CACHE_DIR = None
_OA_KEY = None
_OFFLINE = False
_LOCK = threading.Lock()
MISSING_URLS = []


def set_cache_dir(path):
    global _CACHE_DIR
    _CACHE_DIR = Path(path) if path else None
    if _CACHE_DIR is not None:
        _CACHE_DIR.mkdir(parents=True, exist_ok=True)


def set_oa_key(key):
    global _OA_KEY
    _OA_KEY = (key or '').strip()


def set_offline(flag):
    global _OFFLINE
    _OFFLINE = bool(flag)


def _auto_key():
    global _OA_KEY
    if _OA_KEY is not None:
        return _OA_KEY
    key = os.environ.get('OPENALEX_API_KEY', '').strip()
    if not key:
        for base in [Path.cwd()] + list(Path.cwd().parents)[:4] + [Path.home() / 'Desktop' / '拔尖创新人才数据库']:
            for cand in (base / '人才采集助手' / '网站' / '接口配置.json',):
                if cand.exists():
                    try:
                        d = json.loads(cand.read_text(encoding='utf-8'))
                        for k, v in d.items():
                            if isinstance(v, str) and v.strip() and 'openalex' in k.lower() and 'key' in k.lower():
                                key = v.strip()
                                break
                    except Exception:
                        pass
                if key:
                    break
            if key:
                break
    _OA_KEY = key
    return key


SENSITIVE_QUERY_PARAMS = ('api_key', 'apikey')


def sanitize_url(url):
    """去除 URL 中的 api_key / apikey 参数（保留参数顺序），返回可安全落盘、写日志与计算缓存哈希的地址。"""
    parts = urllib.parse.urlsplit(str(url or ''))
    pairs = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
             if k.lower() not in SENSITIVE_QUERY_PARAMS]
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, urllib.parse.urlencode(pairs), parts.fragment))


def _redact(text):
    s = str(text or '')
    key = _OA_KEY or os.environ.get('OPENALEX_API_KEY', '').strip()
    if key:
        s = s.replace(key, '***REDACTED***')
    # 兜底处理任意 api_key=xxx 片段
    s = re.sub(r'([?&](?:api_key|apikey)=)[^&\s]+', r'\1***REDACTED***', s, flags=re.I)
    return s


def cache_file_name(url):
    """给定 URL（自动去除 api_key），返回缓存文件名 sha256(去密钥URL)前32位.json。"""
    clean = sanitize_url(url)
    return hashlib.sha256(clean.encode('utf-8')).hexdigest()[:32] + '.json'


def _cache_path(url):
    if _CACHE_DIR is None:
        return None
    clean = sanitize_url(url)
    return _CACHE_DIR / cache_file_name(clean)


def get_json(url, timeout=18, headers=None, retries=3, auth_query=None):
    """优先读磁盘缓存；否则直连 HTTPS JSON API；限流退避；离线/失败记录缺失 URL。
    安全硬约束：auth_query（如 api_key）仅在发起 HTTP 请求的局部变量 req_url 中临时拼接，
    绝不写入缓存哈希、缓存文件名、missing_urls.txt、异常消息或 notes。url 入参本身若带 api_key 也会先剥离。
    """
    global _OFFLINE
    clean_url = sanitize_url(url)
    cp = _cache_path(clean_url)
    if cp is not None and cp.exists():
        try:
            return json.loads(cp.read_text(encoding='utf-8'))
        except Exception:
            pass

    if clean_url in MISSING_URLS:
        raise RuntimeError('URL 已在缺失清单中（等待网页工具抓取入缓存）：' + clean_url[:90])
    if _OFFLINE:
        MISSING_URLS.append(clean_url)
        raise RuntimeError('离线/沙箱无直连网络，已登记缺失 URL（不含任何密钥）：' + clean_url[:90])

    h = {'User-Agent': BROWSER_UA, 'Accept': 'application/json'}
    if headers:
        h.update(headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    last_err = None
    conn_fails = 0
    for attempt in range(retries):
        req_url = clean_url
        if auth_query:
            sep = '&' if urllib.parse.urlsplit(clean_url).query else '?'
            req_url = clean_url + sep + urllib.parse.urlencode({k: v for k, v in auth_query.items() if v})
        try:
            req = urllib.request.Request(req_url, headers=h)
            with opener.open(req, timeout=timeout) as r:
                obj = json.loads(r.read().decode('utf-8'))
                if cp is not None:
                    tmp = cp.with_suffix('.tmp')
                    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding='utf-8')
                    os.replace(tmp, cp)
                time.sleep(0.12)
                return obj
        except urllib.error.HTTPError as e:
            # 不把 HTTPError 对象本身向外抛（其 .url 属性可能带完整请求地址），改为构造只含状态码与无密钥URL的错误
            code = e.code
            last_err = RuntimeError(f'HTTP {code} 请求未成功（密钥仅在请求时附加，未落盘）：{clean_url[:100]}')
            if code == 404:
                break
            if code == 429:
                break
            if code in (403, 500, 502, 503):
                time.sleep(1.5 * (attempt + 1))
                continue
            break
        except (socket.gaierror, ConnectionRefusedError) as e:
            last_err = RuntimeError('网络连接失败：' + _redact(e))
            conn_fails += 1
            if conn_fails >= 1:
                _OFFLINE = True
                break
        except Exception as e:
            last_err = RuntimeError('请求异常：' + _redact(e))
            time.sleep(0.8 * (attempt + 1))
        finally:
            req_url = None
    if clean_url not in MISSING_URLS:
        MISSING_URLS.append(clean_url)
    raise last_err or RuntimeError('请求失败：' + clean_url[:90])


def write_missing_urls(out_dir):
    out = Path(out_dir) / 'missing_urls.txt'
    uniq = list(dict.fromkeys(sanitize_url(u) for u in MISSING_URLS))
    MISSING_URLS[:] = uniq
    out.write_text('\n'.join(uniq) + ('\n' if uniq else ''), encoding='utf-8')
    return uniq


def norm_name(t):
    return re.sub(r'[^a-z0-9]', '', (t or '').lower())


def clean_en_name(en):
    if not en:
        return ''
    s = re.sub(r'（[^）]*）', '', en).strip()
    s = re.sub(r'\b(Jr\.?|III|IV|II|Sir|Prof\.?)\b', '', s, flags=re.I).strip()
    return re.sub(r'\s+', ' ', s)


def name_parts(en):
    s = clean_en_name(en)
    parts = [p for p in s.split() if len(re.sub(r'[^A-Za-z]', '', p)) >= 2]
    if not parts:
        return '', ''
    return parts[0], parts[-1]


def given_ok(display_name, en):
    first, last = name_parts(en)
    if not last or norm_name(last) not in norm_name(display_name):
        return False
    dn = norm_name(display_name)
    f = norm_name(first)
    return bool(f) and (f in dn or (f[0] in dn))


def extract_orcids_from_text(text):
    out = []
    for f in re.findall(r'\b\d{4}-\d{4}-\d{4}-\d{3}[\dX]\b', text or ''):
        if f not in out and not f.startswith('0000-0000'):
            out.append(f)
    return out


def orcid_personal(oid):
    oid = oid.strip().rstrip('/').split('/')[-1]
    if not re.fullmatch(r'\d{4}-\d{4}-\d{4}-\d{3}[\dX]', oid):
        return None
    d = get_json(f'https://pub.orcid.org/v3.0/{oid}/personal-details', timeout=15,
                 headers={'Accept': 'application/json'})
    nm = d.get('name') or {}
    fam = (nm.get('family-name') or {}).get('value') or ''
    giv = (nm.get('given-names') or {}).get('value') or ''
    return dict(oid=oid, family=fam, given=giv)


def orcid_matches(oid, en):
    try:
        info = orcid_personal(oid)
        if not info or not info['family']:
            return ''
        first, last = name_parts(en)
        fam_norm = norm_name(info['family'])
        last_norm = norm_name(last)
        if last_norm and (last_norm in fam_norm or (fam_norm in last_norm and len(fam_norm) >= 4)):
            if info['given']:
                given_n = norm_name(info['given'])
                first_n = norm_name(first)
                if first_n and given_n and first_n[0] != given_n[0]:
                    return ''
            return info['oid']
    except Exception:
        return ''
    return ''


def oa_get(path, params=None):
    key = _auto_key()
    p = {k: v for k, v in dict(params or {}).items() if k.lower() not in SENSITIVE_QUERY_PARAMS}
    url = 'https://api.openalex.org/' + path
    if p:
        url += '?' + urllib.parse.urlencode(p)
    auth = {'api_key': key} if key else None
    return get_json(url, timeout=20, headers={'User-Agent': 'AwardTalentIngest/1.0 (mailto:research@example.org)'}, auth_query=auth)


def oa_author_by_id(aid):
    aid = aid.strip().rstrip('/').split('/')[-1]
    if not re.fullmatch(r'A\d+', aid):
        return None
    try:
        return oa_get('authors/' + aid)
    except Exception:
        return None


def oa_author_by_orcid(oid):
    try:
        return oa_get('authors/orcid:' + oid)
    except Exception:
        return None


def _oa_inst_context(a):
    hist_insts = [i.get('display_name', '') for i in (a.get('affiliations') or []) if isinstance(i, dict)]
    last_insts = [i.get('display_name', '') for i in (a.get('last_known_institutions') or []) if isinstance(i, dict)]
    country_codes = {i.get('country_code') for i in (a.get('last_known_institutions') or []) if isinstance(i, dict)}
    return last_insts, hist_insts, country_codes


def _org_tokens_from(text):
    return [w for w in re.findall(r'[A-Za-z]{4,}', text or '') if w.lower() not in GENERIC_ORG_WORDS]


def _author_aff_hit(a, org_tokens):
    last_insts, hist_insts, _ = _oa_inst_context(a)
    all_inst_norm = norm_name(' '.join(last_insts + hist_insts))
    return sum(1 for w in dict.fromkeys(org_tokens) if norm_name(w) in all_inst_norm)


def _authorship_byline_hit(auth_entry, org_tokens):
    """单篇论文署名单位（institutions / raw_affiliation_strings）与目标机构关键词匹配——最贴近“该时期任职经历”。"""
    inst_names = [i.get('display_name', '') for i in (auth_entry.get('institutions') or []) if isinstance(i, dict)]
    raws = auth_entry.get('raw_affiliation_strings') or []
    blob = norm_name(' '.join(inst_names + raws))
    return sum(1 for w in dict.fromkeys(org_tokens) if norm_name(w) in blob)


def _summarize_candidate(a):
    last_insts, _, _ = _oa_inst_context(a)
    oid = ((a.get('ids') or {}).get('orcid') or '').replace('https://orcid.org/', '')
    aid = str(a.get('id') or '').rstrip('/').split('/')[-1]
    return f"{aid}（{a.get('display_name', '')}，机构：{'/'.join(last_insts[:2]) or '未标'}，论文数{a.get('works_count', 0)}，ORCID:{oid or '无'}）"


def find_openalex_author(v, verified_orcid='', known_dois=None):
    """严格身份确认（不再靠“名字+国家+发文量”打分自动选人；works_count 只用于候选展示排序）：
    自动确认仅限两条硬路径之一：
      A. 已通过 ORCID 官方 personal-details 核名的 ORCID，且 OpenAlex authors/orcid 节点存在、姓名一致且 ORCID 无冲突；
      B. 已知代表作 DOI（来自官方传记/用户核实或 v[56] 既有 DOI）在 OpenAlex 单篇记录中确有该作者署名，
         且该篇署名单位或其 OpenAlex 历史/现职机构与目标机构相符（或该节点 ORCID 经官方核名一致）。
    其余情况一律返回 (None, ...)，由上层标记“作者身份待核”并附候选清单供人工选择，绝不自动把指标写到陌生人名下。
    返回 (author_dict_or_None, how_str, pending_note_or_empty)。
    """
    en = clean_en_name(v[2])
    if verified_orcid:
        oa = oa_author_by_orcid(verified_orcid)
        if oa and given_ok(oa.get('display_name', ''), en):
            node_oid = ((oa.get('ids') or {}).get('orcid') or '').replace('https://orcid.org/', '').lower()
            if node_oid and node_oid != verified_orcid.lower():
                return None, '', f'OpenAlex 节点 ORCID({node_oid}) 与已核名 ORCID({verified_orcid}) 冲突，已拒绝合并，作者身份待核。'
            return oa, f'ORCID {verified_orcid} 经官方核名且精确匹配 OpenAlex 节点', ''

    org_tokens = _org_tokens_from(v[21] or '')
    dois_to_try = list(dict.fromkeys([d.strip() for d in (known_dois or []) if d and d.strip()]))[:6]
    confirmed_by_doi = None
    for doi in dois_to_try:
        enc = urllib.parse.quote(doi, safe='/:()')
        try:
            one = oa_get('works/https://doi.org/' + enc)
        except Exception:
            continue
        for auth_entry in (one.get('authorships') or []):
            author_info = auth_entry.get('author') or {}
            aid_full = author_info.get('id') or ''
            if not aid_full or not given_ok(author_info.get('display_name', ''), en):
                continue
            cand = oa_author_by_id(aid_full)
            if not cand or not given_ok(cand.get('display_name', ''), en):
                continue
            # 交叉证据1：该节点 ORCID 经官方 personal-details 核名一致
            cand_oid = ((cand.get('ids') or {}).get('orcid') or '').replace('https://orcid.org/', '')
            orcid_cross_ok = bool(cand_oid and orcid_matches(cand_oid, en))
            # 交叉证据2：机构相符（优先看该篇论文的署名单位，再看历史/现职机构）
            aff_hit = _author_aff_hit(cand, org_tokens)
            byline_hit = _authorship_byline_hit(auth_entry, org_tokens)
            if orcid_cross_ok or (org_tokens and (aff_hit >= 1 or byline_hit >= 1)):
                why = ('已知代表作DOI核实本人署名+ORCID交叉核名一致' if orcid_cross_ok
                       else f'已知代表作DOI核实本人署名（{doi}）+署名/历史机构相符（命中机构词 {aff_hit or byline_hit} 个）')
                confirmed_by_doi = (cand, why)
                break
        if confirmed_by_doi:
            return confirmed_by_doi[0], confirmed_by_doi[1], ''

    # 未能硬确认：只检索并展示候选供人工核对，绝不自动选中
    first, last = name_parts(en)
    if not last:
        return None, '', ''
    cands_preview = ''
    try:
        res = oa_get('authors', {'search': en, 'per-page': 8})
        pool = []
        for a in res.get('results') or []:
            if given_ok(a.get('display_name', ''), en):
                pool.append((_author_aff_hit(a, org_tokens), a.get('works_count') or 0, a))
        pool.sort(key=lambda x: (-x[0], -x[1]))
        tops = [_summarize_candidate(x[2]) for x in pool[:3]]
        if tops:
            cands_preview = '；近似姓名候选（仅参考，未自动采纳）：' + ' | '.join(tops)
    except Exception:
        pass
    pending = (f'作者身份待核：未提供经核名的 ORCID，也未能用已知代表作 DOI+相符机构（或 ORCID）交叉确认本人 OpenAlex 节点，'
               f'为避免同名误合并，论文数/被引/代表作/合作网络指标一律未自动填写。{cands_preview} '
               f'处理建议：补充官方主页/ORCID 核名后的 v[71]（ORCID）或官方传记/得主页列出的代表作 DOI（--known-dois）后重跑。')
    return None, '', pending


def representative_works(oa_author, en, n=3):
    aid_full = oa_author['id']
    aid_short = aid_full.rstrip('/').split('/')[-1]
    try:
        res = oa_get('works', {'filter': f'author.id:{aid_full}', 'sort': 'cited_by_count:desc', 'per-page': 25})
    except Exception:
        return []
    cands = []
    for w in res.get('results') or []:
        doi = (w.get('doi') or '').replace('https://doi.org/', '').strip()
        title = (w.get('title') or '').strip()
        if not doi or not title or (w.get('cited_by_count') or 0) < 5:
            continue
        if re.search(r'^(erratum|correction|retraction|editorial|comment on)\b', title, re.I):
            continue
        if w.get('type') not in (None, 'article', 'review', 'book', 'book-chapter', 'proceedings-article', 'preprint'):
            continue
        cands.append((w, doi, title))
        if len(cands) >= 12:
            break

    chosen = []
    for w, doi, title in cands:
        if len(chosen) >= n:
            break
        encoded = urllib.parse.quote(doi, safe='/:()')
        try:
            one = oa_get('works/https://doi.org/' + encoded)
        except Exception:
            continue
        ids = [str((a.get('author') or {}).get('id') or '').rstrip('/').split('/')[-1] for a in (one.get('authorships') or [])]
        if aid_short not in ids:
            continue
        venue = ((one.get('primary_location') or {}).get('source') or {}).get('display_name') or '出版信息未标'
        cited = one.get('cited_by_count') or 0
        yr = one.get('publication_year') or w.get('publication_year') or ''
        t = (one.get('type') or '').lower()
        wt = '综述论文' if t == 'review' else ('图书专著' if t == 'book' else ('图书章节' if t == 'book-chapter' else ('会议论文' if t == 'proceedings-article' else '研究论文')))
        chosen.append(dict(title=title, year=str(yr), doi=doi, cited=cited, venue=venue, wtype=wt))
    return chosen


def format_works_fields(chosen):
    today = datetime.date.today().isoformat()
    lines = [f"{i}. {w['title']}（{w['year']}年，{w['venue']}，{w['wtype']}，被引 {w['cited']} 次〔OpenAlex，截至{today}〕）DOI: {w['doi']}"
             for i, w in enumerate(chosen, 1)]
    return '\n'.join(lines), '；'.join(w['year'] for w in chosen), '; '.join(w['doi'] for w in chosen)


def format_geo_directions(lat, lon):
    lat, lon = float(lat), float(lon)
    ns = '北纬' if lat >= 0 else '南纬'
    ew = '东经' if lon >= 0 else '西经'
    return f"{ns} {abs(lat):.4f}°，{ew} {abs(lon):.4f}°"


def extract_city_and_state(place_text):
    first_seg = re.split(r'[，,、/（(]', place_text)[0].strip()
    state_code = ''
    city = first_seg
    m = re.match(r"^([A-Za-z][A-Za-z\s\.\-\']*?)[,\s]+([A-Z]{2})$", first_seg)
    if m:
        city = m.group(1).strip()
        state_code = m.group(2)
    return city, US_STATES.get(state_code, '')


def geocode_place(place_text, country=''):
    """Open-Meteo 地理编码 + 国家代码（ISO-2）及美国州全名校验；最多3次重试；输出带东南西北方向格式。"""
    if not place_text or not place_text.strip():
        return ''
    city, state_full = extract_city_and_state(place_text)
    if len(city) < 2:
        return ''
    country_iso = next((iso for k, iso in COUNTRY_ISO.items() if k in (country or '') or k in (place_text or '')), '')
    params = {'name': city, 'count': 20, 'format': 'json',
              'language': ('zh' if re.search(r'[一-鿿]', city) else 'en')}
    if country_iso:
        params['countryCode'] = country_iso
    u = 'https://geocoding-api.open-meteo.com/v1/search?' + urllib.parse.urlencode(params)
    try:
        j = get_json(u, timeout=15, retries=3)
        results = j.get('results') or []
    except Exception:
        return ''
    for r in results:
        if country_iso and r.get('country_code') != country_iso:
            continue
        if state_full and (r.get('admin1') or '') != state_full:
            continue
        rn = (r.get('name') or '').lower().replace('-', ' ')
        for a, b in (('é', 'e'), ('è', 'e'), ('ô', 'o'), ('ü', 'u'), ('ä', 'a'), ('ö', 'o'), ('å', 'a'), ('ø', 'o')):
            rn = rn.replace(a, b)
        cn = city.lower().replace('-', ' ')
        if rn != cn and norm_name(rn) != norm_name(cn):
            continue
        return format_geo_directions(r['latitude'], r['longitude'])
    return ''


def compute_network_metrics(oa_author, self_oa_id, max_works=400, award_year='', max_cumulative_works=10000):
    """合作网络指标口径严格区分（列名遵循网站固定96列模板，不改列名）：
    - 77 累计合作者人数：游标分页拉取该作者**全部**论文统计去重非本人合作者（硬上限 max_cumulative_works 篇）。
      只有当确实拉齐全部论文（fetched >= total_count 或无下一页游标）时才填入 77，保证“累计”名副其实；
      若极端高产作者超出上限未拉全，77 留空并在 notes/metrics_detail 如实记录部分样本统计，绝不拿近期样本冒充累计。
    - 78 国际合作论文比例、79 跨机构合作论文比例、80 合作网络密度：按 publication_date:desc 取最近 max_works 篇样本计算（4位小数）。
      所有 quote 明确写明样本起止日期、纳入论文数、作者总论文数、查询日期与公式，绝不冒充全生涯普查比例。
    - 另算“获奖前五年”指标（award_year 往前推 5 个完整自然年，严格不含获奖当年与获奖后）：
      合作者人数、重复合作者比例（窗口内合作>=2篇的合作者数/窗口去重合作者总数），连同窗口起止日期、纳入论文数、
      查询日期与完整性标记存入返回的 metrics_detail，并由上层写入 notes（不新增网站列，不破坏96列索引）。
    """
    self_oa_id = str(self_oa_id or '').rstrip('/').split('/')[-1]
    today = datetime.date.today().isoformat()
    first_res = oa_get('works', {'filter': f'author.id:{self_oa_id}', 'sort': 'publication_date:desc', 'per-page': 200, 'cursor': '*'})
    total_count = int((first_res.get('meta') or {}).get('count') or 0)
    pages = [first_res]
    cursor = first_res.get('meta', {}).get('next_cursor')
    seen_cursors = set()

    # 拉全量（用于77全生涯累计与获奖前五年窗口）：只认游标耗尽（next_cursor 为空）才算拉到底，
    # 避免仅凭 meta.count 提前截停；上限 max_cumulative_works 保护极端接口成本
    while cursor and cursor not in seen_cursors:
        fetched_so_far = sum(len(p.get('results') or []) for p in pages)
        if fetched_so_far >= max_cumulative_works:
            break
        seen_cursors.add(cursor)
        p = oa_get('works', {'filter': f'author.id:{self_oa_id}', 'sort': 'publication_date:desc', 'per-page': 200, 'cursor': cursor})
        pages.append(p)
        cursor = p.get('meta', {}).get('next_cursor')
        if not (p.get('results') or []):
            break

    all_works = []
    for p in pages:
        all_works.extend(p.get('results') or [])
    all_works = all_works[:max_cumulative_works]
    n_all = len(all_works)
    if not n_all:
        return {}

    fetched_complete = not cursor

    def work_coauthors(w):
        out = []
        for a in (w.get('authorships') or []):
            aid_short = str(((a.get('author') or {}).get('id')) or '').rstrip('/').split('/')[-1]
            if aid_short and aid_short != self_oa_id:
                out.append(aid_short)
        return sorted(set(out))

    # 77：全生涯去重合作者（仅当全量拉齐时填列）
    full_coauthor_set = set()
    for w in all_works:
        full_coauthor_set.update(work_coauthors(w))

    # 78–80：最近 max_works 篇样本
    sample_works = all_works[:max_works]
    n_w = len(sample_works)
    dates = sorted(d for d in ((w.get('publication_date') or '')[:10] for w in sample_works) if len(d) == 10)
    sample_start = dates[0] if dates else ''
    sample_end = dates[-1] if dates else ''

    coauthors_sample = set()
    intl = 0
    multi_inst = 0
    freq = {}
    pairs = set()
    pair_map = {}
    for w in sample_works:
        aus = w.get('authorships') or []
        a_ids = work_coauthors(w)
        inst_ids = set()
        countries = set()
        for a in aus:
            for inst in (a.get('institutions') or []):
                iid = inst.get('id')
                cc = inst.get('country_code')
                if iid:
                    inst_ids.add(iid)
                if cc:
                    countries.add(cc)
        for cid in a_ids:
            coauthors_sample.add(cid)
            freq[cid] = freq.get(cid, 0) + 1
        if len(countries) >= 2:
            intl += 1
        if len(inst_ids) >= 2:
            multi_inst += 1
        pair_map[w.get('id', str(len(pair_map)))] = a_ids

    top_nodes = [k for k, _ in sorted(freq.items(), key=lambda kv: (-kv[1], kv[0]))[:300]]
    node_set = set(top_nodes)
    n_nodes = len(top_nodes)
    for ids_list in pair_map.values():
        pids = [x for x in ids_list if x in node_set]
        for i in range(len(pids)):
            for j in range(i + 1, len(pids)):
                pairs.add((pids[i], pids[j]))
    edges = len(pairs)
    density = (2.0 * edges / (n_nodes * (n_nodes - 1))) if n_nodes >= 2 else 0.0

    values = {'78': f'{intl / n_w:.4f}', '79': f'{multi_inst / n_w:.4f}', '80': f'{density:.4f}'}
    sample_meta_str = f'样本按 publication_date:desc 取最近 {n_w} 篇（非全生涯均值），样本发表日期范围 {sample_start} 至 {sample_end}，作者论文总数 {total_count}，查询日期 {today}'
    quotes = {
        '78': f'OpenAlex {self_oa_id}：{sample_meta_str}；其中参与机构覆盖>=2个国家的国际合作论文 {intl} 篇，比例={intl}/{n_w}={intl/n_w:.4f}',
        '79': f'OpenAlex {self_oa_id}：{sample_meta_str}；其中署名机构数>=2个的跨机构合作论文 {multi_inst} 篇，比例={multi_inst}/{n_w}={multi_inst/n_w:.4f}',
        '80': f'OpenAlex {self_oa_id}：{sample_meta_str}；取样本内最高频至多300位合作者（本样本实际 {n_nodes} 位）构成共现子网，无向边数={edges}，网络密度=2E/[N(N-1)]={density:.4f}',
    }
    detail = {
        'query_date': today,
        'oa_id': self_oa_id,
        'total_works_reported_by_openalex': total_count,
        'career_coauthor_cumulative_complete': bool(fetched_complete),
        'recent_sample_78_80': {
            'sample_size_papers': n_w, 'date_start': sample_start, 'date_end': sample_end,
            'distinct_coauthors_in_sample': len(coauthors_sample),
            'international_papers': intl, 'multi_institution_papers': multi_inst,
            'network_top_nodes_cap': 300, 'network_actual_nodes': n_nodes, 'network_edges': edges,
            'note': '78/79/80 为近期论文样本指标；77 仅在 career_coauthor_cumulative_complete=True 时为全生涯累计值。',
        },
    }

    wc_card = oa_author.get('works_count') if isinstance(oa_author, dict) else None
    diff_note = (f'（注：author.id 检索过滤口径共 {total_count} 篇，与作者主页卡片 works_count={wc_card} 存在类型/合并记录统计差异，合作者统计按实际纳入的 {n_all} 篇 authorships 去重计算）'
                 if wc_card and int(wc_card) != total_count else '')
    if fetched_complete:
        values['77'] = str(len(full_coauthor_set))
        quotes['77'] = f'OpenAlex {self_oa_id} 全生涯累计口径：共纳入 {n_all} 篇论文（分页游标已全部拉到底 next_cursor 耗尽，检索计数 {total_count}）{diff_note}，查询日期 {today}；全生涯非本人去重合作者人数={len(full_coauthor_set)}'
        detail['career_distinct_coauthors_full'] = len(full_coauthor_set)
        detail['career_works_included_for_77'] = n_all
    else:
        detail['partial_career_coauthor_count_not_written_to_77'] = len(full_coauthor_set)
        detail['partial_career_works_fetched'] = n_all
        quotes['77'] = ''

    # 获奖前五年窗口（严格不含获奖当年）
    pre_summary = ''
    if str(award_year or '').strip().isdigit():
        ay = int(str(award_year).strip()[:4])
        w_start, w_end = f'{ay - 5}-01-01', f'{ay - 1}-12-31'
        # 全量已拉齐 或 拉到的最旧论文日期已早于窗口起点 => 窗口内论文无遗漏
        min_fetched_date = min((w.get('publication_date') or '9999-12-31')[:10] for w in all_works)
        window_complete = fetched_complete or (min_fetched_date <= w_start)
        pre_works = [w for w in all_works if w_start <= (w.get('publication_date') or '')[:10] <= w_end]
        pre_freq = {}
        for w in pre_works:
            for cid in work_coauthors(w):
                pre_freq[cid] = pre_freq.get(cid, 0) + 1
        pre_total_co = len(pre_freq)
        pre_repeat_co = sum(1 for c in pre_freq.values() if c >= 2)
        pre_repeat_ratio = round(pre_repeat_co / pre_total_co, 4) if pre_total_co else None
        detail['pre_award_5y'] = {
            'definition': '获奖前5个完整自然年（不含获奖当年与获奖后）',
            'award_year': ay, 'window_start': w_start, 'window_end': w_end,
            'papers_in_window': len(pre_works), 'window_complete': bool(window_complete),
            'distinct_coauthors': pre_total_co,
            'repeat_coauthors_ge2_papers': pre_repeat_co,
            'repeat_coauthor_ratio': pre_repeat_ratio,
            'query_date': today,
            'formula': '重复合作者比例 = 窗口内合作>=2篇的去重合作者人数 / 窗口内全部去重合作者人数',
        }
        if window_complete:
            ratio_txt = f'{pre_repeat_ratio:.4f}' if pre_repeat_ratio is not None else ''
            pre_summary = (f'获奖前五年[{w_start}至{w_end}，不含获奖当年]合作指标：合作者 {pre_total_co} 人、'
                           f'重复合作者比例 {ratio_txt}（窗口内论文 {len(pre_works)} 篇，合作>=2篇者 {pre_repeat_co} 人；'
                           f'查询日期 {today}，完整窗口无截断，详见 metrics_detail.pre_award_5y）')
        else:
            detail['pre_award_5y']['note'] = '作者论文数超出分页上限，未能覆盖整个获奖前窗口，已保留部分统计并标记 window_complete=False'
            pre_summary = f'获奖前五年[{w_start}至{w_end}]窗口未拉全（仅覆盖到 {min_fetched_date}，部分窗口统计见 metrics_detail.pre_award_5y，未冒充完整窗口值）'

    return {
        'values': values,
        'quotes': quotes,
        'detail': detail,
        'pre_award_summary': pre_summary,
        'partial_77_note': ('' if fetched_complete else f'作者论文总数 {total_count} 超过本次全量分页上限 {max_cumulative_works} 篇（已拉 {n_all} 篇，部分样本去重合作者 {len(full_coauthor_set)} 人），为避免把样本值误当“累计”填入第77列，77 已留空并仅在 metrics_detail 记录部分统计。'),
    }


def enrich(v_in, research_sources=None, oa_id_hint='', network=True, max_works=400, known_dois=None):
    """返回 dict(found, notes, oa_id, evidence, metrics_detail)。evidence 自动为 API 算出的硬指标附带可核查来源。"""
    v = (list(v_in) + [''] * 96)[:96]
    v = [str(x or '') for x in v]
    en = clean_en_name(v[2])
    found = {}
    notes = []
    evidence = {}
    metrics_detail = {}
    verified_orcid = ''

    try:
        cands = []
        if v[71].strip():
            cands.append(v[71].strip())
        for s in (research_sources or []):
            if s.get('text'):
                cands.extend(extract_orcids_from_text(s.get('text')))
        verified_orcid = next((ok for ok in (orcid_matches(c, en) for c in dict.fromkeys(cands)) if ok), '')
    except Exception:
        pass

    all_known_dois = [d for d in (known_dois or []) if d]
    if v[56].strip():
        all_known_dois.extend(d for d in re.split(r'[;；,\s]+', v[56]) if DOI_LIKE(d))

    oa = None
    oa_how = ''
    try:
        oa, oa_how, pending_note = find_openalex_author(v, verified_orcid, known_dois=all_known_dois)
        if pending_note and not oa:
            notes.append(pending_note)
    except Exception as e:
        notes.append('OpenAlex 作者检索异常（已跳过，不猜人）：' + _redact(str(e))[:120])

    if not verified_orcid and oa:
        try:
            cand_oid = ((oa.get('ids') or {}).get('orcid') or '').replace('https://orcid.org/', '')
            if cand_oid and orcid_matches(cand_oid, en):
                verified_orcid = cand_oid
        except Exception:
            pass
    if verified_orcid and not v[71].strip():
        found['71'] = verified_orcid
        notes.append(f'ORCID {verified_orcid} 经 ORCID 官方接口姓名核对')
        evidence['71'] = {
            'url': f'https://pub.orcid.org/v3.0/{verified_orcid}/personal-details',
            'quote': f'ORCID 官方 personal-details 姓名记录核对一致：family/given 与本人匹配，ORCID={verified_orcid}',
            'kind': 'api',
        }

    oa_id = ''
    try:
        # oa_id_hint 也须通过机构或 ORCID 交叉核验才采纳（不能只凭名字相符）
        if not oa and oa_id_hint:
            cand_oa = oa_author_by_id(oa_id_hint)
            if cand_oa and given_ok(cand_oa.get('display_name', ''), en):
                node_oid = ((cand_oa.get('ids') or {}).get('orcid') or '').replace('https://orcid.org/', '')
                oid_cross_ok = (bool(verified_orcid) and node_oid.lower() == verified_orcid.lower()) or bool(node_oid and orcid_matches(node_oid, en))
                aff_cross_ok = _author_aff_hit(cand_oa, _org_tokens_from(v[21])) >= 1
                if oid_cross_ok or aff_cross_ok:
                    oa = cand_oa
                    oa_how = '指定 OpenAlex 节点（oa_id_hint）经姓名+机构/ORCID 交叉核验一致'
                else:
                    notes.append(f'指定的 oa_id={oa_id_hint} 仅姓名拼写相近，未通过机构或 ORCID 交叉核验，已按“作者身份待核”拒绝自动写入指标（确属本人请补充 ORCID 或 --known-dois）。')
        if oa:
            oa_id = oa['id'].rstrip('/').split('/')[-1]
            oa_author_url = f'https://api.openalex.org/authors/{oa_id}'
            if not v[72].strip() and oa.get('works_count') is not None:
                found['72'] = str(oa['works_count'])
                evidence['72'] = {'url': oa_author_url, 'quote': f"OpenAlex 作者记录 id={oa_id}，works_count（论文总数）={oa['works_count']}", 'kind': 'api'}
            if not v[73].strip() and oa.get('cited_by_count') is not None:
                found['73'] = str(oa['cited_by_count'])
                evidence['73'] = {'url': oa_author_url, 'quote': f"OpenAlex 作者记录 id={oa_id}，cited_by_count（总被引次数）={oa['cited_by_count']}", 'kind': 'api'}
            if not v[51].strip():
                ws = representative_works(oa, en, 3)
                if ws:
                    v51, v53, v56 = format_works_fields(ws)
                    found['51'], found['53'], found['56'] = v51, v53, v56
                    notes.append(f'代表作经 OpenAlex {oa_id} 单篇 DOI 逐篇核验署名（{oa_how}）')
                    for col, w in (('51', ws[0]), ('53', ws[0]), ('56', ws[0])):
                        evidence[col] = {
                            'url': 'https://doi.org/' + w['doi'],
                            'quote': f"代表作首篇 {w['title']}（{w['year']}），OpenAlex 单篇 DOI 记录作者含 {oa_id}，被引 {w['cited']} 次（多篇完整列表见字段值）",
                            'kind': 'api',
                        }
            if network:
                try:
                    nm = compute_network_metrics(oa, oa_id, max_works=max_works, award_year=v[18])
                    vals, quotes = nm.get('values', {}), nm.get('quotes', {})
                    metrics_detail = nm.get('detail') or {}
                    for col, val in vals.items():
                        if not v[int(col)].strip() and quotes.get(col):
                            found[col] = val
                            evidence[col] = {'url': f'https://api.openalex.org/authors/{oa_id}/works', 'quote': quotes[col], 'kind': 'api'}
                    notes.append('合作网络指标口径：77 为全生涯累计合作者（拉齐全量才填），78/79/80 为近期论文样本比例与密度（样本起止日期、论文数、查询日期见各字段证据 quote）')
                    if nm.get('pre_award_summary'):
                        notes.append(nm['pre_award_summary'])
                    if nm.get('partial_77_note'):
                        notes.append(nm['partial_77_note'])
                except Exception as e:
                    notes.append(f'合作网络指标计算跳过（不影响其他字段）：{_redact(str(e))[:100]}')
    except Exception as e:
        notes.append('OpenAlex 指标计算遇到异常已跳过：' + _redact(str(e))[:120])
    try:
        if v[63].strip() and not v[65].strip():
            co = geocode_place(v[63], v[64])
            if co:
                found['65'] = co
                notes.append(f'城市经纬度按工作地 {v[63]} 核验（国家与州名一致）')
                city_part = extract_city_and_state(v[63])[0]
                evidence['65'] = {
                    'url': 'https://geocoding-api.open-meteo.com/v1/search?name=' + urllib.parse.quote(city_part),
                    'quote': f"Open-Meteo 地理编码 {v[63]}（国家代码匹配） -> {co}",
                    'kind': 'api',
                }
    except Exception:
        pass
    return dict(found=found, notes=[_redact(n) for n in notes], oa_id=oa_id, evidence=evidence, metrics_detail=metrics_detail)


def DOI_LIKE(s):
    return bool(re.fullmatch(r'10\.\d{4,9}/\S+', str(s or '').strip(), flags=re.I))
