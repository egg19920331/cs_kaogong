#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 data/content.json 生成 Skill 的两个参考文档，保证 Skill 与网站数据同源。

输出：
  skill/changsha-gongkao-qa/references/hot-topics.md
  skill/changsha-gongkao-qa/references/sources.md
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
C = json.loads((ROOT / "data" / "content.json").read_text(encoding="utf-8"))
REF = ROOT / "skill" / "changsha-gongkao-qa" / "references"
REF.mkdir(parents=True, exist_ok=True)


def build_topics():
    lines = [
        "# 近一年热议 / 高频考点",
        "",
        f"> 数据快照 {C['meta']['snapshotDate']}｜窗口 {C['meta']['hotWindow']}｜与网站「热议考点」板块同源。",
        "> 热度为本站依据**信源数量 × 时效性 × 真题命中**的估算值，不代表官方概率或难度。",
        "> 机构预测与社媒讨论只作线索，回答用户时不得表述为「必考」「官方说法」。",
        "",
        "## 按热度排序",
        "",
    ]
    for i, t in enumerate(sorted(C["hotTopics"], key=lambda x: -x["heat"]), 1):
        lines += [
            f"### {i}. {t['title']} · 热度 {t['heat']}",
            "",
            f"- **模块**：{t['category']}｜**适用**：{t['examType']}｜**收录日期**：{t['publishedAt']}｜**信源数**：{t['sourceCount']}",
            f"- **为什么可能考**：{t['why']}",
            "- **关键考点**：" + "；".join(t["points"]),
            f"- **备考动作**：{t['action']}",
            "- **关联年份**：" + "、".join(t["relatedYears"]),
            "- **信源**：",
        ]
        for s in t["sources"]:
            lines.append(f"  - [{s['type']}] {s['name']} — {s['url']}")
        lines.append("")
    lines += [
        "## 使用规范",
        "",
        "1. 用户问「考了什么」→ 优先引用 `real-questions-2024-2026.md` 的真题事实。",
        "2. 用户问「可能考什么 / 怎么准备」→ 引用本文件，并显式说明是趋势研判。",
        "3. 每条结论附至少一个信源链接；官方大纲 PDF 优先级最高。",
        "",
    ]
    (REF / "hot-topics.md").write_text("\n".join(lines), encoding="utf-8")


def build_sources():
    groups = {}
    for s in C["sources"]:
        groups.setdefault(s["type"], []).append(s)
    lines = [
        "# 信源清单",
        "",
        f"> 共 {len(C['sources'])} 个信源｜数据快照 {C['meta']['snapshotDate']}",
        "> 权威等级：★★★★★ 政府官网 / 官方大纲 / 官方职位表；★★★★☆ 真题 PDF；★★★☆☆ 机构与官方转录；★★☆☆☆ 社媒讨论。",
        "> **政府官网为唯一报考依据**；机构与社媒内容仅作线索与考点研判，必须回溯原文核验。",
        "",
        "| 类型 | 名称 | 权威 | 用途 | 用于板块 | 扫描频率 | 链接 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    order = ["官方", "官方大纲", "官方职位表", "职位表转录", "机构", "社媒", "真题"]
    for t in order + [k for k in groups if k not in order]:
        for s in groups.get(t, []):
            lines.append(
                f"| {s['type']} | {s['name']} | {s['authority']} | {s['usage']} | {s['section']} | {s['freq']} | {s['url']} |"
            )
    lines += [
        "",
        "## 更新规则",
        "",
        f"- **每日 08:00（Asia/Shanghai）**：{C['meta']['dailyCron']}，扫描 1—2 类信源并增量更新网站。",
        f"- **每周一 09:00（Asia/Shanghai）**：{C['meta']['weeklyCron']}，扫描 3、4 类信源，重跑职位表统计、更新知识结构与本 Skill，并升 patch 版本号后重新打包（版本号与快照日见 SKILL.md）。",
        "- 重大公告（省考公告、职位表、大纲修订）发布后 24 小时内追加说明并提升版本号。",
        "- 扫描结果写入 `data/scan-log.json`，包含抓取时间、信源、新增条目数与失败项。",
        "",
        "## 引用格式",
        "",
        "`【来源：信源名称，发布日期，URL】`。同一结论有多个信源时，按官方 > 大纲 > 真题 > 机构 > 社媒排序，优先给权威最高的一个。",
        "",
        f"> {C['meta']['disclaimer']}",
        "",
    ]
    (REF / "sources.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    build_topics()
    build_sources()
    print(f"已生成 hot-topics.md / sources.md：考点 {len(C['hotTopics'])} 条，信源 {len(C['sources'])} 个")
