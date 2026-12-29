#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""下载官方人物照片并转为 RGB JPEG；支持本地图片输入、自定义输出路径、离线已下载文件，无 PIL/curl 时也能降级工作。"""
import argparse
import io
import json
import os
import shutil
import subprocess
import urllib.request
from pathlib import Path

UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36'


def detect_project(explicit=''):
    if explicit:
        return explicit
    env = os.environ.get('GDTIT_PROJECT', '').strip()
    if env:
        return env
    cwd = Path.cwd()
    for base in [cwd] + list(cwd.parents)[:4]:
        if (base / '人才采集助手' / '网站').is_dir():
            return str(base)
    home_default = Path.home() / 'Desktop' / '拔尖创新人才数据库'
    return str(home_default) if (home_default / '人才采集助手' / '网站').is_dir() else ''


def download(url):
    if shutil.which('curl'):
        r = subprocess.run(['curl', '-q', '-sSL', '-A', UA, '--max-time', '25', url], capture_output=True, timeout=35)
        if r.returncode == 0 and r.stdout:
            return r.stdout
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=25) as resp:
        return resp.read()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--id', help='人物编号（未传 --out 时写入本机 网站/portraits/{id}.jpg）')
    ap.add_argument('--url', help='图片 https/http URL')
    ap.add_argument('--file', help='本地已下载的图片路径（与 --url 二选一，适合无联网沙箱）')
    ap.add_argument('--out', help='自定义输出 jpg 路径（通用模式推荐指定，如 profile_dir/photo.jpg）')
    ap.add_argument('--project', default='', help='可选：本机项目根目录（自动探测；无项目时请务必用 --out）')
    args = ap.parse_args()

    raw = Path(args.file).read_bytes() if args.file else (download(args.url) if args.url else b'')
    assert raw, '未获取到图片字节（请提供 --file 或 --url）'

    try:
        from PIL import Image
    except Exception:
        Image = None

    w, h, pil_ok = 0, 0, False
    if Image is not None:
        im = Image.open(io.BytesIO(raw))
        im.load()
        w, h = im.size
        assert w >= 100 and h >= 100, f'图片尺寸过小或不是有效肖像：{w}x{h}'
        if im.mode not in ('RGB', 'L'):
            im = im.convert('RGBA')
            bg = Image.new('RGB', im.size, (255, 255, 255))
            bg.paste(im, mask=im.split()[-1])
            im = bg
        else:
            im = im.convert('RGB')
        pil_ok = True

    out = None
    if args.out:
        out = Path(args.out)
    else:
        proj = detect_project(args.project)
        assert proj and args.id, '未检测到本机数据库项目或缺少 --id；通用模式请显式指定 --out 路径'
        out = Path(proj) / '人才采集助手' / '网站' / 'portraits' / f'{args.id}.jpg'
    out.parent.mkdir(parents=True, exist_ok=True)

    if pil_ok:
        im.save(str(out), format='JPEG', quality=90, optimize=True)
        print(json.dumps(dict(ok=True, converted_to_jpeg=True, path=str(out), bytes=out.stat().st_size, dimensions=[w, h]), ensure_ascii=False))
    else:
        # 环境无 Pillow 时保留原图字节并如实说明，绝不伪装成已转 JPEG
        raw_out = out if out.suffix.lower() in ('.jpg', '.jpeg', '.png', '.webp') else out.with_suffix('.img')
        raw_out.write_bytes(raw)
        print(json.dumps(dict(ok=True, converted_to_jpeg=False, note='运行环境未安装 Pillow，已保存原始图片字节，未做尺寸与格式转换', path=str(raw_out), bytes=len(raw)), ensure_ascii=False))


if __name__ == '__main__':
    main()
