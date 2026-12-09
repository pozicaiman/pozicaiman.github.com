#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""构建 source/manuals 下的所有 Sphinx 专题手册。

目录约定：
    source/manuals/<topic>/_src/    Sphinx 工程源（conf.py、*.rst）
    source/manuals/<topic>/         构建产物（与 Hexo 站点一起发布）

用法：
    python tools/build_manuals.py            # 构建全部专题
    python tools/build_manuals.py k8s-ops    # 只构建指定专题
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANUALS_DIR = ROOT / 'source' / 'manuals'


def discover_topics(only=None):
    topics = sorted(p.parent.parent for p in MANUALS_DIR.glob('*/_src/conf.py'))
    if only:
        topics = [t for t in topics if t.name == only]
    return topics


def clean_output(topic_dir: Path):
    """清理上一次构建产物，保留 _src。"""
    for item in topic_dir.iterdir():
        if item.name == '_src':
            continue
        if item.is_dir():
            shutil.rmtree(item)
        else:
            item.unlink()


def build(topic_dir: Path) -> bool:
    src = topic_dir / '_src'
    print(f'[build] {topic_dir.name}  {src} -> {topic_dir}')
    # doctrees 放到系统临时目录，避免污染仓库
    with tempfile.TemporaryDirectory(prefix='sphinx-doctrees-') as doctrees:
        cmd = [
            sys.executable, '-m', 'sphinx',
            '-b', 'html',
            '-d', doctrees,
            '-q',
            str(src), str(topic_dir),
        ]
        result = subprocess.run(cmd)
    return result.returncode == 0


def main():
    only = sys.argv[1] if len(sys.argv) > 1 else None
    topics = discover_topics(only)

    if not topics:
        print(f'未找到 Sphinx 工程：{MANUALS_DIR}/<topic>/_src/conf.py')
        return 1

    failed = []
    for topic in topics:
        clean_output(topic)
        if not build(topic):
            failed.append(topic.name)

    if failed:
        print(f'\n构建失败：{", ".join(failed)}')
        return 1

    print(f'\n构建完成，共 {len(topics)} 个专题。接下来执行 npx hexo generate 发布站点。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
