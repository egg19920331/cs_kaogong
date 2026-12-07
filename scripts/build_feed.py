# -*- coding: utf-8 -*-
"""
湘考雷达 · 统一信息流生成器

把「公告 / 岗位 / 热议考点 / 真实扫描线索 / 知识结构 / 数据洞察 / Skill /
关键时间节点」打平成一条按日期倒序的资讯流（feed），供首页以
时间轴卡片展示。每条都带具体数据、来源、推荐理由与
可回溯的原文链接，不生成任何编造内容：所有数值来自官方职位表 / 公告 /
扫描日志。

输入：data/content.json  data/positions.json  data/stats.json  data/inbox.json
输出：data/feed.json
"""
import json
import os
import re
from collections import Counter
from datetime import date, datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = os.path.join(ROOT, "data")


def load(name, default=None):
    p = os.path.join(D, name)
    if not os.path.exists(p):
        return default if default is not None else {}
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def days_between(a, b):
    try:
        pa = [int(x) for x in str(a)[:10].split("-")]
        pb = [int(x) for x in str(b)[:10].split("-")]
        return (date(*pb) - date(*pa)).days
    except Exception:
        return 0


def clip(s, n=150):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def kpi(label, value):
    if value in (None, "", "不限", 0):
        return None
    return {"label": str(label), "value": str(value)}


def kpis(*pairs):
    out = []
    for label, value in pairs:
        item = kpi(label, value)
        if item:
            out.append(item)
    return out


def make(item):
    """补齐默认字段，保证前端渲染稳定。"""
    base = {
        "id": "", "type": "notice", "typeLabel": "资讯", "date": "", "time": "",
        "title": "", "summary": "", "why": "", "tip": "", "know": "", "source": "",
        "sourceUrl": "", "sourceType": "官方", "sourceCount": 1, "score": 70,
        "heatLabel": "关注度", "tags": [], "kpis": [], "status": "",
        "isNew": False, "needVerify": False, "verifiedLabel": "",
        "ref": None, "detailLabel": "查看详情",
    }
    base.update(item)
    base["tags"] = [t for t in base["tags"] if t][:6]
    base["kpis"] = [k for k in base["kpis"] if k][:6]
    return base


def build():
    content = load("content.json")
    positions = load("positions.json", [])
    stats = load("stats.json", {})
    inbox = load("inbox.json", {"items": []})
    meta = content.get("meta", {})
    today = meta.get("snapshotDate") or datetime.now().strftime("%Y-%m-%d")
    status_map = content.get("statusMap", {})
    status_labels = {v.get("label") for v in status_map.values() if v.get("label")}
    required = (content.get("knowledge") or {}).get("requiredByTag") or {}
    feed = []

    # ---------- 1. 招考公告：每条直接展示招录人数、报名与考试节点、专业要求 ----------
    for n in content.get("notices", []):
        if n.get("duplicateOf"):
            continue  # 与人工版重复的自动副本不重复生成信息流卡片
        sid = n.get("status", "")
        label = status_map.get(sid, {}).get("label", "")
        score = 60
        if sid == "open":
            score = 97
        elif sid in ("closing", "exam-soon"):
            score = 95
        elif sid == "upcoming":
            score = 88
        elif sid == "closed":
            score = 70
        elif sid == "exam-done":
            score = 62
        else:
            score = 64
        if n.get("itFriendly"):
            score += 3
        if (n.get("recruits") or 0) >= 30:
            score += 2
        score = min(score, 99)

        # 先剔除数据里残留的旧状态词，再插入当前状态，避免「已截止」和 #即将笔试 并存
        tags = [t for t in list(n.get("tags") or []) if t not in status_labels]
        if label:
            tags.insert(0, label)
        if n.get("itFriendly"):
            tags.insert(1, "计算机类可报")
        atts = n.get("attachments") or []
        parsed_jobs = sum(int(a.get("parsed") or 0) for a in atts)
        if atts:
            tags.append("附件 %d 份" % len(atts))
        if parsed_jobs:
            tags.append("岗位表已解析")
        feed.append(make({
            "id": "N-" + n["id"],
            "type": "notice",
            "typeLabel": "招考公告",
            "date": n.get("publishDate") or today,
            "title": n.get("title", ""),
            "summary": n.get("summary", ""),
            "why": n.get("majorHighlight", ""),
            "tip": n.get("tip", ""),
            "source": n.get("sourceName", ""),
            "sourceUrl": n.get("sourceUrl", ""),
            "sourceType": n.get("sourceType") or "官方",
            "sourceCount": 1 + len(n.get("extraSources") or []),
            "score": score,
            "heatLabel": "报考优先级",
            "tags": tags,
            "kpis": kpis(
                ("招录人数", (str(n["recruits"]) + " 人") if n.get("recruits") else ""),
                ("岗位数", (str(n["positions"]) + " 岗") if n.get("positions") else ""),
                ("报名截止", n.get("applyEnd")),
                ("笔试时间", n.get("examDate")),
                ("笔试科目", clip(n.get("examSubjects"), 28)),
                ("报名方式", clip(n.get("applyMethod"), 28)),
                ("官方附件", ("%d 份" % len(atts)) if atts else ""),
                ("附件解析岗位", ("%d 条" % parsed_jobs) if parsed_jobs else ""),
            ),
            "status": sid,
            "isNew": (n.get("publishDate") or "") >= today,
            "ref": {"kind": "notice", "id": n["id"]},
            "detailLabel": "查看公告详情",
        }))

    # ---------- 2. 岗位速递：直接列出专业 / 学历 / 年龄 / 考试科目等硬条件 ----------
    # 同一单位带编号的同类岗位（如「专任教师1…9」）聚合成一条，避免刷屏；
    # 代表岗位保留全部硬条件，其余同批岗位在摘要中列出编号并指向岗位库。
    notice_date = {n["id"]: (n.get("publishDate") or today)
                   for n in content.get("notices", []) if not n.get("duplicateOf")}
    STATUS_RANK = {"open": 0, "closing": 1, "exam-soon": 2, "upcoming": 3,
                   "closed": 4, "archived": 5, "exam-done": 6}

    def norm_title(t):
        return re.sub(r"[0-9０-９]+(?:类)?$", "", str(t or "")).strip() or str(t or "")

    def srank(p):
        return STATUS_RANK.get(p.get("status"), 9)

    # 笔试已结束的岗位仍保留在信息流里，但按公告发布日归档、不再冒充「今日 NEW」
    pick = [p for p in positions if p.get("status") in ("open", "closing", "exam-soon", "exam-done")]
    extra = [p for p in positions
             if p.get("status") == "archived" and p.get("region") in ("长沙", "省直")
             and p.get("majorTag") == "计算机类"]
    groups = {}
    for p in pick + extra:
        key = (p.get("org"), norm_title(p.get("title")))
        groups.setdefault(key, []).append(p)
    ordered = sorted(groups.items(), key=lambda kv: (min(srank(p) for p in kv[1]), -len(kv[1])))
    # 笔试已结束的岗位状态优先级最低，容易被 [:22] 截断；提到生成队列最前，
    # 但它们的卡片日期用公告发布日，feed 最终按日期倒序会自然沉到末尾，不占首页。
    done_keys = {k for k, v in groups.items() if any(q.get("status") == "exam-done" for q in v)}
    ordered = [kv for kv in ordered if kv[0] in done_keys] + [kv for kv in ordered if kv[0] not in done_keys]

    for gkey, ps in ordered[:22]:
        p = sorted(ps, key=lambda x: (srank(x), -int(x.get("count") or 1)))[0]
        similar = len(ps)
        others = [q.get("title", "") for q in ps if q["id"] != p["id"]][:4]
        head = "%s · %s（%s" % (p.get("org", ""), norm_title(p.get("title")), p.get("majorTag", ""))
        head += " · 同批 %d 岗）" % similar if similar > 1 else "）"
        summary = ("招录 %s 人。专业要求：%s；学历学位：%s / %s；年龄：%s；笔试科目：%s。"
                   % (p.get("count", 1), p.get("major", ""), p.get("education", ""),
                      p.get("degree", ""), p.get("age", ""), p.get("exam", "")))
        if similar > 1:
            summary += " 该单位本批另有 %d 个同类岗位（%s%s），完整清单见岗位库。" % (
                similar - 1, "、".join(others), "…" if similar - 1 > len(others) else "")
        feed.append(make({
            "id": "P-" + p["id"],
            "type": "position",
            "typeLabel": "岗位速递",
            # 正在报名的岗位每日推送到今日流；历史岗位按公告发布日归档
            "date": today if p.get("status") in ("open", "closing", "exam-soon")
                    else notice_date.get(p.get("noticeId"), today),
            "title": head,
            "summary": summary,
            "why": "专业口径「%s」命中，属于计算机 / 信息管理类可报岗位；点击可查看代表岗位的完整任职条件与必备知识储备。"
                   % p.get("majorTag", ""),
            "tip": clip(
                "任职条件：%s；身份要求：%s；基层经历：%s；服务年限：%s；开考比例：%s；咨询：%s"
                % (p.get("other") or p.get("certificate") or "详见职位表",
                   p.get("identity") or "不限", p.get("experience") or "不限",
                   p.get("service") or "不限", p.get("ratio") or "详见公告",
                   p.get("phone") or "详见公告"), 240),
            "know": "、".join((required.get(p.get("majorTag"), []) or [])[:6]),
            "source": p.get("source", ""),
            "sourceUrl": p.get("sourceUrl", ""),
            "sourceType": "官方",
            "score": 94 if p.get("status") in ("open", "closing") else (62 if p.get("status") == "exam-done" else 80),
            "heatLabel": "岗位匹配度",
            "tags": [p.get("majorTag", ""), p.get("category", ""), p.get("region", ""),
                     p.get("education", ""), status_map.get(p.get("status"), {}).get("label", "")],
            "kpis": kpis(
                ("招录", str(p.get("count", 1)) + " 人"),
                ("同类岗位", str(similar) + " 个"),
                ("专业", clip(p.get("major"), 42)),
                ("学历学位", (p.get("education", "") + " / " + p.get("degree", "")).strip(" /")),
                ("报名截止", p.get("deadline")),
                ("笔试科目", clip(p.get("exam"), 42)),
            ),
            "status": p.get("status", ""),
            "isNew": p.get("status") in ("open", "closing", "exam-soon"),
            "ref": {"kind": "position", "id": p["id"]},
            "detailLabel": "查看完整岗位条件",
        }))

    # ---------- 3. 热议考点：热度、聚合信源数、为什么可能考、备考动作 ----------
    for t in content.get("hotTopics", []):
        srcs = t.get("sources") or []
        feed.append(make({
            "id": "T-" + t["id"],
            "type": "topic",
            "typeLabel": "热议考点",
            "date": t.get("publishedAt") or today,
            "title": t.get("title", ""),
            "summary": t.get("why", ""),
            "why": "高频要点：" + "、".join((t.get("points") or [])[:5]),
            "tip": t.get("action", ""),
            "source": srcs[0].get("name", "") if srcs else "多源聚合",
            "sourceUrl": srcs[0].get("url", "") if srcs else "",
            "sourceType": srcs[0].get("type", "机构") if srcs else "机构",
            "sourceCount": t.get("sourceCount") or len(srcs),
            "score": t.get("heat", 70),
            "heatLabel": "热议热度",
            "tags": list(t.get("tags") or []) + [t.get("category", ""), t.get("examType", "")],
            "kpis": kpis(
                ("热度", str(t.get("heat", "")) + " / 100"),
                ("聚合信源", str(t.get("sourceCount") or len(srcs)) + " 个"),
                ("适用考试", t.get("examType")),
                ("关联年份", "、".join(t.get("relatedYears") or [])),
            ),
            "ref": {"kind": "topic", "id": t["id"]},
            "detailLabel": "查看考点拆解",
        }))

    # ---------- 4. 每日扫描真实捕获：体现「每天更新」的线索流 ----------
    in_items = inbox.get("items") or []
    # 考点类线索已由 hotTopics 生成 type=topic 卡片（热议考点），这里不再重复生成 scan 卡片，
    # 避免同一条考点信息在信息流里出现两次、或仍被当成招考公告展示。
    announcements = [i for i in in_items
                     if i.get("kind") not in ("辟谣", "考点") and not i.get("excluded")]
    src_counts = Counter(i.get("source", "") for i in announcements)
    for it in announcements:
        found_at = it.get("foundAt") or ""
        captured = found_at[:10] or today
        feed.append(make({
            "id": it.get("id") or ("S-" + str(len(feed))),
            "type": "scan",
            "typeLabel": "信源捕获",
            "date": captured,
            "time": found_at[11:16],
            "title": it.get("title", ""),
            "summary": "每日自动扫描在「%s」栏目捕获，并已直接发布为招考条目（该栏目本轮共 %d 条），公告发布日期 %s。"
                       "原文链接已附；岗位表、报名时间与专业要求请以官方原文为准。"
                       % (it.get("source", ""), src_counts.get(it.get("source", ""), 0),
                          it.get("date") or "未标注"),
            "why": "信源渠道捕获后按用户授权自动发布，便于第一时间看到新公告；具体报考条件仍需回到原文确认。",
            "tip": "点击「查看原文」核对岗位表附件与招录条件；本页摘要不作为报考依据。",
            "source": it.get("source", ""),
            "sourceUrl": it.get("url", ""),
            "sourceType": ("官方" if it.get("cityLocal") or any(k in (it.get("source") or "")
                                        for k in ("人社", "政府", "红星网", "公务员局", "教育部"))
                           else "机构"),
            "score": 72,
            "heatLabel": "时效分",
            "tags": ((["长沙本市", it.get("district", "")] if it.get("cityLocal") else []) +
                     ["每日扫描", "已自动发布", it.get("source", "").split(" · ")[0]]),
            "kpis": kpis(("公告发布日期", it.get("date")), ("捕获时间", found_at),
                         ("同栏目线索", str(src_counts.get(it.get("source", ""), 0)) + " 条"),
                         ("发布状态", "已发布 · 请核对原文")),
            "isNew": captured >= today,
            "needVerify": False,
            "detailLabel": "查看原文",
        }))

    # ---------- 5. 近 3 年数据洞察（来自官方职位表全量解析） ----------
    insights = [
        ("2026 湖南省考职位表全量解析：7080 个职位 / 10198 人",
         "从红星网官方 xlsx 逐行解析 6 张工作表（省直、市州、法院、检察院、公安、执法队伍），"
         "合计 %s 个职位、招录 %s 人。" % (stats.get("totalPositions"), stats.get("totalRecruits")),
         [("总职位", str(stats.get("totalPositions"))), ("总招录", str(stats.get("totalRecruits")) + " 人")]),
        ("计算机 / 信息类可报职位 888 个，招录 1303 人",
         "按专业要求字段匹配电子信息和计算机类、计算机科学与技术、软件工程、信息安全、"
         "数据科学、人工智能等口径，命中 %s 个职位、%s 人。"
         % (stats.get("itPositions"), stats.get("itRecruits")),
         [("IT 职位", str(stats.get("itPositions"))), ("IT 招录", str(stats.get("itRecruits")) + " 人")]),
        ("长沙 + 省直 IT 岗 %s 个 / %s 人，本科可报占绝对多数"
         % (stats.get("changshaProvincePositions"), stats.get("changshaProvinceRecruits")),
         "按考区筛选长沙与省直，叠加 IT 专业口径得到 %s 个职位、%s 人；"
         "学历分布：本科 %s、研究生 %s、专科 %s。"
         % (stats.get("changshaProvincePositions"), stats.get("changshaProvinceRecruits"),
            (stats.get("education") or {}).get("大学本科"),
            (stats.get("education") or {}).get("研究生"),
            (stats.get("education") or {}).get("大学专科")),
         [("长沙+省直", str(stats.get("changshaProvincePositions")) + " 职位"),
          ("本科可报", str((stats.get("education") or {}).get("大学本科")) + " 职位")]),
        ("笔试卷种分布：县乡卷 415、行政执法卷 188、省市卷 80",
         "IT 类岗位的笔试科目分布决定复习侧重："
         + "；".join("%s %s 个" % (e["name"].replace("行测、申论", "").strip("（） ") or "通用卷", e["count"])
                    for e in (stats.get("exams") or [])[:4]) + "。",
         [("主要卷种", "县乡卷 / 行政执法卷"), ("加试", "公安专业科目、财经专业知识")]),
        ("专业词频 TOP：电子信息和计算机类 511 次居首",
         "对 IT 类职位的专业要求字段切词统计："
         + "、".join("%s %s" % (w["name"], w["count"]) for w in (stats.get("majorWords") or [])[:6]) + "。",
         [("统计口径", "IT 相关职位专业要求"), ("样本", "2026 省考职位表")]),
    ]
    for i, (title, summary, kp) in enumerate(insights):
        feed.append(make({
            "id": "I-%02d" % (i + 1),
            "type": "insight",
            "typeLabel": "数据洞察",
            "date": today,
            "title": title,
            "summary": summary,
            "why": "基于近 3 年岗位要求与官方职位表统计，用于判断「该补哪块知识、报哪类岗」。",
            "tip": "到「知识结构」板块查看按卷种权重切分的六大知识域与三阶段复习路径。",
            "source": stats.get("source", "湖南省2026年考试录用公务员职位表"),
            "sourceUrl": stats.get("sourceUrl", ""),
            "sourceType": "官方",
            "score": 85 - i * 2,
            "heatLabel": "参考价值",
            "tags": ["全量解析", "近 3 年", "职位表"],
            "kpis": [{"label": a, "value": b} for a, b in kp],
            "ref": {"kind": "anchor", "id": "knowledge"},
            "detailLabel": "查看知识结构",
        }))

    # ---------- 6. 知识结构六大知识域（每周更新） ----------
    for d in (content.get("knowledge") or {}).get("domains", []):
        feed.append(make({
            "id": "K-" + d["id"],
            "type": "knowledge",
            "typeLabel": "知识结构",
            "date": today,
            "title": "%s %s（公务员卷权重 %s%% / 事业单位卷 %s%%）"
                     % (d.get("icon", "◆"), d.get("name", ""), d.get("weightGwy"), d.get("weightSydw")),
            "summary": d.get("desc", ""),
            "why": "对应岗位：" + clip(d.get("posts", ""), 90),
            "tip": "必背专题：" + "、".join((d.get("topics") or [])[:4]),
            "source": "2024—2026 湖南省考 / 事业单位联考大纲与真题结构",
            "sourceUrl": "",
            "sourceType": "真题/大纲",
            "score": 72 + int(d.get("weightGwy") or 0) // 3,
            "heatLabel": "权重分",
            "tags": (d.get("topics") or [])[:3] + ["每周更新"],
            "kpis": kpis(("公务员卷", str(d.get("weightGwy")) + "%"),
                         ("事业单位卷", str(d.get("weightSydw")) + "%"),
                         ("依据", clip(d.get("evidence"), 26))),
            "ref": {"kind": "anchor", "id": "knowledge"},
            "detailLabel": "查看复习路径",
        }))

    # ---------- 7. 关键时间节点 ----------
    # 已过节点不再显示「距今 N 天」和「提前 3 天备材料」，也不占今日流，避免误导。
    for c in content.get("countdowns", []):
        delta = days_between(today, c.get("date", today))
        past = delta < 0
        if past:
            dist = "已过 %d 天" % (-delta)
            why = "该节点已结束：报名 / 笔试均不可补报，请转向成绩发布、资格复审与面试准备。"
            node_score, node_tags, node_date = 40, ["已过节点", "回顾"], c.get("date") or today
            node_title = "%s（%s · 已结束）" % (c.get("label", ""), c.get("date", ""))
        else:
            dist = "还有 %d 天" % delta if delta > 0 else "就在今天"
            why = "错过报名 / 笔试节点无法补报，建议提前 3 天完成材料准备。"
            node_score, node_tags, node_date = 86, ["倒计时", "关键节点"], today
            node_title = "%s（%s）" % (c.get("label", ""), c.get("date", ""))
        feed.append(make({
            "id": "C-" + c["id"],
            "type": "alert",
            "typeLabel": "时间节点",
            "date": node_date,
            "title": node_title,
            "summary": c.get("note", ""),
            "why": why,
            "source": "各招录机关官方公告汇总",
            "sourceUrl": "",
            "sourceType": "官方",
            "score": node_score,
            "heatLabel": "紧急度",
            "tags": node_tags,
            "kpis": kpis(("节点日期", c.get("date")), ("距今", dist)),
            "ref": {"kind": "anchor", "id": "notices"},
            "detailLabel": "查看相关公告",
        }))

    # ---------- 8. Skill 更新 ----------
    sk = content.get("skill") or {}
    if sk:
        feed.append(make({
            "id": "SK-1",
            "type": "skill",
            "typeLabel": "Skill 更新",
            "date": sk.get("updatedAt") or today,
            "title": "答疑 Skill %s v%s 已更新（%s 个触发词 / %s 项能力 / %s 个参考文件）"
                     % (sk.get("name", ""), sk.get("version", ""),
                        len(sk.get("triggers") or []), len(sk.get("capabilities") or []),
                        len(sk.get("files") or [])),
            "summary": sk.get("summary", ""),
            "why": "每周一 09:00 自动周更：重算热议考点窗口与热度、重跑岗位表统计、刷新信源快照，"
                   "同步更新 SKILL.md 与全部 references/、升 patch 版本号并重新打包。"
                   "最近一次周更 " + (sk.get("updatedAt") or "—") + "。",
            "tip": "安装方式：" + sk.get("install", ""),
            "source": "本站整理 · 真题 / 大纲 / 官方职位表",
            "sourceUrl": "",
            "sourceType": "本站",
            "score": 80,
            "heatLabel": "更新分",
            "tags": ["可下载", "每周更新", "Agent Skill"],
            "kpis": kpis(("版本", "v" + str(sk.get("version"))),
                         ("最近周更", str(sk.get("updatedAt") or "—")),
                         ("触发词", str(len(sk.get("triggers") or [])) + " 个"),
                         ("参考文件", str(len(sk.get("files") or [])) + " 个")),
            "ref": {"kind": "anchor", "id": "skill"},
            "detailLabel": "下载 Skill 包",
        }))

    # ---------- 9. 官方辟谣 / 防骗提醒（A 级信源类别） ----------
    # 这一类的准入规则最严：只收录已人工核对发布主体、日期、原文链接的条目。
    # 扫描器命中的新辟谣线索先进 data/inbox.json（verified=false），不自动进入本区。
    for a in (content.get("antiFraud") or []):
        lv = a.get("level", "B")
        feed.append(make({
            "id": "AF-" + a["id"],
            "type": "safety",
            "typeLabel": "官方辟谣",
            "date": a.get("date") or today,
            "title": a.get("title", ""),
            "summary": a.get("summary", ""),
            "why": a.get("risk", ""),
            "tip": a.get("advice", ""),
            "source": a.get("sourceName", ""),
            "sourceUrl": a.get("sourceUrl", ""),
            "sourceType": "官方" if lv == "A" else "权威媒体",
            "sourceCount": 1,
            "score": 93 if lv == "A" else 88,
            "heatLabel": "可信等级",
            "verifiedLabel": lv + " 级 · 已核验来源",
            "tags": ([a.get("org", ""), a.get("category", "")] + list(a.get("tags") or []))[:6],
            "kpis": kpis(
                ("发布主体", clip(a.get("org"), 26)),
                ("日期", a.get("date", "")),
                ("风险类型", clip(a.get("risk"), 26)),
            ),
            "ref": {"kind": "anchor", "id": "anti-fraud"},
            "detailLabel": "查看防骗专区",
        }))

    # ---------- 排序 & 元信息 ----------
    feed.sort(key=lambda x: (x["date"], x["score"]), reverse=True)

    by_type = Counter(x["type"] for x in feed)
    by_date = Counter(x["date"] for x in feed)
    log = load("scan-log.json", []) or []
    last = log[-1] if isinstance(log, list) and log else {}
    found_today = sum(1 for x in feed if x["isNew"])

    out = {
        "generatedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "snapshotDate": today,
        "total": len(feed),
        "byType": dict(by_type),
        "byDate": dict(by_date),
        "lastScan": last,
        "updateLog": list(reversed(log))[:8],
        "newToday": found_today,
        "typeLabels": {
            "notice": "招考公告", "position": "岗位速递", "topic": "热议考点",
            "scan": "信源捕获", "insight": "数据洞察", "knowledge": "知识结构",
            "alert": "时间节点", "skill": "Skill 更新", "safety": "官方辟谣",
        },
        "items": feed,
    }
    with open(os.path.join(D, "feed.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    print("feed 条目：%d" % len(feed))
    print("按类型：", dict(by_type))
    print("日期分组数：%d，今日/新增：%d" % (len(by_date), found_today))
    print("最新 5 条：")
    for x in feed[:5]:
        print("  ", x["date"], "|", x["typeLabel"], "|", clip(x["title"], 48))
    return out


if __name__ == "__main__":
    build()
