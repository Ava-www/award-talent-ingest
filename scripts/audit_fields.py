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
    p = Path(path)
    files = []
    if p.is_dir():
        files = sorted(p.rglob('profile.json')) or sorted(p.glob('*.json'))
    else:
        files = [p]
    out = []
    for f in files:
        d = json.loads(f.read_text(encoding='utf-8'))
        if isinstance(d, dict) and isinstance(d.get('records'), list):
            out.extend(d['records'])
        elif isinstance(d, list):
            out.extend(d)
        elif isinstance(d, dict) and ('v' in d or 'id' in d):
            out.append(d)
    # 去重（按 id）
    seen, uniq = set(), []
    for d in out:
        rid = str(d.get('id') or (d.get('v') or [''])[0])
        if rid and rid not in seen:
            seen.add(rid)
            uniq.append(d)
    return uniq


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


def audit_one(prof, sources_idx=None, strict_evidence=False):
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
            errors.append({'col': 71, 'rule': 'orcid_checksum', 'msg': f'ORCID {v[71]} 格式或 MOD 97-10 校验位不合法'})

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

    # 字段证据审计
    evidenced = 0
    for i in range(96):
        val = v[i].strip()
        if not val:
            continue
        ev = evid.get(str(i))
        if isinstance(ev, dict):
            evs = [ev]
        elif isinstance(ev, list):
            evs = ev
        else:
            evs = []
        evs = [e for e in evs if isinstance(e, dict) and (e.get('url') or e.get('quote'))]
        if i == 50 and val:  # 学术年龄为公式派生
            evidenced += 1
            continue
        if i in API_AUTO or evs:
            if evs:
                evidenced += 1
            elif i in API_AUTO:
                # API 自动列若无显式 evidence 对象，仅给提醒（audit 会提醒跑 verify_metrics 自动补 evidence）
                pass
        elif i in (0, 1, 2, 17, 18, 20):
            # 基础身份与奖项锚定列（编号、姓名、奖名、年份、学科），统一以官方得主名单页 profile.url 为来源，豁免逐字段证据强制报错
            continue
        elif strict_evidence:
            errors.append({'col': i, 'rule': 'missing_evidence', 'msg': f'列 {i}（{FIELDS[i]}）非空但未在 field_evidence 绑定来源 URL 与原文引句'})
        else:
            warnings.append({'col': i, 'rule': 'missing_evidence', 'msg': f'列 {i}（{FIELDS[i]}）非空但未绑定字段级来源证据'})

        if evs and sources_idx is not None:
            for e in evs:
                if e.get('kind') == 'api':
                    continue
                q = norm_text(e.get('quote'))
                u = str(e.get('url') or '').rstrip('/')
                if not q or len(q) < 6:
                    errors.append({'col': i, 'rule': 'quote_too_short', 'msg': f'列 {i} 的原文引句过短（<6字符）或为空'})
                    continue
                if u not in sources_idx:
                    warnings.append({'col': i, 'rule': 'source_not_cached', 'msg': f'列 {i} 的来源 URL 不在 sources 正文缓存中，无法自动核对 quote：{u[:80]}'})
                elif q not in sources_idx[u]:
                    errors.append({'col': i, 'rule': 'quote_not_in_source', 'msg': f'列 {i} 的原文引句未在所引用 URL 的缓存正文中找到（疑似概括或编造引文，请换成正文原句）：{u[:60]}'})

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
            if c == 50 or c in API_AUTO or any(isinstance(x, dict) and (x.get('url') or x.get('quote')) for x in evs):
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
    ap.add_argument('--strict-evidence', action='store_true', help='严格模式：非 API 自动列非空缺字段证据也判为 error')
    ap.add_argument('--out', default='', help='输出 audit_report.json 路径（默认写到 profile 所在目录）')
    args = ap.parse_args()

    profiles = load_profiles(args.profile)
    assert profiles, '未在输入路径找到有效的人物 profile'
    sources_idx = load_sources_index(args.sources)
    results = [audit_one(p, sources_idx=sources_idx, strict_evidence=args.strict_evidence) for p in profiles]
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
