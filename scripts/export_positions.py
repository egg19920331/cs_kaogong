#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从官方职位表 / 岗位表 xlsx 导出结构化岗位数据与统计。

数据源（全部为公开官方附件，见 data/raw/）：
  - hn2026_jobs.xlsx : 湖南省2026年考试录用公务员职位表（红星网附件）
  - caijing.xlsx     : 湖南财政经济学院2026年第二批专任教师岗位表（省人社厅附件）
  - yuelu.xlsx       : 岳麓山工业创新中心2026年公开招聘岗位表（省人社厅附件）
  - nvzi.xlsx        : 湖南女子学院2026年第三批公开招聘岗位表（省人社厅附件）

输出：
  - data/positions.json  岗位明细（供网站「岗位库」使用）
  - data/stats.json      统计（供网站「知识结构」使用）
"""
import json
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data"

# 计算机 / 信息管理类专业识别口径
IT_CORE = (
    r"计算机|软件工程|网络工程|信息安全|数据科学|人工智能|网络空间安全|信息与通信|"
    r"计算机技术|大数据|电子信息|智能科学|物联网|区块链|云计算|信息管理与信息系统|"
    r"图书情报|保密技术|数字|通信工程|电子科学|自动化|集成电路|密码|测绘"
)
# 「电子信息和计算机类」等大类口径也算，但排除仅因财会「大数据与会计」误命中的岗位
EXCLUDE_ACCOUNTING_ONLY = r"^(?:(?!计算机|软件|网络|信息|数据科学|人工智能|电子信息|智能科学|通信|数字|物联网|区块链|云计算|密码|测绘).)*$"


def s(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    return str(v).strip()


def load_gwy():
    sheets = ["省直机关及直属单位", "市州及以下机关", "法院系统", "检察院系统", "公安系统", "综合行政执法队伍"]
    frames = []
    for sh in sheets:
        df = pd.read_excel(RAW / "hn2026_jobs.xlsx", sheet_name=sh, header=None)
        hdr = next((i for i in range(min(6, len(df))) if str(df.iloc[i, 0]).strip() == "考区"), None)
        if hdr is None:
            continue
        d = df.iloc[hdr + 1 :].copy()
        d.columns = [str(x).strip() for x in df.iloc[hdr].tolist()]
        d["_sheet"] = sh
        frames.append(d)
    a = pd.concat(frames, ignore_index=True)
    return a[a["考区"].notna()].copy()


def classify_major(text):
    """返回岗位专业标签。"""
    if not text or text in ("不限", "无"):
        return "不限专业"
    if re.search(r"信息管理与信息系统|图书情报|档案管理|信息资源管理|情报", text):
        return "信息管理类"
    if re.search(r"计算机|软件|网络|数据|人工智能|电子信息|智能科学|通信|区块链|云计算|物联网|保密技术|数字", text):
        return "计算机类"
    return "其他专业"


def export_gwy_positions(a):
    a["人数"] = pd.to_numeric(a["招录人数"], errors="coerce").fillna(0).astype(int)
    maj = a["专业要求"].fillna("").astype(str)
    it = a[maj.str.contains(IT_CORE, regex=True)].copy()
    # 过滤：仅因「大数据与会计」等财会词命中的，仍保留但打上标签，由前端筛选
    rows = []
    focus = a[
        (a["考区"].astype(str).isin(["长沙", "省直"]))
        & maj.str.contains(IT_CORE, regex=True)
    ]
    # 补充地市中「职位名称含计算机/信息/网络/数据」的典型岗位
    extra = a[
        (~a["考区"].astype(str).isin(["长沙", "省直"]))
        & a["职位名称"].fillna("").astype(str).str.contains(r"计算机|信息|网络|数据|通信|网信|大数据", regex=True)
        & maj.str.contains(IT_CORE, regex=True)
    ].head(24)

    for _, r in pd.concat([focus, extra]).iterrows():
        m = s(r.get("专业要求"))
        rows.append({
            "id": "GWY26-" + re.sub(r"\W", "", s(r.get("单位名称")))[:8] + "-" + str(len(rows) + 1).zfill(3),
            "batch": "湖南省2026年考试录用公务员",
            "noticeId": "gwy-2026-hunan",
            "org": s(r.get("单位名称")),
            "dept": "",
            "title": s(r.get("职位名称")),
            "count": int(r["人数"]),
            "region": s(r.get("考区")),
            "level": s(r.get("单位层级")),
            "category": "公务员",
            "major": m,
            "majorTag": classify_major(m),
            "education": s(r.get("最低学历要求")),
            "degree": s(r.get("学位要求")),
            "age": s(r.get("最高年龄要求")),
            "identity": s(r.get("报考人员身份要求")),
            "experience": s(r.get("基层工作年限要求")),
            "gender": s(r.get("性别要求")),
            "politics": "",
            "household": s(r.get("户籍要求")),
            "certificate": s(r.get("职业资格证书等要求")),
            "exam": s(r.get("笔试考试科目")),
            "other": s(r.get("其他招录条件及说明")),
            "service": s(r.get("最低服务年限要求")),
            "ratio": s(r.get("笔试最低开考比例")),
            "physical": s(r.get("体能测评项目和标准")),
            "health": s(r.get("体检标准")),
            "phone": " / ".join(x for x in [s(r.get("咨询电话1")), s(r.get("咨询电话2"))] if x),
            "apply": "湖南人事考试网网上报名（2026-01-29 09:00 至 02-04 17:00）",
            "deadline": "2026-02-04",
            "status": "archived",
            "source": "湖南省2026年考试录用公务员职位表（红星网附件）",
            "sourceUrl": "https://img.hxw.gov.cn/2026/01-13/c8bf0670-4ac0-4d1b-acc8-5c2c06849917.xlsx",
        })
    return rows, it


def export_sydw_positions():
    rows = []
    specs = [
        ("caijing.xlsx", "湖南财政经济学院2026年第二批专任教师公开招聘", "caijing-2026", "长沙", "事业单位"),
        ("yuelu.xlsx", "岳麓山工业创新中心2026年公开招聘", "yuelu-2026", "长沙", "事业单位"),
        ("nvzi.xlsx", "湖南女子学院2026年第三批公开招聘", "nvzi-2026", "长沙", "事业单位"),
    ]
    for fname, batch, nid, region, cat in specs:
        df = pd.read_excel(RAW / fname, header=1)
        for i, r in df.iterrows():
            if str(r.iloc[0]).startswith("注") or s(r.get("部门")) == "":
                continue
            major = re.sub(r"\(\d+\)\s*", "", s(r.get("专业要求")))
            major = " / ".join(x.strip() for x in major.split("\n") if x.strip())
            other = re.sub(r"\s+", " ", s(r.get("其他要求")))
            rows.append({
                "id": nid.upper() + "-" + str(len(rows) + 1).zfill(3),
                "batch": batch,
                "noticeId": nid,
                "org": s(r.get("招聘单位")) or batch.split("2026")[0],
                "dept": s(r.get("部门")),
                "title": s(r.get("岗位\n名称")) or s(r.get("岗位名称")),
                "count": int(float(r.get("招聘\n计划数") or r.get("招聘计划数") or 1)),
                "region": region,
                "level": "省直 / 高校 / 新型研发机构",
                "category": cat,
                "major": major,
                "majorTag": classify_major(major),
                "education": s(r.get("学历学位")),
                "degree": "博士研究生" if "博士" in s(r.get("学历学位")) else "",
                "age": s(r.get("年龄要求")),
                "identity": "限高校毕业生" if "限高校毕业生" in other else "不限",
                "experience": "2年及以上岗位相关工作经历可放宽年龄" if "两年及以上" in other or "2年及以上" in other else "不限",
                "gender": "不限",
                "politics": "",
                "household": "不限",
                "certificate": "不限",
                "exam": "无笔试，直接考核（学术评议 50% + 试讲 50%）" if nid != "yuelu-2026" else "无笔试，直接考核（专家评议）",
                "other": other,
                "service": "不限",
                "ratio": "不设开考比例",
                "physical": "无",
                "health": "参照公务员录用标准",
                "phone": s(r.get("咨询/举报电话")).replace("举报电话", " / 举报"),
                "apply": "报名至 2026-12-31，随到随招，招满即止",
                "deadline": "2026-12-31",
                "status": "open",
                "source": batch + "岗位表（湖南省人社厅附件）",
                "sourceUrl": "https://rst.hunan.gov.cn/rst/xxgk/zpzl/sydwzp/index.html",
            })
    return rows


def manual_positions():
    """来自国考职位表 / 院校 / 气象部门公告的公开岗位（人工核对自官方公告原文）。"""
    return [
        {
            "id": "GK27-NFRA-001", "batch": "中央机关及其直属机构2027年度考试录用公务员", "noticeId": "gk-2027",
            "org": "国家金融监督管理总局湖南监管局（汉寿监管支局）", "dept": "科技部门", "title": "科技部门一级主任科员及以下",
            "count": 1, "region": "湖南·常德汉寿", "level": "县（区）级及以下", "category": "公务员",
            "major": "本科：计算机类（计算机科学与技术、软件工程、网络工程、信息安全、智能科学与技术、电子与计算机工程、数据科学与大数据技术、网络空间安全、保密技术）；研究生：信息与通信工程、控制科学与工程、计算机科学与技术、软件工程、网络空间安全、电子信息",
            "majorTag": "计算机类", "education": "本科及以上", "degree": "与最高学历相对应的学位", "age": "38周岁以下",
            "identity": "限应届高校毕业生", "experience": "无限制", "gender": "不限", "politics": "不限", "household": "不限",
            "certificate": "不限", "exam": "行测、申论（市地级及以下）、金融监管计算机类专业科目", "other": "主要从事金融信息科技风险监管、电子设备软硬件管理及信息系统运行维护；报名时须同时填写专业名称与专业代码",
            "service": "不限", "ratio": "3:1", "physical": "无", "health": "公务员录用体检通用标准",
            "phone": "0731-82830698 / 0731-82830426",
            "apply": "报名已于 2026-10-24 结束；笔试 2026-11-29 已结束", "deadline": "2026-10-24", "examDate": "2026-11-29", "status": "exam-done",
            "source": "2027年度国考职位表（国家公务员局）", "sourceUrl": "https://www.gwyzwb.com/2027/17108.html",
        },
        {
            "id": "GK27-PBC-001", "batch": "中央机关及其直属机构2027年度考试录用公务员", "noticeId": "gk-2027",
            "org": "中国人民银行湖南省分行（益阳市分行安化营业管理部）", "dept": "综合业务部门", "title": "综合业务部门一级主任科员及以下",
            "count": 1, "region": "湖南·益阳安化", "level": "县（区）级及以下", "category": "公务员",
            "major": "电子信息类（0807）、计算机类（0809）", "majorTag": "计算机类",
            "education": "仅限本科", "degree": "学士", "age": "38周岁以下", "identity": "限应届高校毕业生",
            "experience": "无限制", "gender": "不限", "politics": "不限", "household": "不限",
            "certificate": "大学英语四级 425 分及以上（或雅思 6.5 / 托福 90 及以上）",
            "exam": "行测、申论（市地级及以下）", "other": "主要从事金融科技建设和管理、综合管理等工作；各学历阶段均需取得相应学历学位；专业条件以最高学历对应专业为准",
            "service": "不限", "ratio": "3:1", "physical": "无", "health": "公务员录用体检通用标准",
            "phone": "0731-84301504 / 0731-84301573",
            "apply": "报名已于 2026-10-24 结束；笔试 2026-11-29 已结束", "deadline": "2026-10-24", "examDate": "2026-11-29", "status": "exam-done",
            "source": "2027年度国考职位表（国家公务员局）", "sourceUrl": "https://baokao.offcn.com/index.php/zwcx/zw/261005949.html",
        },
        {
            "id": "CSU-LIB-001", "batch": "中南大学图书馆非事业编制工作人员招聘", "noticeId": "csu-lib-2026",
            "org": "中南大学图书馆", "dept": "资源建设", "title": "资源建设岗",
            "count": 1, "region": "长沙", "level": "高校（劳务派遣）", "category": "编外/派遣",
            "major": "本科为图书情报与档案管理类、计算机类；或研究生为图书情报、信息资源管理、计算机科学与技术",
            "majorTag": "信息管理类", "education": "本科及以上（本科统招并获学士）", "degree": "学士及以上", "age": "38周岁以下（1988-11-01 及以后出生）",
            "identity": "不限", "experience": "学习与工作经历连续完整", "gender": "不限", "politics": "不限", "household": "不限",
            "certificate": "不限", "exam": "笔试 + 面试（时间另行通知）",
            "other": "资源采访与招投标、资产登记建账、资源内容揭示与描述、读者答疑与故障处理、资源数据及利用数据统计分析、协助阅读推广；实行劳务派遣",
            "service": "不限", "ratio": "不限", "physical": "无", "health": "体检与政审",
            "phone": "邮箱 f-lib@csu.edu.cn",
            "apply": "2026-11-30 前将报名表、简历、学历学位证、身份证等材料发至 f-lib@csu.edu.cn", "deadline": "2026-11-30", "status": "closed",
            "source": "中南大学人事处招聘公告", "sourceUrl": "https://rsc.csu.edu.cn/info/1123/2033.htm",
        },
        {
            "id": "CSU-LIB-002", "batch": "中南大学图书馆非事业编制工作人员招聘", "noticeId": "csu-lib-2026",
            "org": "中南大学图书馆", "dept": "检索查新与专利服务", "title": "检索查新与专利服务岗",
            "count": 1, "region": "长沙", "level": "高校（劳务派遣）", "category": "编外/派遣",
            "major": "理工医或图书情报与档案管理类；有查新及专利分析工作经验或专利服务资格证书优先",
            "majorTag": "信息管理类", "education": "硕士研究生及以上", "degree": "硕士及以上", "age": "38周岁以下",
            "identity": "不限", "experience": "学习与工作经历连续完整", "gender": "不限", "politics": "不限", "household": "不限",
            "certificate": "不限（相关资格证优先）", "exam": "笔试 + 面试",
            "other": "开展战略情报分析、知识产权分析、科技查新、专题检索服务；需较好的文字表达与文书处理能力",
            "service": "不限", "ratio": "不限", "physical": "无", "health": "体检与政审",
            "phone": "邮箱 f-lib@csu.edu.cn",
            "apply": "2026-11-30 前发送材料至 f-lib@csu.edu.cn", "deadline": "2026-11-30", "status": "closed",
            "source": "中南大学人事处招聘公告", "sourceUrl": "https://rsc.csu.edu.cn/info/1123/2033.htm",
        },
        {
            "id": "METEO-2701-001", "batch": "湖南省气象部门事业单位2027年度公开招聘应届毕业生公告（2701号）", "noticeId": "meteo-2027",
            "org": "湖南省气象数据中心（湖南省气象探测中心、湖南省气象档案馆）", "dept": "数据管理", "title": "数据管理",
            "count": 1, "region": "长沙", "level": "省直事业单位", "category": "事业单位",
            "major": "人工智能（按《气象部门人员招聘专业目录（2027版）》认定）", "majorTag": "计算机类",
            "education": "硕士研究生", "degree": "硕士", "age": "不超过38周岁（1987年11月以后出生）",
            "identity": "2027届应届 / 2025-2026 未落实工作单位毕业生", "experience": "应届生", "gender": "不限", "politics": "不限", "household": "不限",
            "certificate": "不限", "exam": "详见公告（气象部门统一招聘考试）",
            "other": "2027 届须于 2027-12-31 前取得毕业证、学位证并报到；博士岗位年龄可放宽至 40 周岁",
            "service": "不限", "ratio": "不限", "physical": "无", "health": "参照公务员录用标准",
            "phone": "详见公告",
            "apply": "网上系统报名，截止 2026-11-16", "deadline": "2026-11-16", "status": "closed",
            "source": "湖南省气象部门2027年度公开招聘公告", "sourceUrl": "https://www.gaoxiaojob.com/job/detail/2390617.html",
        },
        {
            "id": "HMLC-2026-001", "batch": "湖南现代物流职业技术学院2026年公开招聘", "noticeId": "hmlc-2026",
            "org": "湖南现代物流职业技术学院", "dept": "物流工程学院", "title": "物流工程技术专任教师（A类）",
            "count": 1, "region": "长沙", "level": "高职院校", "category": "事业单位",
            "major": "机械工程、电气工程、电子科学与技术、信息与通信工程、控制科学与工程、计算机科学与技术、交通运输工程、网络空间安全",
            "majorTag": "计算机类", "education": "博士研究生", "degree": "博士", "age": "40周岁及以下",
            "identity": "应届与往届均可", "experience": "不限", "gender": "不限", "politics": "不限", "household": "不限",
            "certificate": "不限", "exam": "A类岗位：直接考核（试讲 / 学术评议），无笔试",
            "other": "试用期满、获得职称后可聘用至相应专技岗位等级；须提交个人学术成果材料",
            "service": "不限", "ratio": "不设开考比例", "physical": "无", "health": "参照公务员录用标准",
            "phone": "邮箱 26165521@qq.com（组织人事部）",
            "apply": "自公告发布之日至 2026-12-31，邮箱报名，随到随招、招满即止", "deadline": "2026-12-31", "status": "open",
            "source": "湖南现代物流职业技术学院2026年公开招聘公告", "sourceUrl": "https://www.hmlc.edu.cn/info/1020/20241.htm",
        },
        {
            "id": "XZGJJ-2026-001", "batch": "2026年湖南省直住房资金管理中心编外工作人员招聘", "noticeId": "xzgjj-2026",
            "org": "湖南省直住房资金管理中心", "dept": "信息技术", "title": "计算机岗位",
            "count": 1, "region": "长沙", "level": "省直（编外）", "category": "编外/派遣",
            "major": "计算机类（详见公告附件岗位表）", "majorTag": "计算机类",
            "education": "详见公告附件", "degree": "详见公告附件", "age": "详见公告附件",
            "identity": "不限", "experience": "不限", "gender": "不限", "politics": "不限", "household": "不限",
            "certificate": "不限", "exam": "笔试 + 面试",
            "other": "协助开展公积金业务系统运维、计算机软硬件维护、信息化项目建设；需能适应出差",
            "service": "不限", "ratio": "不限", "physical": "无", "health": "详见公告",
            "phone": "0731（详见公告）",
            "apply": "2026-11-02 09:00 至 11-06 17:00 网上报名", "deadline": "2026-11-06", "status": "closed",
            "source": "湖南省直住房资金管理中心招聘公告", "sourceUrl": "https://m.cs.bendibao.com/job/gongkao/exam163770.html",
        },
    ]


def build_stats(a, it):
    a = a.copy()
    a["人数"] = pd.to_numeric(a["招录人数"], errors="coerce").fillna(0).astype(int)
    words = Counter()
    for text in it["专业要求"].fillna("").astype(str):
        for w in re.split(r"[，,、/；;\n（）()]", text):
            w = w.strip()
            if 2 <= len(w) <= 18:
                words[w] += 1
    exams = Counter(it["笔试考试科目"].fillna("").astype(str))
    return {
        "snapshotDate": datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d"),
        "source": "湖南省2026年考试录用公务员职位表（红星网附件，7080 个职位全量解析）",
        "sourceUrl": "https://img.hxw.gov.cn/2026/01-13/c8bf0670-4ac0-4d1b-acc8-5c2c06849917.xlsx",
        "totalPositions": int(len(a)),
        "totalRecruits": int(a["人数"].sum()),
        "itPositions": int(len(it)),
        "itRecruits": int(pd.to_numeric(it["招录人数"], errors="coerce").fillna(0).sum()),
        "changshaProvincePositions": int(len(it[it["考区"].astype(str).isin(["长沙", "省直"])])),
        "changshaProvinceRecruits": int(pd.to_numeric(it[it["考区"].astype(str).isin(["长沙", "省直"])]["招录人数"], errors="coerce").fillna(0).sum()),
        "education": {k: int(v) for k, v in it["最低学历要求"].value_counts().items()},
        "exams": [{"name": k, "count": int(v)} for k, v in exams.most_common(8)],
        "majorWords": [{"name": k, "count": int(v)} for k, v in words.most_common(22)],
        "identity": {k: int(v) for k, v in it["报考人员身份要求"].value_counts().head(5).items()},
        "service": {k: int(v) for k, v in it["最低服务年限要求"].value_counts().head(4).items()},
        "politicsInOther": int(it["其他招录条件及说明"].fillna("").astype(str).str.contains("中共党员").sum()),
        "note": "口径：专业要求字段命中计算机/软件/网络/数据/人工智能/电子信息/通信/智能科学/数字等关键词；含少量「大数据与会计」等财会岗位，前端可按专业标签二次筛选。",
    }


def main():
    a = load_gwy()
    maj = a["专业要求"].fillna("").astype(str)
    it = a[maj.str.contains(IT_CORE, regex=True)].copy()
    gwy_rows, _ = export_gwy_positions(a)
    rows = gwy_rows + export_sydw_positions() + manual_positions()
    # 去重
    seen, uniq = set(), []
    for r in rows:
        key = (r["org"], r["title"], r["major"][:40])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(r)
    # 保留两类由 daily 链路增量写入的岗位：
    #  ① sync_positions.py 自动收录的公告岗位（autoPublished）
    #  ② sync_attachments.py 从官方附件解析出的岗位（parsedFrom）
    # 过去只保留 ①，导致每周一重建职位表时把 983 条附件解析岗位全部抹掉，
    # 而附件缓存只记 count、不记 rows，daily 又因缓存命中跳过重解析，岗位永久丢失。
    # ② 不能用 sourceUrl 去重：同一份附件会解析出上百条岗位，必须整体保留，
    #    其幂等由 sync_attachments.py 按「附件 URL + 原表行号」保证。
    try:
        prev = json.loads((OUT / "positions.json").read_text(encoding="utf-8"))
    except Exception:
        prev = []
    seen_urls = {str(x.get("sourceUrl") or "") for x in uniq}
    kept_auto = kept_parsed = 0
    for r in prev:
        if r.get("parsedFrom"):
            uniq.append(r)
            kept_parsed += 1
            continue
        if not r.get("autoPublished"):
            continue
        u = str(r.get("sourceUrl") or "")
        if not u or u in seen_urls:
            continue
        uniq.append(r)
        seen_urls.add(u)
        kept_auto += 1
    stats = build_stats(a, it)
    (OUT / "positions.json").write_text(json.dumps(uniq, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"岗位 {len(uniq)} 条（保留每日自动收录 {kept_auto} 条、附件解析 {kept_parsed} 条），统计："
          f"全量 {stats['totalPositions']} 职位 / {stats['totalRecruits']} 人；"
          f"IT 口径 {stats['itPositions']} 职位 / {stats['itRecruits']} 人；"
          f"长沙+省直 {stats['changshaProvincePositions']} 职位")


if __name__ == "__main__":
    main()
