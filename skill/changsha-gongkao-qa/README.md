# changsha-gongkao-qa · 长沙 & 湖南公考答疑 Skill

版本 `1.0.0` · 数据快照 `2026-11-28` · 由「湘考雷达」项目生成

## 这是什么

一个可安装到 Agent 的 Skill 包。它把湘考雷达聚合的**官方职位表、招考公告、考试大纲、2024—2026 真题考点、知识结构与 35 个信源**整理成结构化参考文档，让你的 agent 能回答：

- 我（计算机 / 信息管理类，本科 / 硕士 / 博士）能报长沙哪些岗位？
- 2027 湖南省考 / 事业单位联考什么时候报名、考什么？
- 「电子信息和计算机类」到底包含哪些专业？
- 行政执法卷、C 类综应、湖南省情怎么准备？
- 2026 年湖南行测 / 申论考了什么？近三年高频考点是什么？
- 计算机类岗位的「必备知识储备」有哪些？

## 安装

```bash
# 1. 解压到你的 agent 的 skills 目录（按实际 agent 调整路径）
unzip changsha-gongkao-qa.zip -d ~/.codebuddy/skills/

# 2. 重启或刷新 agent，使 Skill 被加载
# 3. 直接用自然语言提问，例如：
#    「我计算机本科，能报长沙哪些公务员岗位？」
```

常见 skills 目录：

| Agent | 目录 |
| --- | --- |
| CodeBuddy / Claude Code 类 | `~/.codebuddy/skills/` 或项目 `.codebuddy/skills/` |
| 其他支持 SKILL.md 的 agent | 其文档指定的 skills 目录 |

也可以不解压，直接把本目录整个复制到 skills 目录下。

## 目录结构

```
changsha-gongkao-qa/
├── SKILL.md                              Skill 定义、触发词、答疑工作流、输出规范与铁律
├── README.md                             本文件
└── references/
    ├── exam-overview.md                  考试体系、年度时间线、科目与卷种、报名流程
    ├── position-requirements.md          专业目录口径、官方职位表统计、真实岗位样例、材料清单
    ├── knowledge-map.md                  六大知识域、按类别权重、三阶段复习路径、身份画像
    ├── real-questions-2024-2026.md       近三年真题考点摘要与真题原文链接
    ├── hot-topics.md                     近一年热议 / 高频考点与备考动作
    ├── faq.md                            高频问答样例
    └── sources.md                        完整信源清单、权威等级、更新频率
```

## 数据从哪来

- **湖南省 2026 年考试录用公务员职位表**（红星网官方 xlsx，7080 个职位 / 10198 人全量解析）
- **湖南省人社厅、长沙市人社局、湖南省人民政府、长沙市政府门户网站**的公开招考公告与岗位表附件
- **《事业单位公开招聘分类考试公共科目笔试考试大纲（2026 年版）》**（湖南省政府网 PDF）
- **2024 / 2025 / 2026 年湖南省考行测、申论真题**（考生回忆版，公开题库与 PDF）
- 机构考情分析与社媒考生讨论（仅作线索，已标注权威等级）

所有关键条目在文档中均附原文 URL 与发布日期。

## 更新

| 频率 | 内容 |
| --- | --- |
| 每日 08:00（Asia/Shanghai） | 网站侧：扫描官方公告与考点信源，增量更新 `data/content.json` |
| 每周一 09:00（Asia/Shanghai） | 本 Skill：重跑职位表统计、扫描真题与大纲、更新 `references/`、版本号 +1、重新打包 zip |
| 重大公告 24 小时内 | 省考公告、大纲修订发布后追加说明 |

在网站项目中运行：

```bash
python3 scripts/export_positions.py   # 从官方 xlsx 重新导出岗位与统计
python3 scripts/update_data.py        # 扫描信源（daily / weekly）
python3 scripts/build_data.py         # 重建站点数据
python3 scripts/pack_skill.py         # 重新打包 Skill zip
```

## 免责声明

本 Skill 为资讯聚合与备考参考，**不构成报考依据**。招录条件、时间、岗位以招录机关官方网站发布的公告及附件为准；第三方站点与社媒内容仅作线索。真题为考生回忆版，非官方试题。数据快照 `2026-11-28`，使用前请确认是否需要更新。
