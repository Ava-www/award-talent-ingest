#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跨平台安装本 Skill（award-talent-ingest）到支持 Agent Skills 标准的工具技能目录。
支持目标：
  codex / agents  -> ~/.agents/skills/award-talent-ingest （OpenAI Codex 官方当前个人技能目录）
  codex-legacy    -> ~/.codex/skills/award-talent-ingest （旧版兼容目录）
  claude          -> ~/.claude/skills/award-talent-ingest
  repo            -> 当前工作目录下 .agents/skills/award-talent-ingest
  doubao          -> 自动查找豆包 Agent workspace 的 .user_skills/award-talent-ingest
  custom          -> 需配合 --dest 指定目标技能根目录或直接指定目标文件夹
特点：只复制标准 Skill 文件（排除 __pycache__/.pyc/.DS_Store/zip）；已存在旧版时先备份再覆盖；--dry-run 仅预览不写入。
"""
import argparse
import datetime
import json
import shutil
from pathlib import Path

SKILL_NAME = 'award-talent-ingest'
SRC_DIR = Path(__file__).resolve().parent.parent


def doubao_user_skills_candidates():
    home = Path.home()
    cands = [
        home / 'Library/Application Support/Doubao/Default/.doubao/agent_mode/workspace/.user_skills',
        home / '.doubao/agent_mode/workspace/.user_skills',
        home / 'AppData/Roaming/Doubao/Default/.doubao/agent_mode/workspace/.user_skills',
    ]
    return [p for p in cands if p.parent.exists() or p.exists()]


def resolve_dest_root(target, dest=''):
    if dest:
        p = Path(dest).expanduser().resolve()
        # 如果用户直接传了 .../award-talent-ingest 目录，取其父目录作为技能根
        if p.name == SKILL_NAME or (p / 'SKILL.md').exists():
            return p.parent
        return p
    home = Path.home()
    if target in ('codex', 'agents'):
        return home / '.agents' / 'skills'
    if target == 'codex-legacy':
        return home / '.codex' / 'skills'
    if target == 'claude':
        return home / '.claude' / 'skills'
    if target == 'repo':
        return Path.cwd() / '.agents' / 'skills'
    if target == 'doubao':
        cands = doubao_user_skills_candidates()
        if cands:
            return cands[0]
        raise SystemExit('未自动定位到豆包 workspace/.user_skills，请用 --dest 指定其完整路径')
    raise SystemExit(f'未知 target: {target}')


def ignore_func(directory, names):
    return {n for n in names if n in ('__pycache__', '.DS_Store') or n.endswith('.pyc') or n.endswith('.zip')}


def install_to(target, dest='', dry_run=False):
    dest_root = resolve_dest_root(target, dest)
    dst = dest_root / SKILL_NAME
    backup = None
    if dst.exists() and not dry_run:
        ts = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
        backup = dst.parent / f'{SKILL_NAME}.bak_{ts}'
        shutil.copytree(dst, backup, ignore=ignore_func)
    if not dry_run:
        # 先复制到临时目录再原子替换目录，避免复制中途失败留下半残目录
        tmp = dst.parent / f'.{SKILL_NAME}.installing'
        if tmp.exists():
            shutil.rmtree(tmp)
        shutil.copytree(SRC_DIR, tmp, ignore=ignore_func)
        if dst.exists():
            shutil.rmtree(dst)
        tmp.rename(dst)
    return dict(ok=True, target=target, src=str(SRC_DIR), installed_to=str(dst),
                backup=str(backup) if backup else '', dry_run=dry_run)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--target', default='codex', choices=['codex', 'agents', 'codex-legacy', 'claude', 'repo', 'doubao', 'custom'])
    ap.add_argument('--dest', default='', help='自定义目标技能根目录（或最终 skill 目录）')
    ap.add_argument('--all-local', action='store_true', help='同时安装到 Codex(~/.agents/skills)、Claude(~/.claude/skills)（仅创建对应上级目录存在的目标）')
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    results = []
    if args.all_local:
        for t, check_dir in [('codex', Path.home() / '.agents'), ('claude', Path.home() / '.claude')]:
            if check_dir.exists() or args.dry_run:
                results.append(install_to(t, dry_run=args.dry_run))
        if not results:
            results.append(install_to('codex', dry_run=args.dry_run))
    else:
        results.append(install_to(args.target, args.dest, args.dry_run))
    print(json.dumps({'ok': True, 'results': results}, ensure_ascii=False))


if __name__ == '__main__':
    main()
