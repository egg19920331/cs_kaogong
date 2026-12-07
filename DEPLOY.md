# 部署与运维说明

## 1. 这是什么

一个**纯静态站点**：无后端、无数据库、无 npm 构建、无外部 CDN 依赖。

**交付物 `index.html` 是零依赖的自包含单文件**：CSS、JS、`window.SITE_DATA`（含全量信息流）、Skill 安装包与文档全部以内联 `<style>` / `<script>` / `data:` URI 形式写进同一个文件，不发起任何 `fetch()` / XHR，也不引用 `assets/`、`data/`、`downloads/` 中的任何文件。因此：

- 直接双击 `index.html`（`file://`）能看到全部数据；
- **只上传 `index.html` 一个文件**到知乎 AI Work / web coding 平台就能完整显示（预览面板、iframe、srcdoc 等只注入 HTML 的场景也不会出现空骨架）；
- 不需要配置 CORS、不需要 API 密钥、不需要环境变量、不需要保持目录结构。

多文件版本仍保留在仓库里供开发使用：`index.src.html` 是模板，`scripts/build_data.py` 会把外部资源内联生成 `index.html`。

## 2. 目录结构

```
.
├── index.html                 ★ 交付物：零依赖自包含单文件（内联一切）
├── index.src.html             页面模板（开发用，引用外部 assets/ 与 data/）
├── assets/
│   ├── style.css              全部样式（含深浅色主题与响应式）
│   └── app.js                 渲染、筛选、搜索、详情抽屉、主题切换
├── data/
│   ├── site-data.js           前端数据（自动生成，构建时内联进 index.html）
│   ├── site-data.json         同源 JSON（供其他系统读取）
│   ├── feed.json              统一信息流（自动生成）
│   ├── content.json           ← 主要维护文件：公告 / 考点 / 知识结构 / 信源 / Skill 元信息
│   ├── positions.json         由官方 xlsx 导出的岗位明细（自动生成）
│   ├── stats.json             官方职位表统计（自动生成）
│   ├── inbox.json             扫描得到的待核实线索（自动生成）
│   ├── scan-log.json          扫描日志（自动生成）
│   └── raw/                   原始官方附件（xlsx），可溯源
├── downloads/
│   ├── changsha-gongkao-qa.zip   答疑 Skill 安装包
│   └── SKILL.md                  Skill 定义在线预览
├── skill/changsha-gongkao-qa/    Skill 源文件（打包来源）
├── .github/workflows/daily.yml  ★ 唯一的外部依赖：每日 / 每周定时重建（可选）
├── scripts/
│   ├── export_positions.py       解析官方职位表 xlsx → positions.json / stats.json
│   ├── build_skill_refs.py       从 content.json 生成 Skill 的 hot-topics.md / sources.md
│   ├── pack_skill.py             重建 Skill 文档并打包 zip
│   ├── build_feed.py             打平全部内容 → 统一信息流 feed.json
│   ├── build_single.py           内联全部资源 → 自包含 index.html
│   ├── build_data.py             总重建入口（数据 → 信息流 → 单文件）
│   └── update_data.py            信源扫描器（daily / weekly / --apply）
├── README.md
└── DEPLOY.md                    本文件
```

## 3. 部署到知乎 AI Work / 其他 web coding 平台

### 通用步骤（推荐：只传一个文件）

1. **只把 `index.html` 上传 / 粘贴到平台项目根目录**，设为入口文件。
2. 平台若提供「静态站点 / 单页应用」模板，选静态即可，无需 Node 构建命令。
3. 发布即可。页面内所有资源已内联，不需要上传 `assets/`、`data/`、`downloads/`，也不存在相对路径被平台重写的问题。

### 若想保留源码目录一起部署

- 上传整个目录也可以：`index.src.html` 是可读的开发模板（引用外部资源），但**对外入口请始终用 `index.html`**。
- Skill 安装包已内联为 `data:` URI，单文件下点击「下载 Skill 包」仍可正常下载。若平台禁用 `data:` URI 下载，可把 `content.json` 里 `skill.zipPath` 改成对象存储 / GitHub Release 的外部 URL，再运行 `build_data.py`。
- 修改内容后运行 `python3 scripts/build_data.py` 重新生成 `index.html` 并重新上传；`update_data.py daily / weekly` 也会自动调用它。

### 本地预览

```bash
cd /workspace
python3 -m http.server 8080
# 浏览器打开 http://localhost:8080
```

也可直接 `file:///workspace/index.html` 打开。

## 4. 内容更新流程

```bash
# ① 每日 08:00：扫描权威信源 → 写线索池与扫描日志 → 按准入规则自动发布公告线索
#    → 打开公告详情页发现官方附件（sync_attachments.py）→ 解析 xlsx / docx 岗位表并幂等并入岗位库
#    → 岗位库增量并入（sync_positions.py）→ 热议考点增量并入 + 时间窗刷新
#    → 更新快照日 → 自动重建信息流 / 站点数据 / index.html
#    （这一条命令已包含重建，不需要再单独跑 build_data.py）
python3 scripts/update_data.py daily

# ② 公告线索已在 ① 中自动发布（按原文 URL 幂等去重）
#    条目保留原文链接；站内条目均为信源收录，不再单列收录方式标记
#    详情页附件在公告卡片与详情弹窗中可点击下载；未解析字段留空，不编造
# ③ 只发布不扫描（补发历史线索 / 手动重建时用）
python3 scripts/update_data.py daily --publish-only

# ④ 每周一 09:00：热议考点全量重算（归档超 1 年条目 / 自动条目热度时间衰减）
#    + 重跑官方职位表统计 + 周更 Skill（升 patch 版本、刷新快照、追加更新记录、
#      给全部参考文档打周更标记、重新打包 zip 与 SKILL.md）+ 重建站点数据
#    pack_skill.py --bump 按 ISO 周幂等，同一周重复跑不会连升版本
python3 scripts/update_data.py weekly

# 也可单独执行
python3 scripts/export_positions.py   # 官方 xlsx 有更新时（会保留每日增量并入的岗位）
python3 scripts/sync_attachments.py   # 只补跑附件发现 + 岗位表解析（--force 忽略 7 天缓存）
python3 scripts/sync_positions.py     # 只补跑岗位库每日增量（按原文 URL 幂等）
python3 scripts/update_data.py daily --denoise --dry-run  # 试跑存量去噪（不写文件）
python3 scripts/build_skill_refs.py   # 重建 Skill 参考文档
python3 scripts/pack_skill.py         # 重新打包 zip
python3 scripts/build_data.py         # 重建信息流 + site-data.js / .json + 单文件 index.html
```

改 `data/content.json` 里的 `meta.snapshotDate` / `snapshotTime` 后运行 `build_data.py`，页面上的数据快照、倒计时、信息流与单文件都会同步更新。

> **重要**：按用户授权，扫描器抓到的公告线索经地域与类型准入校验后会**直接发布**为招考条目，并保留原文链接；官方辟谣类线索仍留在人工核对池。政府官网是唯一报考依据，页面所有条目都请点原文核对报考条件与附件。附件解析只做「读表头 + 映射列名」，识别不到标准表头的附件只登记链接，不猜测内容。

### 官方辟谣 / 防骗提醒信源（准入最严）

`content.json` 的 `antiFraud` / `antiFraudChecklist` 由人工维护，`sources` 中 `type=官方辟谣` 的 5 个入口为 A 级。每次 `daily` 会额外做两件事：

1. 用官方哨兵目标识别「声明 / 提示」类标题 → 命中写入 `inbox.json`，标记 `kind=辟谣`、`autoPublish=false`；`--apply` 会显式跳过，不会混进 `notices`。
2. 巡检 `antiFraud` 每条 `sourceUrl` 的可达性 → 写 `data/anti-fraud-check.json`，页面专区展示巡检结果。

新条目人工上线流程：打开原文 → 核对发布主体、日期、链接 → 补全 `antiFraud` 条目字段（`level` / `sourceName` / `sourceUrl` / `verified` / `verifiedNote`）→ 运行 `python3 scripts/build_data.py`。**不要**把辟谣线索通过 `--apply` 并入 `notices`。重建步骤已改为检查返回码，任一失败即非零退出，避免「工作流绿勾但页面没更新」。

## 5. 每天自动更新：能零依赖到什么程度

### 5.0 先把边界说清楚

「自动更新」其实是两件事，能力完全不同：

| 层级 | 每天自动变化的内容 | 最少需要什么 |
| --- | --- | --- |
| **页面内（真·零依赖）** | 倒计时 T-N 天、报名状态自动流转（正在报名 → 即将截止 → 已截止）、日期分组（今日 / 昨日 / N 天前）、近 7/30 天筛选、NEW 标记、按日期解锁的备考日程、数据新鲜度提示 | **什么都不需要**。打开页面就生效，不需要服务器、后端、数据库、API、定时任务，也不需要你的电脑开机 |
| **内容层（抓新公告）** | 新发布的公告正文、岗位表附件、新考点 | **至少需要一个外部计时器**。可以是平台自带的定时构建、GitHub Actions、crontab，或一个云函数 |

为什么第二层不可能由页面单独完成，是三个硬限制：

1. **静态文件不会自己改写自己**：浏览器对托管平台上的 `index.html` 只有读权限，JS 算出的新数据没法写回去；换台设备打开还是旧文件。
2. **政务网站不允许跨域读取**：浏览器 `fetch()` 政府官网会被 CORS 拦截，拿不到公告列表。
3. **页面关闭时没有任何代码在跑**：没有后台进程，就没有「每天 08:00」这个时刻。

所以严格意义上「每天自动抓到新公告且零依赖」做不到。但可以把外部依赖压缩到**只剩一个文件**（5.2），并且让页面在这之外**每天自己变新**（5.1）。

### 5.1 页面内零依赖自更新（已内置，无需任何配置）

`assets/app.js` 里的自更新引擎以 **Asia/Shanghai 当前日期**为基准（不再是写死的快照日），每次打开页面自动执行：

- 重算全部倒计时、报名状态、日期分组、时间范围筛选与 `NEW` 标记；
- 按日期**解锁当天的预排期备考日程**：每日考点轮换（取自 18 个真实热议考点）、每周一主攻知识域、每月 1 日核对报考清单、每月 15 日复盘、考务关键节点；全部在浏览器本地生成，**明确标注「预排期 · 非实时公告」**，不冒充抓取结果；
- 显示数据新鲜度：快照距今 0—1 天绿、2—7 天黄、超过 7 天红，并直白提示「静态页不会自动抓取新公告」；
- 页面开着跨过零点会自动重渲染；
- 加 `?as-of=2026-12-31` 可预览任意一天的页面状态（方便验收）；
- 「尝试实时捕获官方新公告」按钮：经公共只读代理读取 3 个官方栏目，发现新标题就插入信息流并标注「未经核验」，缓存在本机 `localStorage`。这是**可选增强**，可被限流，失败静默降级，不点就不会发任何外部请求。

点信息流顶部的「自更新是怎么工作的 →」可以在页面里看到同一份说明。

> 只要**只上传 `index.html` 这一个文件**，以上能力就已经生效，不需要配置、不需要联网（实时捕获除外）。

### 5.2 要抓到新公告：最少只需要一个定时任务文件

仓库里已附带 `.github/workflows/daily.yml`，这是内容层更新所需的**唯一额外文件**。启用方式：

1. 把整个项目放进 GitHub 仓库（保留 `scripts/`、`data/`、`.github/`）；
2. 在仓库 Settings → Actions 启用工作流写权限；
3. 每天 08:00、每周一 09:00（北京时间）会自动跑，也可以在 Actions 页手动点一次。

工作流实际只执行一条命令：

```bash
python3 scripts/update_data.py daily
```

这条命令内部已完成整条链路：扫描 36 个信源目标（含 24 个长沙本市官方栏目、2 个官方辟谣哨兵） → 写 `inbox.json` / `scan-log.json` → **按准入规则自动发布湖南公务员 / 事业单位公告线索** → **打开公告详情页发现官方附件、解析 xlsx / docx 岗位表并并入岗位库**（结果缓存在 `attachments.json`，7 天内不重复请求） → 岗位库增量并入 → 热议考点增量并入 → 更新快照日 → **自动重建信息流、`site-data.js` 与单文件 `index.html`** → 把新文件提交回仓库。不需要再单独跑 `build_data.py`，也不需要服务器或数据库。附件解析只用工作流已安装的 `requests / beautifulsoup4 / openpyxl` 与标准库，**不需要改 `daily.yml` 的依赖行**。

平台若从该仓库同步文件，页面上就会显示新的扫描时间、新捕获的线索与更新日志。公告线索**经地域与类型准入校验后按用户授权直接发布**为招考条目，保留原文链接；报名时间、招录人数、岗位表等未采集字段一律留空，不编造。站内条目均为信源收录，不再单列收录方式标记。

### 5.3 其他等价的定时触发方式

只要能每天定时执行上面那条命令，效果一样，任选其一：

```cron
# Linux / 服务器 crontab（Asia/Shanghai）
0 8 * * * cd /path/to/site && /usr/bin/python3 scripts/update_data.py daily >> /var/log/csgk-daily.log 2>&1
0 9 * * 1 cd /path/to/site && /usr/bin/python3 scripts/update_data.py weekly >> /var/log/csgk-weekly.log 2>&1
```

- **Vercel / Cloudflare / Netlify**：用 Cron 触发一个 Build Hook，构建命令填 `python3 scripts/update_data.py daily`，产物目录指向仓库根目录。
- **知乎 AI Work 等 web coding 平台**：若平台提供「定时任务 / 定时执行脚本」，把命令填进去；若只支持静态托管且不支持 git 同步，则内容层无法全自动，建议用 GitHub Actions 生成产物后手动同步，或退回到 5.1（页面时间字段仍然每天自动更新）+ 页面内「实时捕获」按钮兜底。
- **WorkBuddy 自动化任务**：为本会话创建每日 08:00 / 每周一 09:00 两个任务，指令为运行 `python3 scripts/update_data.py daily` / `weekly` 并汇报新增线索数。

> 自动化完成「扫描 + 自动发布 + 重建 + 汇报」；自动条目未经人工核对，报考请以官方原文为准。

### 5.4 三种档位怎么选

| 档位 | 额外依赖 | 每天页面会变什么 | 适合 |
| --- | --- | --- | --- |
| A. 只传 `index.html` | **无** | 倒计时、状态、日期分组、筛选、NEW、当日备考日程、新鲜度 | 只想先上线、不想运维 |
| B. 加一个定时工作流（当前配置） | 1 个 yml + 一个代码仓库 | A 的全部 + 扫描时间、新线索、更新日志、**信源公告自动上线** | 推荐，长期无人值守 |
| C. B + 人工精修 | B + 每周花几分钟 | B 的全部 + 补齐报名时间、岗位表与专业要求等字段 | 需要对考生负责的场景 |

## 6. 常见问题

| 问题 | 处理 |
| --- | --- |
| 页面只剩空结构、看不到数据 | 请确认打开 / 上传的是**重新生成后的 `index.html`**（自包含单文件，约 1.3 MB），而不是 `index.src.html` 或旧版多文件入口。用文本编辑器打开 `index.html`，应能看到 `<style>`、`<script>` 与 `window.SITE_DATA` 都在文件内部。运行 `python3 scripts/build_data.py` 可重新生成。 |
| 提示数据未加载 | 单文件版本不会依赖 `data/site-data.js`；若出现该提示，说明打开的是开发模板 `index.src.html`，请改用 `index.html`。不要把数据改成 `fetch()` 加载，`file://` 下会受 CORS 限制。 |
| 信息流卡片下方还有旧版板块 | 这是设计：信息流是首页主体，下方的「招考信息 / 岗位库 / 热议考点 / 知识结构 / Skill / 信源中心」是可筛选的深度档案区。 |
| 部分政府官网抓取失败 | 脚本已内置 https→http 降级与证书忽略；部分站点（省政府列表页、高校人才网）有反爬或返回空壳，会记入 `scan-log.json` 的 `failed`，不影响其他信源。 |
| 社媒（知乎 / 小红书 / 微博）没抓到内容 | 这类站点需登录且有反爬，脚本标记为「人工核验」，不强行抓取。社媒考点由人工整理进 `content.json` 并附原文链接。 |
| 中文 URL 打不开 | 链接均为真实来源 URL，浏览器会自动编码；个别机构链接可能失效，请回溯站点首页。 |
| 想换配色 / 加板块 | 改 `assets/style.css` 顶部的 CSS 变量即可换主题；板块数据在 `data/content.json`，改完运行 `build_data.py`。 |
| 左侧标签栏不见了 / 想改模块 | 左侧标签栏在 `index.src.html` 的 `<aside class="sidebar">`，宽度由 `--sbw` 控制；960px 以下自动变成顶部横向标签条。新增模块需同时加 `data-view`、给 `<section>` 设对应 id，并加进 `assets/app.js` 的 `VIEWS` 数组。 |
| 点标签后内容没切换 | 确认打开的是重新生成的 `index.html`；切换逻辑在 `assets/app.js` 的 `setView()`，依赖 `[hidden] { display:none !important }` 这条规则。 |
| 数据过期了 | 页面的倒计时、状态与日期分组会按当天自动重算，不会显示过期的 T-N 天；内容快照距今多少天会在新鲜度条上变色提示。要更新公告正文，运行 `python3 scripts/update_data.py daily`（会自动改快照日并重建），或配置 5.2 的定时任务。 |
| 想让页面每天自动更新 | 见第 5 节。时间字段与备考日程**已经零依赖自动更新**；抓新公告最少需要 `.github/workflows/daily.yml` 这一个定时任务文件。 |
| 「实时捕获」按钮一直没结果 | 公共只读代理可能被限流或该网络无法访问，属正常降级；页面其余功能不受影响。稳定的新公告抓取请用 5.2 的定时任务。 |
| 用 `?as-of=` 预览后日期不对 | 该参数只用于验收预览，去掉参数即恢复按真实当天计算。 |

## 7. 依赖

- **页面运行与页面内自更新：零依赖**（无后端、无 CDN、无 fetch、无账号、无定时任务）。
- 内容层定时更新：Python 3.9+，`requests`、`beautifulsoup4`、`pandas`、`openpyxl`（CI 会安装），外加任意一个能每天定时执行命令的地方。
- 可选的「浏览器实时捕获」按钮依赖公共只读代理 `r.jina.ai`；不点击则完全不使用。

> 收录范围（2026-12-04）：自动发布只接受湖南地区 + 公务员 / 事业单位招录信息，外省、职业资格考试、编外非编、企业招聘、培训软文与政策新闻一律过滤；详见 README「收录范围与去噪」与 `scripts/update_data.py` 的 `relevance()`。
