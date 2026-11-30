#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""合并站点内容、岗位库与统计，生成前端可直接加载的数据文件。

输入：data/content.json（人工 / 每日扫描维护的内容）
      data/positions.json（由 export_positions.py 从官方 xlsx 导出）
      data/stats.json     （由 export_positions.py 从官方 xlsx 导出）
      data/feed.json      （由 build_feed.py 生成的统一信息流）
      index.src.html      （页面模板，人工维护）
输出：data/site-data.json（供脚本 / 其他系统读取）
      data/site-data.js  （window.SITE_DATA，供静态页面以 <script> 加载）
      index.html         （零依赖单文件：内联 CSS / JS / 数据 / Skill 包）

一条命令重建全部：python3 scripts/build_data.py
"""
import json
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "data"


def load(name, default=None):
    p = D / name
    if not p.exists():
        if default is not None:
            return default
        raise FileNotFoundError(name)
    return json.loads(p.read_text(encoding="utf-8"))


def scan_summary():
    """把最近一次信源扫描结果注入站点数据，让「每日更新」在页面上可见。"""
    empty = {"lastScan": None, "pending": [], "pendingTotal": 0}
    lp, ip = D / "scan-log.json", D / "inbox.json"
    if not lp.exists() or not ip.exists():
        return empty
    try:
        logs = json.loads(lp.read_text(encoding="utf-8"))
        inbox = json.loads(ip.read_text(encoding="utf-8"))
    except Exception:
        return empty
    last = logs[-1] if logs else None
    notices = [i for i in inbox.get("items", []) if i.get("kind") == "公告" and not i.get("verified")]
    af_pending = [i for i in inbox.get("items", []) if i.get("kind") == "辟谣" and not i.get("verified")]
    pending = [{
        "title": i["title"], "url": i.get("url", ""), "date": i.get("date", ""),
        "source": i.get("source", ""),
    } for i in notices[:6]]
    return {"lastScan": last, "pending": pending, "pendingTotal": len(notices),
            "antiFraudPending": len(af_pending)}


def main():
    content = load("content.json")
    positions = load("positions.json")
    stats = load("stats.json")

    data = {
        "meta": {**content["meta"], "generatedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S")},
        "statusMap": content["statusMap"],
        "countdowns": content["countdowns"],
        "notices": content["notices"],
        "positions": positions,
        "hotTopics": content["hotTopics"],
        "knowledge": content["knowledge"],
        "stats": stats,
        "sources": content["sources"],
        "skill": content["skill"],
        "faq": content["faq"],
        "timeline": content["timeline"],
        "antiFraud": content.get("antiFraud", []),
        "antiFraudChecklist": content.get("antiFraudChecklist", []),
        "antiFraudCheck": load("anti-fraud-check.json", None),
        "scanSummary": scan_summary(),
    }

    # 先写一次基础数据，再生成统一信息流，最后把 feed 合并进最终产物
    (D / "site-data.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    import build_feed
    feed = build_feed.build()
    data["feed"] = feed

    (D / "site-data.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    js = "/* 湘考雷达 · 自动生成，请勿手改；改 data/content.json 后运行 python3 scripts/build_data.py */\n"
    js += "window.SITE_DATA = " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n"
    (D / "site-data.js").write_text(js, encoding="utf-8")

    print(
        f"已生成 site-data.js / .json：公告 {len(data['notices'])}、岗位 {len(positions)}、"
        f"考点 {len(data['hotTopics'])}、信源 {len(data['sources'])}、"
        f"知识域 {len(data['knowledge']['domains'])}、信息流 {feed['total']}"
    )

    # 生成零依赖单文件 index.html（任何预览 / 托管环境只传这一个文件也能完整显示）
    try:
        import build_single
        build_single.build()
    except Exception as e:
        print("单文件生成失败（可继续用多文件版本）：", e)


if __name__ == "__main__":
    main()
