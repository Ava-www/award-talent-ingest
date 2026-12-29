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
from pathlib import Path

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

# 需要列入“待核候选字段清单”的证据类规则（非纯格式问题，字段有值但证据链不完整）
CANDIDATE_FIELD_RULES = {
    'missing_evidence', 'missing_api_evidence', 'quote_too_short', 'sources_not_provided', 'source_not_cached',
    'quote_not_in_source', 'semantic_evidence_mismatch', 'kinship_evidence_mismatch', 'year_value_not_in_quote', 'duplicate_id',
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


def load_sources_index(path):
    if not path or not Path(path).exists():
        return None
    raw = json.loads(Path(path).read_text(encoding='utf-8'))
    items = raw.items() if isinstance(raw, dict) else [(x.get('url', ''), x.get('text', '')) for x in raw if isinstance(x, dict)]
    idx = {}
    for u, t in items:
        if u:
            idx[str(u).rstrip('/')] = norm_text(t)
    return idx


def audit_one(prof, sources_idx=None, strict_evidence=True, require_source_text=True):
    v = prof.get('v') or []
    evid = prof.get('field_evidence') or {}
    rid = str(prof.get('id') or (v[0] if v else ''))
    errors, warnings = [], []

    if not isinstance(v, list) or len(v) != 96 or not all(isinstance(x, str) for x in v):
        return {'id': rid, 'ok': False, 'errors': [{'col': -1, 'rule': 'schema', 'msg': 'v 必须是 96 个字符串'}], 'warnings': [], 'groups': []}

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

    if v[71].strip():
        if not orcid_check_digit_ok(v[71].strip()):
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
        for d in re.split(r'[;；]\s*', v[56].strip()):
            if d and not DOI_RE.match(d.strip()):
                warnings.append({'col': 56, 'rule': 'doi_format', 'msg': f'DOI 格式可疑：{d}'})

    # 年份逻辑（本科 30/31、硕士 36/37、博士 42/43；出生 3、获奖 18）
    birth = year_int(v[3])
    award = year_int(v[18])
    pairs = [('本科', v[30], v[31], 30), ('硕士', v[36], v[37], 36), ('博士', v[42], v[43], 42)]
    for label, s, e, col in pairs:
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
    # 学术年龄 50 一致性（库内既有口径：获奖年-博士毕业年 或 获奖年-首个正式任职年）
    if v[50].strip() and award:
        m50 = re.search(r'\d+', v[50])
        y47 = year_int(v[47])
        allowed = [award - y43] if (award and y43) else []
        if award and y47:
            allowed.append(award - y47)
        if m50 and allowed and all(abs(int(m50.group(0)) - d) > 1 for d in allowed):
            warnings.append({'col': 50, 'rule': 'academic_age', 'msg': f'学术年龄 {v[50]} 与 获奖年-博士毕业年({award - y43 if y43 else ""}) 或 获奖年-首个正式任职年({award - y47 if y47 else ""}) 均不一致'})

    # v[51] 与 53/56 条数一致性（51 按换行数计）
    if v[51].strip() and v[53].strip():
        n51 = len([x for x in v[51].splitlines() if x.strip()])
        n53 = len([x for x in v[53].split('；') if x.strip()])
        n56 = len([x for x in re.split(r'[;；]', v[56]) if x.strip()]) if v[56].strip() else 0
        if n51 != n53 or (n56 and n51 != n56):
            warnings.append({'col': 51, 'rule': 'works_count_match', 'msg': f'代表作行数({n51})、发表年份条数({n53})、DOI条数({n56})不一致'})

    # 字段证据审计（strict_evidence 与 require_source_text 默认均为 True）
    evidenced = 0
    for i in range(96):
        val = v[i].strip()
        if not val:
            continue
        ev = evid.get(str(i))
        raw_evs = [ev] if isinstance(ev, dict) else (ev if isinstance(ev, list) else [])
        evs_all = [e for e in raw_evs if isinstance(e, dict)]
        fname = FIELDS[i]

        if i in ANCHOR_COLS:
            # 基础身份与奖项锚定列以 profile.url（官方名单/个人页）统一作来源（导出 Sheet2 自动带上该 URL）
            if strict_evidence and not str(prof.get('url') or '').strip():
                warnings.append({'col': i, 'rule': 'anchor_official_url_missing', 'msg': f'锚定列 {i}（{fname}）建议补充顶层 profile.url 官方得主名单/个人页地址'})
            continue

        if i == 50:
            # 学术年龄为公式派生：须有博士毕业年43或首个任职年47作底
            if not (v[43].strip() or v[47].strip()):
                errors.append({'col': i, 'rule': 'derived_without_basis', 'msg': '列 50 学术年龄为公式派生值，但 v[43]（博士毕业年）与 v[47]（首个任职年）均为空'})
            else:
                evidenced += 1
            continue

        if i in API_AUTO:
            # 硬指标列（51/53/56/65/71/72/73/77–80）禁止手填无凭据数字：必须附 verify_metrics 产出的 kind=api 证据
            api_evs = [e for e in evs_all if e.get('kind') == 'api'
                       and str(e.get('url') or '').startswith('http') and len(str(e.get('quote') or '').strip()) >= 6]
            if not api_evs:
                msg = f'列 {i}（{fname}）属于脚本核验硬指标，非空必须附 verify_metrics.py 生成的 kind=api 证据（含 url 与 quote），禁止手填无凭据数值'
                if strict_evidence:
                    errors.append({'col': i, 'rule': 'missing_api_evidence', 'msg': msg})
                else:
                    warnings.append({'col': i, 'rule': 'missing_api_evidence', 'msg': msg})
            else:
                evidenced += 1
            if i in API_INT_COLS and not re.fullmatch(r'\d+', val):
                errors.append({'col': i, 'rule': 'api_int_format', 'msg': f'列 {i}（{fname}）应为非负整数字符串，当前为：{val}'})
            if i in API_RATIO_COLS and not re.fullmatch(r'(?:0\.\d{4}|1\.0000)', val):
                errors.append({'col': i, 'rule': 'api_ratio_format', 'msg': f'列 {i}（{fname}）应为 0.0000–1.0000 的四位小数比例，当前为：{val}'})
            continue

        # 非 API 检索事实字段（家庭、教育、导师、履历、机构等）
        complete_evs = [e for e in evs_all
                        if str(e.get('url') or '').startswith(('http://', 'https://')) and str(e.get('quote') or '').strip()]
        if not complete_evs:
            msg = f'列 {i}（{fname}）非空但未绑定完整的来源网址 url 与原文引句 quote'
            if strict_evidence:
                errors.append({'col': i, 'rule': 'missing_evidence', 'msg': msg})
            else:
                warnings.append({'col': i, 'rule': 'missing_evidence', 'msg': msg})
            continue

        evidenced += 1
        verified_quotes = []
        for e in complete_evs:
            if e.get('kind') == 'api':
                continue
            q_raw = str(e.get('quote') or '')
            q = norm_text(q_raw)
            u = str(e.get('url') or '').rstrip('/')
            if len(q) < 6:
                errors.append({'col': i, 'rule': 'quote_too_short', 'msg': f'列 {i} 的原文引句过短（去空白后<6字符）或为空'})
                continue
            if sources_idx is None:
                if strict_evidence and require_source_text:
                    errors.append({'col': i, 'rule': 'sources_not_provided', 'msg': f'列 {i}（{fname}）提供了引句，但未传 --sources 正文缓存；严格模式下必须核对引句确实出自可读正文'})
            elif u not in sources_idx:
                if strict_evidence and require_source_text:
                    errors.append({'col': i, 'rule': 'source_not_cached', 'msg': f'列 {i} 的来源 URL 不在 sources 正文缓存中，无法核对原句：{u[:80]}'})
            elif q not in sources_idx[u]:
                errors.append({'col': i, 'rule': 'quote_not_in_source', 'msg': f'列 {i} 的原文引句未在所引用 URL 的缓存正文中找到（疑似概括或编造引文，请换成正文原句）：{u[:60]}'})
            else:
                verified_quotes.append(q_raw)

        # 字段-证据语义对应核对（只对已通过原文逐字匹配的引句执行，避免引句本身造假时误算）
        if verified_quotes:
            merged_raw = ' '.join(verified_quotes)
            merged_norm = norm_text(merged_raw)
            # (a) 学历/学位字段：引句须含学历/学位/毕业线索（“母亲是小学教师”不能支持“母亲最高学历”）
            if i in (12, 13) or '学历' in fname or '学位' in fname:
                if not EDU_LEVEL_RE.search(merged_raw):
                    errors.append({'col': i, 'rule': 'semantic_evidence_mismatch',
                                   'msg': f'列 {i}（{fname}）为学历学位类字段，但原文引句不含任何学历/学位/毕业线索（职业描述不能支撑最高学历）'})
            # (b) 亲属字段：引句须出现对应亲属称谓，防止拿导师/本人/其他亲属经历张冠李戴
            for prefix, pat in KINSHIP_PATTERNS.items():
                if fname.startswith(prefix) and not re.search(pat, merged_raw, flags=re.I):
                    errors.append({'col': i, 'rule': 'kinship_evidence_mismatch',
                                   'msg': f'列 {i}（{fname}）的原文引句未出现对应亲属称谓（{prefix}相关词），疑似引用了其他人物的经历'})
                    break
            # (c) 纯年份字段：所填年份须出现在已核验原文引句里
            if i in PURE_YEAR_COLS and len(val) <= 30:
                for y in sorted(set(re.findall(r'(?:19|20)\d{2}', val))):
                    if y not in merged_norm:
                        errors.append({'col': i, 'rule': 'year_value_not_in_quote',
                                       'msg': f'列 {i}（{fname}）填写的年份 {y} 未出现在已核验的原文引句中，请核对是否引用了别的事件年份'})
            # (d) 职业字段罕见词提醒（warning，不硬拦截冷门职业名）
            if i in (14, 15) and not OCCUPATION_CUE_RE.search(merged_raw):
                warnings.append({'col': i, 'rule': 'check_occupation_semantics',
                                 'msg': f'列 {i}（{fname}）证据已匹配原文，但未命中常见职业关键词，请人工确认引句明确提及该职业'})

    groups_stat = []
    for name, s, e in group_slices():
        vis_cols = [c for c in range(s, e) if c != 56]
        filled = sum(1 for c in vis_cols if v[c].strip())
        g_evid = 0
        for c in vis_cols:
            if not v[c].strip():
                continue
            ev = evid.get(str(c))
            evs = [ev] if isinstance(ev, dict) else (ev if isinstance(ev, list) else [])
            has_api_ev = any(isinstance(x, dict) and x.get('kind') == 'api' and x.get('url') and x.get('quote') for x in evs)
            has_web_ev = any(isinstance(x, dict) and x.get('url') and x.get('quote') for x in evs)
            if (c == 50 and (v[43].strip() or v[47].strip())) or c in ANCHOR_COLS or (c in API_AUTO and has_api_ev) or (c not in API_AUTO and has_web_ev):
                g_evid += 1
        groups_stat.append({
            'group': name, 'visible_fields': len(vis_cols), 'filled': filled,
            'fill_rate': round(filled / len(vis_cols) * 100, 1) if vis_cols else 0,
            'evidenced': g_evid,
        })

    total_vis = sum(g['visible_fields'] for g in groups_stat)
    total_filled = sum(g['filled'] for g in groups_stat)
    return {
        'id': rid, 'name': v[1], 'ok': len(errors) == 0,
        'error_count': len(errors), 'warning_count': len(warnings),
        'errors': errors, 'warnings': warnings,
        'overall_visible_filled': f'{total_filled}/{total_vis}',
        'groups': groups_stat,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--profile', required=True, help='profile.json、profiles 目录（递归找 profile.json）或含 records/v 的 JSON')
    ap.add_argument('--sources', default='', help='可选：sources.json（[{url,text}] 或 {url: text}），提供后自动核对 quote 是否出自原文')
    ap.add_argument('--strict-evidence', dest='strict_evidence', action='store_true', default=True, help='（默认开启）严格证据模式：事实字段非空必须有 url+quote 且通过正文匹配')
    ap.add_argument('--no-strict-evidence', dest='strict_evidence', action='store_false', help='非正式预览模式：缺证据仅警告（正式交付不建议使用）')
    ap.add_argument('--allow-uncached-sources', action='store_true', help='允许证据 URL 不在 --sources 正文缓存中（默认拦截 source_not_cached）')
    ap.add_argument('--out', default='', help='输出 audit_report.json 路径（默认写到 profile 所在目录）')
    args = ap.parse_args()

    profiles = load_profiles(args.profile)
    assert profiles, '未在输入路径找到有效的人物 profile'
    sources_idx = load_sources_index(args.sources)
    results = [audit_one(p, sources_idx=sources_idx, strict_evidence=args.strict_evidence, require_source_text=not args.allow_uncached_sources) for p in profiles]
    results = apply_cross_record_errors(results, profiles)
    report = {
        'ok': all(r['ok'] for r in results),
        'total_people': len(results),
        'clean_people': sum(1 for r in results if r['ok']),
        'people': results,
    }
    out = Path(args.out) if args.out else (Path(args.profile) / 'audit_report.json' if Path(args.profile).is_dir() else Path(args.profile).with_name('audit_report.json'))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({
        'ok': report['ok'], 'total_people': report['total_people'], 'clean_people': report['clean_people'],
        'out': str(out),
        'brief': [{'id': r['id'], 'ok': r['ok'], 'errors': r['error_count'], 'warnings': r['warning_count'],
                   'filled': r['overall_visible_filled'],
                   'group_fill_rates': {g['group']: g['fill_rate'] for g in r['groups']}} for r in results],
    }, ensure_ascii=False))
    sys.exit(0 if report['ok'] else 1)


if __name__ == '__main__':
    main()
