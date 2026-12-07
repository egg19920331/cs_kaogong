#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""公告附件发现与岗位表解析（每日 08:00 由 update_data.py 调用）。

背景：过去抓取器只 GET 栏目列表页，从 <a> 里取「标题 / 链接 / 日期」，
从未打开公告详情页，因此详情页里的岗位表附件一直没被看见；唯一解析过的
4 个 xlsx 是项目初期人工下载、并在 export_positions.py 里写死表结构的。

本脚本补上缺失的第二步：

  1. 对每条公告请求详情页，提取带明确扩展名的官方附件（名称 / URL / 格式 / 类型）；
  2. 只解析 xlsx / docx 中的「岗位表」类附件：通用表头识别 + 列名同义词映射，
     按附件 URL 幂等生成岗位记录并入岗位库，记录 parsedFrom 便于回溯；
  3. xls / et / doc / pdf / zip 等格式只登记链接、不猜测内容（如实标注）；
  4. 识别「同一公告人工版 + 自动版」重复收录，自动版标 duplicateOf 并合并附件；
  5. 结果缓存到 data/attachments.json，7 天内不重复请求；失败静默降级，不阻塞主链路。

依赖：requests / beautifulsoup4 / openpyxl（daily.yml 已安装）+ 标准库 zipfile/xml，
不需要 python-docx / xlrd / pdfplumber，因此无需改动工作流文件。

用法：python3 scripts/sync_attachments.py [--dry-run] [--force] [--max-detail N]
"""
import argparse
import hashlib
import io
import json
import re
import sys
import time
import warnings
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CACHE_PATH = DATA / "attachments.json"
sys.path.insert(0, str(ROOT / "scripts"))
from update_data import norm, _today, _as_date, find_duplicate_notice  # noqa: E402

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}
# 只认带明确扩展名的链接：政务站附件多为 P020xxx.xlsx / files/xxx.docx，
# 而「职位表下载」这类导航链接通常是机构站点的 html 页面，不算官方附件。
ATT_EXT = re.compile(r"\.(xlsx|xls|docx|doc|pdf|zip|et|wps|csv)(\?|#|$)", re.I)
PARSEABLE = {"xlsx", "docx"}
KIND_RULES = [
    ("岗位表", r"岗位表|职位表|一览表|计划表|需求表|招聘表|岗位、计划|岗位计划|职位计划|招聘计划"),
    ("名单公示", r"名单|公示|拟聘|拟录|入围|体检|递补|成绩|排名|结果"),
    ("报名材料", r"报名表|登记表|申请表|承诺书"),
    ("目录指南", r"目录|指南|须知|说明|报考指南|专业目录|学科"),
]
CACHE_DAYS = 7
DETAIL_WORKERS, DETAIL_TIMEOUT = 8, 12
FILE_WORKERS, FILE_TIMEOUT = 5, 18
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_ROWS = 400
MAX_POSITIONS_PER_FILE = 300

# 列名同义词：按「先特殊后一般」的顺序匹配，避免「岗位代码」被当成岗位名称
COL_RULES = [
    ("code", r"岗位代码|职位代码|岗位编号|职位编号|代码|编号"),
    ("count", r"招聘人数|招录人数|岗位职数|职位数|职数|计划数|招聘计划|招录计划|名额|人数|计划"),
    ("major", r"专业要求|专业名称|所学专业|专业及代码|专业|学科"),
    ("education", r"学历要求|学历学位|最低学历|学历"),
    ("degree", r"学位要求|学位"),
    ("age", r"年龄要求|年龄"),
    ("org", r"招聘单位|用人单位|单位名称|主管部门|单位|部门"),
    ("title", r"岗位名称|职位名称|招聘岗位名称|招聘岗位|报考岗位|岗位|职位|名称"),
    ("other", r"其他要求|其它要求|其他条件|备注|其他"),
]
COL_ORDER = [k for k, _ in COL_RULES]
COL_MAP = dict(COL_RULES)


def log(msg):
    print("[附件] " + msg, flush=True)


def clean(v):
    if v is None:
        return ""
    s = str(v).replace("\xa0", " ").replace("\u3000", " ")
    return re.sub(r"\s+", " ", s).strip()


def to_int(v):
    m = re.search(r"\d+", clean(v))
    return int(m.group(0)) if m else 0


def load_json(path, default):
    p = Path(path)
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def fetch(url, timeout, binary=False):
    """单次轻量请求；https 失败时降级 http。不抛异常，返回 (数据, 错误)。"""
    variants = [url]
    if url.startswith("https://"):
        variants.append("http://" + url[8:])
    elif url.startswith("http://"):
        variants.append("https://" + url[7:])
    last = ""
    for u in variants:
        try:
            r = requests.get(u, headers=HEADERS, timeout=timeout, verify=False)
            if r.status_code == 200 and len(r.content) > 200:
                if binary:
                    return r.content, ""
                r.encoding = r.apparent_encoding or "utf-8"
                return r.text, ""
            last = "HTTP %d (%d bytes)" % (r.status_code, len(r.content))
        except Exception as e:
            last = "%s: %s" % (type(e).__name__, str(e)[:80])
    return None, last


def attachment_kind(name):
    for kind, pat in KIND_RULES:
        if re.search(pat, name, re.I):
            return kind
    return "其它附件"


def discover(n):
    """请求公告详情页，返回附件清单。"""
    url = str(n.get("sourceUrl") or "").strip()
    if not url.startswith("http"):
        return [], "非详情页"
    # 少数人工条目的原文链接本身就是附件（如省考职位表 xlsx）：直接登记，不再请求详情页
    m = ATT_EXT.search(url)
    if m:
        name = str(n.get("title") or "官方附件")
        return [{
            "name": name[:90], "url": url, "ext": m.group(1).lower(),
            "kind": attachment_kind(name), "parsed": 0, "note": "原文即附件",
        }], ""
    html, err = fetch(url, DETAIL_TIMEOUT)
    if not html:
        return [], err or "空响应"
    soup = BeautifulSoup(html, "html.parser")
    found, seen = [], set()
    for tag in soup.find_all(["a", "iframe", "embed"]):
        raw = tag.get("href") or tag.get("src") or ""
        href = urljoin(url, raw).split("#")[0]
        m = ATT_EXT.search(href)
        if not m or not href.startswith("http") or href in seen:
            continue
        seen.add(href)
        name = clean(tag.get_text(" ", strip=True)) or clean(tag.get("title")) or "官方附件"
        ext = m.group(1).lower()
        found.append({
            "name": name[:90], "url": href, "ext": ext,
            "kind": attachment_kind(name), "parsed": 0, "note": "",
        })
    return found, ""


# ------------------------- 表格解析 -------------------------

def _map_row(row):
    """把一行单元格映射成 {语义键: 列号}；匹配时去掉空格以兼容「其 他 要 求」。"""
    colmap = {}
    for j, cell in enumerate(row):
        c = clean(cell).replace(" ", "")
        if not c or len(c) > 30:
            continue
        for key in COL_ORDER:
            if re.search(COL_MAP[key], c) and key not in colmap:
                colmap[key] = j
                break
    return colmap


def find_header(rows):
    """在前 8 行里找表头；支持政务站常见的「两行合并表头」。

    主表头通常是「岗位代码 / 岗位名称 / 岗位职数 / 岗位类别 / 资格条件」，
    紧邻的下一行是子表头「学历学位（及以上）/ 年龄（以下）/ 其他要求」。
    只有当下一行补充了 ≥2 个新语义列、且不含岗位名称时，才当作子表头合并，
    避免把第一条数据行误认成表头。
    """
    for i, row in enumerate(rows[:8]):
        colmap = _map_row(row)
        if "title" not in colmap or len(colmap) < 2:
            continue
        hdr = i
        if i + 1 < len(rows):
            sub = _map_row(rows[i + 1])
            extra = {k: j for k, j in sub.items() if k not in colmap}
            if extra and "title" not in sub and len(extra) >= 2:
                colmap.update(extra)
                hdr = i + 1
        return hdr, colmap
    return None, {}


def read_xlsx(data):
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    sheets = []
    for ws in list(wb.worksheets)[:4]:
        rows = []
        for r in ws.iter_rows(max_row=MAX_ROWS, values_only=True):
            rows.append([clean(v) for v in r])
        sheets.append((ws.title, rows))
    wb.close()
    return sheets


def read_docx(data):
    import zipfile
    from xml.etree import ElementTree as ET
    z = zipfile.ZipFile(io.BytesIO(data))
    root = ET.fromstring(z.read("word/document.xml"))
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    sheets = []
    for ti, tbl in enumerate(root.iter(W + "tbl"), 1):
        rows = []
        for tr in tbl.iter(W + "tr"):
            cells = []
            for tc in tr.iter(W + "tc"):
                cells.append(clean("".join(t.text or "" for t in tc.iter(W + "t"))))
            rows.append(cells)
        sheets.append(("表格%d" % ti, rows))
    return sheets


def major_tag(major):
    if not major or "以官方" in major:
        return "未解析"
    if re.search(r"计算机|软件|电子信息|信息技术|数据科学|人工智能|网络空间|信息安全|自动化", major):
        return "计算机类"
    if re.search(r"信息管理|信息资源管理|图书情报|档案|情报学", major):
        return "信息管理类"
    if re.search(r"^不限$|不限专业|无限制", major):
        return "不限专业"
    return "其他专业"


def rows_to_positions(rows, hdr, colmap, notice, att, sheet_name, today):
    out = []
    notice_url = str(notice.get("sourceUrl") or "")
    src = str(notice.get("sourceName") or notice.get("org") or "见原文")
    title_base = str(notice.get("title") or "")
    cat = "事业单位" if re.search(r"事业单位|学院|大学|学校|医院|研究院|职业技术学院|教师", title_base) else "公务员"
    for i, row in enumerate(rows[hdr + 1:], start=hdr + 1):
        def g(key):
            j = colmap.get(key)
            return clean(row[j]) if j is not None and j < len(row) else ""
        job = g("title")
        if not job or len(job) > 60 or re.search(r"合计|小计|总计|^注", job):
            continue
        # 单位列缺失时不拿「信源名称」冒充招聘单位（会把省人社厅写成具体用人单位）
        org = g("org") or "以官方附件为准"
        major = g("major") or "以官方附件为准"
        rec = {
            "id": "ATT-" + hashlib.md5((att["url"] + "#" + sheet_name + "#" + str(i)).encode("utf-8")).hexdigest()[:10].upper(),
            "batch": title_base,
            "noticeId": notice.get("id", ""),
            "org": org,
            "dept": "",
            "title": job,
            "count": to_int(g("count")),
            "region": notice.get("region") or "湖南（以原文为准）",
            "level": "",
            "category": cat,
            "major": major,
            "majorTag": major_tag(major),
            "education": g("education") or "以官方附件为准",
            "degree": g("degree"), "age": g("age"), "identity": "", "experience": "",
            "gender": "", "politics": "", "household": "", "certificate": "", "exam": "",
            "other": g("other"), "service": "", "ratio": "", "physical": "", "health": "",
            "phone": "",
            "apply": "报名条件与流程详见官方公告：" + notice_url,
            "deadline": "", "examDate": "",
            "status": notice.get("status") or "closed",
            "source": src + " · 岗位表附件",
            "sourceUrl": notice_url,
            "attachmentUrl": att["url"],
            "attachmentName": att["name"],
            "parsedFrom": {
                "attachmentUrl": att["url"], "attachmentName": att["name"],
                "ext": att["ext"], "noticeId": notice.get("id", ""),
                "sheet": sheet_name, "row": i,
                "columns": sorted(colmap.keys()), "parsedAt": today,
            },
            "needVerify": True,
            "publishDate": str(notice.get("publishDate") or ""),
            "cityLocal": bool(notice.get("cityLocal")),
            "district": str(notice.get("district") or ""),
        }
        out.append(rec)
        if len(out) >= MAX_POSITIONS_PER_FILE:
            break
    return out


def parse_attachment(att, notice, today):
    """下载并解析一份岗位表附件，返回 (岗位记录列表, 说明)。失败不抛异常。"""
    if att["ext"] not in PARSEABLE:
        return [], "格式 .%s 只登记链接、不猜测内容" % att["ext"]
    data, err = fetch(att["url"], FILE_TIMEOUT, binary=True)
    if not data:
        return None, "下载失败：%s（下次重试）" % err
    if len(data) > MAX_FILE_BYTES:
        return None, "附件超过 8 MB，跳过解析"
    if not data.startswith(b"PK"):
        return None, "返回的不是有效的 xlsx / docx 文件（可能是拦截页）"
    try:
        sheets = read_xlsx(data) if att["ext"] == "xlsx" else read_docx(data)
    except Exception as e:
        return None, "解析失败：%s: %s" % (type(e).__name__, str(e)[:80])
    rows_all, notes = [], []
    for sheet_name, rows in sheets:
        hdr, colmap = find_header(rows)
        if hdr is None:
            continue
        got = rows_to_positions(rows, hdr, colmap, notice, att, sheet_name, today)
        if got:
            rows_all.extend(got)
            notes.append("%s 识别到 %d 行" % (sheet_name, len(got)))
    if not rows_all:
        return [], "附件可读取，但未识别到标准岗位表表头，只登记链接不猜测内容"
    truncated = len(rows_all) > MAX_POSITIONS_PER_FILE
    note = "；".join(notes[:3])
    if truncated:
        note += "；表格较大，仅解析前 %d 行（完整职位表请下载官方附件）" % MAX_POSITIONS_PER_FILE
    return rows_all[:MAX_POSITIONS_PER_FILE], note


# ------------------------- 重复收录识别 -------------------------

def mark_duplicates(notices):
    """人工条目优先；与之重复的自动条目标 duplicateOf，并把附件信息并到主条目。"""
    # 每次重算，规则收紧后能自动解除此前的误标，不留残留
    for n in notices:
        if n.get("autoPublished"):
            n.pop("duplicateOf", None)
    marked = 0
    for n in notices:
        if not n.get("autoPublished") or n.get("duplicateOf"):
            continue
        dup = find_duplicate_notice(n.get("title", ""), notices, manual_only=True)
        if not dup or dup["id"] == n["id"]:
            continue
        n["duplicateOf"] = dup["id"]
        # 主条目若还没有附件清单，先继承自动条目已发现的附件
        if n.get("attachments") and not dup.get("attachments"):
            dup["attachments"] = n["attachments"]
            dup["attachmentsCheckedAt"] = n.get("attachmentsCheckedAt", "")
        marked += 1
    return marked


# ------------------------- 主流程 -------------------------

def main():
    ap = argparse.ArgumentParser(description="公告附件发现与岗位表解析")
    ap.add_argument("--dry-run", action="store_true", help="只统计、不写文件")
    ap.add_argument("--force", action="store_true", help="忽略缓存，重新检查全部公告详情页")
    ap.add_argument("--max-detail", type=int, default=120, help="单次最多检查多少个详情页")
    ap.add_argument("--max-parse", type=int, default=60, help="单次最多下载解析多少份附件")
    args = ap.parse_args()

    started = time.time()
    content = load_json(DATA / "content.json", {"notices": [], "meta": {}})
    positions = load_json(DATA / "positions.json", [])
    cache = load_json(CACHE_PATH, {"updatedAt": "", "notices": {}, "parsed": {}, "failures": {}})
    cache.setdefault("notices", {})
    cache.setdefault("parsed", {})
    cache.setdefault("failures", {})
    notices = content.get("notices", [])
    today = _today().isoformat()

    dup_count = mark_duplicates(notices)
    log("重复收录识别：标记 %d 条自动公告为人工版副本（不删除数据，仅不重复展示）" % dup_count)

    # 已由 export_positions.py 专用链路解析过的官方职位表（省考 7080 职位表等）：
    # 仍登记附件链接，但不再重复解析，避免同一份 xlsx 在岗位库生成两套记录。
    specialized_urls = {str(p.get("sourceUrl") or "").strip()
                        for p in positions if not p.get("parsedFrom")}
    for n in notices:
        for s in (n.get("extraSources") or []):
            if isinstance(s, dict) and s.get("url"):
                specialized_urls.add(str(s["url"]).strip())
    log("已由职位表专用链路处理的附件 URL：%d 个（不重复解析）" % len(specialized_urls))

    # 1. 选出需要检查详情页的公告
    todo = []
    for n in notices:
        if n.get("duplicateOf"):
            continue
        url = str(n.get("sourceUrl") or "").strip()
        if not url.startswith("http"):
            continue
        c = cache["notices"].get(n["id"]) or {}
        checked = _as_date(c.get("checkedAt"))
        fresh = (not args.force and checked
                 and (date.fromisoformat(today) - checked).days < CACHE_DAYS
                 and c.get("sourceUrl") == url)
        if fresh:
            n["attachments"] = c.get("attachments") or []
            n["attachmentsCheckedAt"] = c.get("checkedAt")
            continue
        todo.append(n)
        if len(todo) >= args.max_detail:
            break
    log("待检查详情页 %d 条（单次上限 %d；7 天内已检查且无变化的公告不重复请求）"
        % (len(todo), args.max_detail))

    # 2. 并发发现附件
    discovered = {}
    if todo:
        with ThreadPoolExecutor(max_workers=DETAIL_WORKERS) as pool:
            futs = {pool.submit(discover, n): n for n in todo}
            for f in as_completed(futs):
                n = futs[f]
                try:
                    atts, err = f.result()
                except Exception as e:
                    atts, err = [], "%s: %s" % (type(e).__name__, str(e)[:70])
                if err:
                    cache["failures"][n["id"]] = err
                    # 失败不写 checkedAt，下次继续重试
                    n["attachments"] = (cache["notices"].get(n["id"]) or {}).get("attachments") or []
                    continue
                discovered[n["id"]] = atts
                n["attachments"] = atts
                n["attachmentsCheckedAt"] = today
                cache["notices"][n["id"]] = {
                    "checkedAt": today, "sourceUrl": n.get("sourceUrl", ""),
                    "attachments": atts,
                }
                cache["failures"].pop(n["id"], None)
    ok_detail = len(discovered)
    total_atts = sum(len(a) for a in discovered.values())
    log("详情页成功 %d / %d，本轮发现附件 %d 份（累计缓存 %d 条公告）"
        % (ok_detail, len(todo), total_atts, len(cache["notices"])))

    # 2b. 副本公告上新发现的附件同步回主条目（必须在挑选解析任务之前），
    #     否则副本独有的岗位表附件会被漏掉，或生成指向副本的孤儿岗位。
    by_id = {n["id"]: n for n in notices}
    for n in notices:
        if not n.get("duplicateOf") or not n.get("attachments"):
            continue
        main = by_id.get(n["duplicateOf"])
        if not main:
            continue
        cur = {a.get("url") for a in (main.get("attachments") or [])}
        extra = [a for a in n["attachments"] if a.get("url") not in cur]
        if extra:
            main["attachments"] = (main.get("attachments") or []) + extra
            main["attachmentsCheckedAt"] = n.get("attachmentsCheckedAt") or today
            ent = cache["notices"].get(main["id"])
            if ent:
                ent["attachments"] = main["attachments"]

    # 2c. 从解析缓存重建每条附件的解析结果：先清零再回填，避免上一轮残留的
    #     「已解析 N 岗」与「已由专用链路处理」自相矛盾。
    for n in notices:
        for a in (n.get("attachments") or []):
            a["parsed"], a["note"] = 0, ""
            e = cache["parsed"].get(a.get("url"))
            if e and e.get("count") is not None:
                a["parsed"] = e["count"]
                a["note"] = e.get("note", "")

    # 3. 挑选需要解析的岗位表附件（新 URL / 此前下载失败 / 岗位库缺失需自愈）
    parse_jobs = []
    parsed_in_positions = {
        str((p.get("parsedFrom") or {}).get("attachmentUrl") or "").strip()
        for p in positions if p.get("parsedFrom")
    }
    for n in notices:
        if n.get("duplicateOf"):
            continue
        for a in n.get("attachments") or []:
            if a.get("kind") != "岗位表" or a.get("ext") not in PARSEABLE:
                continue
            if a["url"] in specialized_urls:
                a["note"] = "该职位表已由职位表专用解析链路处理，岗位已在岗位库"
                cache["parsed"].pop(a["url"], None)  # 清掉早期重复解析的缓存
                continue
            old = cache["parsed"].get(a["url"])
            if old and old.get("count") is not None:
                # 自愈：缓存记得这份附件曾解析出岗位，但岗位库里已没有对应记录
                # （历史上 weekly 重跑 export_positions.py 会整体抹掉 parsedFrom 岗位）。
                # 此时必须重新下载解析补回，否则缓存命中会让岗位永久缺失。
                if (old.get("count") or 0) > 0 and a["url"] not in parsed_in_positions:
                    log("自愈重解析：%s（缓存 %d 岗，岗位库缺失）"
                        % (str(a.get("name") or a["url"])[:36], old["count"]))
                    parse_jobs.append((n, a))
                    continue
                # count=0 表示「文件有效但未识别到表头」，属于确定性结论，不再重复下载
                a["parsed"] = old["count"]
                a["note"] = old.get("note", "")
                continue
            if old and (old.get("attempts") or 0) >= 3 and not args.force:
                a["note"] = old.get("note", "多次下载失败，暂不重试")
                continue
            parse_jobs.append((n, a))
            if len(parse_jobs) >= args.max_parse:
                break
        if len(parse_jobs) >= args.max_parse:
            break

    parsed_rows = {}
    if parse_jobs:
        with ThreadPoolExecutor(max_workers=FILE_WORKERS) as pool:
            futs = {pool.submit(parse_attachment, a, n, today): (n, a) for n, a in parse_jobs}
            for f in as_completed(futs):
                n, a = futs[f]
                try:
                    rows, note = f.result()
                except Exception as e:
                    rows, note = None, "%s: %s" % (type(e).__name__, str(e)[:70])
                if rows is None:
                    # 网络 / 临时失败：记录重试次数，最多重试 3 次后不再拖累每日任务
                    a["note"] = note
                    prev = cache["parsed"].get(a["url"]) or {}
                    cache["parsed"][a["url"]] = {
                        "count": None, "note": note, "parsedAt": today,
                        "attempts": (prev.get("attempts") or 0) + 1,
                        "noticeId": n.get("id", ""), "attachmentName": a.get("name", ""),
                    }
                    continue
                a["parsed"] = len(rows)
                a["note"] = note
                cache["parsed"][a["url"]] = {
                    "count": len(rows), "note": note, "parsedAt": today,
                    "noticeId": n.get("id", ""), "attachmentName": a.get("name", ""),
                    "ext": a.get("ext", ""),
                }
                parsed_rows[a["url"]] = rows
    log("岗位表解析：本轮处理 %d 份，成功解析 %d 份、生成 %d 条岗位明细"
        % (len(parse_jobs), sum(1 for r in parsed_rows.values() if r),
           sum(len(r) for r in parsed_rows.values())))

    # 4. 岗位明细的唯一真相是 positions.json；缓存只记「哪些附件已解析、解析出多少条」，
    #    避免上千条岗位记录在缓存里重复存一份（缓存体积从 2.3 MB 降到几十 KB）。
    new_rows = [r for rows in parsed_rows.values() for r in rows]
    fresh_urls = set(parsed_rows.keys())
    base = [p for p in positions
            if not (p.get("parsedFrom") and p["parsedFrom"].get("attachmentUrl") in fresh_urls)]
    merged = base + new_rows
    all_parsed = [p for p in merged if p.get("parsedFrom")]

    # 6. 更新 meta
    meta = content.setdefault("meta", {})
    att_total = sum(len(n.get("attachments") or []) for n in notices if not n.get("duplicateOf"))
    parsed_files = sum(1 for e in cache["parsed"].values() if e.get("count") is not None)
    meta["attachmentsCron"] = (
        "每日 08:00（Asia/Shanghai）检查公告详情页附件，解析 xlsx / docx 岗位表并按附件 URL 幂等并入岗位库")
    meta["attachmentsUpdatedAt"] = today
    meta["attachmentsNote"] = (
        "已登记 %d 份官方附件，解析 %d 份岗位表、生成 %d 条岗位明细；"
        "xls / et / doc / pdf / zip 等格式只登记链接、不猜测内容；"
        "未识别到标准表头的附件也只登记链接。报考条件请以官方原文为准。"
        % (att_total, parsed_files, len(all_parsed)))
    meta["positionsCron"] = (
        "每日 08:00（Asia/Shanghai）把信源公告与官方岗位表附件增量并入岗位库（按原文 / 附件 URL 幂等）")
    meta["positionsNote"] = (
        "岗位库岗位信息来自官方职位表、招录公告与已解析的岗位表附件；"
        "已登记 %d 份官方附件，解析 %d 份岗位表、生成 %d 条岗位明细；"
        "xls / et / doc / pdf / zip 等格式只登记链接、不猜测内容；"
        "字段缺失的一律留白、不编造，报考条件请以官方原文为准。"
        % (att_total, parsed_files, len(all_parsed)))

    log("汇总：公告 %d 条（去重后 %d 条）、附件 %d 份、解析岗位 %d 条、岗位库 %d → %d 条、耗时 %.1fs"
        % (len(notices), sum(1 for n in notices if not n.get("duplicateOf")),
           att_total, len(all_parsed), len(positions), len(merged), time.time() - started))
    if args.dry_run:
        log("[dry-run] 未写文件")
        return

    save_json(DATA / "content.json", content)
    save_json(DATA / "positions.json", merged)
    cache["updatedAt"] = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
    save_json(CACHE_PATH, cache)
    log("已写入 content.json / positions.json / attachments.json")


if __name__ == "__main__":
    main()
