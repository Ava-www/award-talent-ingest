#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""独立便携版硬指标核验入口（调用同目录 metrics_core.py，无任何外部项目依赖）。
支持 OpenAlex Key（--api-key 或环境变量 OPENALEX_API_KEY，可缺省），以及禁联网沙箱的缓存重跑模式。"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import metrics_core as mc
from field_gates import split_doi_list


def build_v(obj):
    if isinstance(obj.get('v'), list) and len(obj['v']) == 96:
        return [str(x or '') for x in obj['v']]
    v = [''] * 96
    v[1] = str(obj.get('cn', obj.get('name_zh', '')) or '')
    v[2] = str(obj.get('en', obj.get('en_name', '')) or '')
    v[3] = str(obj.get('birth_year', '') or '')
    v[4] = str(obj.get('birth_place', '') or '')
    v[5] = str(obj.get('birth_country', '') or '')
    v[17] = str(obj.get('prize', '') or '')
    v[18] = str(obj.get('year', '') or '')
    v[20] = str(obj.get('discipline', '') or '')
    v[21] = str(obj.get('org', '') or '')
    v[63] = str(obj.get('work_place', '') or '')
    v[64] = str(obj.get('work_country', '') or '')
    return v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', required=True, help='人物 JSON：含 v(96列) 或 cn/en/prize/year/discipline/work_place/work_country/org，及可选 oa_id、sources')
    ap.add_argument('--output', help='结果 JSON 输出路径')
    ap.add_argument('--sources', help='可选：来源正文 JSON 数组 [{url,label,status,text}]，用于在 ORCID 前紧邻姓名归属上下文中扫描并核对本人 ORCID（多候选歧义不自动采纳）')
    ap.add_argument('--api-key', default='', help='可选 OpenAlex API Key（不传则读环境变量 OPENALEX_API_KEY 或本地项目配置，无 Key 也可用公共接口）')
    ap.add_argument('--cache-dir', default='', help='API JSON 缓存目录（默认 <output所在目录>/api_cache 或 ./api_cache）')
    ap.add_argument('--offline', action='store_true', help='离线模式：不直连网络，只读缓存并把缺失 URL 写入 missing_urls.txt（供无联网 Python 的沙箱使用）')
    ap.add_argument('--no-network', action='store_true', help='跳过合作网络指标(77–80)计算以节省请求')
    ap.add_argument('--max-works', type=int, default=400, help='旧“近期样本”参考统计的样本数上限（默认400，仅记入 metrics_detail 参考）；正式 77/78/79 均为全生涯口径、80 为窗口前100合作者子网密度，不受该样本数限制')
    ap.add_argument('--known-dois', default='', help='可选：本人官方主页/官方自传列出的代表作 DOI（多个用英文分号或逗号分隔），用于与任职机构交叉确认 OpenAlex 本人节点')
    ap.add_argument('--name-variants', default='', help='可选：有官方来源支撑的有据姓名变体全名（分号分隔，用于中间名/昵称署名核对；不允许只写首字母）')
    ap.add_argument('--person-id', default='', help='可选：跨多次获奖稳定的人物标识（不传则优先用核名 ORCID，否则用英文全名+出生年生成）')
    args = ap.parse_args()

    out_path = Path(args.output) if args.output else None
    work_dir = out_path.parent if out_path else Path.cwd()
    work_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = Path(args.cache_dir) if args.cache_dir else (work_dir / 'api_cache')
    mc.set_cache_dir(cache_dir)
    mc.set_offline(args.offline)
    if args.api_key:
        mc.set_oa_key(args.api_key)

    obj = json.loads(Path(args.input).read_text(encoding='utf-8'))
    v = build_v(obj)
    if obj.get('en') and not v[2]:
        v[2] = str(obj['en'])

    sources = []
    if args.sources:
        sources = json.loads(Path(args.sources).read_text(encoding='utf-8'))
    elif isinstance(obj.get('sources'), list):
        sources = obj['sources']

    known_dois = []
    known_dois.extend(split_doi_list(args.known_dois or ''))
    if isinstance(obj.get('known_dois'), list):
        known_dois.extend(str(x).strip() for x in obj['known_dois'] if str(x).strip())

    name_variants = [x.strip() for x in re.split(r'[;；]', args.name_variants or '') if x.strip()]
    if isinstance(obj.get('name_variants'), list):
        name_variants.extend(str(x).strip() for x in obj['name_variants'] if str(x).strip())

    r = mc.enrich(v, sources, oa_id_hint=str(obj.get('oa_id', '') or ''), network=not args.no_network,
                  max_works=max(200, args.max_works), known_dois=known_dois,
                  name_variants=name_variants, explicit_person_id=args.person_id or str(obj.get('person_id') or ''))
    found, notes, oa_id, evidence = r['found'], r['notes'], r['oa_id'], r['evidence']
    metrics_detail = r.get('metrics_detail') or {}
    merged = list(v)
    for k, val in found.items():
        merged[int(k)] = val

    missing = mc.write_missing_urls(work_dir)
    result = dict(
        ok=True, oa_id=oa_id, person_id=r.get('person_id', ''), found=found, notes=notes, evidence=evidence, merged_v=merged,
        metrics_detail=metrics_detail,
        placeholder_free=not any('没有查到' in x or '未查到' in x for x in merged),
        offline_mode=args.offline, missing_urls_count=len(missing),
        missing_urls_file=str(work_dir / 'missing_urls.txt') if missing else '',
        cache_dir=str(cache_dir),
    )
    if missing:
        result['how_to_fill_missing'] = (
            '部分 API URL 未取回（常见原因：沙箱禁 Python 联网，或未配 OpenAlex Key 导致共享 IP 每日免费预算耗尽返回 429）。安全说明：missing_urls.txt 中的 URL 已全部自动去除 api_key，可直接安全交给网页工具或他人查看，Key 只会在 Python 联网发请求瞬间临时附加。两种解决办法任选：'
            '(A 推荐批量任务) 让用户去 openalex.org 免费注册自己的 API Key（个人每天免费额度约10000积分，远高于无Key共享IP的约1000积分），'
            '设置环境变量 OPENALEX_API_KEY 或加 --api-key 参数后重跑；'
            '(B 无需 Key 兜底) Agent 用自带的网页浏览工具逐个访问 missing_urls.txt 中的 URL（切勿自行拼接 api_key 参数），把返回的原始 JSON 存为 cache_dir 下以“该 URL 字符串（即 missing_urls.txt 每行原文）的 sha256 前32位”命名的 .json 文件'
            "（hashlib.sha256(line.encode('utf-8')).hexdigest()[:32]+'.json'，与 metrics_core.cache_file_name(url) 完全一致），然后重新运行本命令（可带 --offline），即可从缓存完成核验。"
        )
    if out_path:
        out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        brief = {k: v2 for k, v2 in result.items() if k not in ('merged_v', 'how_to_fill_missing')}
        brief['output'] = str(out_path)
        print(json.dumps(brief, ensure_ascii=False))
    else:
        brief = {k: v2 for k, v2 in result.items() if k not in ('merged_v', 'how_to_fill_missing')}
        print(json.dumps(brief, ensure_ascii=False))


if __name__ == '__main__':
    main()
