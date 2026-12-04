# GitHub 零基础部署指南（方案 B：每天自动更新）

> 全程只用浏览器网页操作，不需要安装任何软件、不需要学任何命令。
> 预计耗时 15 分钟。做完之后网站每天 08:00 自动抓新公告并重建。

---

## 第 0 步：理解你要做的事（1 分钟）

GitHub 是一个「存放代码/文件的网站」。你要做的只有 3 件事：

1. **注册一个账号**
2. **把网站文件上传到一个新仓库（Repository）**
3. **打开一个开关**，让 GitHub 每天 08:00 自动运行更新脚本

顺便你还会免费得到一个可以分享给别人的网址（GitHub Pages）。

---

## 第 1 步：注册账号（2 分钟）

1. 浏览器打开 **https://github.com**
2. 点右上角 **Sign up**，输入邮箱、设密码、取用户名（比如 `zhangsan`，以后网址会用到）
3. 收邮箱验证码完成注册

---

## 第 2 步：上传文件（5 分钟）

1. 登录后，点右上角 **+** → **New repository**
2. 填写：
   - **Repository name**：`cs-gongkao`（名字随意，别用中文）
   - 选择 **Public**（必须选 Public，Pages 免费版要求公开）
   - 不要勾选任何初始化选项（不要 Add README）
3. 点绿色按钮 **Create repository**
4. 进入新页面后，点 **uploading an existing file** 这个链接
5. **先把你收到的 `github-upload.zip` 解压到电脑上的任意文件夹**（右键 → 解压/Extract All）
6. 解压后你会得到一个文件夹，里面包含 `index.html`、`scripts`、`data`、`.github` 等
7. **把这个文件夹里的全部内容，一起拖进 GitHub 的上传虚线框**
8. 页面下方会显示文件列表，等进度条全部走完（约 5 MB，1 分钟内）
9. 拉到底部，点绿色按钮 **Commit changes**（意思是「保存这一批文件」）

> ⚠️ **重要检查**：文件列表里必须能看到 `.github/workflows/daily.yml` 这个文件。
> 有些浏览器拖拽时会忽略带点的隐藏文件夹。如果列表里没有它：
> - 点虚线框里的 **choose your files**，手动进入解压文件夹中的 `.github/workflows` 目录，选中 `daily.yml` 单独上传即可。
> - 还不行就用方法 B（GitHub Desktop，见文末）。

---

## 第 3 步：打开两个开关（2 分钟）

### 开关 ① 允许自动更新写回文件

1. 进入你的仓库页面，点顶部标签 **Settings**（齿轮图标那一排）
2. 左侧菜单点 **Actions** → **General**
3. 往下翻到 **Workflow permissions**
4. 选 **Read and write permissions**
5. 点 **Save**

### 开关 ② 免费获得一个公开网址（GitHub Pages）

1. 还是在 **Settings** 里，左侧菜单点 **Pages**
2. **Source** 选 `Deploy from a branch`
3. **Branch** 选 `main`，目录选 `/ (root)`，点 **Save**
4. 等大约 1 分钟，刷新页面，会出现绿色提示：

```
Your site is live at https://你的用户名.github.io/cs-gongkao/
```

这个网址就是你的网站，可以发给任何人。

---

## 第 4 步：手动验证一次自动更新（3 分钟）

定时任务不用等到明早 8 点，现在就能手动触发：

1. 仓库顶部标签点 **Actions**
2. 左侧列表点「**湘考雷达 · 自动更新**」
3. 右侧点 **Run workflow** 按钮 → 直接点绿色 **Run workflow**
4. 约 2 分钟后刷新，出现一条带绿勾 ✓ 的运行记录，点进去能看到：
   「扫描 36 个信源（含 24 个长沙本市栏目）→ 按湖南地域 + 公务员/事业单位规则过滤 → 新增合规线索 N 条 → 重建 index.html」
5. 回到仓库首页，会看到 `index.html` 等文件的更新时间变成了刚刚——说明**整条自动链路已打通**

---

## 第 5 步：完成，之后什么都不用做

- **每天 08:00（北京时间）**：自动扫描官方信源、抓新线索、重建页面
- **每周一 09:00**：额外重算岗位统计、知识结构、重新打包 Skill
- GitHub Pages 会自动展示最新的 `index.html`，你的网站每天都是新的
- 想随时手动跑一次：重复第 4 步点 **Run workflow** 即可

> 小提示：
> - 仓库如果**连续 60 天没有任何活动**，GitHub 会自动暂停定时任务，会发邮件提醒你，点一下仓库里的 Resume 即可恢复。
> - 定时任务实际执行时间可能比 08:00 晚几分钟到半小时，这是 GitHub 免费版的正常排队，不影响功能。

---

## 备用方法 B：GitHub Desktop（图形界面，拖拽即用）

如果网页拖拽上传不顺利，用官方桌面软件，全程鼠标点击：

1. 打开 https://desktop.github.com ，下载并安装 GitHub Desktop
2. 打开软件，登录你的 GitHub 账号
3. 菜单 **File → Add local repository** → 选择解压出来的文件夹
   （如果提示「not a repository」，点 **create a repository here**）
4. 左下角填一句说明（如「初始上传」）→ 点 **Commit to main**
5. 点顶部 **Publish repository** → 取消勾选 Keep this code private（保持公开）→ 点 **Publish**
6. 完成。之后每次想手动更新，点一下 **Fetch origin / Push origin** 即可

---

## 之后想更新内容怎么办

- **什么都不做**：定时任务自己跑（内容层自动）
- **公告自动发布**：每日扫描抓到、并通过「湖南地域 + 公务员 / 事业单位」准入校验的公告线索会直接发布到「招考信息」，并附原文链接；页面可用「收录方式」筛选区分自动 / 人工条目
- **修改文字/配色**：告诉我改动内容，我改好后你重新上传一次即可

---

## 常见问题

| 问题 | 处理 |
| --- | --- |
| Actions 页面没有显示「湘考雷达 · 自动更新」 | `.github/workflows/daily.yml` 没传上去，按第 2 步的 ⚠️ 检查 |
| Run workflow 按钮是灰的 | 没做第 3 步开关 ①，或没传 yml 文件 |
| 运行出现红色 ✗ | 点进失败记录截图给我，通常一两处小问题即可修复 |
| Pages 显示 404 | 等 1-2 分钟刷新；确认第 3 步开关 ② 已保存，且分支选的是 main |
| 网址打开还是旧页面 | Pages 有几分钟缓存，Ctrl+F5 强制刷新 |
| 想换仓库名 | Settings → General → 顶部改名，Pages 网址会跟着变 |
