#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把采集到的人物档案（profile.json 数组或目录）生成完整交付包：
1) 与网站展示一致的 Excel 汇总（默认 95 列，隐藏代表作DOI列56，14组彩色合并表头）
   - Sheet1 拔尖创新人才档案
   - Sheet2 字段来源与证据（每个非空字段一行：字段名、字段值、来源URL、原文引句）
   - Sheet3 采集质检与说明（按14组填写率、质检结果、口径说明）
   （若运行环境无 openpyxl，自动降级生成 UTF-8 BOM CSV 文件，不报错中断。）
2) 每人一份按14个分组排版的 Markdown 深度档案（含来源证据链接）。
3) 整理后的 profiles/*.json 与可选 zip 打包。
"""
import argparse
import csv
import datetime
import json
import re
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import audit_fields as af

GROUP_COLORS = [
    'D9E2F3', 'FCE4D6', 'FFF2CC', 'E2EFDA', 'DDEBF7', 'F8CBAD', 'EAD1DC',
    'D0E0E3', 'FFF2CC', 'E2F0D9', 'D9E1F2', 'FCE5CD', 'D9D2E9', 'CFE2F3',
]


def safe_name(s):
    s = re.sub(r'[\\/:*?"<>|\s]+', '_', str(s or '未命名'))
    return s[:80]


def evidence_rows_for(prof, meta):
    v = prof['v']
    evid = prof.get('field_evidence') or {}
    rows = []
    for c in range(96):
        if c == 56 and not meta['include_doi']:
            continue
        val = v[c].strip()
        if not val:
            continue
        gname = next((n for n, s, e in af.group_slices() if s <= c < e), '')
        ev = evid.get(str(c))
        evs = [ev] if isinstance(ev, dict) else (ev if isinstance(ev, list) else [])
        evs = [x for x in evs if isinstance(x, dict)]
        if c == 50 and not evs:
            rows.append([prof.get('id', ''), v[1], gname, c, meta['fields'][c], val, '公式派生：获奖年份(18)-博士毕业年份(43)', '按公式从获奖年份与博士毕业年份计算', 'derived'])
        elif evs:
            for x in evs:
                rows.append([prof.get('id', ''), v[1], gname, c, meta['fields'][c], val, x.get('url', ''), x.get('quote', ''), x.get('kind', 'web')])
        elif c in af.ANCHOR_COLS and str(prof.get('url') or '').strip():
            rows.append([prof.get('id', ''), v[1], gname, c, meta['fields'][c], val, str(prof.get('url')).strip(), '基础身份/奖项锚定列，统一以官方得主名单页或个人官方页（profile.url）为来源', 'official_page'])
        else:
            rows.append([prof.get('id', ''), v[1], gname, c, meta['fields'][c], val, '（未单独绑定字段级证据，见 notes）', prof.get('notes', '')[:500] if isinstance(prof.get('notes'), str) else str(prof.get('notes', ''))[:500], 'notes'])
    return rows


def build_markdown(prof, audit_res, fields, include_doi=False, candidate_draft=False):
    v = prof['v']
    evid = prof.get('field_evidence') or {}
    notes = prof.get('notes', '')
    if candidate_draft:
        qstatus = '候选诊断稿（存在未过审字段，仅供核对候选，不可作为正式档案使用）'
    else:
        qstatus = '正式档案通过严格审计（0 错误，事实字段均经原文核验）' if audit_res['ok'] else f"存在 {audit_res['error_count']} 个错误"
    lines = [
        f"# {v[1]}（{v[2] or v[1]}）拔尖创新人才档案",
        '',
        f"- **人物编号**：{v[0]}",
        f"- **奖项与年份**：{v[17]}（{v[18]}年，{v[20]}）",
        f"- **个人资料来源**：{prof.get('url') or '见证据明细'}",
        f"- **质检状态**：{qstatus}，警告 {audit_res['warning_count']} 条",
        f"- **可见字段填写量**：{audit_res['overall_visible_filled']}",
        '',
        '## 各分组填写完整度',
        '',
        '| 分组 | 已填/可见字段数 | 填写率 |',
        '|---|---:|---:|',
    ]
    for g in audit_res['groups']:
        lines.append(f"| {g['group']} | {g['filled']}/{g['visible_fields']} | {g['fill_rate']}% |")

    for g in audit_res['groups']:
        gname = g['group']
        gs = next(s for n, s, e in af.group_slices() if n == gname)
        ge = next(e for n, s, e in af.group_slices() if n == gname)
        lines += ['', f'## {gname}', '', '| 字段 | 内容 |', '|---|---|']
        for c in range(gs, ge):
            if c == 56 and not include_doi:
                continue
            val = v[c].replace('|', '\\|').replace('\r\n', '\n').replace('\n', '<br>')
            lines.append(f'| {fields[c]} | {val} |')

    lines += ['', '## 字段来源与原文引句', '']
    ev_lines = []
    for c in range(96):
        if not v[c].strip() or (c == 56 and not include_doi):
            continue
        ev = evid.get(str(c))
        evs = [ev] if isinstance(ev, dict) else (ev if isinstance(ev, list) else [])
        for x in evs:
            if isinstance(x, dict) and (x.get('url') or x.get('quote')):
                u = x.get('url', '')
                link = f'[{u}]({u})' if u.startswith('http') else u
                q = str(x.get('quote', '')).replace('\n', ' ')
                ev_lines.append(f'- **{fields[c]}**：{q} —— {link}')
    lines.extend(ev_lines or ['- 暂无逐字段证据条目（请运行审计检查来源绑定）'])
    if notes:
        lines += ['', '## 采集与核查说明（notes）', '', str(notes)]
    return '\n'.join(lines) + '\n'


def write_excel(path_xlsx, profiles, audits, fields_meta, audit_summary, include_doi, candidate_draft=False):
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
        from openpyxl.utils import get_column_letter
    except Exception:
        return False

    fields = fields_meta['fields']
    wb = Workbook()
    ws = wb.active
    ws.title = '拔尖创新人才档案'

    keep = [i for i in range(96) if i != 56 or include_doi]
    thin = Side(style='thin', color='D9D9D9')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    font_hdr = Font(name='Arial', size=10, bold=True)
    font_body = Font(name='Arial', size=10)
    align_hdr = Alignment(horizontal='center', vertical='center', wrap_text=True)
    align_body = Alignment(vertical='top', wrap_text=True)

    # 合并分组表头
    for gi, (gname, s, e) in enumerate(af.group_slices()):
        cols = [i for i in keep if s <= i < e]
        if not cols:
            continue
        c1, c2 = keep.index(cols[0]) + 1, keep.index(cols[-1]) + 1
        ws.merge_cells(start_row=1, start_column=c1, end_row=1, end_column=c2)
        cell = ws.cell(row=1, column=c1, value=gname)
        fill = PatternFill('solid', fgColor=GROUP_COLORS[gi % len(GROUP_COLORS)])
        for cc in range(c1, c2 + 1):
            ws.cell(row=1, column=cc).fill = fill
            ws.cell(row=1, column=cc).border = border
        cell.font = font_hdr
        cell.alignment = align_hdr

        for off, col in enumerate(cols):
            hc = ws.cell(row=2, column=c1 + off, value=fields[col])
            hc.font = font_hdr
            hc.fill = fill
            hc.alignment = align_hdr
            hc.border = border

    for r_off, prof in enumerate(profiles):
        for c_off, col in enumerate(keep):
            cell = ws.cell(row=3 + r_off, column=c_off + 1, value=prof['v'][col])
            cell.font = font_body
            cell.alignment = align_body
            cell.border = border

    ws.row_dimensions[1].height = 26
    ws.row_dimensions[2].height = 40
    ws.freeze_panes = 'D3'
    ws.auto_filter.ref = f'A2:{get_column_letter(len(keep))}{max(2, 2 + len(profiles))}'
    for idx, col in enumerate(keep):
        letter = get_column_letter(idx + 1)
        if col in (0, 1, 2, 20, 21):
            w = 26
        elif col in (3, 6, 18, 30, 31, 36, 37, 42, 43, 50, 72, 73):
            w = 12
        else:
            w = 34
        ws.column_dimensions[letter].width = w

    # Sheet 2：字段来源与证据
    ws2 = wb.create_sheet('字段来源与证据')
    h2 = ['人物编号', '中文姓名', '所属分组', '列索引(0基)', '字段名称', '字段值', '来源URL', '原文引句（quote）', '证据类型']
    meta = {'fields': fields, 'include_doi': include_doi}
    all_ev_rows = []
    for p in profiles:
        all_ev_rows.extend(evidence_rows_for(p, meta))
    for r_idx, row in enumerate([h2] + all_ev_rows, 1):
        for c_idx, val in enumerate(row, 1):
            cell = ws2.cell(row=r_idx, column=c_idx, value=val)
            cell.font = font_hdr if r_idx == 1 else font_body
            cell.alignment = align_hdr if r_idx == 1 else align_body
            if r_idx == 1:
                cell.fill = PatternFill('solid', fgColor='D9E2F3')
    ws2.freeze_panes = 'A2'
    for i, w in enumerate([26, 16, 20, 12, 26, 50, 48, 60, 12], 1):
        ws2.column_dimensions[get_column_letter(i)].width = w

    # Sheet 3：采集质检与说明
    ws3 = wb.create_sheet('采集质检与说明')
    today = datetime.date.today().isoformat()
    notes_rows = [
        ['说明项', '内容'],
        ['档案性质', '候选诊断稿（含未过审字段，仅供核对，不可直接作为正式档案/入库表）' if candidate_draft else '正式档案（默认严格证据门禁已通过：事实字段含来源URL+原文引句并经正文缓存核对）'],
        ['生成日期', today],
        ['列口径', f'默认展示 {len(keep)} 列（隐藏代表作DOI列索引56；内部JSON仍保留完整96列）'],
        ['经纬度格式', '统一为「北纬/南纬 XX.XXXX°，东经/西经 YY.YYYY°」四位小数方向格式'],
        ['留空原则', '查不到可靠公开来源或未经核实的字段一律留空，绝不填写「没有查到/暂无」或猜测编造'],
        ['ORCID与代表作', 'ORCID 经官方 personal-details 核对姓名；代表作逐篇调 OpenAlex 单篇 DOI 核验本人署名'],
        ['证据核对', '字段证据表中的原文引句由 audit_fields.py 与缓存网页正文做原文包含核对'],
        [],
        ['人物编号', '中文姓名', '质检结果', '错误数', '警告数', '已填可见字段', '各分组填写率', '核查备注'],
    ]
    for a, p in zip(audits, profiles):
        rates = '；'.join(f"{g['group']} {g['fill_rate']}%" for g in a['groups'])
        notes_val = p.get('notes', '')
        if not isinstance(notes_val, str):
            notes_val = json.dumps(notes_val, ensure_ascii=False)
        notes_rows.append([
            a['id'], a['name'], '通过' if a['ok'] else '有错误', a['error_count'], a['warning_count'],
            a['overall_visible_filled'], rates, notes_val[:2000],
        ])
    for r_idx, row in enumerate(notes_rows, 1):
        for c_idx, val in enumerate(row, 1):
            cell = ws3.cell(row=r_idx, column=c_idx, value=val)
            cell.font = font_hdr if r_idx in (1, 10) else font_body
            cell.alignment = align_body
    for i, w in enumerate([26, 16, 12, 10, 10, 16, 80, 60], 1):
        ws3.column_dimensions[get_column_letter(i)].width = w

    wb.save(str(path_xlsx))
    return True


def write_csv_fallback(out_dir, profiles, audits, fields_meta, include_doi, candidate_draft=False):
    fields = fields_meta['fields']
    keep = [i for i in range(96) if i != 56 or include_doi]
    prefix = '拔尖创新人才档案_候选诊断稿_未过审' if candidate_draft else '拔尖创新人才档案_主表'
    p1 = out_dir / f'{prefix}.csv'
    with open(p1, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow([fields[i] for i in keep])
        for p in profiles:
            w.writerow([p['v'][i] for i in keep])
    p2 = out_dir / '字段来源与证据.csv'
    with open(p2, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['人物编号', '中文姓名', '所属分组', '列索引', '字段名称', '字段值', '来源URL', '原文引句', '证据类型'])
        for p in profiles:
            for r in evidence_rows_for(p, {'fields': fields, 'include_doi': include_doi}):
                w.writerow(r)
    return str(p1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--profiles', required=True, help='profile JSON 路径或包含 profile.json 的目录（支持数组、{records:[]} 或单人 dict）')
    ap.add_argument('--out-dir', required=True, help='输出目录')
    ap.add_argument('--include-doi-col', action='store_true', help='在 Excel/Markdown 中也展示第56列代表作DOI（默认隐藏）')
    ap.add_argument('--sources', default='', help='正式导出强烈建议且默认必需：sources.json 正文缓存（非API事实字段必须核对引句出自缓存正文）')
    ap.add_argument('--no-strict-evidence', dest='strict_evidence', action='store_false', default=True,
                    help='非正式预览模式：缺证据仅警告；如需据此导出请务必加 --allow-errors（正式导出默认严格拦截）')
    ap.add_argument('--allow-uncached-sources', action='store_true', help='允许证据 URL 不在 --sources 正文缓存中（默认拦截）')
    ap.add_argument('--allow-errors', action='store_true', help='显式导出候选诊断稿（文件名明确标“候选诊断稿_未过审”，未过审字段另存 candidates_pending.json）')
    ap.add_argument('--zip', dest='zip_path', default='', help='可选：额外把整个交付目录打包为指定 zip 路径')
    args = ap.parse_args()

    profiles = af.load_profiles(args.profiles)
    assert profiles, '未找到可生成档案的人物数据'
    fields_meta = json.loads((HERE.parent / 'references' / 'fields.json').read_text(encoding='utf-8'))
    fields = fields_meta['fields']

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sources_idx = af.load_sources_index(args.sources)
    audits = [af.audit_one(p, sources_idx=sources_idx,
                           strict_evidence=args.strict_evidence,
                           require_source_text=not args.allow_uncached_sources) for p in profiles]
    audits = af.apply_cross_record_errors(audits, profiles)
    audit_report = {'ok': all(a['ok'] for a in audits), 'total_people': len(profiles), 'people': audits}
    (out_dir / 'audit_report.json').write_text(json.dumps(audit_report, ensure_ascii=False, indent=2), encoding='utf-8')

    # 凡有字段未过证据门禁，就生成“候选保留清单”（缺证据但已填值的字段供人工核对或补证，绝不混称正式已证实数据）
    pending_candidates = []
    for p, a in zip(profiles, audits):
        bad_items = [e for e in a['errors'] if e.get('rule') in af.CANDIDATE_FIELD_RULES]
        if bad_items:
            v = p['v']
            pending_candidates.append({
                'id': a['id'], 'name': a['name'],
                'pending_fields': [{'col': e['col'], 'field': fields[e['col']] if isinstance(e.get('col'), int) and 0 <= e['col'] < 96 else '',
                                    'current_value': v[e['col']] if isinstance(e.get('col'), int) and 0 <= e['col'] < 96 else '',
                                    'rule': e['rule'], 'reason': e['msg']} for e in bad_items],
                'action_hint': '以上字段保留为待核候选：请补齐对应 URL 的原文引句与正文缓存，或将无充分依据的字段值清空后再跑正式导出。',
            })
    if pending_candidates:
        (out_dir / 'candidates_pending.json').write_text(json.dumps(pending_candidates, ensure_ascii=False, indent=2), encoding='utf-8')
    elif (out_dir / 'candidates_pending.json').exists():
        (out_dir / 'candidates_pending.json').unlink()

    if not audit_report['ok'] and not args.allow_errors:
        bad = [(a['id'], a['error_count']) for a in audits if not a['ok']]
        print(json.dumps({'ok': False, 'delivered': False, 'audit_report': str(out_dir / 'audit_report.json'),
                          'candidates_pending': str(out_dir / 'candidates_pending.json') if pending_candidates else '',
                          'people_with_errors': bad,
                          'hint': '档案未通过默认严格审计门禁（存在 error）。请按 audit_report.json 补证或清空无依据字段后重跑；未过审候选已列在 candidates_pending.json。如确需导出供人工核对的草稿，可加 --allow-errors（文件名会明确标注“候选诊断稿_未过审”）。'}, ensure_ascii=False))
        sys.exit(2)

    candidate_draft = (not audit_report['ok']) or args.allow_errors or not args.strict_evidence
    # 文件名防覆盖：同批内相同 safe_name 绝不互相覆盖；重复 id 仍会触发 duplicate_id 审计记录
    (out_dir / 'markdown').mkdir(exist_ok=True)
    (out_dir / 'json').mkdir(exist_ok=True)
    used_names = {}
    renamed_files = []
    for p, a in zip(profiles, audits):
        base_fn = safe_name(p['v'][0] or f'{p["v"][18]}-{p["v"][1]}')
        fn = base_fn
        seq = 1
        while fn.lower() in used_names:
            seq += 1
            fn = f'{base_fn}_{seq}'
        if fn != base_fn:
            renamed_files.append({'id': p.get('id'), 'base_name': base_fn, 'saved_as': fn})
        used_names[fn.lower()] = True
        (out_dir / 'json' / f'{fn}.json').write_text(json.dumps(p, ensure_ascii=False, indent=2), encoding='utf-8')
        (out_dir / 'markdown' / f'{fn}.md').write_text(build_markdown(p, a, fields, args.include_doi_col, candidate_draft=candidate_draft), encoding='utf-8')

    xlsx_name = '拔尖创新人才档案_候选诊断稿_未过审.xlsx' if candidate_draft else '拔尖创新人才档案_汇总.xlsx'
    xlsx_path = out_dir / xlsx_name
    has_xlsx = write_excel(xlsx_path, profiles, audits, fields_meta, {}, args.include_doi_col, candidate_draft=candidate_draft)
    main_file = str(xlsx_path) if has_xlsx else write_csv_fallback(out_dir, profiles, audits, fields_meta, args.include_doi_col, candidate_draft=candidate_draft)

    zip_path = ''
    if args.zip_path:
        zip_path = str(Path(args.zip_path).resolve())
        Path(zip_path).parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
            for f in sorted(out_dir.rglob('*')):
                if f.is_file() and '__pycache__' not in f.parts:
                    zf.write(f, f.relative_to(out_dir.parent))

    print(json.dumps({
        'ok': True, 'people': len(profiles), 'excel_format': 'xlsx' if has_xlsx else 'csv(openpyxl未安装)',
        'is_candidate_draft': candidate_draft, 'renamed_files_for_collision_avoidance': renamed_files,
        'candidates_pending_file': str(out_dir / 'candidates_pending.json') if pending_candidates else '',
        'main_file': main_file, 'out_dir': str(out_dir), 'zip_path': zip_path,
        'all_audit_clean': audit_report['ok'],
    }, ensure_ascii=False))


if __name__ == '__main__':
    main()
