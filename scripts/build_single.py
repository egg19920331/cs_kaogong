# -*- coding: utf-8 -*-
"""
湘考雷达 · 零依赖单文件构建器

把 CSS、JS、数据、Skill 包与文档全部内联进 index.html，产物不依赖
assets/、data/、downloads/ 中任何文件，也不是 fetch / XHR（file:// 下
会被浏览器拦截），因此：

  - 直接双击本地 index.html 就能看到全部数据
  - 只把 index.html 单文件上传到知乎 AI Work 等 web coding 平台也能完整显示
  - 预览面板 / iframe / srcdoc 等只注入 HTML 的场景不会再出现空骨架

输入：index.src.html（模板）+ assets/ + data/site-data.js + downloads/
输出：index.html（自包含，可直接交付）
"""
import base64
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def data_uri(rel, mime):
    with open(os.path.join(ROOT, rel), "rb") as f:
        raw = f.read()
    return "data:%s;base64,%s" % (mime, base64.b64encode(raw).decode("ascii"))


def safe_script(js):
    """防止数据里出现 </script> 提前闭合内联脚本。"""
    return js.replace("</script", "<\\/script").replace("</SCRIPT", "<\\/SCRIPT")


def inline_link(html, rel, mime, filename=None):
    """把指向本地文件的 <a href="rel"> 换成 base64 data URI（可下载）。"""
    uri = data_uri(rel, mime)
    name = filename or os.path.basename(rel)
    pat = re.compile(r'<a([^>]*?)href="' + re.escape(rel) + r'"([^>]*?)>')

    def repl(m):
        attrs = (m.group(1) + " " + m.group(2))
        attrs = re.sub(r'\s*target="_blank"', "", attrs)
        attrs = re.sub(r'\s*rel="noopener noreferrer"', "", attrs)
        attrs = re.sub(r'\s+download(?=\s|$)', "", attrs)  # 去掉模板里的裸 download，避免重复属性
        attrs = attrs.strip()
        return '<a %s href="%s" download="%s">' % (attrs, uri, name)

    out, n = pat.subn(repl, html)
    if not n:
        print("  ! 未匹配到链接：", rel)
    return out


def build():
    html = read("index.src.html")

    # 1. 内联样式
    css = read("assets/style.css")
    html, n = re.subn(
        r'<link rel="stylesheet" href="assets/style\.css">',
        lambda m: "<style>\n" + css + "\n</style>", html)
    if not n:
        raise RuntimeError("未找到 CSS 引用")

    # 2. 内联数据（window.SITE_DATA，纯 JS 赋值，无 fetch）
    site_js = read("data/site-data.js")
    html, n = re.subn(
        r'<script src="data/site-data\.js"></script>',
        lambda m: "<script>\n" + safe_script(site_js) + "\n</script>", html)
    if not n:
        raise RuntimeError("未找到 site-data.js 引用")

    # 3. 内联前端逻辑
    app_js = read("assets/app.js")
    html, n = re.subn(
        r'<script src="assets/app\.js"></script>',
        lambda m: "<script>\n" + safe_script(app_js) + "\n</script>", html)
    if not n:
        raise RuntimeError("未找到 app.js 引用")

    # 4. 把下载 / 外链文档内联成 data URI，保证单文件也能下载 Skill 包
    html = inline_link(html, "downloads/changsha-gongkao-qa.zip", "application/zip")
    html = inline_link(html, "downloads/SKILL.md", "text/markdown;charset=utf-8")
    html = inline_link(html, "DEPLOY.md", "text/markdown;charset=utf-8")
    html = inline_link(html, "README.md", "text/markdown;charset=utf-8")
    html = inline_link(html, "data/site-data.json", "application/json;charset=utf-8")

    # 5. 标记构建方式，方便在页面上说明「零依赖」
    html = html.replace("<html lang=\"zh-CN\" data-theme=\"light\">",
                        "<html lang=\"zh-CN\" data-theme=\"light\" data-build=\"single-file\">")

    out = os.path.join(ROOT, "index.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)

    print("  单文件 index.html：%.0f KB（CSS %d KB + 数据 %d KB + JS %d KB + Skill 包内联）" % (
        os.path.getsize(out) / 1024,
        len(css) / 1024, len(site_js) / 1024, len(app_js) / 1024))
    print("  外部依赖检查：", "无" if not re.search(r'(?:src|href)="(?:assets|data|downloads)/', html) else "仍有残留")
    return out


if __name__ == "__main__":
    build()
