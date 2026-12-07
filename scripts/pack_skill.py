#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""重建 Skill 参考文档并打包为可下载的 zip。

用法：
  python3 scripts/pack_skill.py            # 只重建参考文档与 zip，不升版本
  python3 scripts/pack_skill.py --bump    # 每周一 09:00 由 update_data.py weekly 调用：
                                          # 升 patch 版本、刷新数据快照、写更新记录、
                                          # 给全部参考文档打周更标记，然后重新打包

输出：downloads/changsha-gongkao-qa.zip
      downloads/SKILL.md（供网站「在线看 SKILL.md」使用）

为什么要 --bump：
  过去 weekly 只重建 hot-topics.md / sources.md 两份文档，SKILL.md 是整份复制、
  content.json 的 skill.version / updatedAt 从没人改，于是「每周一 09:00 更新」
  在页面上完全看不出来（版本号永远 1.0.0、日期永远 2026-11-28），甚至 SKILL.md
  里还写着旧快照，和已经刷新的 references 自相矛盾。--bump 把版本、日期、
  更新记录、快照标记、zip 全部一起滚动，并按 ISO 周幂等，重复跑不会连升版本。
"""
import argparse
import json
import re
import shutil
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skill" / "changsha-gongkao-qa"
REF = SKILL / "references"
DOWN = ROOT / "downloads"
CONTENT = ROOT / "data" / "content.json"
STATS = ROOT / "data" / "stats.json"

SNAPSHOT_MARK = re.compile(r"^> 周更快照 .*$", re.M)


def now_cs():
    """北京时间（Asia/Shanghai），与站点其它脚本口径一致。"""
    return datetime.now(timezone(timedelta(hours=8)))


def refresh_refs():
    """从 content.json 重建由数据驱动的两份参考文档。"""
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    from build_skill_refs import build_sources, build_topics
    build_topics()
    build_sources()


def stamp_references(snapshot, version):
    """给全部参考文档统一打本次周更标记，手写文档也能看出已核对过。"""
    line = "> 周更快照 %s · v%s（每周一 09:00 自动核对，数据以官方公告为准）" % (snapshot, version)
    n = 0
    for p in sorted(REF.glob("*.md")):
        text = p.read_text(encoding="utf-8")
        if SNAPSHOT_MARK.search(text):
            out = SNAPSHOT_MARK.sub(line, text, count=1)
        else:
            lines = text.splitlines()
            idx = next((i for i, l in enumerate(lines) if l.startswith("# ")), -1)
            lines.insert(idx + 1, "")
            lines.insert(idx + 2, line)
            out = "\n".join(lines)
        p.write_text(out.rstrip() + "\n", encoding="utf-8")
        n += 1
    print("  已给 %d 份参考文档打周更标记：%s" % (n, line))


def update_skill_md(sk, snapshot):
    """同步 SKILL.md 的 frontmatter、正文快照与更新记录章节。"""
    p = SKILL / "SKILL.md"
    text = p.read_text(encoding="utf-8")
    version, today = sk["version"], sk["updatedAt"]

    text = re.sub(r"(?m)^version:\s*\S+\s*$", "version: " + version, text, count=1)
    text = re.sub(r"(?m)^updated:\s*\S+\s*$", "updated: " + today, text, count=1)
    text = re.sub(r"本 Skill 数据快照为 `[\d-]+`",
                  "本 Skill 数据快照为 `%s`" % snapshot, text)
    # 兼容文档里可能以其它写法出现的旧快照日期
    text = re.sub(r"数据快照\s*`?2026-11-28`?", "数据快照 `%s`" % snapshot, text)

    rows = [
        "## 更新记录",
        "",
        "| 日期 | 版本 | 变更 |",
        "| --- | --- | --- |",
    ]
    for c in reversed(sk["changelog"]):
        rows.append("| %s | v%s | %s |" % (
            c["date"], c["version"], str(c["note"]).replace("|", "／")))
    rows += [
        "",
        "> 每周一 09:00（Asia/Shanghai）自动周更：重算热议考点与岗位表统计、刷新信源快照、",
        "> 升 patch 版本号并重新打包；重大公告（省考公告、大纲修订）发布后 24 小时内追加。",
        "",
    ]
    log_md = "\n".join(rows)
    text = text.split("\n## 更新记录")[0].rstrip() + "\n\n" + log_md
    p.write_text(text, encoding="utf-8")
    print("  SKILL.md → v%s / updated %s / 快照 %s" % (version, today, snapshot))


def update_skill_readme(sk):
    """同步 Skill 自带 README 里的版本号与快照说明。"""
    p = SKILL / "README.md"
    if not p.exists():
        return
    text = p.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^>\s*当前版本.*$",
                  "> 当前版本 v%s · 更新于 %s（每周一 09:00 自动周更）"
                  % (sk["version"], sk["updatedAt"]), text, count=1)
    if "当前版本" not in text:
        lines = text.splitlines()
        idx = next((i for i, l in enumerate(lines) if l.startswith("# ")), -1)
        lines.insert(idx + 1, "")
        lines.insert(idx + 2, "> 当前版本 v%s · 更新于 %s（每周一 09:00 自动周更）"
                     % (sk["version"], sk["updatedAt"]))
        text = "\n".join(lines)
    p.write_text(text.rstrip() + "\n", encoding="utf-8")


def bump_skill():
    """周更主流程：升版本、刷新快照、写更新记录。同一 ISO 周内重复执行幂等。"""
    C = json.loads(CONTENT.read_text(encoding="utf-8"))
    sk, meta = C["skill"], C["meta"]
    now = now_cs()
    today = now.strftime("%Y-%m-%d")
    week = now.strftime("%G-W%V")
    snapshot = meta.get("snapshotDate") or today

    if meta.get("skillLastWeek") == week:
        print("  [skip] 本周 %s 已完成周更（v%s），不重复升版本" % (week, sk["version"]))
        return False

    old = str(sk.get("version") or "1.0.0")
    parts = old.split(".")
    try:
        parts[-1] = str(int(parts[-1]) + 1)
    except ValueError:
        parts = ["1", "0", "1"]
    new_ver = ".".join(parts)

    shown_notices = len([n for n in (C.get("notices") or []) if not n.get("duplicateOf")])
    note = ("每周一 09:00 自动周更：重算热议考点窗口与热度、重跑岗位表统计，"
            "信源快照刷新至 %s（%d 个信源 / %d 条热议考点 / %d 条公告）；"
            "SKILL.md、全部参考文档与 zip 包同步重新打包。"
            % (snapshot, len(C.get("sources") or []),
               len(C.get("hotTopics") or []), shown_notices))

    sk["version"] = new_ver
    sk["updatedAt"] = today
    sk["changelog"] = ((sk.get("changelog") or []) +
                       [{"date": today, "version": new_ver, "note": note}])[-12:]

    meta["skillVersion"] = new_ver
    meta["skillUpdatedAt"] = today
    meta["skillSnapshotDate"] = snapshot
    meta["lastWeeklyRun"] = now.strftime("%Y-%m-%d %H:%M") + "（Asia/Shanghai）"
    meta["skillLastWeek"] = week

    CONTENT.write_text(json.dumps(C, ensure_ascii=False, indent=2), encoding="utf-8")
    print("  版本号 %s → %s，更新日 %s，快照 %s" % (old, new_ver, today, snapshot))

    # stats.json 的快照日过去写死在 export_positions.py，这里兜底同步一次
    if STATS.exists():
        try:
            s = json.loads(STATS.read_text(encoding="utf-8"))
            s["snapshotDate"] = snapshot
            STATS.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:
            print("  ! stats.json 快照同步失败（不影响打包）：%s" % e)

    # 顺序要紧：先重建数据驱动的两份文档，再给全部文档打标记
    refresh_refs()
    stamp_references(snapshot, new_ver)
    update_skill_md(sk, snapshot)
    update_skill_readme(sk)
    return True


def pack():
    DOWN.mkdir(exist_ok=True)
    shutil.copy2(SKILL / "SKILL.md", DOWN / "SKILL.md")
    zip_path = DOWN / "changsha-gongkao-qa.zip"
    if zip_path.exists():
        zip_path.unlink()
    files = sorted(p for p in SKILL.rglob("*") if p.is_file())
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in files:
            z.write(p, "changsha-gongkao-qa/" + str(p.relative_to(SKILL)))
            print("  +", p.relative_to(SKILL))
    print("\n已打包 %d 个文件 → %s (%.1f KB)" % (
        len(files), zip_path, zip_path.stat().st_size / 1024))


def main():
    ap = argparse.ArgumentParser(description="重建并打包答疑 Skill")
    ap.add_argument("--bump", action="store_true",
                    help="周更模式：升版本、刷新快照、写更新记录（按 ISO 周幂等）")
    args = ap.parse_args()
    if args.bump:
        bump_skill()
    else:
        refresh_refs()
    pack()


if __name__ == "__main__":
    main()
