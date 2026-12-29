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


def _cache_path(url):
    if _CACHE_DIR is None:
        return None
    h = hashlib.sha256(url.encode('utf-8')).hexdigest()[:32]
    return _CACHE_DIR / f'{h}.json'


def get_json(url, timeout=18, headers=None, retries=3):
    """优先读磁盘缓存；否则直连 HTTPS JSON API（绕过代理异常）；限流退避；离线环境记录缺失 URL。"""
    global _OFFLINE
    cp = _cache_path(url)
    if cp is not None and cp.exists():
        try:
            return json.loads(cp.read_text(encoding='utf-8'))
        except Exception:
            pass

    if url in MISSING_URLS:
        raise RuntimeError('URL 已在缺失清单中（等待网页工具抓取入缓存）：' + url[:90])
    if _OFFLINE:
        MISSING_URLS.append(url)
        raise RuntimeError('离线/沙箱无直连网络，已登记缺失 URL：' + url[:90])

    h = {'User-Agent': BROWSER_UA, 'Accept': 'application/json'}
    if headers:
        h.update(headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    last_err = None
    conn_fails = 0
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=h)
            with opener.open(req, timeout=timeout) as r:
                obj = json.loads(r.read().decode('utf-8'))
                if cp is not None:
                    tmp = cp.with_suffix('.tmp')
                    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding='utf-8')
                    os.replace(tmp, cp)
                time.sleep(0.12)
                return obj
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code == 404:
                break
            if e.code == 429:
                # OpenAlex 无Key共享IP每日预算耗尽时 Retry-After 常为数千秒，短睡重试无意义，直接登记缺失URL供网页工具或换Key处理
                break
            if e.code in (403, 500, 502, 503):
                time.sleep(1.5 * (attempt + 1))
                continue
            break
        except (socket.gaierror, ConnectionRefusedError) as e:
            last_err = e
            conn_fails += 1
            if conn_fails >= 1:
                _OFFLINE = True
                break
        except Exception as e:
            last_err = e
            time.sleep(0.8 * (attempt + 1))
    if url not in MISSING_URLS:
        MISSING_URLS.append(url)
    raise last_err or RuntimeError('请求失败：' + url[:90])


def write_missing_urls(out_dir):
    out = Path(out_dir) / 'missing_urls.txt'
    uniq = list(dict.fromkeys(MISSING_URLS))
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
    p = dict(params or {})
    if key:
        p['api_key'] = key
    url = 'https://api.openalex.org/' + path
    if p:
        url += '?' + urllib.parse.urlencode(p)
    return get_json(url, timeout=20, headers={'User-Agent': 'AwardTalentIngest/1.0 (mailto:research@example.org)'})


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


def find_openalex_author(v, verified_orcid=''):
    en = clean_en_name(v[2])
    if verified_orcid:
        oa = oa_author_by_orcid(verified_orcid)
        if oa and given_ok(oa.get('display_name', ''), en):
            return oa, 'ORCID精确匹配OpenAlex'
    first, last = name_parts(en)
    if not last:
        return None, ''
    try:
        res = oa_get('authors', {'search': en, 'per-page': 8})
    except Exception:
        return None, ''
    org_tokens = [w for w in re.findall(r'[A-Za-z]{4,}', v[21] or '') if w.lower() not in GENERIC_ORG_WORDS]
    country_iso = next((iso for k, iso in COUNTRY_ISO.items() if k in (v[5] or '') or k in (v[4] or '')), '')

    scored = []
    for a in res.get('results') or []:
        dn = a.get('display_name') or ''
        if not given_ok(dn, en):
            continue
        dn_norm = norm_name(dn)
        first_exact = norm_name(first) in dn_norm
        hist_insts = [i.get('display_name', '') for i in (a.get('affiliations') or []) if isinstance(i, dict)]
        last_insts = [i.get('display_name', '') for i in (a.get('last_known_institutions') or [])]
        all_inst_norm = norm_name(' '.join(last_insts + hist_insts))
        aff_hit = sum(1 for w in dict.fromkeys(org_tokens) if norm_name(w) in all_inst_norm)
        country_codes = {i.get('country_code') for i in (a.get('last_known_institutions') or []) if isinstance(i, dict)}
        c_hit = 1 if country_iso and country_iso in country_codes else 0
        wc = a.get('works_count') or 0
        score = (10 if first_exact else 4) + min(3, aff_hit) * 5 + c_hit * 3 + min(4, wc // 40)
        scored.append((score, a))
    if not scored:
        return None, ''
    scored.sort(key=lambda x: (-x[0], -(x[1].get('works_count') or 0)))
    top_score, top = scored[0]
    second_score = scored[1][0] if len(scored) > 1 else 0
    second_wc = (scored[1][1].get('works_count') or 0) if len(scored) > 1 else 0
    top_wc = top.get('works_count') or 0

    cand_oid = ((top.get('ids') or {}).get('orcid') or '').replace('https://orcid.org/', '')
    if cand_oid and orcid_matches(cand_oid, en):
        if top_score > second_score or top_wc >= max(10, 2 * (second_wc or 1)):
            return top, 'OpenAlex候选+ORCID官方核名交叉一致'
    if top_score >= 15 and top_score >= second_score + 5:
        return top, 'OpenAlex姓名与历史/现职机构及国家特征明确区分'
    return None, ''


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


def compute_network_metrics(oa_author, self_oa_id, max_works=400):
    """基于 OpenAlex 该作者最近 max_works 篇可获取论文（sort=publication_date:desc）确定性计算：
    77 累计合作者人数（样本内去重非本人作者数）、78 国际合作论文比例（作者机构涉及>=2国代码的论文占比，4位小数）、
    79 跨机构合作论文比例（作者机构ID数>=2的论文占比，4位小数）、80 合作网络密度（样本中最高频至多300位合作者的共现子网密度，4位小数）。
    所有口径与样本量写进 evidence 的 quote，可复现、不冒充全生涯普查值。"""
    res = oa_get('works', {'filter': f'author.id:{self_oa_id}', 'sort': 'publication_date:desc', 'per-page': 200})
    # 首页200篇直接算；如需超过200篇再翻页（最多 max_works）
    pages = [res]
    if max_works > 200:
        cursor = res.get('meta', {}).get('next_cursor')
        while cursor and sum(len(p.get('results') or []) for p in pages) < max_works:
            pages.append(oa_get('works', {'filter': f'author.id:{self_oa_id}', 'sort': 'publication_date:desc', 'per-page': 200, 'cursor': cursor}))
            cursor = pages[-1].get('meta', {}).get('next_cursor')
            if not (pages[-1].get('results') or []):
                break
    works = []
    for p in pages:
        works.extend(p.get('results') or [])
    works = works[:max_works]
    n_w = len(works)
    if not n_w:
        return {}

    coauthors = set()
    intl = 0
    multi_inst = 0
    freq = {}
    pairs = set()

    for w in works:
        aus = w.get('authorships') or []
        a_ids = []
        inst_ids = set()
        countries = set()
        for a in aus:
            aid_short = str(((a.get('author') or {}).get('id')) or '').rstrip('/').split('/')[-1]
            if aid_short and aid_short != self_oa_id:
                a_ids.append(aid_short)
                coauthors.add(aid_short)
                freq[aid_short] = freq.get(aid_short, 0) + 1
            for inst in (a.get('institutions') or []):
                iid = inst.get('id')
                cc = inst.get('country_code')
                if iid:
                    inst_ids.add(iid)
                if cc:
                    countries.add(cc)
        a_ids_uniq = sorted(set(a_ids))
        if len(countries) >= 2:
            intl += 1
        if len(inst_ids) >= 2:
            multi_inst += 1
        # 记录该篇内部合作者共现对（仅对频次靠前集合在二次遍历统计以控制内存）
        w['_pair_ids'] = a_ids_uniq

    out = {
        '77': str(len(coauthors)),
    }
    quote_base = f'OpenAlex {self_oa_id} 最近 {n_w} 篇论文样本（sort=publication_date:desc）统计'
    top_nodes = [k for k, _ in sorted(freq.items(), key=lambda kv: (-kv[1], kv[0]))[:300]]
    node_set = set(top_nodes)
    n_nodes = len(top_nodes)
    edges = 0
    if n_nodes >= 2:
        for w in works:
            pids = [x for x in w['_pair_ids'] if x in node_set]
            for i in range(len(pids)):
                for j in range(i + 1, len(pids)):
                    pairs.add((pids[i], pids[j]))
        edges = len(pairs)
    density = (2.0 * edges / (n_nodes * (n_nodes - 1))) if n_nodes >= 2 else 0.0

    out['78'] = f'{intl / n_w:.4f}'
    out['79'] = f'{multi_inst / n_w:.4f}'
    out['80'] = f'{density:.4f}'
    for w in works:
        w.pop('_pair_ids', None)

    return {
        'values': out,
        'quotes': {
            '77': f'{quote_base}，样本内非本人去重合作者人数={len(coauthors)}',
            '78': f'{quote_base}，其中参与机构覆盖>=2个国家的国际合作论文 {intl} 篇，比例={intl}/{n_w}={intl/n_w:.4f}',
            '79': f'{quote_base}，其中署名机构数>=2个的跨机构合作论文 {multi_inst} 篇，比例={multi_inst}/{n_w}={multi_inst/n_w:.4f}',
            '80': f'{quote_base}，取样本内最高频 {n_nodes} 位合作者构成共现子网，无向边数={edges}，网络密度=2E/[N(N-1)]={density:.4f}',
        },
    }


def enrich(v_in, research_sources=None, oa_id_hint='', network=True, max_works=400):
    """返回 dict(found, notes, oa_id, evidence)。evidence 自动为 API 算出的硬指标附带可核查来源。"""
    v = (list(v_in) + [''] * 96)[:96]
    v = [str(x or '') for x in v]
    en = clean_en_name(v[2])
    found = {}
    notes = []
    evidence = {}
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

    oa = None
    oa_how = ''
    try:
        oa, oa_how = find_openalex_author(v, verified_orcid)
    except Exception:
        pass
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
            'quote': f'ORCID 官方 personal-details 记录姓名核对一致：{verified_orcid}',
            'kind': 'api',
        }

    oa_id = ''
    try:
        if not oa and oa_id_hint:
            cand_oa = oa_author_by_id(oa_id_hint)
            if cand_oa and given_ok(cand_oa.get('display_name', ''), en):
                oa = cand_oa
                oa_how = '指定 OpenAlex 节点核验姓名一致'
        if oa:
            oa_id = oa['id'].rstrip('/').split('/')[-1]
            oa_author_url = f'https://api.openalex.org/authors/{oa_id}'
            if not v[72].strip() and oa.get('works_count') is not None:
                found['72'] = str(oa['works_count'])
                evidence['72'] = {'url': oa_author_url, 'quote': f"OpenAlex 作者 {oa_id} works_count={oa['works_count']}", 'kind': 'api'}
            if not v[73].strip() and oa.get('cited_by_count') is not None:
                found['73'] = str(oa['cited_by_count'])
                evidence['73'] = {'url': oa_author_url, 'quote': f"OpenAlex 作者 {oa_id} cited_by_count={oa['cited_by_count']}", 'kind': 'api'}
            if not v[51].strip():
                ws = representative_works(oa, en, 3)
                if ws:
                    v51, v53, v56 = format_works_fields(ws)
                    found['51'], found['53'], found['56'] = v51, v53, v56
                    notes.append(f'代表作经 OpenAlex {oa_id} 单篇 DOI 逐篇核验署名（{oa_how}）')
                    for col, w in (('51', ws[0]), ('53', ws[0]), ('56', ws[0])):
                        evidence[col] = {
                            'url': 'https://doi.org/' + w['doi'],
                            'quote': f"代表作 {w['title']}（{w['year']}），OpenAlex 单篇 DOI 记录作者含 {oa_id}，被引 {w['cited']} 次",
                            'kind': 'api',
                        }
            if network and (not v[77].strip() or not v[78].strip() or not v[79].strip() or not v[80].strip()):
                try:
                    nm = compute_network_metrics(oa, oa_id, max_works=max_works)
                    vals, quotes = nm.get('values', {}), nm.get('quotes', {})
                    oa_author_url = f'https://api.openalex.org/authors/{oa_id}'
                    for col, val in vals.items():
                        if not v[int(col)].strip():
                            found[col] = val
                            evidence[col] = {'url': oa_author_url, 'quote': quotes[col], 'kind': 'api'}
                    notes.append('合作网络指标 77–80 已按 OpenAlex 论文样本口径计算（精确样本范围与公式见字段证据 quote）')
                except Exception as e:
                    notes.append(f'合作网络指标计算跳过（不影响其他字段）：{str(e)[:60]}')
    except Exception as e:
        notes.append(f'OpenAlex 指标计算遇到异常已跳过：{str(e)[:60]}')
    try:
        if v[63].strip() and not v[65].strip():
            co = geocode_place(v[63], v[64])
            if co:
                found['65'] = co
                notes.append(f'城市经纬度按工作地 {v[63]} 核验（国家与州名一致）')
                evidence['65'] = {
                    'url': 'https://geocoding-api.open-meteo.com/v1/search?name=' + urllib.parse.quote(extract_city_and_state(v[63])[0]),
                    'quote': f"Open-Meteo 地理编码 {v[63]}（国家代码匹配） -> {co}",
                    'kind': 'api',
                }
    except Exception:
        pass
    return dict(found=found, notes=notes, oa_id=oa_id, evidence=evidence)
