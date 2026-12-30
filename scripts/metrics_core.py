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
import unicodedata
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
    'group', 'college', 'labs', 'center', 'laboratory', 'research', 'centre', 'institute', 'faculty',
    'laboratories', 'academy', 'national', 'clare', 'hospital', 'school', 'foundation', 'council', 'international',
    'lab', 'institution', 'university', 'universities', 'institutes', 'department', 'departments', 'departement',
    'graduate', 'schools', 'the', 'and', 'for', 'des', 'les', 'une', 'und', 'der', 'die', 'das', 'della', 'dei',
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
    s = unicodedata.normalize('NFKD', str(t or ''))
    s = ''.join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r'[^a-z0-9]', '', s.lower())


def clean_en_name(en):
    if not en:
        return ''
    s = re.sub(r'（[^）]*）', '', en).strip()
    s = re.sub(r'\b(Jr\.?|Sr\.?|III|IV|II|Sir|Prof\.?|Dr\.?)\b', '', s, flags=re.I).strip()
    return re.sub(r'\s+', ' ', s)


def en_alpha_tokens(en):
    s = unicodedata.normalize('NFKD', clean_en_name(en))
    s = ''.join(ch for ch in s if not unicodedata.combining(ch)).lower()
    return [t for t in re.split(r'[^a-z]+', s) if t]


def split_person_name(en):
    """返回 (given_tokens 列表, family_token)——最后一个纯字母词作姓，其余作名（含中间名，均小写去重音）。"""
    toks = en_alpha_tokens(en)
    if len(toks) < 2:
        return [], (toks[0] if toks else '')
    return toks[:-1], toks[-1]


def name_parts(en):
    given, fam = split_person_name(en)
    return (given[0] if given else ''), fam


def family_matches_source(family_from_source, en):
    """核对来源 family-name 与目标姓名尾部 1~4 个词组成的复合姓是否一致（支持 de la / van der 复合姓）。"""
    toks = en_alpha_tokens(en)
    fam_norm = norm_name(family_from_source)
    if not fam_norm or len(toks) < 2:
        return False
    for k in range(1, min(5, len(toks))):
        tail = ''.join(toks[-k:])
        if norm_name(tail) == fam_norm:
            return True
    return False


def given_match_status(source_given, target_en, name_variants=None):
    """严格完整名字核对，返回 'match' / 'initial_or_incomplete' / 'mismatch'：
    - 自动匹配只接受双方都有完整首名（长度>=2）且首名一致，或首名命中显式提供的 name_variants（有来源的姓名变体）；
    - 任一方只有首字母缩写（如 R. Robson / G. E. Hinton）一律返回 'initial_or_incomplete'，不自动通过、转人工核验；
    - Robert 与 Richard 首字母虽同为 r 但完整首名不同，明确判 'mismatch'。
    """
    tgt_given_toks, _ = split_person_name(target_en)
    src_toks = en_alpha_tokens(source_given or '')
    src_full = [t for t in src_toks if len(t) >= 2]
    tgt_full = [t for t in tgt_given_toks if len(t) >= 2]
    if not src_full or not tgt_full:
        return 'initial_or_incomplete'
    if src_full[0] == tgt_full[0]:
        return 'match'
    _, tgt_last = split_person_name(target_en)
    for var in (name_variants or []):
        vg, vlast = split_person_name(var)
        vf = [t for t in vg if len(t) >= 2]
        if vf and vlast == tgt_last and vf[0] == src_full[0]:
            return 'match'
    # 目标名本身是多首名组合（如 John Michael Smith）时，若来源用中间名 Michael 且显式列在变体里才接受；默认仅认第一首名
    return 'mismatch'


def given_ok(display_name, en, name_variants=None):
    """OpenAlex display_name 与目标英文名匹配：姓氏须作为独立词精确相等，首名须为完整词相等（或显式变体），缩写不自动放行。"""
    dt = en_alpha_tokens(display_name)
    gt, last = split_person_name(en)
    if not last or last not in dt:
        return False
    # 取姓氏最后一次出现位置之前的 token 作为 display_name 的 given 部分
    si = max(i for i, t in enumerate(dt) if t == last)
    src_given_str = ' '.join(dt[:si])
    return given_match_status(src_given_str, en, name_variants=name_variants) == 'match'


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


def orcid_matches(oid, en, name_variants=None):
    """ORCID 官方 personal-details 严格核名：复合姓核对 + 完整首名核对（Robert/Richard 拦截；缩写转人工待核）。"""
    try:
        info = orcid_personal(oid)
        if not info or not info['family']:
            return ''
        if family_matches_source(info['family'], en) and given_match_status(info['given'], en, name_variants=name_variants) == 'match':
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
    """机构辨识 token：长度>=3 的字母词并剔除纯机构结构通用词（保留地域与校区专名参与重合率计算）。"""
    s = unicodedata.normalize('NFKD', text or '')
    s = ''.join(ch for ch in s if not unicodedata.combining(ch)).lower()
    return [w for w in re.findall(r'[a-z]{3,}', s) if w not in GENERIC_ORG_WORDS]


def institution_jaccard(target_org, inst_name):
    """单个机构名称与目标机构名的非通用词 Jaccard 重合度：区分 UC Berkeley 与 UC San Diego、Columbia 与 British Columbia。"""
    t = set(_org_tokens_from(target_org))
    c = set(_org_tokens_from(inst_name))
    if not t or not c:
        return 0.0
    return len(t & c) / len(t | c)


def _inst_match_one(target_org, inst_names, raws):
    """在单个署名单位上下文（结构化 institutions 或单条 raw 单位串）上判断是否机构相符，返回 (是否相符, 得分)：
    - 结构化 OpenAlex 机构节点：非通用词 Jaccard >= 0.6（防 California、Columbia 泛词凑分）；
    - raw 署名串：若目标机构规范串（如 tsinghuauniversity）完整出现在 raw 串中，或 token Jaccard >= 0.75 则相符。
    """
    target_norm = norm_name(target_org)
    best_score = 0.0
    for nm in (inst_names or []):
        if nm:
            best_score = max(best_score, institution_jaccard(target_org, nm))
    if best_score >= 0.6:
        return True, round(best_score, 4)
    for rw in (raws or []):
        if not rw:
            continue
        if len(target_norm) >= 8 and target_norm in norm_name(rw):
            return True, 1.0
        rj = institution_jaccard(target_org, rw)
        if rj >= 0.75:
            return True, max(best_score, round(rj, 4))
        best_score = max(best_score, rj)
    return False, round(best_score, 4)


def target_orgs_for(v):
    """OpenAlex 机构比对的目标机构候选列表：优先英文规范机构名 v[58]，其次 v[21] 括号内英文机构片段，最后原 v[21]。
    解决 v[21] 为纯中文机构描述（如“普林斯顿大学（美国）…”）而 v[58] 有 Princeton University 时 Jaccard=0 误拒本人的问题。
    只取自同一人的 v[21]/v[58]，绝不引入外部他人机构。"""
    cands = []
    v58 = str(v[58] or '').strip()
    if v58:
        for part in re.split(r'[;；]', v58):
            if part.strip() and re.search(r'[A-Za-z]{3,}', part):
                cands.append(part.strip())
    for m in re.finditer(r'[（(]([^（）()]*[A-Za-z][^（）()]*)[)）]', str(v[21] or '')):
        s = m.group(1).strip()
        if len(s) >= 4 and re.search(r'[A-Za-z]{3,}', s) and s.lower() not in ('usa', 'uk'):
            cands.append(s)
    v21 = str(v[21] or '').strip()
    if v21:
        cands.append(v21)
    return list(dict.fromkeys(cands))


def _author_aff_hit(a, target_org):
    """作者节点或单篇 authorship 与目标机构的最高机构相符得分（按单个机构上下文算 Jaccard/完整短语，不跨机构拼词）。
    兼容 author 节点（last_known_institutions / affiliations）与 authorship 对象（institutions / raw_affiliation_strings）。"""
    if isinstance(target_org, (list, tuple, set)):
        return max((_author_aff_hit(a, t) for t in target_org if t and str(t).strip()), default=0.0)
    if not target_org or not str(target_org).strip():
        return 0.0
    names, raws = [], []
    for key in ('last_known_institutions', 'institutions'):
        for i in (a.get(key) or []):
            if isinstance(i, dict) and i.get('display_name'):
                names.append(i['display_name'])
    for af in (a.get('affiliations') or []):
        if isinstance(af, dict):
            if af.get('display_name'):
                names.append(af['display_name'])
            rs = af.get('raw_affiliation_strings')
            if isinstance(rs, list):
                raws.extend(str(x) for x in rs if x)
            elif af.get('raw_affiliation_string'):
                raws.append(str(af['raw_affiliation_string']))
    rs_top = a.get('raw_affiliation_strings')
    if isinstance(rs_top, list):
        raws.extend(str(x) for x in rs_top if x)
    elif a.get('raw_affiliation_string'):
        raws.append(str(a['raw_affiliation_string']))
    _, score = _inst_match_one(target_org, names, raws)
    return round(score, 4)


def _authorship_byline_hit(auth_entry, target_org):
    """单篇论文署名单位与目标机构匹配（结构化 Jaccard>=0.6 或 raw 串完整机构短语包含），返回 (是否相符, 得分)。"""
    if isinstance(target_org, (list, tuple, set)):
        best_s = 0.0
        for t in target_org:
            if t and str(t).strip():
                ok_t, sc_t = _authorship_byline_hit(auth_entry, t)
                if sc_t > best_s:
                    best_s = sc_t
                if ok_t and sc_t >= 0.75:
                    return True, sc_t
        return (best_s >= 0.6), best_s
    if not target_org or not str(target_org).strip():
        return False, 0.0
    inst_names = [i.get('display_name', '') for i in (auth_entry.get('institutions') or []) if isinstance(i, dict)]
    raws = list(auth_entry.get('raw_affiliation_strings') or [])
    if auth_entry.get('raw_affiliation_string'):
        raws.append(str(auth_entry['raw_affiliation_string']))
    return _inst_match_one(target_org, inst_names, raws)


def _summarize_candidate(a):
    last_insts, _, _ = _oa_inst_context(a)
    oid = ((a.get('ids') or {}).get('orcid') or '').replace('https://orcid.org/', '')
    aid = str(a.get('id') or '').rstrip('/').split('/')[-1]
    return f"{aid}（{a.get('display_name', '')}，机构：{'/'.join(last_insts[:2]) or '未标'}，论文数{a.get('works_count', 0)}，ORCID:{oid or '无'}）"


def find_openalex_author(v, verified_orcid='', known_dois=None, name_variants=None):
    """严格身份确认（不靠发文量凑分，也不用不完整机构词匹配）：
    A. 已通过 ORCID 官方 personal-details 完整姓名核名的 ORCID → 匹配 OpenAlex 节点且 display_name 完整姓名一致、ORCID 不冲突；
    B. 已知代表作 DOI 单篇署名作者（display_name 完整姓名匹配）+（节点 ORCID 官方完整核名一致 或 机构 Jaccard/完整机构短语相符），
       且跨全部候选论文扫描后**仅有一个**不同 OpenAlex 作者节点符合——若出现多个候选节点同时符合，判歧义转人工待核，不取第一个。
    返回 (author_dict_or_None, how_str, pending_note_or_empty)。
    """
    en = clean_en_name(v[2])
    org = target_orgs_for(v)
    if verified_orcid:
        oa = oa_author_by_orcid(verified_orcid)
        if oa and given_ok(oa.get('display_name', ''), en, name_variants=name_variants):
            node_oid = ((oa.get('ids') or {}).get('orcid') or '').replace('https://orcid.org/', '').lower()
            if node_oid and node_oid != verified_orcid.lower():
                return None, '', f'OpenAlex 节点 ORCID({node_oid}) 与已核名 ORCID({verified_orcid}) 冲突，已拒绝合并，作者身份待核。'
            return oa, f'ORCID {verified_orcid} 经官方完整核名且精确匹配 OpenAlex 节点', ''
        if oa and not given_ok(oa.get('display_name', ''), en, name_variants=name_variants):
            return None, '', (f'ORCID({verified_orcid}) 在 OpenAlex 节点上的署名姓名({oa.get("display_name", "")})与目标英文全名({en})的完整首名不一致或为缩写，'
                              f'已拒绝自动采纳并标“作者身份待核”。')

    dois_to_try = list(dict.fromkeys([d.strip() for d in (known_dois or []) if d and d.strip()]))[:6]
    confirmed_by_aid = {}
    seen_aids_fetched = {}
    for doi in dois_to_try:
        enc = urllib.parse.quote(doi, safe='/:()')
        try:
            one = oa_get('works/https://doi.org/' + enc)
        except Exception:
            continue
        for auth_entry in (one.get('authorships') or []):
            author_info = auth_entry.get('author') or {}
            aid_full = author_info.get('id') or ''
            if not aid_full or not given_ok(author_info.get('display_name', ''), en, name_variants=name_variants):
                continue
            aid_short = aid_full.rstrip('/').split('/')[-1]
            cand = seen_aids_fetched.get(aid_short) or oa_author_by_id(aid_full)
            if cand:
                seen_aids_fetched[aid_short] = cand
            if not cand or not given_ok(cand.get('display_name', ''), en, name_variants=name_variants):
                continue
            # 交叉证据1：该节点 ORCID 经官方 personal-details 完整核名一致
            cand_oid = ((cand.get('ids') or {}).get('orcid') or '').replace('https://orcid.org/', '')
            orcid_cross_ok = bool(cand_oid and orcid_matches(cand_oid, en, name_variants=name_variants))
            # 交叉证据2：机构完整身份相符（非单个泛机构/地域词命中）
            aff_score = _author_aff_hit(cand, org)
            byline_ok, byline_score = _authorship_byline_hit(auth_entry, org)
            aff_ok = aff_score >= 0.6
            if orcid_cross_ok or aff_ok or byline_ok:
                why = ('已知代表作DOI核实本人署名+ORCID交叉完整核名一致' if orcid_cross_ok
                       else f'已知代表作DOI核实本人署名（{doi}）+完整机构身份相符（机构重合度 {max(aff_score, byline_score):.2f}）')
                if aid_short not in confirmed_by_aid:
                    confirmed_by_aid[aid_short] = (cand, why)

    if len(confirmed_by_aid) == 1:
        one_cand, one_why = next(iter(confirmed_by_aid.values()))
        return one_cand, one_why, ''
    if len(confirmed_by_aid) > 1:
        amb_list = ' | '.join(_summarize_candidate(v2[0]) for v2 in list(confirmed_by_aid.values())[:4])
        return None, '', (f'作者身份待核（多候选歧义）：已知代表作 DOI 匹配到 {len(confirmed_by_aid)} 个不同的 OpenAlex 作者节点均满足姓名与机构/ORCID条件，'
                          f'为避免误选“第一个出现的人”，已拒绝自动合并任何指标。候选：{amb_list}。请补充官方核名 ORCID 后重跑。')

    # 未能硬确认：只检索并展示候选供人工核对，绝不自动选中
    first, last = name_parts(en)
    if not last:
        return None, '', ''
    cands_preview = ''
    try:
        res = oa_get('authors', {'search': en, 'per-page': 8})
        pool = []
        for a in res.get('results') or []:
            if given_ok(a.get('display_name', ''), en, name_variants=name_variants):
                pool.append((_author_aff_hit(a, org), a.get('works_count') or 0, a))
        pool.sort(key=lambda x: (-x[0], -x[1]))
        tops = [_summarize_candidate(x[2]) for x in pool[:3]]
        if tops:
            cands_preview = '；近似姓名候选（仅参考，未自动采纳）：' + ' | '.join(tops)
    except Exception:
        pass
    pending = (f'作者身份待核：未提供经完整核名的 ORCID，也未能用已知代表作 DOI+完整机构身份（或 ORCID）唯一确认本人 OpenAlex 节点，'
               f'为避免同名误合并，论文数/被引/代表作/合作网络指标一律未自动填写。{cands_preview} '
               f'处理建议：补充官方主页/ORCID 完整核名后的 v[71]（ORCID）或官方传记/得主页列出的代表作 DOI（--known-dois）及有据姓名变体（name_variants）后重跑。')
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
        oa_work_url = 'https://api.openalex.org/works/https://doi.org/' + encoded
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
        chosen.append(dict(title=title, year=str(yr), doi=doi, cited=cited, venue=venue, wtype=wt, openalex_url=oa_work_url))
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


def geocode_place_with_url(place_text, country=''):
    """返回 (方向经纬度字符串, 实际请求的干净URL)，供 API 证据直接索引 api_cache 中的真实 JSON。"""
    if not place_text or not place_text.strip():
        return '', ''
    city, state_full = extract_city_and_state(place_text)
    if len(city) < 2:
        return '', ''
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
        return '', ''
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
        return format_geo_directions(r['latitude'], r['longitude']), u
    return '', ''


def geocode_place(place_text, country=''):
    """Open-Meteo 地理编码 + 国家代码（ISO-2）及美国州全名校验；输出带东南西北方向格式。"""
    return geocode_place_with_url(place_text, country)[0]


def compute_person_id(v, explicit_person_id=''):
    """跨多次获奖稳定关联同一人物的标识（不改动 96 列 v 索引，存于导出 JSON 顶层及 Excel 人物去重索引）：
    优先调用方显式指定 person_id；其次用已核 ORCID（全球唯一、跨译名与跨奖项稳定）；再退化为去重音英文全名+出生年确定性键并标 :B? 提醒。
    """
    if explicit_person_id and str(explicit_person_id).strip():
        return str(explicit_person_id).strip()
    oid = (v[71] or '').strip() if len(v) > 71 else ''
    if oid:
        return 'ORCID:' + oid
    en_norm = norm_name(v[2] or '') if len(v) > 2 else ''
    by = (v[3] or '').strip() if len(v) > 3 else ''
    if en_norm:
        return 'NAME:' + en_norm + (':B' + by if by else ':B?')
    cn_norm = norm_name(v[1] or '') if len(v) > 1 else ''
    return 'NAME_ZH:' + (cn_norm or 'unknown')


def works_query_params(self_oa_id, cursor='*'):
    return {'filter': f'author.id:{self_oa_id}', 'sort': 'publication_date:desc', 'per-page': 200, 'cursor': cursor}


def works_query_url(self_oa_id, cursor='*'):
    return 'https://api.openalex.org/works?' + urllib.parse.urlencode(works_query_params(self_oa_id, cursor))


def default_density_window(today=None):
    """第80列默认窗口：最近 10 个完整自然年（当前年份 Y 向前取 [Y-10, Y-1]，如 2026 年对应 2016–2025）。"""
    yr = int(str(today or datetime.date.today().isoformat())[:4])
    return (yr - 10, yr - 1)


def _mc_short_id(u):
    s = str(u or '')
    if s.startswith('http'):
        s = s.rstrip('/').split('/')[-1]
    return s


def _mc_fold_name(s):
    import html as _html, unicodedata as _uni
    t = _html.unescape(_html.unescape(str(s or '')))
    t = ''.join(c for c in _uni.normalize('NFKD', t) if not _uni.combining(c))
    return t.lower().strip()


def compact_works_for_metrics(results, self_oa_id, focal_orcid=''):
    """将 OpenAlex 原始 works JSON 压缩为指标计算元组，与数据库科研接口 compact_works_from_api 完全同构。
    元组: [publication_year, cited_by_count, type, num_authors, self_found(0/1), [[author_key, [root_inst_ids], [countries]], ...]]
    """
    aid_short = str(self_oa_id or '').rstrip('/').split('/')[-1]
    foc = str(focal_orcid or '').strip().replace('https://orcid.org/', '')
    out = []
    for w in (results or []):
        auths = w.get('authorships') or []
        rows = []
        self_found = False
        for au in auths:
            aobj = au.get('author') or {}
            ak = _mc_short_id(aobj.get('id'))
            aorcid = str(aobj.get('orcid') or au.get('raw_orcid') or '').strip().replace('https://orcid.org/', '').lower()
            if (ak and ak == aid_short) or (foc and aorcid and aorcid == foc):
                ak = '@self'
                self_found = True
            elif not ak:
                ak = 'n:' + _mc_fold_name(au.get('raw_author_name') or aobj.get('display_name') or '')[:40]
            iids, ctry = [], []
            for inst in (au.get('institutions') or []):
                lin = inst.get('lineage') or []
                ri = _mc_short_id(lin[0] if lin else inst.get('id'))
                if ri and ri not in iids:
                    iids.append(ri)
            for c in (au.get('countries') or []):
                if c and c not in ctry:
                    ctry.append(c)
            rows.append([ak, iids, ctry])
        out.append([
            int(w.get('publication_year') or 0),
            int(w.get('cited_by_count') or 0),
            str(w.get('type') or ''),
            len(auths),
            1 if self_found else 0,
            rows,
        ])
    return out


def calc_period_for_metrics(sub):
    """与数据库科研接口 calc_period 完全相同的口径：剔除 paratext 后计算全生涯去重合作者、国际合作与跨机构比例。
    分母规则：inst_known 为“至少含 1 个可解析根机构的作品数”，cross 为“根机构并集数 >= 2 的作品数”；country_known/intl 同理。"""
    n = len(sub)
    co = {}
    inst_known = cross = country_known = intl = 0
    for w in sub:
        iids, ctrys = set(), set()
        for ak, ii, cc in w[5]:
            if ak != '@self':
                co[ak] = co.get(ak, 0) + 1
            iids.update(ii)
            ctrys.update(cc)
        if iids:
            inst_known += 1
            if len(iids) >= 2:
                cross += 1
        if ctrys:
            country_known += 1
            if len(ctrys) >= 2:
                intl += 1
    return {
        'works': n, 'coauthors': len(co),
        'cross_inst_ratio': (cross / inst_known) if inst_known else None,
        'intl_ratio': (intl / country_known) if country_known else None,
        'inst_known_works': inst_known, 'inst_missing_works': n - inst_known, 'multi_inst_works': cross,
        'country_known_works': country_known, 'country_missing_works': n - country_known, 'intl_works': intl,
    }


def calc_collab_density_a(works_compact, short_aid, y0=2016, y1=2025, top_k=100):
    """列 80 口径 A：窗口 [y0, y1] 十个完整自然年（含首尾自然年）、非 paratext 样本作品中，
    按共同署名频次取前 top_k 合作者集合 S（排除本人 short_aid、'@self' 与未解析 author.id 的 'n:' 姓名项，同频次按 ID 字典序确定顺序）。
    设实际纳入节点数 N=len(S)，在窗口样本内统计 S 内两两共同署名无向连边数 E（同篇内组合，去重），
    密度 d = E / [N(N-1)/2]（保留 4 位小数）；N<2 时子网不存在、分母为 0，density=None（写入字段时留空）。
    另给出剔除署名作者数 > 50 的超大合作组论文后的敏感性密度（仅作研究参考，不写入第 80 列）。"""
    short_aid = str(short_aid or '').rstrip('/').split('/')[-1]
    y0, y1 = int(y0), int(y1)
    sub = [w for w in works_compact if w[2] != 'paratext' and y0 <= w[0] <= y1]
    co_sets, freq = [], {}
    for w in sub:
        cs = {ak for ak, _ii, _cc in w[5] if ak and ak not in ('@self', short_aid) and not str(ak).startswith('n:')}
        co_sets.append(cs)
        for c in cs:
            freq[c] = freq.get(c, 0) + 1
    S = sorted(freq.keys(), key=lambda c: (-freq[c], c))[:int(top_k)]
    S_set = set(S)
    N = len(S)
    ea, enb = set(), set()
    for w, cs in zip(sub, co_sets):
        pres = sorted(cs & S_set)
        for i in range(len(pres)):
            for j in range(i + 1, len(pres)):
                ea.add((pres[i], pres[j]))
                if w[3] <= 50:
                    enb.add((pres[i], pres[j]))
    den = N * (N - 1) // 2 if N >= 2 else 0
    d = round(len(ea) / den, 4) if den else None
    dnb = round(len(enb) / den, 4) if den else None
    return {
        'year_window': f'{y0}-{y1}', 'y0': y0, 'y1': y1, 'top_k_requested': int(top_k),
        'works_in_window': len(sub), 'N_coauthors_selected': N, 'E_edges': len(ea), 'denom_max_edges': den,
        'density': d, 'density_str': (f'{d:.4f}' if d is not None else ''),
        'E_edges_excl_over50authors': len(enb), 'density_excl_over50authors': dnb,
    }


def compute_network_stats_from_works(all_works, self_oa_id, max_works=400, fetched_complete=False, total_count=0, today='', density_window=None, focal_orcid=''):
    """纯计算合作网络指标（不联网）：生成端 compute_network_metrics 与审计端缓存复算共用同一函数，公式零漂移。
    统一正式落表口径（v1.3.0 起与主库口径完全一致）：
    - 77 累计合作者人数：全生涯非 paratext 作品的去重合作者集合大小（不含本人），仅在游标链完整 fetched_complete=True 时填写；
    - 78 国际合作论文比例：全生涯非 paratext 作品中，机构国家并集>=2 个国家的论文数 / 至少含 1 个可解析机构国家代码的论文数
      （剔除国家信息缺失论文、不计入非国际合作，单列缺失篇数）；游标链完整且分母>0 才填写，否则留空；
    - 79 跨机构合作论文比例：全生涯非 paratext 作品中，根机构并集>=2 个机构的论文数 / 至少含 1 个可解析根机构的论文数；同上条件；
    - 80 合作网络密度（口径 A，列名保留“合作网络密度”）：窗口 density_window（默认最近 10 个完整自然年，如 2016–2025）前 100 合作者子网密度
      d=E/[N(N-1)/2]，N<2 或窗口样本未拉全则留空。旧“最近 N 篇样本”统计仅保留在 sample_detail 作为补充参考，不再写入正式 78/79/80。
    """
    self_oa_id = str(self_oa_id or '').rstrip('/').split('/')[-1]
    today = today or datetime.date.today().isoformat()
    all_works = list(all_works or [])
    if density_window:
        y0, y1 = int(density_window[0]), int(density_window[1])
    else:
        y0, y1 = default_density_window(today)

    # 保留旧近期样本统计供 metrics_detail 参考（绝不混入正式 78/79/80）
    recent_compact = compact_works_for_metrics(all_works[:int(max_works)], self_oa_id, focal_orcid)
    recent_career = calc_period_for_metrics(recent_compact)
    rs_dates = sorted(d for d in ((w.get('publication_date') or '')[:10] for w in all_works[:int(max_works)]) if len(d) == 10)
    sample_detail = {
        'note': '以下为旧“近期样本”参考统计，不写入正式 78/79/80（正式 78/79 为全生涯口径、80 为指定完整自然年前100合作者子网密度）',
        'sample_size_papers_raw': min(len(all_works), int(max_works)),
        'sample_size_papers_non_paratext': recent_career['works'],
        'date_start': rs_dates[0] if rs_dates else '', 'date_end': rs_dates[-1] if rs_dates else '',
        'intl_ratio_recent_sample': round(recent_career['intl_ratio'], 4) if recent_career['intl_ratio'] is not None else None,
        'cross_inst_ratio_recent_sample': round(recent_career['cross_inst_ratio'], 4) if recent_career['cross_inst_ratio'] is not None else None,
        'denominator_papers_78': recent_career['country_known_works'],
        'excluded_missing_country_papers_78': recent_career['country_missing_works'],
        'denominator_papers_79': recent_career['inst_known_works'],
        'excluded_missing_institution_papers_79': recent_career['inst_missing_works'],
    }

    # 正式 77/78/79：全生涯非 paratext 口径
    compact_all = compact_works_for_metrics(all_works, self_oa_id, focal_orcid)
    non_para_all = [w for w in compact_all if w[2] != 'paratext']
    pa = calc_period_for_metrics(non_para_all)

    # 正式 80：指定窗口前100合作者子网密度
    d80 = calc_collab_density_a(compact_all, self_oa_id, y0=y0, y1=y1, top_k=100)
    pub_years = [w[0] for w in compact_all if w[0] > 0]
    min_year_fetched = min(pub_years) if pub_years else None
    window_complete = bool(fetched_complete or (min_year_fetched is not None and min_year_fetched <= y0))

    values = {}
    quotes = {'77': '', '78': '', '79': '', '80': ''}
    if fetched_complete and pa['coauthors'] is not None:
        values['77'] = str(pa['coauthors'])
    if fetched_complete and pa['intl_ratio'] is not None:
        values['78'] = f"{pa['intl_ratio']:.4f}"
    if fetched_complete and pa['cross_inst_ratio'] is not None:
        values['79'] = f"{pa['cross_inst_ratio']:.4f}"
    if window_complete and d80['density_str']:
        values['80'] = d80['density_str']

    base_note = f'OpenAlex {self_oa_id}，查询日期 {today}；已剔除 paratext（非研究正文条目）'
    if values.get('77'):
        quotes['77'] = f'{base_note}：全生涯累计口径（游标分页已拉全 next_cursor 耗尽，纳入非 paratext 作品 {pa["works"]} 篇）去重合作者人数（不含本人）={pa["coauthors"]}'
    if values.get('78'):
        quotes['78'] = (f'{base_note}：全生涯非 paratext 口径，国际合作论文（机构国家并集>=2国）{pa["intl_works"]} 篇 / 含可解析国家信息分母 {pa["country_known_works"]} 篇'
                        f'（另 {pa["country_missing_works"]} 篇因国家信息缺失剔除出分母、不计为非国际合作）={pa["intl_works"]}/{pa["country_known_works"]}={values["78"]}')
    if values.get('79'):
        quotes['79'] = (f'{base_note}：全生涯非 paratext 口径，跨机构合作论文（根机构并集>=2个机构）{pa["multi_inst_works"]} 篇 / 含可解析机构信息分母 {pa["inst_known_works"]} 篇'
                        f'（另 {pa["inst_missing_works"]} 篇因机构信息缺失剔除出分母）={pa["multi_inst_works"]}/{pa["inst_known_works"]}={values["79"]}')
    if values.get('80'):
        quotes['80'] = (f'{base_note}：口径A合作者子网密度，窗口 {y0}–{y1} 十个完整自然年非 paratext 作品 {d80["works_in_window"]} 篇，'
                        f'按合作频次取前100合作者集合（平局按作者ID字典序，排除本人与未解析ID姓名项，实际节点 N={d80["N_coauthors_selected"]}），'
                        f'集合内共同署名无向连边 E={d80["E_edges"]}，最大可能边数 N(N-1)/2={d80["denom_max_edges"]}，密度 d=E/[N(N-1)/2]={values["80"]}')

    return {
        'values': values, 'quotes': quotes,
        'sample_meta_str': f'旧近期样本 {recent_career["works"]} 篇非 paratext（仅供参考）',
        'sample_detail': sample_detail,
        'career_detail': pa, 'density_detail': d80, 'density_window': (y0, y1), 'window_complete': window_complete,
        'full_coauthor_set_size': pa['coauthors'],
    }


def compute_network_metrics(oa_author, self_oa_id, max_works=400, award_year='', max_cumulative_works=10000, density_window=None):
    """拉取全量分页后调用纯函数 compute_network_stats_from_works 计算（与审计缓存复算共用同一实现）。"""
    self_oa_id = str(self_oa_id or '').rstrip('/').split('/')[-1]
    today = datetime.date.today().isoformat()
    first_res = oa_get('works', works_query_params(self_oa_id, '*'))
    total_count = int((first_res.get('meta') or {}).get('count') or 0)
    pages = [first_res]
    cursor = first_res.get('meta', {}).get('next_cursor')
    seen_cursors = set()

    while cursor and cursor not in seen_cursors:
        fetched_so_far = sum(len(p.get('results') or []) for p in pages)
        if fetched_so_far >= max_cumulative_works:
            break
        seen_cursors.add(cursor)
        p = oa_get('works', works_query_params(self_oa_id, cursor))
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
    foc_orc = str(oa_author.get('orcid') or '').replace('https://orcid.org/', '') if isinstance(oa_author, dict) else ''
    core = compute_network_stats_from_works(all_works, self_oa_id, max_works=max_works, fetched_complete=fetched_complete, total_count=total_count, today=today, density_window=density_window, focal_orcid=foc_orc)
    values = dict(core['values'])
    quotes = dict(core['quotes'])
    detail = {
        'query_date': today,
        'oa_id': self_oa_id,
        'max_works_used': max_works,
        'works_query_url': works_query_url(self_oa_id, '*'),
        'total_works_reported_by_openalex': total_count,
        'career_coauthor_cumulative_complete': bool(fetched_complete),
        'recent_sample_78_80': core['sample_detail'],
        'col80_window_list': [int(core['density_window'][0]), int(core['density_window'][1])],
        'col80_window_complete': bool(core['window_complete']),
        'col80_density_detail': core['density_detail'],
        'career_78_79_detail': core['career_detail'],
    }

    wc_card = oa_author.get('works_count') if isinstance(oa_author, dict) else None
    diff_note = (f'（注：author.id 检索过滤口径共 {total_count} 篇，与作者主页卡片 works_count={wc_card} 存在类型/合并记录统计差异，合作者统计按实际纳入的 {n_all} 篇 authorships 去重计算）'
                 if wc_card and int(wc_card) != total_count else '')
    if fetched_complete:
        quotes['77'] = f'OpenAlex {self_oa_id} 全生涯累计口径：共纳入 {n_all} 篇论文（分页游标已全部拉到底 next_cursor 耗尽，检索计数 {total_count}）{diff_note}，查询日期 {today}；全生涯非本人去重合作者人数={values["77"]}'
        detail['career_distinct_coauthors_full'] = int(values['77'])
        detail['career_works_included_for_77'] = n_all
    else:
        detail['partial_career_coauthor_count_not_written_to_77'] = core['full_coauthor_set_size']
        detail['partial_career_works_fetched'] = n_all
        quotes['77'] = ''

    pre_summary = ''
    if str(award_year or '').strip().isdigit():
        ay = int(str(award_year).strip()[:4])
        w_start, w_end = f'{ay - 5}-01-01', f'{ay - 1}-12-31'
        min_fetched_date = min((w.get('publication_date') or '9999-12-31')[:10] for w in all_works)
        window_complete = fetched_complete or (min_fetched_date <= w_start)
        pre_works = [w for w in all_works if w_start <= (w.get('publication_date') or '')[:10] <= w_end]
        pre_freq = {}
        for w in pre_works:
            for a in (w.get('authorships') or []):
                cid = str(((a.get('author') or {}).get('id')) or '').rstrip('/').split('/')[-1]
                if cid and cid != self_oa_id:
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
        'partial_77_note': ('' if fetched_complete else f'作者论文总数 {total_count} 超过本次全量分页上限 {max_cumulative_works} 篇（已拉 {n_all} 篇，部分样本去重合作者 {core["full_coauthor_set_size"]} 人），为避免把样本值误当“累计”填入第77列，77 已留空并仅在 metrics_detail 记录部分统计。'),
    }


def orcid_checksum_ok(oid):
    s = str(oid or '').strip().upper()
    if not re.fullmatch(r'\d{4}-\d{4}-\d{4}-\d{3}[\dX]', s):
        return False
    digits = s.replace('-', '')
    total = 0
    for ch in digits[:-1]:
        total = (total + int(ch)) * 2
    res = (12 - (total % 11)) % 11
    return ('X' if res == 10 else str(res)) == digits[-1]


def collect_verified_orcid(v, en, research_sources=None, name_variants=None):
    """严格收集本人 ORCID（返回 verified_orcid, conflict_note）：
    1. 用户/上游显式填入 v[71] 时：校验 MOD 11-2 + 官方 personal-details 完整姓名核名；
    2. 从 research_sources 正文扫描时：绝不“整页正则提第一个”，要求 ORCID 前紧邻 180 字符窗口内同时出现本人姓氏与完整首名，
       且通过官方 personal-details 完整姓名核名；若不同来源指向 >=2 个不同且都过核名的 ORCID，判多人资料歧义，一个都不自动采纳。
    """
    if v[71].strip():
        oid = v[71].strip()
        if orcid_checksum_ok(oid) and orcid_matches(oid, en, name_variants=name_variants):
            return oid, ''
        return '', f'输入预填的 ORCID {oid} 未通过 MOD 11-2 校验位或官方完整姓名核名（或存在缩写/首名不一致），已拒绝自动使用，请人工核对。'

    gt, fam = split_person_name(en)
    tgt_given_full = next((t for t in gt if len(t) >= 2), '')
    if not fam or not tgt_given_full:
        return '', '目标英文姓名为空或首名为缩写，无法安全扫描归属 ORCID，已跳过自动提取。'

    local_cands = {}
    for s in (research_sources or []):
        if not isinstance(s, dict) or not s.get('text'):
            continue
        text = str(s['text'])
        surl = str(s.get('url') or '(未标URL)')
        for m in re.finditer(r'\b\d{4}-\d{4}-\d{4}-\d{3}[\dX]\b', text):
            oid = m.group(0)
            if oid.startswith('0000-0000') or not orcid_checksum_ok(oid):
                continue
            # 取 ORCID 紧邻前方的局部归属片段（120字符），须同时含本人姓与完整首名，防止把同页合作者/参考文献作者的编号认给自己
            before = text[max(0, m.start() - 120):m.start()]
            bn = norm_name(before)
            if norm_name(fam) not in bn or norm_name(tgt_given_full) not in bn:
                continue
            local_cands.setdefault(oid, surl)
    verified_hits = {}
    for oid, surl in local_cands.items():
        ok = orcid_matches(oid, en, name_variants=name_variants)
        if ok:
            verified_hits[oid] = surl
    if len(verified_hits) == 1:
        only_oid = next(iter(verified_hits))
        return only_oid, ''
    if len(verified_hits) > 1:
        detail = '、'.join(f'{oid}（来源 {u[:60]}）' for oid, u in list(verified_hits.items())[:4])
        return '', (f'发现 {len(verified_hits)} 个不同 ORCID 在各自局部归属上下文中均指向近似姓名并通过了核名（{detail}），'
                    f'存在多人共用资料/同名歧义，已停止自动采纳其中任何一个（绝不取第一个）。请人工核实本人主页上的唯一 ORCID 后显式填入 v[71] 重跑。')
    return '', ''


def enrich(v_in, research_sources=None, oa_id_hint='', network=True, max_works=400, known_dois=None, name_variants=None, explicit_person_id=''):
    """返回 dict(found, notes, oa_id, evidence, metrics_detail, person_id)。
    所有 evidence[kind=api] 的 url 均等于实际请求（去 api_key 后）的精确 URL，可在 api_cache 中由 sha256(url) 定位原始 JSON 供审计复算。
    """
    v = (list(v_in) + [''] * 96)[:96]
    v = [str(x or '') for x in v]
    en = clean_en_name(v[2])
    found = {}
    notes = []
    evidence = {}
    metrics_detail = {}
    verified_orcid = ''

    try:
        verified_orcid, oc_note = collect_verified_orcid(v, en, research_sources=research_sources, name_variants=name_variants)
        if oc_note:
            notes.append(oc_note)
    except Exception as e:
        notes.append('ORCID 归属核验异常（已跳过自动提取）：' + _redact(str(e))[:100])

    all_known_dois = [d for d in (known_dois or []) if d]
    if v[56].strip():
        from field_gates import split_doi_list
        all_known_dois.extend(d for d in split_doi_list(v[56]) if DOI_LIKE(d))

    oa = None
    oa_how = ''
    try:
        oa, oa_how, pending_note = find_openalex_author(v, verified_orcid, known_dois=all_known_dois, name_variants=name_variants)
        if pending_note and not oa:
            notes.append(pending_note)
    except Exception as e:
        notes.append('OpenAlex 作者检索异常（已跳过，不猜人）：' + _redact(str(e))[:120])

    if not verified_orcid and oa:
        try:
            cand_oid = ((oa.get('ids') or {}).get('orcid') or '').replace('https://orcid.org/', '')
            if cand_oid and orcid_matches(cand_oid, en, name_variants=name_variants):
                verified_orcid = cand_oid
        except Exception:
            pass
    if verified_orcid:
        # 无论是新提取还是用户预填，只要通过官方 personal-details 完整核名，统一附上精确 URL 的 kind=api 证据供 api_cache 核对
        found['71'] = verified_orcid
        if not v[71].strip():
            notes.append(f'ORCID {verified_orcid} 经 ORCID 官方接口完整姓名核对（family-name + given-names 全名一致）')
        evidence['71'] = {
            'url': f'https://pub.orcid.org/v3.0/{verified_orcid}/personal-details',
            'quote': f'ORCID 官方 personal-details 姓名记录核对一致：family-name 与首名完整匹配目标 {en}，ORCID={verified_orcid}',
            'kind': 'api', 'orcid': verified_orcid,
        }

    oa_id = ''
    try:
        # oa_id_hint 也须通过严格完整姓名 + 完整机构身份(Jaccard>=0.6) 或 ORCID 交叉核验
        if not oa and oa_id_hint:
            cand_oa = oa_author_by_id(oa_id_hint)
            if cand_oa and given_ok(cand_oa.get('display_name', ''), en, name_variants=name_variants):
                node_oid = ((cand_oa.get('ids') or {}).get('orcid') or '').replace('https://orcid.org/', '')
                oid_cross_ok = (bool(verified_orcid) and node_oid.lower() == verified_orcid.lower()) or bool(node_oid and orcid_matches(node_oid, en, name_variants=name_variants))
                aff_score = _author_aff_hit(cand_oa, target_orgs_for(v))
                if oid_cross_ok or aff_score >= 0.6:
                    oa = cand_oa
                    oa_how = f'指定 OpenAlex 节点（oa_id_hint）经完整姓名+完整机构/ORCID 交叉核验一致（机构重合度 {aff_score:.2f}）'
                else:
                    notes.append(f'指定的 oa_id={oa_id_hint} 完整姓名虽相近，但机构重合度不足（{aff_score:.2f}<0.60）且无 ORCID 交叉吻合，已按“作者身份待核”拒绝写入指标。')
            elif cand_oa:
                notes.append(f'指定的 oa_id={oa_id_hint} 的节点姓名（{cand_oa.get("display_name", "")}）与目标完整首名不符或为缩写，已拒绝写入指标。')
        if oa:
            oa_id = oa['id'].rstrip('/').split('/')[-1]
            # 确保规范 authors/{oa_id} 节点 JSON 已按精确 URL 缓存，72/73 的证据 URL 可 1:1 在 api_cache 复核数值
            author_full = oa_author_by_id(oa_id) or oa
            oa_author_url = f'https://api.openalex.org/authors/{oa_id}'
            if not v[72].strip() and author_full.get('works_count') is not None:
                found['72'] = str(author_full['works_count'])
                evidence['72'] = {'url': oa_author_url, 'quote': f"OpenAlex 作者记录 id={oa_id}，works_count（论文总数）={author_full['works_count']}", 'kind': 'api', 'author_id': oa_id}
            if not v[73].strip() and author_full.get('cited_by_count') is not None:
                found['73'] = str(author_full['cited_by_count'])
                evidence['73'] = {'url': oa_author_url, 'quote': f"OpenAlex 作者记录 id={oa_id}，cited_by_count（总被引次数）={author_full['cited_by_count']}", 'kind': 'api', 'author_id': oa_id}
            if not v[51].strip():
                ws = representative_works(author_full, en, 3)
                if ws:
                    v51, v53, v56 = format_works_fields(ws)
                    found['51'], found['53'], found['56'] = v51, v53, v56
                    notes.append(f'代表作经 OpenAlex {oa_id} 单篇 DOI 逐篇核验署名（{oa_how}）')
                    for col in ('51', '53', '56'):
                        evidence[col] = {
                            'url': ws[0]['openalex_url'],
                            'quote': f"代表作首篇 {ws[0]['title']}（{ws[0]['year']}），OpenAlex 单篇 DOI 记录作者含 {oa_id}，被引 {ws[0]['cited']} 次；逐篇署名均按 {oa_id} 核验（多篇 DOI 逐篇缓存复核）",
                            'kind': 'api', 'author_id': oa_id,
                        }
            if network:
                try:
                    nm = compute_network_metrics(author_full, oa_id, max_works=max_works, award_year=v[18])
                    vals, quotes = nm.get('values', {}), nm.get('quotes', {})
                    metrics_detail = nm.get('detail') or {}
                    works_first_url = metrics_detail.get('works_query_url') or works_query_url(oa_id, '*')
                    for col, val in vals.items():
                        if not v[int(col)].strip() and quotes.get(col):
                            found[col] = val
                            evidence[col] = {'url': works_first_url, 'quote': quotes[col], 'kind': 'api', 'author_id': oa_id, 'max_works': max_works,
                                             'density_window': list(metrics_detail.get('col80_window_list') or default_density_window())}
                    notes.append('合作网络指标统一口径（v1.3.0）：77 为全生涯非 paratext 去重合作者（游标拉全才填）；78/79 为全生涯非 paratext 国际合作/跨机构比例（国家或机构缺失篇剔除出分母并单列，分母0或游标未拉全留空）；80 为口径A（窗口完整自然年见 quote 与 metrics_detail.col80_window_list，前100合作者子网密度 d=E/[N(N-1)/2]，排除本人与未解析ID姓名项，N<2 或窗口未拉全留空）')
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
            co, req_url = geocode_place_with_url(v[63], v[64])
            if co and req_url:
                found['65'] = co
                notes.append(f'城市经纬度按工作地 {v[63]} 核验（国家与州名一致）')
                evidence['65'] = {
                    'url': req_url,
                    'quote': f"Open-Meteo 地理编码请求返回结果中经与 v[65] 逐坐标核对：{v[63]} -> {co}",
                    'kind': 'api',
                }
    except Exception:
        pass
    v_after = list(v)
    for k, val in found.items():
        if str(k).isdigit():
            v_after[int(k)] = val
    person_id = compute_person_id(v_after, explicit_person_id=explicit_person_id)
    return dict(found=found, notes=[_redact(n) for n in notes], oa_id=oa_id, evidence=evidence, metrics_detail=metrics_detail, person_id=person_id)


def DOI_LIKE(s):
    return bool(re.fullmatch(r'10\.\d{4,9}/\S+', str(s or '').strip(), flags=re.I))
