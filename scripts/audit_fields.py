#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全字段格式质检与来源证据审计（纯标准库）。
功能：
1. 检查 v 长度/类型/占位词/编号与年份一致性/ORCID MOD 11-2 校验位/经纬度方向格式与数值范围/DOI 格式/年份先后逻辑。
2. 对非 API 自动字段的非空值，检查 field_evidence 是否有来源 URL 与原文引句 quote；提供 sources 正文缓存时，
   机械校验 quote 是否真实出现在对应 URL 的正文里（防编造引文）。
3. 按网站 14 个分组统计非空率与证据绑定率，输出 audit_report.json。
"""
import argparse
import json
import re
import sys
import unicodedata
import urllib.parse
from pathlib import Path

HERE_SCR = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE_SCR))
import metrics_core as mc
from field_gates import split_doi_list

FIELDS_FP = Path(__file__).resolve().parent.parent / 'references' / 'fields.json'
FIELDS_META = json.loads(FIELDS_FP.read_text(encoding='utf-8'))
FIELDS = FIELDS_META['fields']
GROUPS = FIELDS_META['groups']
API_AUTO = set(FIELDS_META.get('classification', {}).get('api_auto_indices', [51, 53, 56, 65, 71, 72, 73, 77, 78, 79, 80]))

PLACEHOLDERS = ('没有查到', '未查到', '未找到', '待补', '待核实', '暂无')
DOI_RE = re.compile(r'^10\.\d{4,9}/\S+$', re.I)
ORCID_RE = re.compile(r'^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$')
GEO_RE = re.compile(r'^(北纬|南纬)\s(\d{1,2}\.\d{4})°，(东经|西经)\s(\d{1,3}\.\d{4})°$')

ANCHOR_COLS = {0, 1, 2, 17, 18, 20}
API_INT_COLS = {72, 73, 77}
API_RATIO_COLS = {78, 79, 80}
# 纯年份列（字段名以“年份”结尾且非 API 自动列）：填写的 4 位年份须能在已核验原文引句中找到
PURE_YEAR_COLS = {i for i, name in enumerate(FIELDS) if name.endswith('年份') and i not in API_AUTO and i not in ANCHOR_COLS}

# 学历/学位引句线索词（刻意不含“小学”“中学”等裸校段词，防止“母亲是小学教师”被误判为最高学历证据）
EDU_LEVEL_RE = re.compile(
    r'(学历|学位|毕业|就读|攻读|博士|硕士|学士|本科|专科|大专|研究生|Ph\.?\s?D|M\.?\s?A|M\.?\s?Sc|B\.?\s?A|B\.?\s?Sc|B\.?\s?S\b|M\.?\s?S\b'
    r'|bachelor|master(?:s)?(?:\s+of|\s+degree)|doctor(?:ate|al)?(?:\s+degree)?|degree|diploma|educated\s+at|studied\s+at|graduated\s+from)', re.I
)
KINSHIP_PATTERNS = {
    '父亲': r'父亲|父親|爸爸|其父|父母|双亲|father|dad|parents',
    '母亲': r'母亲|母親|妈妈|其母|父母|双亲|mother|mom|parents',
    '配偶': r'配偶|丈夫|妻子|老公|老婆|spouse|husband|wife',
}
OCCUPATION_CUE_RE = re.compile(
    r'(教师|教授|讲师|医生|医师|工程师|研究员|科学家|律师|法官|经理|主任|厂长|校长|院长|局长|部长|官员|公务员|工人|农民|技师|职员|会计|编辑|记者|作家|诗人|军官|军人|牧师|神父|企业家|商人|董事长|设计师|建筑师|技术员|助理|秘书|工匠'
    r'|physician|doctor|teacher|professor|engineer|scientist|researcher|lawyer|manager|director|officer|farmer|worker|laborer|journalist|editor|writer|poet|artist|musician|entrepreneur|executive|administrator|civil\s+servant|military|clerk)', re.I
)

# 允许使用 kind='api' 证据的列白名单（必须与 API_AUTO 完全一致，其余列一律禁止用 api 标签绕过正文核验）
API_EVIDENCE_ALLOWED_COLS = {51, 53, 56, 65, 71, 72, 73, 77, 78, 79, 80}
assert API_EVIDENCE_ALLOWED_COLS == API_AUTO, 'API 证据白名单与 fields.json 配置不一致'

CANDIDATE_FIELD_RULES = {
    'missing_evidence', 'missing_api_evidence', 'quote_too_short', 'sources_not_provided', 'source_not_cached',
    'quote_not_in_source', 'semantic_evidence_mismatch', 'kinship_evidence_mismatch', 'year_value_not_in_quote', 'duplicate_id',
    'api_evidence_on_non_api_field', 'api_response_not_cached', 'api_value_mismatch', 'api_identity_mismatch',
    'inconsistent_author_id', 'anchor_official_url_missing', 'anchor_official_source_not_cached', 'anchor_official_mismatch',
}

PRIZE_FAMILY_CUES = {
    'turing': ['图灵奖', 'turing award', 'turing laureate', 'am. turing award'],
    'nobel': ['诺贝尔奖', 'nobel prize', 'nobel laureate', 'nobel memorial', 'prize in economic sciences in memory of alfred nobel', 'sveriges riksbank prize'],
    'fields': ['菲尔兹奖', 'fields medal', 'fields prize'],
}
DISC_CUES = {
    '化学': ['化学', 'chemistry'],
    '物理学': ['物理学', '物理', 'physics'], '物理': ['物理学', '物理', 'physics'],
    '生理学或医学': ['生理学或医学', '生理学', '生理', 'medicine', 'physiology'], '医学': ['生理学或医学', '生理', 'medicine', 'physiology'],
    '经济学': ['经济学', '经济', 'economic sciences', 'economics'], '经济': ['经济学', 'economic sciences', 'economics'],
    '计算机科学': ['计算机科学', '计算机', 'computer science', 'computing', 'acm'], '计算机': ['计算机科学', '计算机', 'computer science', 'computing', 'acm'],
    '数学': ['数学', 'mathematics', 'mathematical'],
}


def norm_text(s):
    s = unicodedata.normalize('NFKC', str(s or ''))
    for a, b in (('“', '"'), ('”', '"'), ('‘', "'"), ('’', "'"), ('—', '-'), ('–', '-')):
        s = s.replace(a, b)
    return re.sub(r'\s+', '', s)


def orcid_check_digit_ok(oid):
    """ORCID 官方 ISO/IEC 7064 MOD 11-2 校验算法（来源：support.orcid.org Structure of the ORCID Identifier）。"""
    raw = str(oid or '').strip().upper()
    if not ORCID_RE.match(raw):
        return False
    digits = raw.replace('-', '')
    total = 0
    for ch in digits[:-1]:
        total = (total + int(ch)) * 2
    res = (12 - (total % 11)) % 11
    chk = 'X' if res == 10 else str(res)
    return chk == digits[-1]


def year_int(s):
    m = re.search(r'(19|20)\d{2}', str(s or ''))
    return int(m.group(0)) if m else None


def group_slices():
    out = []
    for idx, (start, name) in enumerate(GROUPS):
        end = GROUPS[idx + 1][0] if idx + 1 < len(GROUPS) else 96
        out.append((name, start, end))
    return out


def load_profiles(path):
    """加载档案：仅按文件路径去重（避免同一文件被 glob 匹配两次），绝不按 id 静默吞掉重复记录；
    同 id 重复交由 apply_cross_record_errors 报 duplicate_id 错误拦截。"""
    p = Path(path)
    files = []
    if p.is_dir():
        files = sorted(p.rglob('profile.json')) or sorted(p.glob('*.json'))
    else:
        files = [p]
    files = sorted({f.resolve() for f in files})
    out = []
    for f in files:
        d = json.loads(f.read_text(encoding='utf-8'))
        if isinstance(d, dict) and isinstance(d.get('records'), list):
            out.extend(d['records'])
        elif isinstance(d, list):
            out.extend(d)
        elif isinstance(d, dict) and ('v' in d or 'id' in d):
            out.append(d)
    return out


def apply_cross_record_errors(results, profiles):
    """跨档案一致性检查：同一批次出现重复 id / v[0] 时，给所有涉事档案挂上 duplicate_id 错误（防覆盖/重复入库）。"""
    from collections import Counter
    ids = [str((p.get('v') or [''])[0] or p.get('id') or '').strip() for p in profiles]
    counts = Counter(x for x in ids if x)
    dup_set = {k for k, c in counts.items() if c > 1}
    for r, p, rid in zip(results, profiles, ids):
        if rid and rid in dup_set:
            r['errors'].append({'col': 0, 'rule': 'duplicate_id', 'msg': f'编号 {rid} 在本批次中出现 {counts[rid]} 次（可能是重复提交或同人不同字段误复用同一编号；如为同一人两次获奖，请按“年份-学科-姓名”各自独立编号并互注）'})
            r['error_count'] = len(r['errors'])
            r['ok'] = False
    return results


def norm_ci(s):
    return norm_text(s).lower()


def load_sources_index(path):
    """加载正文缓存 sources.json -> {url去尾斜杠: 小写去空白规范化正文}。"""
    if not path or not Path(path).exists():
        return None
    raw = json.loads(Path(path).read_text(encoding='utf-8'))
    items = raw.items() if isinstance(raw, dict) else [(x.get('url', ''), x.get('text', '')) for x in raw if isinstance(x, dict)]
    idx = {}
    for u, t in items:
        if u:
            idx[str(u).rstrip('/')] = norm_ci(t)
    return idx


def _word_in_en_text(token, text_ci):
    return bool(token) and bool(re.search(r'(?<![a-z])' + re.escape(token.lower()) + r'(?![a-z])', text_ci))


def _english_norm_fold(s):
    import unicodedata as _ud
    t = _ud.normalize('NFKD', str(s or '').lower())
    t = ''.join(ch for ch in t if not _ud.combining(ch))
    return re.sub(r'\s+', ' ', t)


def name_full_in_text(en_name, text_raw):
    """在官方正文（大小写/重音折叠后）中按完整词核对姓氏 + 第一完整名（首字母缩写不自动通过）。"""
    gt, fam = mc.split_person_name(en_name)
    tg = next((t for t in gt if len(t) >= 2), '')
    if not fam or not tg:
        return False
    folded = _english_norm_fold(text_raw)
    return _word_in_en_text(fam, folded) and _word_in_en_text(tg, folded)


def prize_family_of(v17, prof_prize=''):
    blob = (str(v17 or '') + ' ' + str(prof_prize or '')).lower()
    fams = set()
    if '图灵' in blob or 'turing' in blob:
        fams.add('turing')
    if '诺贝尔' in blob or 'nobel' in blob or 'economic sciences in memory' in blob:
        fams.add('nobel')
    if '菲尔兹' in blob or 'fields' in blob:
        fams.add('fields')
    return fams


def prize_cue_ok(v17, prof_prize, text_ci):
    fams = prize_family_of(v17, prof_prize)
    if not fams:
        # 非三大奖：直接核对原文奖项名（去首尾年份数字干扰，取奖项汉字核心词）
        core = re.sub(r'\d{4}年?', '', str(v17 or '')).split('；')[0].strip()
        return bool(core) and norm_ci(core) in text_ci
    return any(norm_ci(c) in text_ci for f in fams for c in PRIZE_FAMILY_CUES[f])


def disc_cue_ok(v20, text_ci):
    cues = DISC_CUES.get(str(v20 or '').strip(), [str(v20 or '').strip()])
    return any(norm_ci(c) in text_ci for c in cues if c)


def _load_json_from_cache_dirs(cache_dirs, clean_url):
    clean = mc.sanitize_url(clean_url)
    fn = mc.cache_file_name(clean)
    for d in cache_dirs:
        fp = Path(d) / fn
        if fp.exists():
            try:
                obj = json.loads(fp.read_text(encoding='utf-8'))
                if isinstance(obj, dict):
                    return obj
            except Exception:
                continue
    return None


def _oa_work_api_url(doi):
    return 'https://api.openalex.org/works/https://doi.org/' + urllib.parse.quote(str(doi).strip(), safe='/:()')


def verify_api_evidence_value(col, val, api_evs, v, prof, cache_dirs):
    """对照 api_cache 中的原始 JSON 复算/核对 API 列的真实值（绝不只看 kind 标签或 quote 字符串）。
    返回 (ok, missing_cache_or_mismatch_type, rule_name, msg)：
      第二返回值区分 'cache_missing'（严格模式下报错，--allow-uncached-sources 可降级）与 'mismatch'（已证实矛盾，始终 error）。
    """
    fname = FIELDS[col]
    if not api_evs:
        return False, 'mismatch', 'missing_api_evidence', f'列 {col}（{fname}）非空必须附 verify_metrics.py 生成的 kind=api 证据'

    if col in (72, 73):
        key = 'works_count' if col == 72 else 'cited_by_count'
        label = 'works_count（论文总数）' if col == 72 else 'cited_by_count（总被引次数）'
        found_cached = False
        for ev in api_evs:
            u = str(ev.get('url') or '')
            obj = _load_json_from_cache_dirs(cache_dirs, u) if u.startswith('http') else None
            if not obj:
                continue
            # 结构核验：OpenAlex author 节点对象必须含 id 与 key 数值字段
            if key not in obj or obj.get('id') is None:
                continue
            found_cached = True
            expected = str(obj.get(key))
            ev_aid = str(ev.get('author_id') or '').replace('https://openalex.org/', '')
            oid_in_url_m = re.search(r'/authors/(A\d+)', u)
            oid_url = oid_in_url_m.group(1) if oid_in_url_m else ''
            obj_aid = str(obj.get('id') or '').rstrip('/').split('/')[-1]
            if ev_aid and oid_url and ev_aid != oid_url:
                return False, 'mismatch', 'api_identity_mismatch', f'列 {col} 证据 author_id({ev_aid}) 与 url 作者编号({oid_url})不一致'
            if obj_aid and oid_url and obj_aid != oid_url:
                return False, 'mismatch', 'api_identity_mismatch', f'列 {col} 缓存 JSON 对应作者({obj_aid})与证据 URL 作者({oid_url})不一致'
            if expected == val:
                return True, '', '', ''
            return False, 'mismatch', 'api_value_mismatch', f'列 {col} 填写值 {val} 与 api_cache 原始 JSON 的 {label}={expected} 不一致（禁止手填/篡改硬指标数值）'
        if found_cached:
            return False, 'mismatch', 'api_value_mismatch', f'列 {col} 缓存核验未通过'
        return False, 'cache_missing', 'api_response_not_cached', f'列 {col}（{fname}）未在 api_cache 找到对应 OpenAlex 作者 JSON 响应（请运行 verify_metrics.py 生成 api_cache 并传 --api-cache）'

    if col == 71:
        oid = val.strip().upper()
        for ev in api_evs:
            u = str(ev.get('url') or '')
            if oid not in u:
                continue
            obj = _load_json_from_cache_dirs(cache_dirs, u)
            if not obj or not isinstance(obj.get('name'), dict):
                continue
            nm = obj['name']
            fam = (nm.get('family-name') or {}).get('value') or ''
            giv = (nm.get('given-names') or {}).get('value') or ''
            if mc.family_matches_source(fam, v[2]) and mc.given_match_status(giv, v[2]) == 'match':
                return True, '', '', ''
            return False, 'mismatch', 'api_identity_mismatch', f'列 71 缓存的 ORCID personal-details 姓名（{giv} {fam}）与档案英文名 {v[2]} 完整首名不一致或含缩写'
        return False, 'cache_missing', 'api_response_not_cached', '列 71（ORCID）未在 api_cache 找到该 ORCID 的 personal-details JSON，无法核验缓存中的真实姓名归属'

    if col == 65:
        for ev in api_evs:
            obj = _load_json_from_cache_dirs(cache_dirs, str(ev.get('url') or ''))
            if not obj or not isinstance(obj.get('results'), list) or not obj['results']:
                continue
            coords = {mc.format_geo_directions(r['latitude'], r['longitude']) for r in obj['results'] if isinstance(r, dict) and 'latitude' in r and 'longitude' in r}
            if val.strip() in coords:
                return True, '', '', ''
            return False, 'mismatch', 'api_value_mismatch', f'列 65 填写经纬度 {val} 不在缓存的 Open-Meteo 返回坐标候选集合内'
        return False, 'cache_missing', 'api_response_not_cached', '列 65 未在 api_cache 找到该次 Open-Meteo 地理编码 JSON 响应（请传 verify_metrics 生成的 api_cache 目录）'

    if col in (51, 53, 56):
        dois = split_doi_list(v[56]) if v[56].strip() else []
        if not dois:
            return False, 'mismatch', 'api_value_mismatch', f'列 {col} 非空但 v[56]（代表作DOI）为空，无法逐篇在 api_cache 核对作者署名'
        oa_id = ''
        for ev in api_evs:
            if ev.get('author_id'):
                oa_id = str(ev['author_id']).replace('https://openalex.org/', '')
                break
        if not oa_id:
            oa_id = str((prof.get('metrics_detail') or {}).get('oa_id') or '')
        if not oa_id:
            return False, 'mismatch', 'api_identity_mismatch', f'列 {col} 证据缺少 author_id（且 profile.metrics_detail.oa_id 也为空），无法核对缓存论文的本人署名'

        objs = []
        for d in dois:
            obj = None
            for cand_url in (_oa_work_api_url(d), _oa_work_api_url(d.lower())):
                obj = _load_json_from_cache_dirs(cache_dirs, cand_url)
                if obj:
                    break
            if not obj or not isinstance(obj.get('authorships'), list) or not obj.get('id'):
                return False, 'cache_missing', 'api_response_not_cached', f'代表作 DOI {d} 的 OpenAlex 单篇 JSON 未在 api_cache 中找到，无法核验本人署名'
            auth_ids = [str((a.get('author') or {}).get('id') or '').rstrip('/').split('/')[-1] for a in obj['authorships']]
            if oa_id not in auth_ids:
                return False, 'mismatch', 'api_identity_mismatch', f'缓存代表作 DOI {d} 的署名作者列表中不含已确认本人节点 {oa_id}，疑似他人作品串档'
            objs.append(obj)
        # 年份序列 53 与缓存 publication_year 逐项比对
        if col == 53 or (col == 51 and v[53].strip()):
            v53_years = [y.strip() for y in re.split(r'[;；]', v[53]) if y.strip()]
            cache_years = [str(o.get('publication_year') or '') for o in objs]
            if v53_years and v53_years != cache_years:
                return False, 'mismatch', 'api_value_mismatch', f'列 53 发表年份序列 {v53_years} 与缓存 OpenAlex 论文发表年份 {cache_years} 不一致'
        # 代表作标题逐行核对
        if v[51].strip():
            lines51 = [ln for ln in v[51].splitlines() if ln.strip()]
            if len(lines51) == len(objs):
                for ln, o in zip(lines51, objs):
                    if norm_ci(o.get('title') or '') not in norm_ci(ln):
                        return False, 'mismatch', 'api_value_mismatch', f'列 51 某行代表作标题与对应缓存 OpenAlex 论文标题不一致：{o.get("title")}'
        return True, '', '', ''

    if col in (77, 78, 79, 80):
        oa_id = ''
        for ev in api_evs:
            if ev.get('author_id'):
                oa_id = str(ev['author_id']).replace('https://openalex.org/', '')
                break
        if not oa_id:
            oa_id = str((prof.get('metrics_detail') or {}).get('oa_id') or '')
        if not oa_id:
            return False, 'mismatch', 'api_identity_mismatch', f'列 {col} 合作指标缺少 author_id 标识（且 metrics_detail.oa_id 为空）'

        # 从游标 '*' 第一页开始，按真实 next_cursor 链逐页读取 api_cache
        first_url = mc.works_query_url(oa_id, '*')
        first_obj = _load_json_from_cache_dirs(cache_dirs, first_url)
        if not first_obj or not isinstance(first_obj.get('results'), list) or not isinstance(first_obj.get('meta'), dict):
            return False, 'cache_missing', 'api_response_not_cached', f'列 {col} 未在 api_cache 找到第一页作品检索 JSON（{first_url[:80]}...）'
        pages = [first_obj]
        cursor = first_obj.get('meta', {}).get('next_cursor')
        seen_c = set()
        chain_complete = True
        while cursor:
            if cursor in seen_c:
                chain_complete = False
                break
            seen_c.add(cursor)
            nxt_obj = _load_json_from_cache_dirs(cache_dirs, mc.works_query_url(oa_id, cursor))
            if not nxt_obj or not isinstance(nxt_obj.get('results'), list):
                chain_complete = False
                break
            pages.append(nxt_obj)
            cursor = nxt_obj.get('meta', {}).get('next_cursor')
        all_works = []
        for p in pages:
            all_works.extend(p.get('results') or [])
        max_works = 400
        for ev in api_evs:
            if isinstance(ev.get('max_works'), int) and ev['max_works'] > 0:
                max_works = ev['max_works']
                break
        max_works = int((prof.get('metrics_detail') or {}).get('max_works_used') or max_works)
        total_count = int(first_obj['meta'].get('count') or len(all_works))
        dw = None
        for ev in api_evs:
            if isinstance(ev.get('density_window'), (list, tuple)) and len(ev['density_window']) == 2:
                dw = ev['density_window']
                break
        if not dw:
            dw = (prof.get('metrics_detail') or {}).get('col80_window_list')
        core = mc.compute_network_stats_from_works(all_works, oa_id, max_works=max_works, fetched_complete=chain_complete, total_count=total_count, density_window=dw)
        expected = core['values'].get(str(col))
        if col in (77, 78, 79) and (not chain_complete or expected is None):
            return False, 'cache_missing', 'api_response_not_cached', f'列 {col} 为全生涯口径（需游标分页链完整且分母>0），当前 api_cache 游标链未拉到底或无有效分母，不能填写该值'
        if expected is None:
            return False, 'mismatch', 'api_value_mismatch', f'列 {col} 按缓存游标链计算应留空（分母为0、窗口N<2或窗口未拉全），当前却填了 {val}'
        if expected != val:
            return False, 'mismatch', 'api_value_mismatch', f'列 {col} 填写值 {val} 与 api_cache 原始作品分页复算结果 {expected} 不一致（疑似手改数值）'
        return True, '', '', ''

    return False, 'mismatch', 'api_evidence_on_non_api_field', f'列 {col} 不在 API 证据白名单内'


def audit_anchors(prof, v, sources_idx, strict_evidence):
    """锚定列 {0,1,2,17,18,20} 核验：优先用官方名单页正文核对姓名/年份/奖项族/学科；个别锚定列可用自身缓存网页证据补齐。
    返回 (anchor_errors, verified_anchor_set)。"""
    errors = []
    verified_cols = set()
    u_off = str(prof.get('official_url') or prof.get('url') or '').strip().rstrip('/')
    anchor_ev = {c: evid_items for c in ANCHOR_COLS for evid_items in [prof.get('field_evidence', {}).get(str(c))]}

    if strict_evidence and not u_off and not all(anchor_ev[c] for c in ANCHOR_COLS):
        errors.append({'col': 0, 'rule': 'anchor_official_url_missing', 'msg': '严格模式下档案缺少官方名单/个人页地址 profile.url（或 official_url），无法核验基础获奖身份'})

    off_text_raw = ''
    if u_off:
        if sources_idx is None:
            if strict_evidence and not all(anchor_ev[c] for c in ANCHOR_COLS):
                errors.append({'col': 0, 'rule': 'sources_not_provided', 'msg': '锚定列官方来源核验需要 --sources 正文缓存（含 profile.url 对应正文）'})
        elif u_off not in sources_idx:
            if strict_evidence:
                errors.append({'col': 0, 'rule': 'anchor_official_source_not_cached', 'msg': f'官方来源 profile.url 不在 --sources 正文缓存中，无法核对人物/奖项/年份/学科对应关系：{u_off[:90]}'})
        else:
            # sources_idx 存的是 norm_ci 后文本（小写、无空白），英文词边界检查用折叠小写保留空格版本亦可：
            # 这里直接对 sources_idx[u_off] 做无空白包含核对（去掉空格后英文词容易连写，故重新规范化单词检查：用无空白匹配 token 序列）
            off_norm = sources_idx[u_off]
            off_text_raw = off_norm  # 用无空白规范化串配合包含判定

    # 使用无空白规范化串做关键词包含（与 quote 核对一致），英文姓名要求 surname 与完整首名均出现（含词序允许颠倒）
    def _official_checks():
        if off_text_raw is None:
            return {}
        en_gt, en_last = mc.split_person_name(v[2])
        tg = next((t for t in en_gt if len(t) >= 2), '')
        last_ok = bool(en_last) and norm_ci(en_last) in off_text_raw
        given_ok_off = bool(tg) and norm_ci(tg) in off_text_raw
        name_ok = bool(last_ok and given_ok_off)
        year_ok = bool(re.fullmatch(r'\d{4}', v[18].strip())) and (v[18].strip() in off_text_raw)
        prize_ok = prize_cue_ok(v[17], prof.get('prize'), off_text_raw)
        disc_ok = disc_cue_ok(v[20], off_text_raw)
        cn_ok = bool(v[1].strip()) and norm_ci(v[1].strip()) in off_text_raw
        return {'name_en': name_ok, 'year': year_ok, 'prize': prize_ok, 'disc': disc_ok, 'cn_name': cn_ok}

    off_res = _official_checks() if off_text_raw is not None else {}

    # 显式锚定证据核验（每列独立检查 quote 在对应缓存正文且包含该锚定值/线索）
    explicit_ok = {}
    for c in sorted(ANCHOR_COLS):
        ev = anchor_ev.get(c)
        evs = [ev] if isinstance(ev, dict) else (ev if isinstance(ev, list) else [])
        ok_c = False
        for e in evs:
            if not isinstance(e, dict) or e.get('kind') == 'api':
                continue
            eu = str(e.get('url') or '').rstrip('/')
            eq = str(e.get('quote') or '')
            qn = norm_ci(eq)
            if len(qn) < 4 or not eu or sources_idx is None or eu not in sources_idx or qn not in sources_idx[eu]:
                continue
            if c == 0 and (v[1] in qn or norm_ci(v[1]) in qn):
                ok_c = True
            elif c == 1 and norm_ci(v[1]) in qn:
                ok_c = True
            elif c == 2 and v[2] and (norm_ci(v[2]) in qn or (name_full_in_text(v[2], eq))):
                ok_c = True
            elif c == 17 and prize_cue_ok(v[17], prof.get('prize'), qn):
                ok_c = True
            elif c == 18 and v[18] and v[18] in qn:
                ok_c = True
            elif c == 20 and disc_cue_ok(v[20], qn):
                ok_c = True
        explicit_ok[c] = ok_c

    # 逐锚定列判定（官方页核对通过 OR 显式锚定证据通过 即认可）
    ok0 = (u_off and off_text_raw is not None and off_res.get('year') and off_res.get('prize') and off_res.get('disc') and off_res.get('name_en')) or explicit_ok[0]
    if ok0:
        verified_cols.add(0)
    ok1 = (u_off and off_text_raw is not None and (off_res.get('cn_name') or off_res.get('name_en'))) or explicit_ok[1]
    if ok1:
        verified_cols.add(1)
    ok2 = (u_off and off_text_raw is not None and off_res.get('name_en')) or explicit_ok[2]
    if ok2:
        verified_cols.add(2)
    ok17 = (u_off and off_text_raw is not None and off_res.get('prize')) or explicit_ok[17]
    if ok17:
        verified_cols.add(17)
    ok18 = (u_off and off_text_raw is not None and off_res.get('year')) or explicit_ok[18]
    if ok18:
        verified_cols.add(18)
    ok20 = (u_off and off_text_raw is not None and off_res.get('disc')) or explicit_ok[20]
    if ok20:
        verified_cols.add(20)

    # 编号 v[0] 结构一致性始终硬校验（与既定“年份-学科-姓名”规则一致）
    if v[0].strip() and all(v[x].strip() for x in (18, 20, 1)):
        if v[0].strip() != f'{v[18].strip()}-{v[20].strip()}-{v[1].strip()}':
            errors.append({'col': 0, 'rule': 'anchor_id_format_mismatch', 'msg': f'编号 {v[0]} 与既定“年份-学科-姓名”规则不符（应为 {v[18]}-{v[20]}-{v[1]}）'})

    # 对未通过的锚定列，给出具体原因（若上面已报过 sources/official_url 缺失类全局错，不重复刷同类，但补具体错配原因）
    has_global_src_err = any(e['rule'] in ('sources_not_provided', 'anchor_official_source_not_cached', 'anchor_official_url_missing') for e in errors)
    label_map = {0: '事件编号与官方身份关联', 1: '中文姓名', 2: f'英文姓名({v[2]})', 17: f'奖项({v[17]})', 18: f'获奖年份({v[18]})', 20: f'学科({v[20]})'}
    for c in sorted(ANCHOR_COLS):
        if c in verified_cols:
            continue
        if has_global_src_err:
            continue
        errors.append({'col': c, 'rule': 'anchor_official_mismatch',
                       'msg': f'锚定列 {c}（{label_map[c]}）未在官方来源缓存正文中核对通过，也无通过核验的显式 field_evidence 支持，请核对人物/年份/奖项/学科是否填错'})
    return errors, verified_cols


def compute_person_index(profiles):
    """跨奖项人物关联索引（person_id）：保留事件编号 id/v[0] 不变，统计去重后真实人数与多次获奖人物清单。"""
    from collections import OrderedDict
    persons = OrderedDict()
    for p in profiles:
        v = p.get('v') or [''] * 96
        pid = mc.compute_person_id(v, explicit_person_id=str(p.get('person_id') or ''))
        entry = persons.setdefault(pid, {'person_id': pid, 'event_ids': [], 'names': [], 'prize_years': [], 'person_id_basis': ('orcid' if pid.startswith('ORCID:') else ('explicit' if pid == str(p.get('person_id') or '') and p.get('person_id') else 'name_fallback'))})
        eid = v[0] or p.get('id') or ''
        if eid and eid not in entry['event_ids']:
            entry['event_ids'].append(eid)
        nm = v[1] or v[2]
        if nm and nm not in entry['names']:
            entry['names'].append(nm)
        py = f'{v[18]}-{v[20]}'
        if py not in entry['prize_years']:
            entry['prize_years'].append(py)
    multi = [e for e in persons.values() if len(e['event_ids']) > 1]
    return {
        'total_event_records': len(profiles),
        'unique_person_count_by_person_id': len(persons),
        'multi_award_persons_count': len(multi),
        'multi_award_persons': multi,
        'person_id_note': '跨奖项统计人数请按 unique_person_count_by_person_id / 各记录 person_id 去重；person_id 以核名 ORCID 优先，无 ORCID 时退化为英文全名+出生年键（以 :B? 结尾表示缺出生年，跨记录关联前建议补 person_id 或 ORCID）。',
    }, list(persons.values())


def audit_one(prof, sources_idx=None, strict_evidence=True, require_source_text=True, api_cache_dirs=None, allow_uncached_api=False):
    v = prof.get('v') or []
    evid = prof.get('field_evidence') or {}
    rid = str(prof.get('id') or (v[0] if v else ''))
    errors, warnings = [], []
    verified_evid_cols = set()

    def emit(level_rule, col, rule, msg, is_error=True):
        if is_error:
            errors.append({'col': col, 'rule': rule, 'msg': msg})
        else:
            warnings.append({'col': col, 'rule': rule, 'msg': msg})

    if not isinstance(v, list) or len(v) != 96 or not all(isinstance(x, str) for x in v):
        return {'id': rid, 'ok': False, 'errors': [{'col': -1, 'rule': 'schema', 'msg': 'v 必须是 96 个字符串'}], 'warnings': [], 'groups': []}

    cache_dirs = [Path(d) for d in (api_cache_dirs or [])]

    for i, val in enumerate(v):
        for ph in PLACEHOLDERS:
            if ph in val:
                errors.append({'col': i, 'rule': 'placeholder', 'msg': f'包含禁用占位词“{ph}”（查不到应留空字符串）'})

    if not v[0].strip() or v[0] != str(prof.get('id') or v[0]):
        warnings.append({'col': 0, 'rule': 'id', 'msg': '人物编号为空或与 profile.id 不一致'})
    if not v[1].strip():
        errors.append({'col': 1, 'rule': 'required', 'msg': '中文姓名不能为空'})
    if not v[2].strip():
        warnings.append({'col': 2, 'rule': 'required', 'msg': '原文/英文姓名（列2）为空，会影响 ORCID 与 OpenAlex 防同名匹配'})
    if v[18].strip() and v[0].strip() and not v[0].startswith(v[18].strip()[:4] + '-'):
        warnings.append({'col': 0, 'rule': 'id_year', 'msg': f'编号 {v[0]} 与获奖年份 {v[18]} 前缀不一致'})

    if v[71].strip() and not orcid_check_digit_ok(v[71].strip()):
        errors.append({'col': 71, 'rule': 'orcid_checksum', 'msg': f'ORCID {v[71]} 格式或 MOD 11-2 校验位不合法'})

    if v[65].strip():
        m = GEO_RE.match(v[65].strip())
        if not m:
            errors.append({'col': 65, 'rule': 'geo_format', 'msg': f'经纬度必须为“北纬 XX.XXXX°，东经/西经 YY.YYYY°”方向格式，当前为：{v[65]}'})
        else:
            la, lo = float(m.group(2)), float(m.group(4))
            if la > 90 or lo > 180:
                errors.append({'col': 65, 'rule': 'geo_range', 'msg': f'经纬度数值超界：纬度 {la}，经度 {lo}'})

    if v[56].strip():
        for d in split_doi_list(v[56]):
            if d and not DOI_RE.match(d.strip()):
                warnings.append({'col': 56, 'rule': 'doi_format', 'msg': f'DOI 格式可疑：{d}'})

    # 年份逻辑（本科 30/31、硕士 36/37、博士 42/43；出生 3、获奖 18）
    birth = year_int(v[3])
    award = year_int(v[18])
    for label, s, e, col in [('本科', v[30], v[31], 30), ('硕士', v[36], v[37], 36), ('博士', v[42], v[43], 42)]:
        ys, ye = year_int(s), year_int(e)
        if ys and ye and ye < ys:
            errors.append({'col': col, 'rule': 'year_order', 'msg': f'{label}学位授予年份({ye})早于入学年份({ys})'})
        if birth and ys and ys < birth + 12:
            warnings.append({'col': col, 'rule': 'age_plausibility', 'msg': f'{label}入学年({ys})距离出生年({birth})不足13年，请核对'})
    y43 = year_int(v[43])
    if birth and y43 and y43 - birth < 20:
        warnings.append({'col': 43, 'rule': 'age_plausibility', 'msg': f'博士毕业年份({y43})距出生年份({birth})仅 {y43 - birth} 年，请核实'})
    if award and y43 and y43 > award:
        warnings.append({'col': 43, 'rule': 'phd_after_prize', 'msg': f'博士毕业年份({y43})晚于获奖年份({award})，请确认是否为非当年学籍口径'})
    if v[50].strip() and award:
        m50 = re.search(r'\d+', v[50])
        y47 = year_int(v[47])
        allowed = [award - y43] if (award and y43) else []
        if award and y47:
            allowed.append(award - y47)
        if m50 and allowed and all(abs(int(m50.group(0)) - d) > 1 for d in allowed):
            warnings.append({'col': 50, 'rule': 'academic_age', 'msg': f'学术年龄 {v[50]} 与 获奖年-博士毕业年或获奖年-首个正式任职年均不一致'})

    if v[51].strip() and v[53].strip():
        n51 = len([x for x in v[51].splitlines() if x.strip()])
        n53 = len([x for x in v[53].split('；') if x.strip()])
        n56 = len(split_doi_list(v[56])) if v[56].strip() else 0
        if n51 != n53 or (n56 and n51 != n56):
            warnings.append({'col': 51, 'rule': 'works_count_match', 'msg': f'代表作行数({n51})、发表年份条数({n53})、DOI条数({n56})不一致'})

    # 跨证据 author_id 一致性预检：同一档案所有 API 代表作/指标证据指向同一个 OpenAlex 作者节点，防拼混两人数据
    oa_ids_seen = set()
    for key, raw_ev in evid.items():
        evs_tmp = [raw_ev] if isinstance(raw_ev, dict) else (raw_ev if isinstance(raw_ev, list) else [])
        for e in evs_tmp:
            if isinstance(e, dict) and e.get('kind') == 'api' and e.get('author_id'):
                oa_ids_seen.add(str(e['author_id']).replace('https://openalex.org/', ''))
    if len(oa_ids_seen) > 1:
        errors.append({'col': 72, 'rule': 'inconsistent_author_id', 'msg': f'不同 API 证据指向了多个不同的 OpenAlex 作者节点（{sorted(oa_ids_seen)}），疑似把不同人的指标拼在同一档案'})

    # 锚定列统一核验（不再无条件跳过）
    anchor_errs, anchor_verified = audit_anchors(prof, v, sources_idx, strict_evidence)
    errors.extend(anchor_errs)
    verified_evid_cols.update(anchor_verified)

    for i in range(96):
        val = v[i].strip()
        if not val:
            continue
        if i in ANCHOR_COLS:
            continue

        ev = evid.get(str(i))
        raw_evs = [ev] if isinstance(ev, dict) else (ev if isinstance(ev, list) else [])
        evs_all = [e for e in raw_evs if isinstance(e, dict)]
        fname = FIELDS[i]

        if i == 50:
            if not (v[43].strip() or v[47].strip()):
                errors.append({'col': i, 'rule': 'derived_without_basis', 'msg': '列 50 学术年龄为公式派生值，但 v[43]（博士毕业年）与 v[47]（首个任职年）均为空'})
            else:
                verified_evid_cols.add(i)
            continue

        api_evs = [e for e in evs_all if e.get('kind') == 'api']

        if i in API_EVIDENCE_ALLOWED_COLS:
            if i in API_INT_COLS and not re.fullmatch(r'\d+', val):
                errors.append({'col': i, 'rule': 'api_int_format', 'msg': f'列 {i}（{fname}）应为非负整数字符串，当前为：{val}'})
            if i in API_RATIO_COLS and not re.fullmatch(r'(?:0\.\d{4}|1\.0000)', val):
                errors.append({'col': i, 'rule': 'api_ratio_format', 'msg': f'列 {i}（{fname}）应为 0.0000–1.0000 的四位小数比例，当前为：{val}'})
            ok_a, fail_kind, rule_a, msg_a = verify_api_evidence_value(i, val, api_evs, v, prof, cache_dirs)
            if ok_a:
                verified_evid_cols.add(i)
            else:
                is_err = True
                if fail_kind == 'cache_missing' and (allow_uncached_api or not strict_evidence):
                    is_err = False
                elif not strict_evidence and rule_a == 'missing_api_evidence':
                    is_err = False
                emit(None, i, rule_a, msg_a, is_error=is_err)
            continue

        # 非 API 检索事实字段：kind='api' 绝不放行，一律拒绝并走网页正文+quote 核验
        if api_evs:
            errors.append({'col': i, 'rule': 'api_evidence_on_non_api_field',
                           'msg': f'列 {i}（{fname}）不是 API 硬指标列，禁止使用 kind="api" 标签绕过原文核验；请提供真实网页 URL、缓存正文与逐字 quote'})
        web_evs_all = [e for e in evs_all if e.get('kind') != 'api']
        complete_evs = [e for e in web_evs_all
                        if str(e.get('url') or '').startswith(('http://', 'https://')) and str(e.get('quote') or '').strip()]
        if not complete_evs:
            msg = f'列 {i}（{fname}）非空但未绑定完整的来源网址 url 与原文引句 quote'
            errors.append({'col': i, 'rule': 'missing_evidence', 'msg': msg}) if strict_evidence else warnings.append({'col': i, 'rule': 'missing_evidence', 'msg': msg})
            continue

        verified_quotes = []
        col_ev_err = False
        for e in complete_evs:
            q_raw = str(e.get('quote') or '')
            q = norm_text(q_raw)
            u = str(e.get('url') or '').rstrip('/')
            if len(q) < 6:
                errors.append({'col': i, 'rule': 'quote_too_short', 'msg': f'列 {i} 的原文引句过短（去空白后<6字符）或为空'})
                col_ev_err = True
                continue
            if sources_idx is None:
                if strict_evidence and require_source_text:
                    errors.append({'col': i, 'rule': 'sources_not_provided', 'msg': f'列 {i}（{fname}）提供了引句，但未传 --sources 正文缓存；严格模式下必须核对引句确实出自可读正文'})
                    col_ev_err = True
            elif u not in sources_idx:
                if strict_evidence and require_source_text:
                    errors.append({'col': i, 'rule': 'source_not_cached', 'msg': f'列 {i} 的来源 URL 不在 sources 正文缓存中，无法核对原句：{u[:80]}'})
                    col_ev_err = True
            elif norm_ci(q_raw) not in sources_idx[u]:
                errors.append({'col': i, 'rule': 'quote_not_in_source', 'msg': f'列 {i} 的原文引句未在所引用 URL 的缓存正文中找到（疑似概括或编造引文）：{u[:60]}'})
                col_ev_err = True
            else:
                verified_quotes.append(q_raw)

        if verified_quotes:
            merged_raw = ' '.join(verified_quotes)
            merged_norm = norm_ci(merged_raw)
            if i in (12, 13) or '学历' in fname or '学位' in fname:
                if not EDU_LEVEL_RE.search(merged_raw):
                    errors.append({'col': i, 'rule': 'semantic_evidence_mismatch',
                                   'msg': f'列 {i}（{fname}）为学历学位类字段，但原文引句不含任何学历/学位/毕业线索（职业描述不能支撑最高学历）'})
                    col_ev_err = True
            for prefix, pat in KINSHIP_PATTERNS.items():
                if fname.startswith(prefix) and not re.search(pat, merged_raw, flags=re.I):
                    errors.append({'col': i, 'rule': 'kinship_evidence_mismatch',
                                   'msg': f'列 {i}（{fname}）的原文引句未出现对应亲属称谓（{prefix}相关词），疑似引用了其他人物的经历'})
                    col_ev_err = True
                    break
            if i in PURE_YEAR_COLS and len(val) <= 30:
                for y in sorted(set(re.findall(r'(?:19|20)\d{2}', val))):
                    if norm_ci(y) not in merged_norm:
                        errors.append({'col': i, 'rule': 'year_value_not_in_quote',
                                       'msg': f'列 {i}（{fname}）填写的年份 {y} 未出现在已核验的原文引句中'})
                        col_ev_err = True
            if i in (14, 15) and not OCCUPATION_CUE_RE.search(merged_raw):
                warnings.append({'col': i, 'rule': 'check_occupation_semantics',
                                 'msg': f'列 {i}（{fname}）证据已匹配原文，但未命中常见职业关键词，请人工确认引句明确提及该职业'})
        if verified_quotes and not col_ev_err:
            verified_evid_cols.add(i)

    groups_stat = []
    for name, s, e in group_slices():
        vis_cols = [c for c in range(s, e) if c != 56]
        filled = sum(1 for c in vis_cols if v[c].strip())
        g_evid = sum(1 for c in vis_cols if v[c].strip() and c in verified_evid_cols)
        groups_stat.append({
            'group': name, 'visible_fields': len(vis_cols), 'filled': filled,
            'fill_rate': round(filled / len(vis_cols) * 100, 1) if vis_cols else 0,
            'evidenced': g_evid,
        })

    total_vis = sum(g['visible_fields'] for g in groups_stat)
    total_filled = sum(g['filled'] for g in groups_stat)
    return {
        'id': rid, 'name': v[1], 'ok': len(errors) == 0,
        'person_id': mc.compute_person_id(v, explicit_person_id=str(prof.get('person_id') or '')),
        'error_count': len(errors), 'warning_count': len(warnings),
        'errors': errors, 'warnings': warnings,
        'overall_visible_filled': f'{total_filled}/{total_vis}',
        'evidenced_visible_fields': sum(1 for c in range(96) if c != 56 and v[c].strip() and c in verified_evid_cols),
        'groups': groups_stat,
    }


def resolve_api_cache_dirs(explicit_dir='', profile_path='', sources_path=''):
    """确定 api_cache 查找目录：显式 --api-cache 优先，同时自动探测 profiles/sources 邻近目录与当前目录下的 api_cache。"""
    cands = []
    if explicit_dir:
        cands.append(Path(explicit_dir))
    if profile_path:
        p = Path(profile_path)
        cands.extend([p / 'api_cache' if p.is_dir() else p.parent / 'api_cache', p.parent / 'api_cache', p / 'api_cache' if p.parent.name == 'persons' else p.parent.parent / 'api_cache'])
    if sources_path:
        cands.append(Path(sources_path).resolve().parent / 'api_cache')
    cands.append(Path.cwd() / 'api_cache')
    out = []
    for c in cands:
        try:
            rc = c.resolve()
        except Exception:
            continue
        if rc.is_dir() and rc not in out:
            out.append(rc)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--profile', required=True, help='profile.json、profiles 目录或含 records/v 的 JSON')
    ap.add_argument('--sources', default='', help='sources.json（[{url,text}] 或 {url: text}），用于核对网页正文引句与官方锚定来源')
    ap.add_argument('--api-cache', default='', help='verify_metrics.py 生成的 api_cache 目录（存放 API 原始 JSON；严格模式下 kind=api 数值均对照它复算）')
    ap.add_argument('--strict-evidence', dest='strict_evidence', action='store_true', default=True, help='（默认开启）严格证据模式')
    ap.add_argument('--no-strict-evidence', dest='strict_evidence', action='store_false', help='非正式预览模式：缺来源/缺缓存仅警告（已证实的数值/身份矛盾仍为 error）')
    ap.add_argument('--allow-uncached-sources', action='store_true', help='允许证据 URL 不在 --sources 正文缓存中、且允许 API 响应未缓存（仅降级“未缓存”，不降级已证实矛盾）')
    ap.add_argument('--out', default='', help='输出 audit_report.json 路径')
    args = ap.parse_args()

    profiles = load_profiles(args.profile)
    assert profiles, '未在输入路径找到有效的人物 profile'
    sources_idx = load_sources_index(args.sources)
    cache_dirs = resolve_api_cache_dirs(args.api_cache, args.profile, args.sources)
    results = [audit_one(p, sources_idx=sources_idx, strict_evidence=args.strict_evidence,
                         require_source_text=not args.allow_uncached_sources,
                         api_cache_dirs=cache_dirs, allow_uncached_api=args.allow_uncached_sources) for p in profiles]
    results = apply_cross_record_errors(results, profiles)
    person_index, person_list = compute_person_index(profiles)
    report = {
        'ok': all(r['ok'] for r in results),
        'total_people': len(results),
        'clean_people': sum(1 for r in results if r['ok']),
        'person_index': person_index,
        'people': results,
    }
    out = Path(args.out) if args.out else (Path(args.profile) / 'audit_report.json' if Path(args.profile).is_dir() else Path(args.profile).with_name('audit_report.json'))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({
        'ok': report['ok'], 'total_people': report['total_people'], 'clean_people': report['clean_people'],
        'unique_persons_by_person_id': person_index['unique_person_count_by_person_id'],
        'api_cache_dirs': [str(d) for d in cache_dirs],
        'out': str(out),
        'brief': [{'id': r['id'], 'ok': r['ok'], 'errors': r['error_count'], 'warnings': r['warning_count'],
                   'filled': r['overall_visible_filled'],
                   'group_fill_rates': {g['group']: g['fill_rate'] for g in r['groups']}} for r in results],
    }, ensure_ascii=False))
    sys.exit(0 if report['ok'] else 1)


if __name__ == '__main__':
    main()
