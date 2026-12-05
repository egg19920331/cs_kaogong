#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""岗位库每日增量同步（2026-12-05 用户要求：每天早 8 点更新岗位库）。

过去 positions.json 只由 export_positions.py 从官方 xlsx / 人工岗位表生成，
而且只在 weekly 跑，导致每天 08:00 抓取到的新岗位公告一直没有进岗位库。

本脚本在每日 08:00（daily.yml 的 cron "0 0 * * *" = 北京时间 08:00）由
update_data.py 调用，把「信源抓取并已发布的招录公告」按原文 URL 幂等地
增量并入岗位库：

  - 只收标题明确带岗位表 / 公开招聘 / 考试录用语义的公告；
  - 排除拟聘用公示、体检、资格复审、递补等流程类信息（不是岗位）；
  - 复用 update_data.relevance() 做地域 / 主体 / 时窗 / 内部招聘复核；
  - 字段不编造：未解析到岗位表附件的条件一律写明「以官方原文为准」；
  - 已收录的自动岗位按 URL 更新，公告被清理时同步移除，保证幂等不残留。

用法：python3 scripts/sync_positions.py [--dry-run]
输出：data/positions.json（追加 / 更新 autoPublished 岗位）
      data/content.json（meta 的岗位库更新标记）
"""
import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
sys.path.insert(0, str(ROOT / "scripts"))
from update_data import relevance, _today, _as_date  # noqa: E402

# 明确「这份公告带岗位信息」的信号
POSITION_SIGNAL = re.compile(
    r"岗位表|职位表|公开招聘|考试录用|招录公告|招考公告|面向社会公开招聘|"
    r"公开招聘工作人员|人才引进|招聘公告"
)
# 流程类信息不是岗位：拟聘用 / 体检 / 复审 / 递补 / 成绩 / 名单 / 修改岗位计划 …
POSITION_FLOW = re.compile(
    r"拟聘用|拟录用|拟聘|公示|体检|资格复审|资格审查|递补|考察|入围|取消|核减|"
    r"修改|变更|调整|成绩|排名|名单|结果|温馨提醒|温馨提示|常见问题|面试公告|"
    r"考核公告|实操|实际操作|体检通知|面试入围|资格审查通知|拟录取"
)
WINDOW_DAYS = 365


def _region(n):
    r = str(n.get("region") or "").strip()
    if r and "省外" not in r:
        return r
    if n.get("cityLocal"):
        return "长沙本市 · " + (n.get("district") or "市直")
    return "湖南（以原文为准）"


def position_from_notice(n):
    """从一条信源公告生成岗位库记录（字段与 xlsx 岗位一致，未知项如实留白）。"""
    url = str(n.get("sourceUrl") or "").strip()
    title = str(n.get("title") or "").strip()
    if not url.startswith("http") or len(title) < 8:
        return None
    src = str(n.get("sourceName") or n.get("org") or "").strip() or "见原文"
    pub = str(n.get("publishDate") or "").strip()[:10]
    category = "事业单位" if re.search(r"事业单位|学院|大学|学校|医院|研究院|职业技术学院|教师", title) else "公务员"
    return {
        "id": "AUTO-P-" + hashlib.md5(url.encode("utf-8")).hexdigest()[:10].upper(),
        "batch": title,
        "noticeId": n.get("id", ""),
        "org": src,
        "dept": "",
        "title": "岗位明细见官方岗位表附件",
        "count": 0,
        "region": _region(n),
        "level": "",
        "category": category,
        "major": "未自动解析岗位表附件，专业要求以官方原文为准",
        "majorTag": "未解析",
        "education": "以官方附件为准",
        "degree": "", "age": "", "identity": "", "experience": "", "gender": "",
        "politics": "", "household": "", "certificate": "", "exam": "",
        "other": "", "service": "", "ratio": "", "physical": "", "health": "", "phone": "",
        "apply": "报名时间、学历与专业条件未自动解析，请以官方公告原文及岗位表附件为准：" + url,
        "deadline": "", "examDate": "",
        "status": n.get("status") or "closed",
        "source": src,
        "sourceUrl": url,
        "autoPublished": True,
        "needVerify": True,
        "publishDate": pub,
        "capturedAt": str(n.get("capturedAt") or ""),
        "cityLocal": bool(n.get("cityLocal")),
        "district": str(n.get("district") or ""),
    }


def main():
    ap = argparse.ArgumentParser(description="岗位库每日增量同步")
    ap.add_argument("--dry-run", action="store_true", help="只统计、不写文件")
    args = ap.parse_args()

    content = json.loads((DATA / "content.json").read_text(encoding="utf-8"))
    positions = json.loads((DATA / "positions.json").read_text(encoding="utf-8"))
    inbox = json.loads((DATA / "inbox.json").read_text(encoding="utf-8"))
    excluded = {str(u) for u in (inbox.get("excludedUrls") or [])}
    today = _today()

    base = [p for p in positions if not p.get("autoPublished")]
    old_auto = {str(p.get("sourceUrl") or ""): p for p in positions if p.get("autoPublished")}

    candidates = []
    for n in content.get("notices", []):
        if not n.get("autoPublished"):
            continue
        title = str(n.get("title") or "")
        url = str(n.get("sourceUrl") or "").strip()
        if url in excluded or not POSITION_SIGNAL.search(title) or POSITION_FLOW.search(title):
            continue
        # 已从官方岗位表附件解析出真实岗位时，不再生成「岗位明细见附件」占位记录
        if any(a.get("parsed") for a in (n.get("attachments") or [])):
            continue
        d = _as_date(n.get("publishDate"))
        if d and (today - d).days > WINDOW_DAYS:
            continue
        ok, _ = relevance(title, str(n.get("sourceName") or ""), url,
                          city=bool(n.get("cityLocal")),
                          date=str(n.get("publishDate") or ""), today=today)
        if not ok:
            continue
        candidates.append(n)

    new_count, updated = 0, 0
    result = {}
    for n in candidates:
        url = str(n.get("sourceUrl") or "").strip()
        rec = position_from_notice(n)
        if not rec:
            continue
        if url in old_auto:
            # 幂等更新：只刷新会随时间变化的字段，保留 id 与原有补齐内容
            keep = old_auto[url]
            for k in ("status", "publishDate", "capturedAt", "region", "cityLocal",
                      "district", "batch", "category", "noticeId"):
                keep[k] = rec[k]
            result[url] = keep
            updated += 1
        else:
            result[url] = rec
            new_count += 1

    dropped = len(old_auto) - len(set(old_auto) & set(result))
    merged = base + list(result.values())
    print("岗位库每日增量：候选公告 %d 条 → 新增 %d 条、更新 %d 条、移除失效 %d 条；"
          "总计 %d 条（其中信源增量 %d 条）"
          % (len(candidates), new_count, updated, dropped, len(merged), len(result)))
    if args.dry_run:
        print("[dry-run] 未写文件")
        return

    (DATA / "positions.json").write_text(
        json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    meta = content["meta"]
    meta["positionsUpdatedAt"] = today.isoformat()
    # positionsCron / positionsNote 由 sync_attachments.py 统一维护（含附件解析说明），
    # 这里不再覆盖，避免每日链路里后跑的脚本把附件解析成果的说明抹掉。
    meta["positionsAutoTotal"] = sum(1 for x in merged
                                     if x.get("parsedFrom") or x.get("autoPublished"))
    meta["positionsNewLastRun"] = new_count
    (DATA / "content.json").write_text(
        json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
    print("已写入 positions.json / content.json（最近同步 %s）" % today.isoformat())


if __name__ == "__main__":
    main()
