#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""重建 Skill 参考文档并打包为可下载的 zip。

用法：python3 scripts/pack_skill.py
输出：downloads/changsha-gongkao-qa.zip
      downloads/SKILL.md（供网站「在线看 SKILL.md」使用）
"""
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skill" / "changsha-gongkao-qa"
DOWN = ROOT / "downloads"
DOWN.mkdir(exist_ok=True)


def refresh_refs():
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    from build_skill_refs import build_sources, build_topics
    build_topics()
    build_sources()


def main():
    refresh_refs()

    # 网站上的 SKILL.md 快照
    shutil.copy2(SKILL / "SKILL.md", DOWN / "SKILL.md")

    zip_path = DOWN / "changsha-gongkao-qa.zip"
    if zip_path.exists():
        zip_path.unlink()
    files = sorted(p for p in SKILL.rglob("*") if p.is_file())
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in files:
            z.write(p, "changsha-gongkao-qa/" + str(p.relative_to(SKILL)))
            print("  +", p.relative_to(SKILL))
    print(f"\n已打包 {len(files)} 个文件 → {zip_path} ({zip_path.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    main()
