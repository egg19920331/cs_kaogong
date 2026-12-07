/* 湘考雷达 · 前端逻辑（纯静态，无构建、无后端依赖） */
(function () {
  "use strict";

  var D = window.SITE_DATA;
  if (!D) { document.body.innerHTML = "<p style='padding:40px'>数据文件未加载：请确认 data/site-data.js 存在。</p>"; return; }

  var $ = function (id) { return document.getElementById(id); };
  var esc = function (v) {
    if (v === undefined || v === null) return "";
    return String(v).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  };
  var nl2 = function (v) { return esc(v).replace(/\n/g, "<br>"); };
  var STATUS_ORDER = { open: 0, closing: 1, "exam-soon": 2, upcoming: 3, closed: 4, "exam-done": 5, archived: 6 };

  /* ---------- 时间基准：以浏览器当前日期（Asia/Shanghai）为准，不用快照日 ---------- */
  function fmtDate(d) {
    return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
  }
  function shanghaiNow() {
    try {
      var parts = new Intl.DateTimeFormat("en-US", {
        timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit",
        hour: "2-digit", minute: "2-digit", hour12: false
      }).formatToParts(new Date());
      var o = {}; parts.forEach(function (p) { o[p.type] = p.value; });
      return { date: o.year + "-" + o.month + "-" + o.day, hhmm: o.hour + ":" + o.minute };
    } catch (e) {
      var d = new Date(Date.now() + 28800000);
      return { date: d.toISOString().slice(0, 10), hhmm: d.toISOString().slice(11, 16) };
    }
  }
  function shiftDate(s, n) {
    var p = String(s).split("-");
    var d = new Date(+p[0], +p[1] - 1, +p[2]);
    d.setDate(d.getDate() + n);
    return fmtDate(d);
  }
  function dateDiff(a, b) {
    var pa = String(a).split("-"), pb = String(b).split("-");
    return Math.round((Date.UTC(+pb[0], +pb[1] - 1, +pb[2]) - Date.UTC(+pa[0], +pa[1] - 1, +pa[2])) / 86400000);
  }
  var ASOF = (function () {
    try { var m = location.search.match(/[?&]as-of=(\d{4}-\d{2}-\d{2})/); return m ? m[1] : null; } catch (e) { return null; }
  })();
  var NOW = shanghaiNow();
  var TODAY = ASOF || NOW.date;              // ?as-of=YYYY-MM-DD 可预览任意一天
  var SNAPSHOT = D.meta.snapshotDate || TODAY;
  var STALE = Math.max(0, dateDiff(SNAPSHOT, TODAY));
  var IS_PREVIEW = !!ASOF;

  var state = {
    notices: { status: "all", category: "all", region: "all", it: "all", q: "" },
    positions: { major: "all", status: "all", category: "all", edu: "all", q: "", limit: 25 },
    topics: { cat: "all" },
    sources: { type: "all", scope: "all" },
    feed: { type: "all", range: "all", q: "", sort: "date", limit: 24 }
  };

  /* ---------------- helpers ---------------- */
  function link(url, text, cls) {
    return '<a class="' + (cls || "") + '" href="' + esc(url) + '" target="_blank" rel="noopener noreferrer">' + esc(text) + "</a>";
  }
  function statusChip(code) {
    var m = D.statusMap[code] || { label: code, tone: "muted" };
    return '<span class="status ' + m.tone + '">' + esc(m.label) + "</span>";
  }
  function daysFrom(dateStr) {
    if (!dateStr) return null;
    var a = new Date(TODAY + "T00:00:00"), b = new Date(dateStr + "T00:00:00");
    return Math.round((b - a) / 86400000);
  }
  function rank(s) { return STATUS_ORDER[s] === undefined ? 9 : STATUS_ORDER[s]; }
  function tagRank(p) {
    return p.majorTag === "计算机类" ? 0 : p.majorTag === "信息管理类" ? 1 : p.majorTag === "不限专业" ? 2 : 3;
  }
  function sortByStatus(a, b) {
    var d = rank(a.status) - rank(b.status);
    if (d) return d;
    return String(b.publishDate || b.deadline || "").localeCompare(String(a.publishDate || a.deadline || ""));
  }
  function uniq(arr) { return Array.from(new Set(arr)); }
  function el(id, html) { var n = $(id); if (n) n.innerHTML = html; }

  /* ---------------- drawer ---------------- */
  function openDrawer(tag, html) {
    $("drawer-tag").textContent = tag;
    $("drawer-body").innerHTML = html;
    $("drawer-body").scrollTop = 0;
    $("drawer").classList.add("show");
    $("drawer").setAttribute("aria-hidden", "false");
    $("drawer-backdrop").classList.add("show");
    document.body.style.overflow = "hidden";
  }
  function closeDrawer() {
    $("drawer").classList.remove("show");
    $("drawer").setAttribute("aria-hidden", "true");
    $("drawer-backdrop").classList.remove("show");
    document.body.style.overflow = "";
  }
  $("drawer-close").addEventListener("click", closeDrawer);
  $("drawer-backdrop").addEventListener("click", closeDrawer);
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") { closeDrawer(); closeSearch(); } });

  /* ---------------- theme ---------------- */
  function setTheme(t) {
    document.documentElement.setAttribute("data-theme", t);
    $("theme-toggle").textContent = t === "dark" ? "◑" : "◐";
    try { localStorage.setItem("csgk-theme", t); } catch (e) {}
  }
  (function initTheme() {
    var t = "light";
    try { t = localStorage.getItem("csgk-theme") || "light"; } catch (e) {}
    setTheme(t);
  })();
  $("theme-toggle").addEventListener("click", function () {
    setTheme(document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark");
  });

  /* ---------------- hero / stats ---------------- */
  function renderHero() {
    var s = D.stats;
    el("hero-desc", esc(D.meta.description));
    el("hero-meta",
      '<span>覆盖窗口 ' + esc(D.meta.dataWindow) + "</span>" +
      '<span>纯静态 · 可直接部署</span>');
    var cards = [
      { n: D.notices.filter(function (x) { return x.status === "open" || x.status === "closing"; }).length, l: "正在 / 即将截止的公告", gold: true },
      { n: D.positions.length, l: "岗位库明细条目", gold: false },
      { n: s.itPositions, l: "官方职位表 IT 口径职位", gold: true },
      { n: D.sources.length, l: "已登记信源", gold: false }
    ];
    el("stat-grid", cards.map(function (c) {
      return '<div class="stat-card"><div class="stat-num ' + (c.gold ? "gold" : "") + '">' + c.n + '</div><div class="stat-label">' + esc(c.l) + "</div></div>";
    }).join(""));
    el("freshness", "数据快照 <b>" + esc(D.meta.snapshotDate) + " " + esc(D.meta.snapshotTime) +
      "</b> · 招考信息与考点 " + esc(D.meta.dailyCron.split("（")[0]) + "，知识结构与答疑 Skill " + esc(D.meta.weeklyCron.split("（")[0]) +
      "。<br>倒计时、报名状态、日期分组与今日日程已按当前日期 <b>" + esc(TODAY) +
      "</b> 在浏览器内实时重算，<b>无需后台或定时任务</b>；信源线索由每日扫描自动发布为招考条目。");
    $("snapshot-badge").textContent = "数据快照 " + D.meta.snapshotDate + " " + D.meta.snapshotTime +
      (IS_PREVIEW ? " · 预览 " + TODAY : " · 时间字段已自更新");
    el("footer-disclaimer", D.meta.disclaimer);
    el("policy-daily", D.meta.dailyCron + "，扫描 1—2 类信源并增量更新。");
    el("policy-weekly", D.meta.weeklyCron + "，扫描 3、4 类信源并更新知识结构与答疑 Skill。");
  }

  /* ---------------- countdown ---------------- */
  function renderCountdowns() {
    el("countdown-strip", D.countdowns.map(function (c) {
      var d = daysFrom(c.date);
      var txt = d === null ? "待定" : d > 0 ? "T-" + d + " 天" : d === 0 ? "今天" : "已过 " + (-d) + " 天";
      var urgent = d !== null && d >= 0 && d <= 3;
      return '<div class="cd-item ' + (urgent ? "urgent" : "") + '" title="' + esc(c.note) + '">' +
        '<div class="cd-days">' + esc(txt) + "</div>" +
        '<div class="cd-label">' + esc(c.label) + "</div>" +
        '<div class="cd-date">' + esc(c.date) + "</div></div>";
    }).join(""));
  }

  /* ---------------- timeline ---------------- */
  function renderTimeline() {
    el("today-count", D.timeline.length + " 条");
    el("timeline", D.timeline.map(function (t) {
      return '<div class="tl-row ' + esc(t.kind) + '" data-kind="' + esc(t.kind) + '" data-ref="' + esc(t.ref) + '">' +
        '<div class="tl-time">' + esc(t.time) + "</div>" +
        '<div class="tl-card">' +
          '<div class="tl-top"><span class="score">' + t.score + "</span>" +
          '<span class="kind-tag">' + (t.kind === "notice" ? "招考" : "考点") + "</span>" +
          '<span class="src-count">' + t.sources + " 个信源聚合</span></div>" +
          '<div class="tl-title">' + esc(t.title) + "</div>" +
          '<div class="tl-tip"><b>提示 · </b>' + esc(t.tip) + "</div>" +
        "</div></div>";
    }).join(""));
    Array.prototype.forEach.call(document.querySelectorAll(".tl-card"), function (n) {
      n.addEventListener("click", function () {
        var row = n.closest(".tl-row"), kind = row.getAttribute("data-kind"), ref = row.getAttribute("data-ref");
        if (kind === "notice") openNotice(ref); else openTopic(ref);
      });
    });
  }

  /* ---------------- filters builder ---------------- */
  function chipHtml(group, key, value, label, active) {
    return '<button class="chip ' + (active ? "on" : "") + '" data-group="' + group + '" data-key="' + key + '" data-value="' + esc(value) + '">' + esc(label) + "</button>";
  }
  function filterRow(label, group, key, options, current) {
    return '<div class="filter-group"><span class="filter-label">' + esc(label) + "</span>" +
      options.map(function (o) { return chipHtml(group, key, o.v, o.l, current === o.v); }).join("") + "</div>";
  }
  function bindChips(containerId, onChange) {
    var c = $(containerId);
    c.addEventListener("click", function (e) {
      var b = e.target.closest(".chip"); if (!b) return;
      var g = b.getAttribute("data-group"), k = b.getAttribute("data-key"), v = b.getAttribute("data-value");
      state[g][k] = v;
      Array.prototype.forEach.call(c.querySelectorAll(".chip[data-key='" + k + "']"), function (x) { x.classList.remove("on"); });
      b.classList.add("on");
      onChange();
    });
  }

  /* ---------------- live feed：按日期分组的资讯流 ---------------- */
  var FEED_TYPES = [
    { v: "all", l: "全部" }, { v: "notice", l: "招考公告" }, { v: "position", l: "岗位速递" },
    { v: "topic", l: "热议考点" }, { v: "scan", l: "信源捕获" }, { v: "insight", l: "数据洞察" },
    { v: "knowledge", l: "知识结构" }, { v: "alert", l: "时间节点" }, { v: "skill", l: "Skill 更新" },
    { v: "schedule", l: "今日日程" }, { v: "safety", l: "官方辟谣" }
  ];
  var FEED_RANGES = [
    { v: "7", l: "近 7 天" }, { v: "30", l: "近 30 天" },
    { v: "365", l: "近 1 年" }, { v: "all", l: "全部时间" }
  ];
  var FEED_CLASS = {
    notice: "n", position: "p", topic: "t", scan: "s",
    insight: "i", knowledge: "k", alert: "a", skill: "sk", schedule: "sc",
    safety: "sf"
  };

  /* ============ 零依赖自更新引擎 ============
     静态页面物理上无法自己抓取政务网站（CORS），也无法改写托管平台上的文件
     （浏览器只有读权限，页面关闭时没有任何代码在跑）。因此本引擎把「每天更新」
     中能在浏览器内完成的部分全部做成实时计算，不依赖后端、定时任务或构建：
       1. 所有时间字段按 Asia/Shanghai 当天重算：倒计时、报名状态、日期分组、
          时间范围筛选、NEW 标记、数据新鲜度；
       2. 按日期自动解锁当天的「预排期备考日程」，明确标注为非实时公告；
       3. 页面开着跨天时自动重渲染；
       4. 可选：打开页面时经公共只读代理捕获官方栏目新标题（可关闭，失败静默降级）。
     唯一不能零依赖完成的是「把新发布的公告正文写进页面」——见页面内
     「自更新是怎么工作的」抽屉与 DEPLOY.md。                                   */

  /* 依据 2024—2026 湖南考务节奏预排的关键节点；带「预计」的均非官方确认日期 */
  var KEYNODES = [
    { date: "2026-11-29", title: "2027 国考公共科目笔试", kind: "考试", note: "湖南地区 584 职位 / 1174 人；上午行测、下午申论" },
    { date: "2026-11-30", title: "中南大学图书馆招聘报名截止", kind: "报名截止", note: "含信息管理 / 计算机类岗位" },
    { date: "2026-12-31", title: "3 家省直单位报名截止", kind: "报名截止", note: "湖南财政经济学院 / 岳麓山工业创新中心 / 现代物流职院" },
    { date: "2027-01-15", title: "2027 湖南省考公告发布（预计）", kind: "预计节点", note: "近两年固定在 1 月中下旬，以红星网公告为准" },
    { date: "2027-01-20", title: "2027 湖南省考网上报名启动（预计）", kind: "预计节点", note: "公告后约 3—5 天开放报名，持续 7—10 天" },
    { date: "2027-03-13", title: "2027 湖南省考笔试（预计）", kind: "预计节点", note: "参考 2026 年 3 月 14 日；行测 + 申论" },
    { date: "2027-03-27", title: "2027 上半年事业单位联考笔试（预计）", kind: "预计节点", note: "职测 08:30—10:00 + 综应 10:00—12:00" },
    { date: "2027-04-15", title: "省考成绩发布与面试准备（预计）", kind: "预计节点", note: "笔试后约 1 个月出成绩" },
    { date: "2027-05-20", title: "三支一扶 / 下半年事业单位批次（预计）", kind: "预计节点", note: "以省人社厅公告为准" },
    { date: "2027-09-01", title: "秋季事业单位招聘批次开启（历史规律）", kind: "历史规律", note: "省直高校、医院集中在 9—11 月发布" },
    { date: "2027-10-14", title: "2028 国考公告发布（预计）", kind: "预计节点", note: "参考 2027 国考于 2026-10-13 发布" },
    { date: "2027-11-28", title: "2028 国考公共科目笔试（预计）", kind: "预计节点", note: "参考 2027 国考于 2026-11-29 笔试" }
  ];
  var SCH_CACHE = {};
  var LIVE_ITEMS = [];
  var LIVE_KEY = "csgk-live-v1";

  function schedBase(ds, id, title, summary, why, tip, kpis, tags, score) {
    return {
      id: id, type: "schedule", typeLabel: "预排期日程", date: ds,
      title: title, summary: summary, why: why, tip: tip,
      source: "本站备考日历 · 依据 2024—2026 考务节奏预排", sourceUrl: "",
      sourceType: "预排期", sourceCount: 1, score: score || 80,
      heatLabel: "日程指数", isNew: true, needVerify: false, preranked: true,
      tags: ["预排期 · 非实时公告"].concat(tags || []), kpis: kpis || [],
      scheduleBasis: "本条是按日期在浏览器本地生成的备考日程，不是实时抓取的招考公告。依据来自本站「热议考点」「知识结构」与历史考务节奏；实时招考信息一律以官方公告原文为准。",
      detailLabel: "查看预排依据"
    };
  }

  function scheduleFor(ds) {
    var out = [], p = ds.split("-"), y = +p[0], m = +p[1], day = +p[2];
    var dow = new Date(y, m - 1, day).getDay();
    var di = Math.floor(Date.UTC(y, m - 1, day) / 86400000);
    var topics = D.hotTopics || [];
    var domains = (D.knowledge && D.knowledge.domains) || [];

    /* ① 每日一考点：从近 1 年真实考点库按日轮换 */
    if (topics.length) {
      var t = topics[((di % topics.length) + topics.length) % topics.length];
      out.push(schedBase(ds, "SCH-" + ds + "-t", "今日考点 · " + t.title,
        String(t.why || "").slice(0, 155),
        "近 1 年热议考点库按日轮换；热度 " + (t.heat || "—") + " 分，聚合 " + (t.sourceCount || 1) + " 个信源。",
        String(t.action || (t.points || []).slice(0, 4).join(" / ")).slice(0, 190),
        [{ label: "热度", value: (t.heat || "—") + " 分" },
         { label: "适用卷种", value: String(t.examType || "通用").slice(0, 22) },
         { label: "聚合信源", value: (t.sourceCount || 1) + " 个" }],
        ["每日考点", t.category || ""], 96));
    }
    /* ② 每周一：本周主攻知识域 */
    if (dow === 1 && domains.length) {
      var dm = domains[((Math.floor(di / 7) % domains.length) + domains.length) % domains.length];
      var dn = dm.name || dm.title || "知识域";
      out.push(schedBase(ds, "SCH-" + ds + "-w", "本周主攻 · " + dn,
        "按六大知识域轮换的周计划。本周集中突破该域的高频考点与对应真题，周末做一次限时套题检验。",
        "知识域权重来自 2024—2026 职位表、考试大纲与真题结构梳理，见页面「知识结构」板块。",
        "本周动作：梳理 " + dn + " 的思维导图 → 精做近 3 年对应真题 → 整理错题与易混点 → 周日限时模考一次。",
        [{ label: "省考权重", value: String(dm.weightGwy || dm.weight || "见知识结构") },
         { label: "周期", value: "本周（7 天）" }, { label: "建议题量", value: "120—180 题" }],
        ["周计划", "知识结构"], 94));
    }
    /* ③ 月初核对报考清单 / 月中复盘 */
    if (day === 1) {
      out.push(schedBase(ds, "SCH-" + ds + "-m1", "本月报考清单核对 · " + y + " 年 " + m + " 月",
        "逐项核对红星网、湖南省人社厅事业单位招聘、长沙市人社局事业单位招考三个官方栏目，检查是否有新增公告与岗位表附件。",
        "省直与市直事业单位公告集中在月初与月中发布，漏看一次可能错过 7—10 天的报名窗口。",
        "打开「信源中心」逐个核对官方栏目；发现含计算机 / 信息管理类的新岗位，记录报名截止日并加入倒计时。",
        [{ label: "必查栏目", value: "3 个官方栏目" }, { label: "重点专业", value: "计算机 / 信息管理" }],
        ["月度核对", "报名窗口"], 95));
    }
    if (day === 15) {
      out.push(schedBase(ds, "SCH-" + ds + "-m2", "月中复盘 · 岗位表与错题双更新",
        "上半月新增公告的岗位条件录入对比表；同时复盘本月错题，按知识域归因。",
        "岗位表会随批次更新，专业口径与学历学位要求可能调整；错题归因比刷新题更能提分。",
        "更新「按身份选岗」对照表 → 按六大知识域统计错题占比 → 下两周主攻占比最高的两域。",
        [{ label: "复盘对象", value: "岗位表 + 错题" }, { label: "周期", value: "每月 15 日" }],
        ["月中复盘", "选岗"], 93));
    }
    /* ④ 关键节点 */
    KEYNODES.forEach(function (k) {
      if (k.date !== ds) return;
      out.push(schedBase(ds, "SCH-" + ds + "-k", k.kind + " · " + k.title,
        k.note,
        "该节点依据近 3 年湖南 / 国家考务节奏预排" + (k.kind.indexOf("预计") >= 0 ? "，为预计日期，非官方确认" : "") + "。",
        "提前 3 天备齐报名材料（学历学位证、学信网备案表、身份证、照片）；已报名的核对准考证打印与考点。",
        [{ label: "节点日期", value: k.date }, { label: "性质", value: k.kind }],
        ["关键节点", k.kind], 98));
    });
    return out;
  }

  function liveScheduleItems() {
    var out = [];
    for (var i = 0; i <= 2; i++) {
      var ds = shiftDate(TODAY, -i);
      if (!SCH_CACHE[ds]) SCH_CACHE[ds] = scheduleFor(ds);
      out = out.concat(SCH_CACHE[ds]);
    }
    return out;
  }
  function feedData() {
    return liveScheduleItems().concat(LIVE_ITEMS).concat((D.feed && D.feed.items) ? D.feed.items : []);
  }

  /* 让所有时间字段跟随真实日期：状态流转 + NEW 重算
     状态完全由「今天」相对两个日期推导，不依赖快照里写死的状态：
       报名截止前              → open / closing（3 天内）
       报名已截止、笔试未到    → exam-soon「即将笔试」
       笔试日期已过            → exam-done「笔试已结束」
     这样 ?as-of= 预览任意一天都能正确倒推，也不会把已考完的笔试标成「即将笔试」。 */
  function applyDailyRefresh() {
    D.feed = D.feed || {};
    D.feed.typeLabels = D.feed.typeLabels || {};
    D.feed.typeLabels.schedule = "预排期日程";
    var DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
    function dateOnly(v) { var s = String(v || "").trim(); return DATE_RE.test(s) ? s : ""; }
    var labels = Object.keys(D.statusMap || {}).map(function (k) { return D.statusMap[k].label; });
    /* upcoming / archived 由数据人工标注，不参与自动流转 */
    var TIME_DRIVEN = { open: 1, closing: 1, "exam-soon": 1, "exam-done": 1, closed: 1 };

    function derive(o, exam, dl) {
      var de = exam ? daysFrom(exam) : null;
      var dd = dl ? daysFrom(dl) : null;
      if (de !== null && de < 0) return "exam-done";
      if (dd !== null && dd < 0) {
        /* 构建期已判定「笔试已结束」但卡片未带笔试日期时，保持终态，不降级为已截止 */
        if (!exam && o.status === "exam-done") return "exam-done";
        return (de !== null && de >= 0) ? "exam-soon" : "closed";
      }
      if (dd !== null) return dd <= 3 ? "closing" : "open";
      return o.status;
    }
    function syncTags(o) {
      var tags = o.tags || [];
      /* 只处理原本就带状态标签的条目，不给普通条目凭空加状态词 */
      if (!tags.some(function (t) { return labels.indexOf(t) >= 0; })) return;
      var clean = tags.filter(function (t) { return labels.indexOf(t) < 0; });
      var nl = (D.statusMap[o.status] || {}).label;
      if (nl) clean.unshift(nl);
      o.tags = clean.slice(0, 6);
    }
    function flow(o) {
      if (!o || !TIME_DRIVEN[o.status]) return;
      o.status = derive(o, dateOnly(o.examDate), dateOnly(o.deadline || o.applyEnd));
      syncTags(o);
    }
    (D.notices || []).forEach(flow);
    (D.positions || []).forEach(flow);

    (D.feed.items || []).forEach(function (x) {
      var dl = "", exam = "", nodeDate = "";
      (x.kpis || []).forEach(function (k) {
        if (k.label === "报名截止" || k.label === "节点日期") dl = k.value;
        if (k.label === "笔试时间" || k.label === "笔试日期" || k.label === "笔试 / 考核") exam = k.value;
        if (k.label === "节点日期") nodeDate = k.value;
      });
      dl = dateOnly(dl); exam = dateOnly(exam);
      if (TIME_DRIVEN[x.status]) {
        x.status = derive(x, exam, dl);
        syncTags(x);  /* 状态标签随状态一起换，避免「已截止」却仍挂 #即将笔试 */
      }
      /* 时间节点卡片的「距今」在构建期是快照值，按当前日期重算（含 as-of 预览） */
      nodeDate = dateOnly(nodeDate);
      if (nodeDate && x.type === "alert") {
        var nd = daysFrom(nodeDate);
        (x.kpis || []).forEach(function (k) {
          if (k.label === "距今") k.value = nd < 0 ? "已过 " + (-nd) + " 天" : (nd === 0 ? "就在今天" : "还有 " + nd + " 天");
        });
      }
      x.isNew = dateDiff(x.date, TODAY) >= 0 && dateDiff(x.date, TODAY) <= 1;
    });
  }

  function nextRunText() {
    if (IS_PREVIEW) return "预览模式 · 不计时";
    var hm = NOW.hhmm.split(":"), cur = (+hm[0]) * 60 + (+hm[1]);
    var left = 480 - cur; if (left <= 0) left += 1440;
    return "内容重建窗口 · 每日 08:00（距 " + Math.floor(left / 60) + " 小时 " + (left % 60) + " 分）｜ 时间字段由浏览器实时重算";
  }

  /* 可选：打开页面时经公共只读代理捕获官方栏目新标题；失败不破坏页面 */
  function normTitle(s) { return String(s || "").replace(/[^\u4e00-\u9fa5a-zA-Z0-9]/g, "").toLowerCase(); }
  function loadLive() {
    try { LIVE_ITEMS = JSON.parse(localStorage.getItem(LIVE_KEY) || "[]") || []; } catch (e) { LIVE_ITEMS = []; }
  }
  function saveLive() {
    try { localStorage.setItem(LIVE_KEY, JSON.stringify(LIVE_ITEMS.slice(0, 40))); } catch (e) { /* 隐私模式忽略 */ }
  }
  function withTimeout(p, ms) {
    return new Promise(function (resolve) {
      var done = false;
      var timer = setTimeout(function () { if (!done) { done = true; resolve([]); } }, ms);
      p.then(function (v) { if (!done) { done = true; clearTimeout(timer); resolve(v); } },
        function () { if (!done) { done = true; clearTimeout(timer); resolve([]); } });
    });
  }
  function fetchOne(src) {
    var url = "https://r.jina.ai/" + src.url;
    return fetch(url).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.text();
    }).then(function (txt) {
      var found = [], re = /\[([^\]\n]{8,70})\]\((https?:\/\/[^\s)]+)\)/g, m;
      while ((m = re.exec(txt)) && found.length < 12) {
        var title = m[1].trim();
        if (!/公告|招聘|招考|考试|职位|公示|报名|遴选|选调/.test(title)) continue;
        if (/登录|注册|首页|更多|下载专区|专题专栏|网站地图/.test(title)) continue;
        found.push({ title: title, url: m[2], source: src.name });
      }
      return found;
    }).catch(function () { return []; });
  }
  function liveFetchTargets() {
    return (D.sources || []).filter(function (s) {
      return s.type === "官方" && s.url && /^https?:\/\//.test(s.url) &&
        /zp|zhaopin|klzp|sydw|rsj|hxw|hunan\.gov/.test(s.url);
    }).slice(0, 3);
  }
  function tryLiveFetch(btn) {
    if (typeof fetch !== "function") { btn.textContent = "当前环境不支持实时捕获"; return; }
    var targets = liveFetchTargets();
    if (!targets.length) { btn.textContent = "没有可用的官方栏目"; return; }
    btn.disabled = true; btn.textContent = "正在核对官方栏目…";
    Promise.all(targets.map(function (s) { return withTimeout(fetchOne(s), 9000); })).then(function (groups) {
      var known = feedData().map(function (x) { return normTitle(x.title); });
      var news = [], seen = {};
      groups.forEach(function (g) {
        g.forEach(function (it) {
          var k = normTitle(it.title);
          if (!k || k.length < 8 || seen[k]) return;
          seen[k] = 1;
          var dup = known.some(function (x) {
            return x && (x.indexOf(k) >= 0 || (k.length > 14 && k.indexOf(x) >= 0));
          });
          if (!dup) news.push(it);
        });
      });
      news = news.slice(0, 6);
      if (news.length) {
        news.forEach(function (it) {
          LIVE_ITEMS.unshift({
            id: "LIVE-" + Math.abs(it.url.length * 31 + news.indexOf(it)), type: "scan",
            typeLabel: "浏览器实时捕获", date: TODAY, time: shanghaiNow().hhmm,
            title: it.title,
            summary: "浏览器打开页面时经公共只读代理在官方栏目发现该条目。本站尚未核对岗位表、报名时间与专业要求，仅供参考，请点击原文核验。",
            why: "标题命中招考关键词，且未出现在当前页面数据中，可能是新发布的公告。",
            tip: "点击「查看原文」核对；确认为计算机 / 信息管理类岗位后，下一次重新生成页面会并入正式岗位库。",
            source: it.source, sourceUrl: it.url, sourceType: "官方", sourceCount: 1,
            score: 78, heatLabel: "时效分", isNew: true, needVerify: true,
            tags: ["浏览器实时捕获", "未经核验", "仅本机缓存"],
            kpis: [{ label: "捕获日期", value: TODAY }, { label: "核验状态", value: "待核对原文" }],
            detailLabel: "查看原文"
          });
        });
        saveLive(); renderFeedFilters(); renderFeed(); renderFeedStatus();
        btn.textContent = "新发现 " + news.length + " 条 · 已加入信息流";
      } else {
        btn.textContent = "未发现新标题 · 页面已是最新";
      }
      setTimeout(function () { btn.disabled = false; }, 1500);
    });
  }

  /* 页面开着跨过零点时，自动按新的一天重算并重渲染 */
  function startDayWatcher() {
    setInterval(function () {
      if (IS_PREVIEW) return;
      var n = shanghaiNow();
      if (n.date !== NOW.date) {
        NOW = n; TODAY = n.date; STALE = Math.max(0, dateDiff(SNAPSHOT, TODAY));
        SCH_CACHE = {}; applyDailyRefresh();
        renderHero(); renderBirthday(); renderCountdowns(); renderFeedStatus(); renderFeedFilters();
        renderFeed(); renderNotices(); renderPositions(); renderScanPanel();
      } else {
        NOW = n;
        var nx = $("fs-next"); if (nx) nx.textContent = nextRunText();
      }
    }, 60000);
  }
  function feedDateLabel(s) {
    if (!s) return "未标注";
    var p = String(s).split("-");
    return p.length >= 3 ? p[1] + " / " + p[2] : s;
  }
  function feedWeek(s) {
    var d = new Date(s + "T00:00:00");
    return isNaN(d.getTime()) ? "" : "周" + "日一二三四五六".charAt(d.getDay());
  }
  function feedGroupLabel(s) {
    var d = daysFrom(s);
    if (d === null) return "日期未标注";
    if (d === 0) return "今日";
    if (d === -1) return "昨日";
    if (d < 0 && d >= -7) return Math.abs(d) + " 天前";
    if (d > 0) return d + " 天后 · 未来节点";
    return "历史归档";
  }

  /* 顶部真实更新状态：数值来自 data/scan-log.json */
  function renderFeedStatus() {
    var f = D.feed || {}, s = f.lastScan || {}, results = s.results || [];
    var when = s.time || D.meta.snapshotDate || "—";
    var schedToday = liveScheduleItems().filter(function (x) { return x.date === TODAY; }).length;
    var lvl = STALE <= 1 ? "ok" : STALE <= 7 ? "warn" : "bad";
    el("feed-status",
      '<div class="fs-main">' +
        '<div class="fs-pulse"><i></i><span>最近一次实际扫描</span></div>' +
        '<div class="fs-when">' + esc(when) + '</div>' +
        '<div class="fs-note">每日 08:00 扫描权威信源；公告线索已按授权直接发布为招考条目，并附原文链接供核对。页面时间字段由浏览器每天自动重算</div>' +
      '</div>' +
      '<div class="fs-metrics">' +
        '<div class="fs-metric"><b>' + esc(String(s.targets || 0)) + '</b><span>扫描信源</span></div>' +
        '<div class="fs-metric"><b>' + esc(String(s.ok || 0)) + '</b><span>抓取成功</span></div>' +
        '<div class="fs-metric"><b>' + esc(String(s.newCandidates || 0)) + '</b><span>本次新线索</span></div>' +
        '<div class="fs-metric"><b>' + esc(String((f.total || 0) + liveScheduleItems().length)) + '</b><span>信息流条目</span></div>' +
        '<div class="fs-metric"><b>' + esc(String((f.newToday || 0) + schedToday)) + '</b><span>今日推送</span></div>' +
      '</div>' +
      '<div class="fs-fresh ' + lvl + '">' +
        '<div class="fsf-head"><i></i><b>零依赖自更新 · 今日已生效</b>' +
        '<span>按当前日期 ' + esc(TODAY) + '（Asia/Shanghai）实时计算' + (IS_PREVIEW ? ' · 预览模式' : '') + '</span></div>' +
        '<div class="fsf-grid">' +
          '<div><b>✓</b><span>倒计时 / 报名状态 / 日期分组 / 时间筛选：已按今天重算</span></div>' +
          '<div><b>✓</b><span>今日预排期日程：自动解锁 <b>' + schedToday + '</b> 条（备考日历，非实时公告）</span></div>' +
          '<div class="' + (STALE > 1 ? "hot" : "") + '"><b>' + (STALE > 1 ? "!" : "✓") + '</b>' +
            '<span>实时公告内容：快照 ' + esc(SNAPSHOT) + '，' +
            (STALE === 0 ? "今日已扫描、自动发布并重建" : "距今 " + STALE + " 天未重新生成（静态页不会自动抓取新公告）") + '</span></div>' +
        '</div>' +
      '</div>' +
      '<div class="fs-actions">' +
        '<button class="btn btn-ghost btn-sm" id="feed-scan-detail">查看扫描明细 →</button>' +
        '<button class="btn btn-ghost btn-sm" id="feed-how">自更新是怎么工作的 →</button>' +
        '<button class="btn btn-ghost btn-sm" id="feed-live">尝试实时捕获官方新公告</button>' +
        '<span class="fs-next" id="fs-next">' + esc(nextRunText()) + '</span>' +
      '</div>');
    var b = $("feed-scan-detail");
    if (b) b.addEventListener("click", function () {
      var rows = results.map(function (r) {
        return '<tr><td>' + esc(r.name) + '</td><td>' +
          (r.ok ? '<span class="ok-dot">●</span> 成功' : '<span class="bad-dot">●</span> 失败') + '</td>' +
          '<td>' + esc(String(r.candidates || 0)) + '</td><td>' + esc(String(r.new || 0)) + '</td>' +
          '<td>' + esc(r.ok ? "—" : (r.reason || "需人工核验")) + '</td></tr>';
      }).join("");
      openDrawer("信源扫描明细",
        '<div class="dw-section"><p>本次扫描 <b>' + esc(String(s.targets || 0)) + '</b> 个目标，成功 <b>' +
        esc(String(s.ok || 0)) + '</b> 个，失败 <b>' + esc(String(s.failed || 0)) +
        '</b> 个，新线索 <b>' + esc(String(s.newCandidates || 0)) + '</b> 条。时间：' + esc(when) + '</p></div>' +
        '<div class="dw-table-wrap"><table class="dw-table"><thead><tr><th>信源</th><th>状态</th><th>候选</th><th>新增</th><th>说明</th></tr></thead><tbody>' +
        rows + '</tbody></table></div>' +
        '<div class="dw-section"><p class="muted">失败目标不猜测内容，保留为「需人工核验」，下一轮扫描自动重试。</p></div>');
    });

    var how = $("feed-how");
    if (how) how.addEventListener("click", function () {
      openDrawer("零依赖自更新 · 能做什么与边界",
        '<div class="dw-section"><h4>先说清楚一个物理限制</h4>' +
        '<p>这个页面是一个<strong>静态文件</strong>。它不会自己改写自己：浏览器对网页只有读权限，' +
        '没法把抓到的内容写回托管平台上的 <code>index.html</code>；政务网站也不允许跨域读取（CORS）；' +
        '页面关闭时更没有任何代码在运行。所以<strong>「抓到新发布的公告正文」这一件事，' +
        '不可能由页面单独完成</strong>，必须有一个在你不打开网页时也在跑的外部计时器。</p></div>' +
        '<div class="dw-section"><h4>本页零依赖、每天自动完成的部分</h4>' +
        '<p>① 所有时间字段按 Asia/Shanghai 当天实时重算：倒计时 T-N 天、报名状态自动从「正在报名」' +
        '流转到「即将截止 / 已截止」、日期分组「今日 / 昨日 / N 天前」、近 7 天 / 30 天筛选、NEW 标记。</p>' +
        '<p>② 按日期自动解锁当天的<strong>预排期备考日程</strong>（每日考点轮换、每周主攻知识域、' +
        '月初核对报考清单、考务关键节点），全部在浏览器本地生成、不联网，并明确标注「非实时公告」。</p>' +
        '<p>③ 数据新鲜度可视化：显示内容快照距今多少天，过期会变黄 / 变红提示，不伪装成实时。</p>' +
        '<p>④ 页面开着跨过零点时自动重渲染；也可以用 <code>?as-of=2026-12-31</code> 预览任意一天。</p>' +
        '<p>⑤ 可选的「实时捕获」按钮：经公共只读代理读取官方栏目，发现新标题就插入信息流并' +
        '标注「未经核验」，结果缓存在本机浏览器；该通道可被限流，失败会静默降级，不影响其余功能。</p></div>' +
        '<div class="dw-section"><h4>要真正抓到新公告，最少需要什么</h4>' +
        '<p>不需要服务器、数据库、后端、API 密钥，也不需要你开机。只需要<strong>一个定时任务</strong>，' +
        '每天执行一次：</p>' +
        '<p><code>python3 scripts/update_data.py daily &amp;&amp; python3 scripts/build_data.py</code></p>' +
        '<p>它会扫描官方信源、把新线索写入 <code>inbox.json</code> 并自动发布为招考条目、更新快照日、重新生成 ' +
        '<code>index.html</code>，然后推回仓库 / 平台。GitHub Actions、Vercel Cron、' +
        'Cloudflare Workers Cron、平台自带的定时构建都可以，配置见随站附带的 ' +
        '<code>.github/workflows/daily.yml</code> 与 DEPLOY.md。</p></div>' +
        '<div class="dw-section"><p class="muted">公告线索按用户授权自动发布，条目保留原文链接；' +
        '报名时间、招录人数、岗位表等未采集字段一律留空，不编造岗位条件。</p></div>');
    });

    var live = $("feed-live");
    if (live) live.addEventListener("click", function () { tryLiveFetch(live); });
  }

  function renderFeedFilters() {
    var f = state.feed;
    el("feed-types", FEED_TYPES.map(function (t) {
      var n = t.v === "all" ? feedData().length : feedData().filter(function (x) { return x.type === t.v; }).length;
      return '<button class="fchip ' + (f.type === t.v ? "on" : "") + '" data-v="' + t.v + '">' +
        esc(t.l) + '<i>' + n + '</i></button>';
    }).join(""));
    el("feed-range", FEED_RANGES.map(function (t) {
      return '<button class="rchip ' + (f.range === t.v ? "on" : "") + '" data-v="' + t.v + '">' + esc(t.l) + '</button>';
    }).join(""));
    $("feed-sort").value = f.sort;
    $("feed-q").value = f.q;
  }

  function feedMatch(x) {
    var f = state.feed;
    if (f.type !== "all" && x.type !== f.type) return false;
    if (f.range !== "all") {
      var d = daysFrom(x.date), n = Number(f.range);
      if (d === null || d < -n) return false;
    }
    if (f.q) {
      var text = [x.title, x.summary, x.why, x.tip, x.source, (x.tags || []).join(" "),
        (x.kpis || []).map(function (k) { return k.label + k.value; }).join(" ")].join(" ").toLowerCase();
      if (text.indexOf(f.q.toLowerCase()) < 0) return false;
    }
    return true;
  }

  function feedCardHtml(x) {
    var cls = FEED_CLASS[x.type] || "n";
    var st = x.status ? (D.statusMap[x.status] || null) : null;
    var kpiHtml = (x.kpis || []).map(function (k) {
      return '<div class="fi-kpi"><span>' + esc(k.label) + '</span><b>' + esc(k.value) + '</b></div>';
    }).join("");
    var tags = (x.tags || []).map(function (t) { return '<span class="fi-tag">#' + esc(t) + '</span>'; }).join("");
    var srcLink = x.sourceUrl ? link(x.sourceUrl, "原文 ↗", "fi-link") : "";
    return '<article class="feed-item fi-' + cls + '" data-id="' + esc(x.id) + '">' +
      '<div class="fi-rail"><div class="fi-score"><b>' + esc(String(x.score || "")) + '</b>' +
        '<small>' + esc(x.heatLabel || "关注度") + '</small></div>' +
        '<div class="fi-date">' + esc(feedDateLabel(x.date)) + '</div></div>' +
      '<div class="fi-body">' +
        '<div class="fi-top">' +
          '<span class="fi-type ft-' + cls + '">' + esc(x.typeLabel) + '</span>' +
          (st ? '<span class="status ' + esc(st.tone) + '">' + esc(st.label) + '</span>' : "") +
          (x.isNew ? '<span class="fi-new">NEW</span>' : "") +
          (x.preranked ? '<span class="fi-prerank">预排期 · 非实时公告</span>' : "") +
          (x.needVerify ? '<span class="fi-verify">请核对官方原文</span>' : "") +
          (x.verifiedLabel ? '<span class="fi-verified">✓ ' + esc(x.verifiedLabel) + '</span>' : "") +
          (x.time ? '<span class="fi-clock">' + esc(x.time) + ' 捕获</span>' : "") +
        '</div>' +
        '<h3 class="fi-title">' + esc(x.title) + '</h3>' +
        (x.summary ? '<p class="fi-summary">' + esc(x.summary) + '</p>' : "") +
        (kpiHtml ? '<div class="fi-kpis">' + kpiHtml + '</div>' : "") +
        (x.why ? '<div class="fi-note fi-why"><b>为什么关注</b><span>' + esc(x.why) + '</span></div>' : "") +
        (x.know ? '<div class="fi-note fi-know"><b>必备知识储备</b><span>' + esc(x.know) + '</span></div>' : "") +
        (x.tip ? '<div class="fi-note fi-tip"><b>报考 / 备考提示</b><span>' + esc(x.tip) + '</span></div>' : "") +
        '<div class="fi-foot"><div class="fi-meta">' +
          '<span class="fi-src">' + esc(x.source || "—") + '</span>' +
          '<span class="fi-src-count">' + esc(String(x.sourceCount || 1)) + ' 个信源</span>' +
          (tags ? '<span class="fi-tags">' + tags + '</span>' : "") +
        '</div><div class="fi-actions">' +
          '<button class="fi-detail" type="button">' + esc(x.detailLabel || "查看详情") + ' →</button>' + srcLink +
        '</div></div>' +
      '</div></article>';
  }

  function openFeedItem(id) {
    var x = feedData().filter(function (i) { return i.id === id; })[0];
    if (!x) return;
    if (x.type === "schedule") {
      openDrawer("预排期日程 · 依据与边界",
        '<div class="dw-section"><p>' + esc(x.scheduleBasis || "") + '</p></div>' +
        '<div class="dw-section"><p><b>为什么今天有这条</b><br>' + esc(x.why || "") + '</p></div>' +
        '<div class="dw-section"><p><b>今天可以做什么</b><br>' + esc(x.tip || "") + '</p></div>' +
        '<div class="dw-section"><p class="muted">预排期日程由浏览器按日期本地生成，不联网、不需要后端，' +
        '也不会伪装成实时抓取的公告。实时招考信息请以「招考信息」板块的官方原文为准。</p></div>');
      return;
    }
    var ref = x.ref;
    if (!ref) { if (x.sourceUrl) window.open(x.sourceUrl, "_blank", "noopener,noreferrer"); return; }
    if (ref.kind === "notice") openNotice(ref.id);
    else if (ref.kind === "position") openPosition(ref.id);
    else if (ref.kind === "topic") openTopic(ref.id);
    else if (ref.kind === "anchor") {
      var n = $(ref.id);
      if (n) {
        var host = n.closest ? n.closest("section") : null;
        var v = host ? host.id : ref.id;
        setView(VIEWS.indexOf(v) >= 0 ? v : "sources", { anchor: ref.id });
      }
    }
  }

  function bindFeedCards() {
    Array.prototype.forEach.call(document.querySelectorAll("#feed-stream .feed-item"), function (n) {
      n.addEventListener("click", function (e) {
        if (e.target.closest && e.target.closest("a")) return;
        openFeedItem(n.getAttribute("data-id"));
      });
    });
  }

  function renderFeed() {
    var f = state.feed;
    var items = feedData().filter(feedMatch);
    if (!feedData().length) {
      el("feed-stream", '<p class="empty">信息流数据未生成，请运行 python3 scripts/build_data.py。</p>');
      return;
    }
    if (f.sort === "score") {
      items = items.slice().sort(function (a, b) { return (b.score || 0) - (a.score || 0); });
    } else {
      items = items.slice().sort(function (a, b) {
        return String(b.date).localeCompare(String(a.date)) || (b.score || 0) - (a.score || 0);
      });
    }
    var shown = items.slice(0, f.limit), html = "";
    if (f.sort === "date") {
      var lastDate = null;
      shown.forEach(function (x) {
        if (x.date !== lastDate) {
          lastDate = x.date;
          var count = items.filter(function (y) { return y.date === x.date; }).length;
          html += '<div class="feed-date"><div class="fd-left"><span class="fd-day">' + esc(feedDateLabel(x.date)) + '</span>' +
            '<span class="fd-week">' + esc(x.date) + ' · ' + esc(feedWeek(x.date)) + '</span></div>' +
            '<span class="fd-tag ' + (x.date === TODAY ? "today" : "") + '">' + esc(feedGroupLabel(x.date)) + '</span>' +
            '<div class="fd-line"></div><span class="fd-count">' + count + ' 条</span></div>';
        }
        html += feedCardHtml(x);
      });
    } else {
      html += '<div class="feed-date"><div class="fd-left"><span class="fd-day">热度榜</span>' +
        '<span class="fd-week">按关注度由高到低</span></div><div class="fd-line"></div>' +
        '<span class="fd-count">' + shown.length + ' 条</span></div>';
      html += shown.map(feedCardHtml).join("");
    }
    el("feed-stream", html);
    $("feed-empty").hidden = items.length > 0;
    $("feed-more").hidden = shown.length >= items.length;
    var byType = {};
    items.forEach(function (x) { byType[x.type] = (byType[x.type] || 0) + 1; });
    el("feed-summary", '共 <b>' + items.length + '</b> 条 · 已显示 ' + shown.length + ' 条' +
      (f.q ? ' · 关键词「' + esc(f.q) + '」' : "") + ' <span class="fs-sep">|</span> ' +
      Object.keys(byType).map(function (k) {
        return esc((D.feed.typeLabels || {})[k] || k) + ' ' + byType[k];
      }).join(' · '));
    bindFeedCards();
  }

  function bindFeedEvents() {
    $("feed-types").addEventListener("click", function (e) {
      var b = e.target.closest(".fchip"); if (!b) return;
      state.feed.type = b.getAttribute("data-v"); state.feed.limit = 24;
      renderFeedFilters(); renderFeed();
    });
    $("feed-range").addEventListener("click", function (e) {
      var b = e.target.closest(".rchip"); if (!b) return;
      state.feed.range = b.getAttribute("data-v"); state.feed.limit = 24;
      renderFeedFilters(); renderFeed();
    });
    $("feed-sort").addEventListener("change", function (e) {
      state.feed.sort = e.target.value; state.feed.limit = 24; renderFeed();
    });
    $("feed-q").addEventListener("input", function (e) {
      state.feed.q = e.target.value.trim(); state.feed.limit = 24; renderFeed();
    });
    $("feed-more").addEventListener("click", function () { state.feed.limit += 24; renderFeed(); });
  }

  function renderUpdateLog() {
    var logs = (D.feed && D.feed.updateLog) || [];
    var rows = logs.map(function (l, i) {
      return '<div class="ul-row"><span class="ul-dot ' + (i === 0 ? "now" : "") + '"></span>' +
        '<div class="ul-time">' + esc(l.time || "—") + '</div>' +
        '<div class="ul-mode">' + (l.mode === "weekly" ? "每周扫描" : "每日扫描") + '</div>' +
        '<div class="ul-desc">' + esc(String(l.targets || 0)) + ' 个信源 · 成功 ' + esc(String(l.ok || 0)) +
        ' · 失败 ' + esc(String(l.failed || 0)) + ' · 新线索 ' + esc(String(l.newCandidates || 0)) + ' 条</div></div>';
    }).join("");
    el("update-log",
      '<div class="ul-head"><h3 class="subhead">更新日志 <small>每次扫描都留痕，抓取失败不编造内容</small></h3>' +
      '<span class="ul-note">每日 08:00 · 每周一 09:00（Asia/Shanghai）</span></div>' +
      '<div class="ul-list">' + (rows || '<p class="muted">暂无扫描记录，运行 python3 scripts/update_data.py daily 后会在此显示。</p>') + '</div>');
  }

  /* ---------------- notices ---------------- */
  function renderLocalCoverage() {
    var box = $("local-coverage");
    if (!box) return;
    var local = D.notices.filter(function (n) { return n.cityLocal; });
    if (!local.length) { box.hidden = true; return; }
    var ds = uniq(local.map(function (n) { return n.district || "市直"; })).filter(Boolean);
    box.hidden = false;
    el("local-coverage",
      '<b>长沙本市已覆盖</b>' +
      '<span>已接入 ' + D.sources.filter(function (s) { return s.local; }).length +
      ' 个本市官方栏目 · 覆盖 ' + ds.length + ' 类地域 · ' + local.length + ' 条本市公告</span>' +
      '<span class="lc-d">' + esc(ds.join(" · ")) + '</span>' +
      '<button type="button" class="chip" id="lc-only">只看本市 →</button>');
    $("lc-only").addEventListener("click", function () {
      state.notices.region = "csLocal";
      Array.prototype.forEach.call(document.querySelectorAll("#notice-filters .chip[data-key='region']"), function (x) {
        x.classList.toggle("on", x.getAttribute("data-value") === "csLocal");
      });
      renderNotices();
      var sec = document.getElementById("notices");
      if (sec && sec.scrollIntoView) sec.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  }
  function renderScopeNote() {
    var sn = $("scope-note");
    if (!sn || !D.meta || !D.meta.scopeNote) return;
    sn.hidden = false;
    el("scope-note", '<b>收录范围</b><span>' + esc(D.meta.scopeNote) + "</span>");
  }
  /* 岗位库 / 热议考点的更新节奏：由 meta 驱动，避免页面写死「每日 08:00 更新」却实际不更新 */
  function renderRhythm() {
    var m = D.meta || {}, tr = $("topic-rhythm"), pr = $("position-rhythm");
    if (tr) {
      tr.textContent = "每日 08:00 增量 · 每周一 09:00 全量重算" +
        (m.hotTopicsUpdatedAt ? " · 最近更新 " + m.hotTopicsUpdatedAt : "");
    }
    if (pr && m.positionsCron) {
      pr.hidden = false;
      el("position-rhythm", '<b>岗位库更新节奏</b><span>' + esc(m.positionsCron) +
        (m.positionsUpdatedAt ? " · 最近同步 " + esc(m.positionsUpdatedAt) : "") +
        (m.positionsAutoTotal ? " · 已同步 " + m.positionsAutoTotal + " 条" : "") +
        "。" + esc(m.positionsNote || "") + "</span>");
    }
  }
  function renderNoticeFilters() {
    var f = state.notices;
    var cats = uniq(D.notices.map(function (n) { return n.category; }));
    el("notice-filters",
      filterRow("状态", "notices", "status", [{ v: "all", l: "全部" }].concat(
        ["open", "closing", "exam-soon", "upcoming", "closed", "exam-done", "archived"].map(function (k) { return { v: k, l: D.statusMap[k].label }; })), f.status) +
      filterRow("类别", "notices", "category", [{ v: "all", l: "全部" }].concat(cats.map(function (x) { return { v: x, l: x }; })), f.category) +
      filterRow("地区", "notices", "region", [
        { v: "all", l: "全部" },
        { v: "csLocal", l: "长沙本市 · " + D.notices.filter(function (n) { return n.cityLocal; }).length },
        { v: "长沙", l: "长沙（按标题）" },
        { v: "省直", l: "省直 / 全省" }
      ], f.region) +
      filterRow("专业", "notices", "it", [{ v: "all", l: "全部" }, { v: "yes", l: "计算机 / 信息管理友好" }], f.it) +
      '<div class="filter-search"><input type="search" id="notice-q" placeholder="搜索公告标题 / 单位 / 关键词" value="' + esc(f.q) + '"></div>'
    );
    $("notice-q").addEventListener("input", function (e) { state.notices.q = e.target.value.trim(); renderNotices(); });
    bindChips("notice-filters", renderNotices);
  }
  function noticeMatch(n) {
    var f = state.notices;
    if (f.status !== "all" && n.status !== f.status) return false;
    if (f.category !== "all" && n.category !== f.category) return false;
    if (f.region === "csLocal" && !n.cityLocal) return false;
    if (f.region === "长沙" && n.region.indexOf("长沙") < 0) return false;
    if (f.region === "省直" && !(n.region.indexOf("省直") >= 0 || n.region.indexOf("全省") >= 0 || n.region.indexOf("湖南") >= 0)) return false;
    if (f.it === "yes" && !n.itFriendly) return false;
    if (f.q) {
      var hay = [n.title, n.org, n.summary, n.majorHighlight, (n.tags || []).join(" ")].join(" ").toLowerCase();
      if (hay.indexOf(f.q.toLowerCase()) < 0) return false;
    }
    return true;
  }
  function renderNotices() {
    var list = D.notices.filter(noticeMatch).sort(sortByStatus);
    el("notice-count", list.length + " / " + D.notices.length + " 条");
    $("notice-empty").hidden = list.length > 0;
    el("notice-list", list.map(function (n) {
      var tone = (D.statusMap[n.status] || {}).tone;
      var atts = n.attachments || [];
      var parsedJobs = atts.reduce(function (s, a) { return s + (a.parsed || 0); }, 0);
      return '<article class="notice-card ' + (tone === "open" ? "is-open" : tone === "urgent" ? "is-urgent" : "") + '" data-id="' + esc(n.id) + '">' +
        '<div class="nc-top">' + statusChip(n.status) +
          '<span class="nc-meta">' + (n.publishDate ? esc(n.publishDate) : "待发布") + " · " + esc(n.category) + "</span></div>" +
        '<h3 class="nc-title">' + esc(n.title) + "</h3>" +
        '<div class="nc-org">' + esc(n.org) + " · " + esc(n.region) + "</div>" +
        '<p class="nc-summary">' + esc(n.summary) + "</p>" +
        '<div class="nc-highlight"><b>专业信号 · </b>' + esc(n.majorHighlight) + "</div>" +
        '<div class="nc-foot">' + (n.tags || []).slice(0, atts.length ? 2 : 3).map(function (t) { return '<span class="tag">' + esc(t) + "</span>"; }).join("") +
          (atts.length ? '<span class="tag">附件 ' + atts.length + " 份</span>" : "") +
          (parsedJobs ? '<span class="tag">岗位表已解析 ' + parsedJobs + " 岗</span>" : "") +
          '<span class="nc-link">查看详情 →</span></div></article>';
    }).join(""));
    Array.prototype.forEach.call(document.querySelectorAll(".notice-card"), function (n) {
      n.addEventListener("click", function () { openNotice(n.getAttribute("data-id")); });
    });
  }

  /* ---------------- positions ---------------- */
  /* 学历归一化：把职位表里的杂散写法归到统一档位（岗位的最低学历要求） */
  function eduTier(p) {
    var s = String(p.education || "");
    if (s.indexOf("博士") >= 0) return 4;
    if (s.indexOf("硕士") >= 0 || (s.indexOf("研究生") >= 0 && s.indexOf("本科") < 0)) return 3;
    if (s.indexOf("本科") >= 0) return 2;
    if (s.indexOf("大专") >= 0 || s.indexOf("专科") >= 0) return 1;
    return 0; /* 不限 / 详见公告附件 / 空 */
  }
  var EDU_TIERS = [
    { v: "0", l: "不限 / 以附件为准" }, { v: "1", l: "大专可报" },
    { v: "2", l: "本科" }, { v: "3", l: "硕士" }, { v: "4", l: "博士" }
  ];
  var EDU_SHORT = ["不限", "大专", "本科", "硕士", "博士"];
  function eduOptions() {
    var cnt = {};
    D.positions.forEach(function (p) { cnt[eduTier(p)] = (cnt[eduTier(p)] || 0) + 1; });
    return [{ v: "all", l: "全部" }].concat(EDU_TIERS.map(function (t) {
      return { v: t.v, l: t.l + (cnt[t.v] ? " · " + cnt[t.v] : "") };
    }));
  }
  function renderPositionFilters() {
    var f = state.positions;
    el("position-filters",
      filterRow("学历", "positions", "edu", eduOptions(), f.edu) +
      filterRow("专业", "positions", "major", [{ v: "all", l: "全部" }, { v: "计算机类", l: "计算机类" }, { v: "信息管理类", l: "信息管理类" }, { v: "不限专业", l: "不限专业" }], f.major) +
      filterRow("状态", "positions", "status", [{ v: "all", l: "全部" }, { v: "open", l: "正在报名" }, { v: "closing", l: "即将截止" }, { v: "exam-soon", l: "即将笔试" }, { v: "closed", l: "已截止" }, { v: "exam-done", l: "笔试已结束" }, { v: "archived", l: "历史归档" }], f.status) +
      filterRow("类别", "positions", "category", [{ v: "all", l: "全部" }, { v: "公务员", l: "公务员" }, { v: "事业单位", l: "事业单位" }, { v: "编外/派遣", l: "编外 / 派遣" }], f.category) +
      '<div class="filter-search"><input type="search" id="position-q" placeholder="搜索单位 / 岗位 / 专业 / 城市" value="' + esc(f.q) + '"></div>'
    );
    $("position-q").addEventListener("input", function (e) { state.positions.q = e.target.value.trim(); state.positions.limit = 25; renderPositions(); });
    bindChips("position-filters", function () { state.positions.limit = 25; renderPositions(); });
    el("pos-legend",
      '<span><i style="background:var(--open)"></i>正在报名</span>' +
      '<span><i style="background:var(--brick)"></i>即将截止 / 笔试</span>' +
      '<span><i style="background:var(--gold-bright)"></i>预告</span>' +
      '<span><i style="background:var(--muted)"></i>已截止 / 笔试已结束 / 历史归档（用于岗位画像与 2027 预判）</span>');
  }
  function positionMatch(p) {
    var f = state.positions;
    if (f.edu !== "all" && String(eduTier(p)) !== f.edu) return false;
    if (f.major !== "all" && p.majorTag !== f.major) return false;
    if (f.status !== "all" && p.status !== f.status) return false;
    if (f.category !== "all" && p.category !== f.category) return false;
    if (f.q) {
      var hay = [p.org, p.title, p.major, p.region, p.batch, p.dept].join(" ").toLowerCase();
      if (hay.indexOf(f.q.toLowerCase()) < 0) return false;
    }
    return true;
  }
  function renderPositions() {
    var all = D.positions.filter(positionMatch).sort(function (a, b) {
      var d = rank(a.status) - rank(b.status);
      if (d) return d;
      var t = tagRank(a) - tagRank(b);
      if (t) return t;
      return String(b.deadline || "").localeCompare(String(a.deadline || ""));
    });
    var list = all.slice(0, state.positions.limit);
    el("position-count", all.length + " / " + D.positions.length + " 条");
    $("position-empty").hidden = all.length > 0;
    $("pos-more").hidden = list.length >= all.length;
    $("pos-more").textContent = "加载更多岗位 ↓（还有 " + (all.length - list.length) + " 条）";
    el("position-body", list.map(function (p) {
      return '<tr data-id="' + esc(p.id) + '">' +
        '<td>' + statusChip(p.status) + "</td>" +
        '<td><div class="pt-org">' + esc(p.title) + "</div><div class=\"pt-sub\">" + esc(p.org) + (p.dept ? " · " + esc(p.dept) : "") + "</div></td>" +
        '<td><div class="pt-major">' + esc(p.major) + "</div><div style=\"margin-top:4px\"><span class=\"major-tag " + esc(p.majorTag) + '\">' + esc(p.majorTag) + "</span></div></td>" +
        '<td><span class="edu-tag">' + EDU_SHORT[eduTier(p)] + '</span><span class="edu-raw">' + esc(p.education) + "</span></td>" +
        '<td class="pt-num">' + p.count + "</td>" +
        "<td>" + esc(p.region) + "</td>" +
        '<td class="pt-arrow">详情 →</td></tr>';
    }).join(""));
    Array.prototype.forEach.call(document.querySelectorAll("#position-body tr"), function (n) {
      n.addEventListener("click", function () { openPosition(n.getAttribute("data-id")); });
    });
  }
  $("pos-more").addEventListener("click", function () { state.positions.limit += 25; renderPositions(); });

  /* ---------------- topics ---------------- */
  function renderTopicFilters() {
    var cats = uniq(D.hotTopics.map(function (t) { return t.category; }));
    el("topic-filters", filterRow("模块", "topics", "cat", [{ v: "all", l: "全部" }].concat(cats.map(function (c) { return { v: c, l: c }; })), state.topics.cat));
    bindChips("topic-filters", renderTopics);
  }
  function renderTopics() {
    var list = D.hotTopics.filter(function (t) { return state.topics.cat === "all" || t.category === state.topics.cat; })
      .sort(function (a, b) { return b.heat - a.heat; });
    el("topic-count", list.length + " 个考点");
    el("topic-list", list.map(function (t) {
      return '<article class="topic-card" data-id="' + esc(t.id) + '" style="cursor:pointer">' +
        '<div class="tc-top"><span class="heat-badge">' + t.heat + "</span>" +
          '<span class="tc-cat">' + esc(t.category) + "</span>" +
          '<span class="tc-date">' + esc(t.publishedAt) + "</span></div>" +
        '<h3 class="tc-title">' + esc(t.title) + "</h3>" +
        '<div class="heat-bar"><i style="width:' + t.heat + '%"></i></div>' +
        '<p class="tc-why">' + esc(t.why) + "</p>" +
        '<div class="tc-points">' + t.points.slice(0, 4).map(function (p) { return '<span class="point-chip">' + esc(p) + "</span>"; }).join("") + "</div>" +
        '<div class="tc-action"><b>备考动作 · </b>' + esc(t.action) + "</div>" +
        '<div class="tc-sources">' + t.sources.slice(0, 3).map(function (s) {
          return '<div class="tc-src"><span class="src-type">' + esc(s.type) + "</span>" + link(s.url, s.name) + "</div>";
        }).join("") + '<div class="tc-src" style="color:var(--gold)">' + t.sourceCount + " 个信源 · 点击查看全部 →</div></div>" +
        "</article>";
    }).join(""));
    Array.prototype.forEach.call(document.querySelectorAll(".topic-card"), function (n) {
      n.addEventListener("click", function (e) { if (e.target.tagName === "A") return; openTopic(n.getAttribute("data-id")); });
    });
  }

  /* ---------------- knowledge ---------------- */
  function bar(label, val, max) {
    var pct = Math.max(3, Math.round(val / max * 100));
    return '<div class="bar-row"><div class="bar-label">' + esc(label) + '</div><div class="bar-val">' + val + "</div>" +
      '<div class="bar-track"><i style="width:' + pct + '%"></i></div></div>';
  }
  function renderKnowledge() {
    var s = D.stats;
    el("stats-panel", [
      { n: s.totalPositions.toLocaleString(), l: "官方职位表职位总数", d: "2026 湖南省考全量解析" },
      { n: s.itPositions.toLocaleString(), l: "计算机 / 信息相关口径职位", d: "招录 " + s.itRecruits.toLocaleString() + " 人", gold: true },
      { n: s.changshaProvincePositions, l: "长沙 + 省直 IT 口径职位", d: "招录 " + s.changshaProvinceRecruits + " 人", gold: true },
      { n: D.positions.length, l: "本站岗位库明细条目", d: "含 2027 国考与在招事业单位岗位" }
    ].map(function (x) {
      return '<div class="stat-box"><div class="n ' + (x.gold ? "gold" : "") + '">' + x.n + '</div><div class="l">' + esc(x.l) + '</div><div class="d">' + esc(x.d) + "</div></div>";
    }).join(""));

    var maxExam = Math.max.apply(null, s.exams.map(function (x) { return x.count; }));
    var maxWord = Math.max.apply(null, s.majorWords.map(function (x) { return x.count; }));
    el("stats-panel", $("stats-panel").innerHTML +
      '<div class="data-notes" style="grid-column:1/-1">' +
        '<div class="data-card"><h4>IT 口径岗位的笔试科目分布（前 8）</h4>' +
          s.exams.map(function (x) { return bar(x.name, x.count, maxExam); }).join("") +
          '<div class="data-source">来源：' + link(s.sourceUrl, "湖南省 2026 年考试录用公务员职位表（官方 xlsx）") + "</div></div>" +
        '<div class="data-card"><h4>专业要求高频词（前 14）</h4>' +
          s.majorWords.slice(0, 14).map(function (x) { return bar(x.name, x.count, maxWord); }).join("") +
          '<div class="data-source">学历分布：本科 ' + (s.education["大学本科"] || 0) + " · 研究生 " + (s.education["研究生"] || 0) + " · 专科 " + (s.education["大学专科"] || 0) +
          " ｜ 要求中共党员 " + s.politicsInOther + " 个职位 ｜ 5 年最低服务年限 " + (s.service["5年"] || 0) + " 个职位</div></div>" +
      "</div>");

    el("domain-grid", D.knowledge.domains.map(function (d) {
      var col = { gold: "var(--gold-bright)", brick: "var(--brick)", teal: "var(--teal)", blue: "var(--blue)", purple: "var(--purple)", green: "var(--green)" }[d.color] || "var(--gold-bright)";
      return '<article class="domain-card"><div class="dc-head"><div class="dc-icon" style="color:' + col + '">' + esc(d.icon) + '</div><div class="dc-name">' + esc(d.name) + "</div></div>" +
        '<div class="dc-weights"><div class="w-item gwy"><span>公务员 ' + d.weightGwy + '%</span><div class="w-track"><i style="width:' + d.weightGwy * 3 + '%"></i></div></div>' +
        '<div class="w-item sydw"><span>事业单位 ' + d.weightSydw + '%</span><div class="w-track"><i style="width:' + d.weightSydw * 3 + '%"></i></div></div></div>' +
        '<p class="dc-desc">' + esc(d.desc) + "</p>" +
        '<div class="dc-topics">' + d.topics.map(function (t) { return "<span>" + esc(t) + "</span>"; }).join("") + "</div>" +
        '<div class="dc-foot"><b>对应岗位：</b>' + esc(d.posts) + "<br><b>依据：</b>" + esc(d.evidence) + "</div></article>";
    }).join(""));

    el("required-grid", Object.keys(D.knowledge.requiredByTag).map(function (k) {
      return '<div class="req-card"><h4><span class="major-tag ' + esc(k) + '">' + esc(k) + "</span> 必备知识储备</h4><ul>" +
        D.knowledge.requiredByTag[k].map(function (x) { return "<li>" + esc(x) + "</li>"; }).join("") + "</ul></div>";
    }).join(""));

    el("path-grid", D.knowledge.paths.map(function (p, i) {
      return '<div class="path-card"><div class="path-num">0' + (i + 1) + '</div><h4>' + esc(p.phase) + '</h4><div class="path-dur">' + esc(p.duration) + "</div><ul>" +
        p.items.map(function (x) { return "<li>" + esc(x) + "</li>"; }).join("") + "</ul></div>";
    }).join(""));

    el("profile-grid", D.knowledge.roleProfiles.map(function (p) {
      return '<div class="profile-card"><h4>' + esc(p.name) + '</h4><div class="p-data">' + esc(p.data) + '</div><div class="p-adv">' + esc(p.advice) + "</div></div>";
    }).join(""));
  }

  /* ---------------- skill ---------------- */
  function renderSkill() {
    var k = D.skill;
    $("skill-version").textContent = k.version;
    $("skill-updated").textContent = "最近周更 " + (k.updatedAt || "—") +
      " · 数据快照 " + ((D.meta && D.meta.skillSnapshotDate) || k.updatedAt || "—") +
      " · 每周一 09:00 自动更新（Asia/Shanghai）";
    $("skill-title").textContent = k.title;
    $("skill-summary").textContent = k.summary;
    $("skill-install-cmd").textContent = "unzip changsha-gongkao-qa.zip -d ~/.codebuddy/skills/ && 重启 agent";
    // 单文件构建版已把 zip 内联成 data URI，不能再被相对路径覆盖
    if (document.documentElement.getAttribute("data-build") !== "single-file") {
      $("skill-download").href = k.zipPath;
    }
    el("skill-triggers", k.triggers.map(function (t) { return "<span>" + esc(t) + "</span>"; }).join(""));
    el("skill-changelog", k.changelog.map(function (c) {
      return '<div class="log-item"><div class="log-meta">' + esc(c.date) + " · v" + esc(c.version) + "</div><p>" + esc(c.note) + "</p></div>";
    }).join(""));
    el("skill-caps", k.capabilities.map(function (c) { return "<li>" + esc(c) + "</li>"; }).join(""));
    el("skill-files", k.files.map(function (f) {
      return '<div class="file-item"><div class="fname">' + esc(f.name) + '</div><div class="fdesc">' + esc(f.desc) + "</div></div>";
    }).join(""));
    el("faq-grid", D.faq.map(function (f) {
      return '<div class="faq-item"><p class="faq-q">' + esc(f.q) + '</p><p class="faq-a">' + esc(f.a) + "</p></div>";
    }).join(""));
  }

  /* ---------------- sources ---------------- */
  function renderSourceFilters() {
    var types = uniq(D.sources.map(function (s) { return s.type; }));
    var localN = D.sources.filter(function (s) { return s.local; }).length;
    el("source-filters",
      filterRow("范围", "sources", "scope", [
        { v: "all", l: "全部" },
        { v: "local", l: "长沙本市 · " + localN },
        { v: "prov", l: "省级及以上" }
      ], state.sources.scope) +
      filterRow("类型", "sources", "type", [{ v: "all", l: "全部" }].concat(types.map(function (t) { return { v: t, l: t }; })), state.sources.type));
    bindChips("source-filters", renderSources);
  }
  function renderSources() {
    var list = D.sources.filter(function (s) {
      if (state.sources.scope === "local" && !s.local) return false;
      if (state.sources.scope === "prov" && s.local) return false;
      return state.sources.type === "all" || s.type === state.sources.type;
    });
    el("source-count", list.length + " / " + D.sources.length + " 个");
    var short = { "官方": "GOV", "官方大纲": "DOC", "官方职位表": "XLS", "机构": "ORG", "社媒": "SOC", "真题": "Q", "职位表转录": "DB", "官方辟谣": "SAFE" };
    el("source-list", list.map(function (s) {
      return '<div class="source-item"><div class="src-icon ' + esc(s.type) + '">' + esc(short[s.type] || "SRC") + "</div>" +
        '<div class="src-body"><div class="src-name">' + link(s.url, s.name) + '<span class="src-auth">' + esc(s.authority) + "</span></div>" +
        '<div class="src-usage">' + esc(s.usage) + "</div>" +
        '<div class="src-bottom"><span>类型 <b>' + esc(s.type) + "</b></span><span>用于板块 <b>" + esc(s.section) + "</b></span><span>扫描 <b>" + esc(s.freq) + "</b></span></div></div></div>";
    }).join(""));
  }

  /* ---------------- 官方辟谣 / 防骗提醒 ---------------- */
  function renderFeedSafety() {
    var box = $("feed-safety");
    if (!box) return;
    var list = D.antiFraud || [];
    if (!list.length) { box.hidden = true; return; }
    var top = list.slice().sort(function (a, b) {
      return String(b.date).localeCompare(String(a.date));
    }).slice(0, 2);
    box.hidden = false;
    el("feed-safety",
      '<div class="sf-icon" aria-hidden="true">!</div>' +
      '<div class="sf-body"><div class="sf-title">官方防骗提醒 · 共 ' + list.length + ' 条已核验来源</div>' +
        '<div class="sf-lines">' + top.map(function (a) {
          return '<div class="sf-line">' + esc(a.date) + ' · ' + esc(a.org) + '：' + esc(a.title) + '</div>';
        }).join("") + '</div></div>' +
      '<button class="sf-btn" type="button" id="sf-go">查看全部 →</button>');
    $("sf-go").addEventListener("click", function () {
      setView("sources", { anchor: "anti-fraud" });
    });
  }

  function renderAntiFraud() {
    var list = D.antiFraud || [];
    el("af-intro", (D.meta && D.meta.antiFraudIntro) || "");
    el("af-count", list.length + " 条");
    var chk = D.antiFraudCheck;
    var pend = (D.scanSummary && D.scanSummary.antiFraudPending) || 0;
    var status = chk
      ? '<span class="af-ok">✓ ' + chk.ok + ' / ' + chk.total + ' 条原文链接可访问</span>' +
        '<span class="af-when">最近巡检 ' + esc(chk.checkedAt) + '</span>'
      : '<span class="af-when">尚未执行链接巡检（运行 python3 scripts/update_data.py daily 后生成）</span>';
    if (pend) status += '<span class="af-pending">' + pend + ' 条辟谣线索在人工核对池</span>';
    el("af-status", status);

    el("af-list", list.map(function (a) {
      var links = (a.sourceUrl ? link(a.sourceUrl, "原文 ↗", "af-link") : "") +
        (a.officialUrl ? link(a.officialUrl, "官方主站 ↗", "af-link") : "");
      return '<article class="af-card">' +
        '<div class="af-top"><span class="af-level lv-' + esc(a.level) + '">' + esc(a.level) + ' 级</span>' +
          '<span class="af-cat">' + esc(a.category) + '</span>' +
          '<span class="af-date">' + esc(a.date) + '</span></div>' +
        '<h4 class="af-title">' + esc(a.title) + '</h4>' +
        '<div class="af-org">' + esc(a.org) + (a.dateNote ? ' · ' + esc(a.dateNote) : '') + '</div>' +
        (a.levelNote ? '<div class="af-levelnote">' + esc(a.levelNote) + '</div>' : "") +
        (a.risk ? '<div class="af-risk"><b>风险</b>' + esc(a.risk) + '</div>' : "") +
        (a.summary ? '<p class="af-summary">' + esc(a.summary) + '</p>' : "") +
        (a.advice ? '<div class="af-advice"><b>怎么做</b>' + esc(a.advice) + '</div>' : "") +
        '<div class="af-foot"><span class="af-src">' + esc(a.sourceName) + '</span>' +
          '<span class="af-verified">✓ ' + esc(a.verifiedNote) + '</span>' + links + '</div>' +
      '</article>';
    }).join(""));

    var cl = D.antiFraudChecklist || [];
    el("af-checklist", '<h4 class="subhead">辨伪清单 · 新增信源前的准入检查</h4>' +
      '<div class="af-cl-grid">' + cl.map(function (x, i) {
        return '<div class="af-cl"><span class="af-cl-n">' + String(i + 1).padStart(2, "0") + '</span>' +
          '<div><b>' + esc(x.title) + '</b><p>' + esc(x.desc) + '</p></div></div>';
      }).join("") + '</div>');
  }

  /* ---------------- scan panel ---------------- */
  function renderScanPanel() {
    var s = D.scanSummary;
    if (!s || !s.lastScan) {
      el("scan-panel", '<div class="scan-head"><span class="scan-live">扫描器已就绪</span><span class="muted">运行 <code>python3 scripts/update_data.py daily</code> 生成首次扫描记录</span></div>');
      return;
    }
    var l = s.lastScan;
    var html = '<div class="scan-head">' +
      '<span class="scan-live"><i></i> 最近一次实际扫描</span>' +
      '<span class="muted">' + esc(l.time) + " · " + esc(l.mode === "daily" ? "每日任务" : "每周任务") + "</span></div>" +
      '<div class="scan-metrics">' +
        '<div><b>' + l.targets + "</b><span>扫描目标</span></div>" +
        '<div><b>' + l.ok + "</b><span>成功抓取</span></div>" +
        '<div><b>' + l.failed + "</b><span>失败 / 人工核验</span></div>" +
        '<div class="gold"><b>' + l.newCandidates + "</b><span>新增线索</span></div>" +
      "</div>" +
      ((l.cityTargets || 0) ? '<p class="muted" style="font-size:11.5px;margin:0 0 12px">长沙本市：' +
        esc(String(l.cityOk || 0)) + " / " + esc(String(l.cityTargets || 0)) + " 个官方栏目抓取成功 · 本轮新增 " +
        esc(String(l.cityNew || 0)) + " 条 · 累计本市公告 " + esc(String(s.cityLocalTotal || 0)) + " 条</p>" : "") +
      (s.pending.length ? '<div class="scan-list-title">最近自动发布的公告（前 ' + s.pending.length + " 条 / 共 " + s.pendingTotal + " 条）" +
        '<span class="muted">· 请点原文核对报考条件</span></div>' +
        '<div class="scan-list">' + s.pending.map(function (p) {
          return '<div class="scan-item">' +
            '<span class="scan-date">' + esc(p.date || "待核") + "</span>" +
            link(p.url, p.title, "scan-link") +
            (p.local ? '<span class="tag">长沙本市</span>' : "") +
            '<span class="scan-src">' + esc(p.source) + "</span></div>";
        }).join("") + "</div>" : "");
    el("scan-panel", html);
  }

  /* ---------------- detail: notice ---------------- */
  function openNotice(id) {
    var n = D.notices.find(function (x) { return x.id === id; });
    if (!n) return;
    var related = D.positions.filter(function (p) { return p.noticeId === id; });
    var cells = [
      ["招录规模", (n.recruits ? n.recruits + " 人" : "待公布") + (n.positions ? " / " + n.positions + " 个职位" : "")],
      ["报名时间", [n.applyStart, n.applyEnd].filter(Boolean).join(" → ") || "待公布"],
      ["笔试 / 考核", n.examDate],
      ["地区 / 类别", n.region + " · " + n.category],
      ["笔试科目", n.examSubjects],
      ["报名方式", n.applyMethod],
      ["发布日期", n.publishDate || "待发布"],
      ["信源类型", n.sourceType]
    ];
    var html = '<h2 class="dw-title">' + esc(n.title) + "</h2>" +
      '<div class="dw-meta">' + statusChip(n.status) + (n.tags || []).map(function (t) { return '<span class="tag">' + esc(t) + "</span>"; }).join("") + "</div>" +
      '<div class="dw-section"><h4>公告要点</h4><p>' + esc(n.summary) + "</p></div>" +
      '<div class="dw-section"><h4>专业信号（计算机 / 信息管理类）</h4><div class="dw-major">' + esc(n.majorHighlight) + "</div></div>" +
      '<div class="dw-section"><h4>关键字段</h4><div class="dw-grid">' +
        cells.map(function (c) { return '<div class="dw-cell"><div class="k">' + esc(c[0]) + '</div><div class="v">' + esc(c[1]) + "</div></div>"; }).join("") +
      "</div></div>" +
      '<div class="dw-section"><h4>报考提示</h4><div class="dw-tip">' + esc(n.tip) + "</div></div>" +
      '<div class="dw-section"><h4>官方 / 原始信源</h4><div class="dw-links">' +
        link(n.sourceUrl, n.sourceName, "dw-link") +
        (n.extraSources || []).map(function (s) { return link(s.url, s.name, "dw-link"); }).join("") +
      "</div></div>" +
      (n.attachments && n.attachments.length ?
        '<div class="dw-section"><h4>官方附件（' + n.attachments.length + ' 份）</h4><div class="dw-links">' +
          n.attachments.map(function (a) {
            var label = a.name + "（" + String(a.ext || "").toUpperCase() +
              (a.parsed ? " · 已解析 " + a.parsed + " 岗" : "") + "）" +
              (a.note ? " · " + String(a.note).slice(0, 46) : "");
            return link(a.url, label, "dw-link");
          }).join("") +
        '</div><p class="muted" style="font-size:11.5px;margin:8px 0 0">' +
          '附件链接来自公告详情页，点击可下载官方原文；xls / et / doc / pdf / zip 等格式只登记链接，不猜测内容。' +
        "</p></div>" : "") +
      (related.length ? '<div class="dw-section"><h4>关联岗位（' + related.length + " 条）</h4><div class=\"dw-pos-list\">" +
        related.slice(0, 14).map(function (p) {
          return '<div class="dw-pos" data-pid="' + esc(p.id) + '"><div class="p1">' + esc(p.title) + " · " + esc(p.org) + '</div><div class="p2">' + esc(p.majorTag) + " · " + esc(p.education) + " · " + p.count + " 人</div></div>";
        }).join("") + (related.length > 14 ? '<div class="muted">仅显示前 14 条，可在岗位库中按公告筛选查看全部。</div>' : "") + "</div></div>" : "") +
      '<div class="dw-section"><p class="muted">' + esc(D.meta.disclaimer) + "</p></div>";
    openDrawer("招考公告 · 详情", html);
    Array.prototype.forEach.call($("drawer-body").querySelectorAll(".dw-pos"), function (node) {
      node.addEventListener("click", function () { openPosition(node.getAttribute("data-pid")); });
    });
  }

  /* ---------------- detail: position ---------------- */
  function openPosition(id) {
    var p = D.positions.find(function (x) { return x.id === id; });
    if (!p) return;
    var cells = [
      ["所属公告", p.batch], ["考区 / 层级", p.region + " · " + p.level],
      ["岗位代码", p.id], ["招录人数", p.count + " 人"],
      ["最低学历", p.education], ["学位要求", p.degree],
      ["最高年龄", p.age], ["报考身份", p.identity],
      ["基层工作年限", p.experience], ["性别要求", p.gender],
      ["户籍要求", p.household], ["职业资格 / 证书", p.certificate],
      ["笔试 / 考核科目", p.exam], ["最低服务年限", p.service],
      ["开考比例", p.ratio], ["体能测评", p.physical],
      ["体检标准", p.health], ["报名截止", p.deadline],
      ["报名方式", p.apply], ["咨询电话 / 邮箱", p.phone]
    ];
    var req = D.knowledge.requiredByTag[p.majorTag] || D.knowledge.requiredByTag["不限专业"];
    var html = '<h2 class="dw-title">' + esc(p.title) + "</h2>" +
      '<div class="dw-meta">' + statusChip(p.status) + '<span class="major-tag ' + esc(p.majorTag) + '">' + esc(p.majorTag) + '</span><span class="tag">' + esc(p.category) + "</span></div>" +
      '<div class="dw-section"><p style="font-size:14px;color:var(--ink)"><b>' + esc(p.org) + "</b>" + (p.dept ? " · " + esc(p.dept) : "") + " · " + esc(p.region) + "</p></div>" +
      '<div class="dw-section"><h4>专业要求（原文）</h4><div class="dw-major">' + esc(p.major) + "</div></div>" +
      '<div class="dw-section"><h4>完整报考条件</h4><div class="dw-grid">' +
        cells.map(function (c) { return '<div class="dw-cell"><div class="k">' + esc(c[0]) + '</div><div class="v">' + esc(c[1]) + "</div></div>"; }).join("") +
      "</div></div>" +
      '<div class="dw-section"><h4>其他招录条件 / 说明</h4><p>' + esc(p.other || "无") + "</p></div>" +
      '<div class="dw-section"><h4>必备知识储备建议（按专业标签）</h4><div class="dw-req">' +
        req.map(function (x) { return "<span>" + esc(x) + "</span>"; }).join("") + "</div></div>" +
      '<div class="dw-section"><h4>数据来源</h4><div class="dw-links">' +
        link(p.sourceUrl, p.source, "dw-link") +
        (p.attachmentUrl ? link(p.attachmentUrl, "岗位表附件：" + (p.attachmentName || "下载官方附件"), "dw-link") : "") +
        (D.notices.find(function (n) { return n.id === p.noticeId; }) ? '<div class="dw-link" data-nid="' + esc(p.noticeId) + '" style="cursor:pointer">查看所属招考公告 →</div>' : "") +
      "</div></div>" +
      '<div class="dw-section"><p class="muted">' +
        (p.parsedFrom ? "本条目由官方岗位表附件自动解析，未识别的字段一律留白；" : "本条目字段来自官方职位表 / 公告，未做推测；") +
        esc(D.meta.disclaimer) + "</p></div>";
    openDrawer("岗位明细 · 详情", html);
    var back = $("drawer-body").querySelector("[data-nid]");
    if (back) back.addEventListener("click", function () { openNotice(back.getAttribute("data-nid")); });
  }

  /* ---------------- detail: topic ---------------- */
  function openTopic(id) {
    var t = D.hotTopics.find(function (x) { return x.id === id; });
    if (!t) return;
    var html = '<h2 class="dw-title">' + esc(t.title) + "</h2>" +
      '<div class="dw-meta"><span class="heat-badge">热度 ' + t.heat + '</span><span class="tc-cat">' + esc(t.category) + '</span><span class="tag">' + esc(t.examType) + '</span><span class="tag">' + esc(t.publishedAt) + "</span></div>" +
      '<div class="dw-section"><h4>为什么可能考</h4><p>' + esc(t.why) + "</p></div>" +
      '<div class="dw-section"><h4>关键考点</h4><ul class="dw-list">' + t.points.map(function (x) { return "<li>" + esc(x) + "</li>"; }).join("") + "</ul></div>" +
      '<div class="dw-section"><h4>备考动作</h4><div class="dw-tip">' + esc(t.action) + "</div></div>" +
      '<div class="dw-section"><h4>关联真题年份</h4><div class="dw-req">' + t.relatedYears.map(function (y) { return "<span>" + esc(y) + "</span>"; }).join("") + "</div></div>" +
      '<div class="dw-section"><h4>聚合信源（' + t.sources.length + "）</h4><div class=\"dw-links\">" +
        t.sources.map(function (s) { return link(s.url, "[" + s.type + "] " + s.name, "dw-link"); }).join("") +
      "</div></div>" +
      '<div class="dw-section"><p class="muted">热度为本站依据信源数量、时效性与真题命中情况的估算值，不代表官方难度或概率。机构与社媒内容仅作线索，请回溯原文核验。</p></div>';
    openDrawer("热议考点 · 详情", html);
  }

  /* ---------------- global search ---------------- */
  function closeSearch() { $("searchbar").hidden = true; }
  function buildIndex() {
    var idx = [];
    D.notices.forEach(function (n) { idx.push({ kind: "公告", title: n.title, sub: n.org + " · " + n.category, text: [n.title, n.org, n.summary, n.majorHighlight, (n.tags || []).join(" ")].join(" "), act: function () { setView("notices", { noScroll: true }); openNotice(n.id); } }); });
    D.positions.forEach(function (p) { idx.push({ kind: "岗位", title: p.title + " · " + p.org, sub: p.majorTag + " · " + p.education + " · " + p.region, text: [p.title, p.org, p.major, p.region, p.batch].join(" "), act: function () { setView("positions", { noScroll: true }); openPosition(p.id); } }); });
    D.hotTopics.forEach(function (t) { idx.push({ kind: "考点", title: t.title, sub: t.category + " · 热度 " + t.heat, text: [t.title, t.why, (t.points || []).join(" ")].join(" "), act: function () { setView("topics", { noScroll: true }); openTopic(t.id); } }); });
    D.sources.forEach(function (s) { idx.push({ kind: "信源", title: s.name, sub: s.type + " · " + s.freq, text: [s.name, s.usage].join(" "), act: function () { window.open(s.url, "_blank", "noopener,noreferrer"); } }); });
    return idx;
  }
  var INDEX = buildIndex();
  function runSearch(q) {
    q = (q || "").trim().toLowerCase();
    var box = $("search-results");
    if (!q) { box.innerHTML = '<div class="search-empty">输入关键词开始检索，例如：计算机、中南大学、申论、职测、国考、图情档</div>'; return; }
    var hits = INDEX.filter(function (i) { return i.text.toLowerCase().indexOf(q) >= 0; }).slice(0, 24);
    if (!hits.length) { box.innerHTML = '<div class="search-empty">没有匹配结果，换个关键词试试。</div>'; return; }
    box.innerHTML = hits.map(function (h, i) {
      return '<div class="search-result" data-i="' + i + '"><span class="sr-kind">' + esc(h.kind) + '</span><span class="sr-title">' + esc(h.title) + '</span><span class="sr-sub">' + esc(h.sub) + "</span></div>";
    }).join("");
    Array.prototype.forEach.call(box.querySelectorAll(".search-result"), function (n) {
      n.addEventListener("click", function () { closeSearch(); hits[Number(n.getAttribute("data-i"))].act(); });
    });
  }
  $("search-toggle").addEventListener("click", function () {
    var b = $("searchbar"); b.hidden = !b.hidden;
    if (!b.hidden) { $("search-input").focus(); runSearch($("search-input").value); }
  });
  $("search-close").addEventListener("click", closeSearch);
  $("search-input").addEventListener("input", function (e) { runSearch(e.target.value); });

  /* ---------------- 模块视图切换：左侧标签栏只显示当前板块 ---------------- */
  var VIEWS = ["feed", "notices", "positions", "topics", "knowledge", "skill", "sources"];
  var currentView = "feed";

  function setView(v, opts) {
    opts = opts || {};
    if (VIEWS.indexOf(v) < 0) v = "feed";
    currentView = v;
    VIEWS.forEach(function (id) {
      var n = $(id);
      if (n) n.hidden = (id !== v);
    });
    /* Hero 与关键节点条只在总览出现，其他视图直接进入内容，避免反复滚动 */
    ["hero", "countdown"].forEach(function (id) {
      var n = $(id); if (n) n.hidden = (v !== "feed");
    });
    Array.prototype.forEach.call(document.querySelectorAll(".sb-item"), function (b) {
      b.classList.toggle("on", b.getAttribute("data-view") === v && !b.getAttribute("data-anchor"));
    });
    if (!opts.fromHash && !opts.noHash) {
      try { history.replaceState(null, "", "#" + v); } catch (e) { /* file:// 下忽略 */ }
    }
    if (opts.anchor) {
      var t = $(opts.anchor);
      if (t) setTimeout(function () { t.scrollIntoView({ behavior: "smooth", block: "start" }); }, 60);
    } else if (!opts.noScroll) {
      window.scrollTo({ top: 0, behavior: "auto" });
    }
  }

  function onHash() {
    var h = (location.hash || "").replace(/^#/, "");
    if (VIEWS.indexOf(h) >= 0) setView(h, { fromHash: true });
    else if (h === "top" || h === "") window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function initSidebar() {
    var counts = {
      feed: feedData().length,
      notices: (D.notices || []).length,
      positions: (D.positions || []).length,
      topics: (D.hotTopics || []).length,
      knowledge: (((D.knowledge || {}).domains) || []).length,
      skill: (((D.skill || {}).files) || []).length || 1,
      sources: (D.sources || []).length
    };
    Array.prototype.forEach.call(document.querySelectorAll(".sb-count"), function (n) {
      var k = n.getAttribute("data-count");
      n.textContent = counts[k] === undefined ? "—" : counts[k];
    });
    var snap = $("sb-snapshot");
    if (snap) snap.textContent = "数据快照 " + D.meta.snapshotDate + " " + D.meta.snapshotTime;
    var sc = $("sb-source-count");
    if (sc) sc.textContent = counts.sources + " 个已登记信源";

    Array.prototype.forEach.call(document.querySelectorAll(".sb-item"), function (b) {
      b.addEventListener("click", function () {
        setView(b.getAttribute("data-view"), { anchor: b.getAttribute("data-anchor") || null });
      });
    });
    window.addEventListener("hashchange", onHash);
    var initial = (location.hash || "").replace(/^#/, "");
    setView(VIEWS.indexOf(initial) >= 0 ? initial : "feed", { fromHash: true, noScroll: true });
  }

  /* ---------------- birthday ---------------- */
  /* 农历十月廿五 → 阳历日期对照表（2026—2099，74 年）。
     生成方式：lunardate 0.2.2 的 LunarDate(y, 10, 25).toSolarDate()；
     再用 lunarcalendar 的 Converter.Lunar2Solar / Solar2Lunar 双向交叉验证，
     并做「阳历 → 农历」反向自洽校验，74 年零不一致。
     表内联于此：不依赖外部库、不需要每日重建、不受快照日影响。 */
  /* BEGIN LUNAR_1025_TABLE */
  var LUNAR_1025 = ["2026-12-03","2027-11-22","2028-12-10","2029-11-30","2030-11-20","2031-12-09","2032-11-27","2033-11-16","2034-12-05","2035-11-24","2036-12-12","2037-12-01","2038-11-21","2039-12-10","2040-11-29","2041-11-18","2042-12-07","2043-11-26","2044-12-13","2045-12-03","2046-11-22","2047-12-11","2048-11-30","2049-11-20","2050-12-08","2051-11-27","2052-12-15","2053-12-04","2054-11-24","2055-12-13","2056-12-01","2057-11-21","2058-12-10","2059-11-29","2060-11-17","2061-12-06","2062-11-25","2063-12-14","2064-12-03","2065-11-22","2066-12-11","2067-12-01","2068-11-19","2069-12-08","2070-11-27","2071-12-16","2072-12-04","2073-11-24","2074-12-13","2075-12-02","2076-11-21","2077-12-10","2078-11-29","2079-11-18","2080-12-05","2081-11-25","2082-12-14","2083-12-04","2084-11-22","2085-12-11","2086-11-30","2087-11-19","2088-12-07","2089-11-26","2090-12-15","2091-12-05","2092-11-24","2093-12-13","2094-12-02","2095-11-21","2096-12-09","2097-11-28","2098-11-17","2099-12-06"];
  /* END LUNAR_1025_TABLE */

  /* 顶部生日烟花：当天首次打开页面时播放 2 秒，烟花下方是祝福语。
     纯 canvas 粒子，不引入任何库；2 秒后自动淡出并隐藏，不占文档流。
     prefers-reduced-motion 下只显示祝福语，不播放粒子。 */
  var FW_PLAYED = "";
  var FW_DURATION = 2000;

  function launchBirthdayFireworks(dayKey) {
    var host = $("bd-fw"), canvas = $("bd-fw-canvas");
    if (!host || !canvas) return;
    if (FW_PLAYED === dayKey) return;          // 同一天只播一次，避免重复渲染叠加
    FW_PLAYED = dayKey;

    var reduced = !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
    var ctx = canvas.getContext ? canvas.getContext("2d") : null;
    var raf = 0, outTimer = 0, cleanTimer = 0, onResize = null, finished = false;

    host.classList.remove("is-out");
    host.hidden = false;
    requestAnimationFrame(function () { if (!finished) host.classList.add("is-on"); });

    function finish() {
      finished = true;
      cancelAnimationFrame(raf); clearTimeout(outTimer); clearTimeout(cleanTimer);
      if (onResize) window.removeEventListener("resize", onResize);
      host.classList.add("is-out");
      cleanTimer = setTimeout(function () {
        if (ctx) ctx.clearRect(0, 0, canvas.width, canvas.height);
        host.classList.remove("is-on", "is-out");
        host.hidden = true;
      }, 320);
    }
    outTimer = setTimeout(finish, FW_DURATION);
    if (reduced || !ctx) return;

    var dpr = Math.min(window.devicePixelRatio || 1, 2), W = 0, H = 0;
    function resize() {
      W = host.clientWidth; H = host.clientHeight;
      canvas.width = Math.max(1, Math.round(W * dpr));
      canvas.height = Math.max(1, Math.round(H * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    resize(); onResize = resize; window.addEventListener("resize", resize);

    var palette = ["#ffd479", "#ff8f5e", "#ff5f7e", "#79d8ff", "#c39bff", "#fff3c8", "#8ff0b5"];
    var launchAt = [0, 230, 460, 700, 960, 1220];
    var launched = 0, t0 = 0, shells = [], sparks = [];

    function launch() {
      var x = W * (0.14 + Math.random() * 0.72);
      var ty = H * (0.14 + Math.random() * 0.40);
      shells.push({ x: x, y: H + 6, ty: ty,
        vy: -(H - ty) / (14 + Math.random() * 8),
        color: palette[(Math.random() * palette.length) | 0] });
    }
    function burst(x, y, color) {
      var n = 52 + ((Math.random() * 26) | 0), base = Math.random() * 6.2832;
      for (var i = 0; i < n; i++) {
        var a = base + i / n * 6.2832 + (Math.random() - .5) * .2;
        var sp = 1.4 + Math.random() * 3.3;
        sparks.push({ x: x, y: y, px: x, py: y,
          vx: Math.cos(a) * sp, vy: Math.sin(a) * sp,
          life: 1, decay: .011 + Math.random() * .013,
          r: 1.2 + Math.random() * 1.6, color: color });
      }
      sparks.push({ x: x, y: y, px: x, py: y, vx: 0, vy: 0,
        life: 1, decay: .06, r: 5.5, color: "#fff8e1", flash: true });
    }

    function frame(ts) {
      if (!t0) t0 = ts;
      var el = ts - t0;
      while (launched < launchAt.length && el >= launchAt[launched]) { launch(); launched++; }

      ctx.clearRect(0, 0, W, H);
      ctx.globalCompositeOperation = "lighter";
      ctx.lineCap = "round";

      for (var i = shells.length - 1; i >= 0; i--) {
        var s = shells[i];
        s.py = s.y; s.y += s.vy;
        ctx.globalAlpha = .9;
        ctx.beginPath(); ctx.moveTo(s.x, s.py); ctx.lineTo(s.x, s.y);
        ctx.strokeStyle = s.color; ctx.lineWidth = 2.4; ctx.stroke();
        if (s.y <= s.ty) { burst(s.x, s.y, s.color); shells.splice(i, 1); }
      }
      for (var j = sparks.length - 1; j >= 0; j--) {
        var p = sparks[j];
        p.px = p.x; p.py = p.y;
        p.x += p.vx; p.y += p.vy;
        p.vx *= .985; p.vy = p.vy * .985 + .045;
        p.life -= p.decay;
        if (p.life <= 0) { sparks.splice(j, 1); continue; }
        ctx.globalAlpha = Math.max(0, p.life);
        ctx.beginPath(); ctx.moveTo(p.px, p.py); ctx.lineTo(p.x, p.y);
        ctx.strokeStyle = p.color; ctx.lineWidth = p.r; ctx.stroke();
        ctx.beginPath(); ctx.arc(p.x, p.y, p.r * (p.flash ? p.life : .8), 0, 6.2832);
        ctx.fillStyle = p.color; ctx.fill();
      }
      ctx.globalAlpha = 1; ctx.globalCompositeOperation = "source-over";
      if (!finished) raf = requestAnimationFrame(frame);
    }
    raf = requestAnimationFrame(frame);
  }

  function renderBirthday() {
    var bar = $("birthday-bar");
    if (!bar) return;
    var p = String(TODAY).split("-");
    var isSolar = (+p[1] === 11 && +p[2] === 19);   // 阳历 11 月 19 日
    var isLunar = LUNAR_1025.indexOf(TODAY) >= 0;   // 农历十月廿五
    if (!isSolar && !isLunar) {
      bar.hidden = true; bar.innerHTML = "";
      var fwOff = $("bd-fw");
      if (fwOff) { fwOff.hidden = true; fwOff.classList.remove("is-on", "is-out"); }
      return;
    }

    var sub, mark;
    if (isSolar && isLunar) {
      sub = "今天既是阳历 11 月 19 日，也恰逢农历十月廿五 · 双喜同日";
      mark = "双喜同日";
    } else if (isSolar) {
      sub = "阳历 11 月 19 日 · 湘考雷达";
      mark = "11 · 19";
    } else {
      sub = "农历十月廿五 · 湘考雷达";
      mark = "十月廿五";
    }
    bar.innerHTML =
      '<span class="bd-icon" aria-hidden="true">' +
        '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">' +
          '<path d="M4 20h16M5 20v-6.5c0-1 .8-1.8 1.8-1.8h10.4c1 0 1.8.8 1.8 1.8V20"/>' +
          '<path d="M5 15.5c1.6 1.4 3.2 1.4 4.7 0 1.5 1.4 3.1 1.4 4.6 0 1.6 1.4 3.2 1.4 4.7 0"/>' +
          '<path d="M12 8.2V5.5M8.5 8.2V6.4M15.5 8.2V6.4"/>' +
          '<circle cx="12" cy="4.2" r=".9" fill="currentColor" stroke="none"/>' +
          '<circle cx="8.5" cy="5.1" r=".7" fill="currentColor" stroke="none"/>' +
          '<circle cx="15.5" cy="5.1" r=".7" fill="currentColor" stroke="none"/>' +
        '</svg>' +
      '</span>' +
      '<span class="bd-text"><b class="bd-title">祝 盔子女士 生日快乐</b>' +
        '<span class="bd-sub">' + esc(sub) + '</span></span>' +
      '<span class="bd-mark">' + esc(mark) + '</span>';
    bar.hidden = false;
    launchBirthdayFireworks(TODAY);
  }

  /* ---------------- boot ---------------- */
  applyDailyRefresh();
  loadLive();
  renderHero();
  renderBirthday();
  renderCountdowns();
  renderFeedStatus();
  renderFeedFilters();
  renderFeedSafety();
  bindFeedEvents();
  renderFeed();
  renderUpdateLog();
  renderNoticeFilters(); renderLocalCoverage(); renderScopeNote(); renderRhythm(); renderNotices();
  renderPositionFilters(); renderPositions();
  renderTopicFilters(); renderTopics();
  renderKnowledge();
  renderSkill();
  renderSourceFilters(); renderSources();
  renderAntiFraud();
  renderScanPanel();
  initSidebar();
  runSearch("");
  startDayWatcher();
})();
