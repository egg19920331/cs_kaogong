#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""湘考雷达 · 信源扫描与增量更新器

设计原则（2026-12-04 用户授权「信源渠道来的信息可以直接发布」）：
扫描到的公告线索会**自动发布**为正式招考条目（data/inbox.json → data/content.json），
按原文 URL 幂等去重，并标记 autoPublished、保留原文链接与地域推断。
自动条目在页面「收录方式」筛选里可与人工核验条目分开查看；详情明确提示
「未经人工核对，请以官方原文为准」，不伪造报名时间、岗位表、招录人数等字段。
「官方辟谣 / 防骗提醒」是唯一例外：误发风险最高，仍保持人工核对，不自动发布。

长沙本市覆盖（2026-12-04）：CS_LOCAL_TARGETS 收录市本级（人社局 / 政府 / 教育局 /
卫健委）与芙蓉、天心、岳麓、开福、雨花、望城、浏阳、宁乡等区县（市）共 24 个
官方招考栏目。抓到的线索带 cityLocal / district 标记，地域直接写成
「长沙本市 · XX 区县」，不再靠标题里有没有「长沙」两个字推断。综合「通知公告」
栏目走严格招录词表，过滤工程招标、行政处罚、干部任免等非招考内容。
长沙县政府门户（www.csx.gov.cn）目前是纯 JS 壳页、无静态可解析列表，如实不纳入。

「官方辟谣 / 防骗提醒」是准入最严的一类信源：扫描器只用官方域名识别
「严正声明 / 澄清 / 谨防 / 合规提示 / 特别提醒」等标题，命中后写入线索池并标记
kind=辟谣、autoPublish=false，必须人工核对发布主体与原文链接才会进入
content.json 的 antiFraud 区。任何情况下都不会自动发布成正式条目。

用法：
    python3 scripts/update_data.py daily              # 每日：扫描 1—2 类信源 + 辟谣关键词
    python3 scripts/update_data.py weekly             # 每周：重算统计 + 重打包 Skill
    python3 scripts/update_data.py daily --apply         # 旧的人工核验并入路径（保留兼容）
    python3 scripts/update_data.py daily --publish-only  # 不扫描，只把线索池公告自动发布并重建
    python3 scripts/update_data.py daily --dry-run       # 只扫描、不写文件（不加此参数则默认写文件）

输出：
    data/inbox.json       信源线索（公告线索会自动发布；辟谣线索留在人工核对池）
    data/scan-log.json    每次扫描的时间、信源、成功/失败、新增数
    data/content.json     招考公告（含自动发布条目）
"""
import argparse
import hashlib
import json
import re
import sys
import time
from collections import Counter
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36"
TIMEOUT = (5, 10)  # (连接超时, 读超时)；境外 runner 上快速失败、留出重试次数

# 抓取目标：优先政府官网列表页；社媒站点因需登录，只登记状态，不强行抓取
SCAN_TARGETS = [
    {"name": "湖南省人社厅 · 事业单位招聘", "url": "http://rst.hunan.gov.cn/rst/xxgk/zpzl/sydwzp/index.html", "type": "官方", "mode": "list"},
    {"name": "湖南省人民政府 · 考录招聘信息", "url": "https://www.hunan.gov.cn/xxgk/rsxx/klzp/", "type": "官方", "mode": "list"},
    {"name": "红星网", "url": "https://www.hxw.gov.cn/", "type": "官方", "mode": "list"},
    {"name": "国家公务员局", "url": "http://www.scs.gov.cn/", "type": "官方", "mode": "list"},
    {"name": "湖南中公教育网", "url": "https://hn.offcn.com/", "type": "机构", "mode": "list"},
    {"name": "易考吧", "url": "https://www.etest8.com/", "type": "机构", "mode": "list"},
    {"name": "高校人才网", "url": "https://www.gaoxiaojob.com/", "type": "机构", "mode": "list"},
    # 官方辟谣 / 防骗提醒：只扫官方域名，命中「声明 / 提示」类标题即进人工核对池
    {"name": "中国政府网 · 政策 / 声明", "url": "https://www.gov.cn/zhengce/", "type": "官方辟谣", "mode": "alert"},
    {"name": "教育部 · 新闻发布 / 提示", "url": "http://www.moe.gov.cn/jyb_xwfb/", "type": "官方辟谣", "mode": "alert"},
    {"name": "知乎 · 湖南省考讨论", "url": "https://www.zhihu.com/search?q=%E6%B9%96%E5%8D%97%E7%9C%81%E8%80%83", "type": "社媒", "mode": "manual"},
    {"name": "小红书 · 湖南省考", "url": "https://www.xiaohongshu.com/search_result?keyword=%E6%B9%96%E5%8D%97%E7%9C%81%E8%80%83", "type": "社媒", "mode": "manual"},
    {"name": "微博 · 湖南省考话题", "url": "https://s.weibo.com/weibo?q=%E6%B9%96%E5%8D%97%E7%9C%81%E8%80%83", "type": "社媒", "mode": "manual"},
]

# 标题关键词：只保留与招录 / 考试强相关的链接，过滤导航与广告
KEYWORDS = re.compile(
    r"招聘|招录|招考|公开选调|公务员|事业单位|考试|职位|岗位表|公告|公示|报名|笔试|面试|"
    r"资格复审|拟聘用|考情|真题|考点|大纲|省考|国考|事业编"
)
# 官方辟谣 / 防骗提醒关键词。
# STRONG 用于把标题归类为「辟谣线索」；WIDE 用于 alert 模式目标的准入（可稍宽，
# 因为命中后仍然只进人工核对池，不会自动发布）。
ALERT_STRONG = re.compile(
    r"严正声明|澄清|辟谣|打假|谨防|防骗|不实信息|虚假招聘|冒用|冒名|诈骗|"
    r"合规提示|从未委托|未授权|特别提醒|以官方.*为准|正规渠道"
)
ALERT_WIDE = re.compile(
    r"严正声明|澄清|辟谣|打假|谨防|防骗|不实|虚假|冒用|冒名|诈骗|"
    r"合规提示|从未委托|未授权|特别提醒|声明|提示|提醒|正规渠道"
)
NOISE = re.compile(
    r"登录|注册|首页|更多|下载专区|友情链接|网站地图|联系我们|版权|导航|专题专栏|APP|客户端|"
    r"课程|辅导|系统班|班次|网校|图书|教材|一对一|咨询电话|报名入口|查询系统|入面分数|"
    r"报名人数|职位查询|试题汇总|题库|直播|优惠|领取|加群|购课|协议班|体验课"
)
DATE_RE = re.compile(r"(20\d{2})[-/年.](\d{1,2})[-/月.](\d{1,2})")

# ---------- 长沙本市官方信源（2026-12-04 实测可访问） ----------
# 用户要求「长沙本市公告也覆盖进来」：把市本级 + 各区县（市）政府 / 人社 / 教育 / 卫健
# 部门的招考栏目直接纳入每日扫描。每条都带 city=True、district，抓到的线索会明确
# 标记为「长沙本市 · XX 区县」，不再靠标题里有没有「长沙」两个字来猜地域。
# strict 说明：
#   exam = 专门招考栏目（人事信息 / 考录招聘 / 教师招聘等），用较宽的招考词表；
#   core = 综合「通知公告」栏目，必须命中招录核心词，避免工程招标、行政处罚等混入。
CS_KEYWORDS = re.compile(
    r"招聘|招录|招考|录用|公开选调|选调|公务员|事业单位|教师招聘|人才引进|考试|职位|岗位|"
    r"报名|笔试|面试|资格复审|资格审查|体检|考察|递补|拟聘|拟录用|公示|公告|通知|岗位表|职位表"
)
CS_CORE = re.compile(
    r"招聘|招录|招考|录用|选调|公务员|事业单位|教师招聘|人才引进|资格复审|资格审查|"
    r"拟聘用|拟录用|体检|递补|笔试|面试|岗位表|职位表|公开招聘|面向社会"
)
CS_NOISE = re.compile(
    r"工程|招标|中标|采购|比选|拍卖|土地|收储|审计|食品安全|抽检|行政处罚|听证|许可证|"
    r"资产处置|流标|废标|河道|公路|保险|建设项目|物业|食堂|车辆|设备|药品|医疗器械|"
    r"救助|助学|社保|退休|执业登记|诊所|医疗机构执业|学区|涉农|施工|监理|询价|"
    r"竞争性|成交公告|合同|捐赠|建议征集|特邀建议人|资产|处置|注销|听证会|"
    r"食品安全|风险核查|补贴发放|评审拟推荐|职称评审|"
    r"职务任免|任前公示|干部任前|领导班子成员|人事任免|同志职务|任职的通知|分工的通知|"
    r"拟任人选|拟任职|干部调整|干部职工|岗位调整|拟任人选的公示"
)

CS_LOCAL_TARGETS = [
    # ---- 市本级 ----
    {"name": "长沙市人社局 · 事业单位公开招聘（选调）", "url": "http://rsj.changsha.gov.cn/rszc/rsrc_131369/gkzk_131379/sydwzk_131381/", "type": "官方", "mode": "list", "city": True, "district": "市直", "strict": "exam"},
    {"name": "长沙市人社局 · 公务员录用（选调）考试", "url": "http://rsj.changsha.gov.cn/rszc/rsrc_131369/gkzk_131379/gwyks_131380/", "type": "官方", "mode": "list", "city": True, "district": "市直", "strict": "exam"},
    {"name": "长沙市人社局 · 人事考试（汇总）", "url": "http://rsj.changsha.gov.cn/rszc/rsrc_131369/gkzk_131379/", "type": "官方", "mode": "list", "city": True, "district": "市直", "strict": "exam"},
    {"name": "长沙市人社局 · 通知公告", "url": "http://rsj.changsha.gov.cn/zxzx_0/tzgg_131288/", "type": "官方", "mode": "list", "city": True, "district": "市直", "strict": "core"},
    {"name": "长沙市人民政府 · 招考资讯", "url": "https://www.changsha.gov.cn/bmrl/bmrlzkzx/", "type": "官方", "mode": "list", "city": True, "district": "市直", "strict": "exam"},
    {"name": "长沙市教育局 · 教师招聘", "url": "http://jyj.changsha.gov.cn/zfxxgk/fdzdgk/jszp/", "type": "官方", "mode": "list", "city": True, "district": "市直", "strict": "exam"},
    {"name": "长沙市教育局 · 人事信息", "url": "http://jyj.changsha.gov.cn/zfxxgk/fdzdgk/rsxx/", "type": "官方", "mode": "list", "city": True, "district": "市直", "strict": "exam"},
    {"name": "长沙市卫健委 · 人事信息", "url": "http://wsjkw.changsha.gov.cn/zfxxgk/fdzdgknr/rsxx_1154/", "type": "官方", "mode": "list", "city": True, "district": "市直", "strict": "exam"},
    {"name": "长沙市卫健委 · 通知公告", "url": "http://wsjkw.changsha.gov.cn/zfxxgk/tzgg_1150/", "type": "官方", "mode": "list", "city": True, "district": "市直", "strict": "core"},
    # ---- 区县（市）----
    {"name": "芙蓉区 · 人事信息", "url": "http://www.furong.gov.cn/affairs/fdzdgknr/personnel/", "type": "官方", "mode": "list", "city": True, "district": "芙蓉区", "strict": "exam"},
    {"name": "芙蓉区 · 通知公告", "url": "http://www.furong.gov.cn/affairs/fdzdgknr/qtfdxx/notice/", "type": "官方", "mode": "list", "city": True, "district": "芙蓉区", "strict": "core"},
    {"name": "天心区 · 考录招聘", "url": "http://www.tianxin.gov.cn/zwgk8/xxgkml9/rsxx7831/klzp917/", "type": "官方", "mode": "list", "city": True, "district": "天心区", "strict": "exam"},
    {"name": "天心区 · 人事信息", "url": "http://www.tianxin.gov.cn/zwgk8/xxgkml9/rsxx7831/", "type": "官方", "mode": "list", "city": True, "district": "天心区", "strict": "exam"},
    {"name": "岳麓区 / 湘江新区 · 人事信息", "url": "http://www.yuelu.gov.cn/yl_xxgk/xxgkml/rsxx/", "type": "官方", "mode": "list", "city": True, "district": "岳麓区 / 湘江新区", "strict": "exam"},
    {"name": "岳麓区 · 通知公告", "url": "http://www.yuelu.gov.cn/yl_xxgk/tzgg/", "type": "官方", "mode": "list", "city": True, "district": "岳麓区", "strict": "core"},
    {"name": "开福区 · 招考招录", "url": "http://www.kaifu.gov.cn/zfxxgk/fdzdgknr/rsxx/zkxx/", "type": "官方", "mode": "list", "city": True, "district": "开福区", "strict": "exam"},
    {"name": "开福区 · 人事信息", "url": "http://www.kaifu.gov.cn/zfxxgk/fdzdgknr/rsxx/", "type": "官方", "mode": "list", "city": True, "district": "开福区", "strict": "exam"},
    {"name": "雨花区 · 通知公告", "url": "http://www.yuhua.gov.cn/zwgk97/jcxxgk/qtfdxx/tzgg19_1/", "type": "官方", "mode": "list", "city": True, "district": "雨花区", "strict": "core"},
    {"name": "雨花区 · 人事信息", "url": "http://www.yuhua.gov.cn/zwgk97/jcxxgk/rsxx/", "type": "官方", "mode": "list", "city": True, "district": "雨花区", "strict": "exam"},
    {"name": "望城区 · 招考录用", "url": "http://www.wangcheng.gov.cn/xxgk_343/qzfxxgkml/gkmlrsxx/gkmlzkxx/", "type": "官方", "mode": "list", "city": True, "district": "望城区", "strict": "exam"},
    {"name": "望城区 · 通知公告", "url": "http://www.wangcheng.gov.cn/xxgk_343/qzfxxgkml/qtzfxxgk_131516/gkmltzgg/", "type": "官方", "mode": "list", "city": True, "district": "望城区", "strict": "core"},
    {"name": "浏阳市 · 通知公告", "url": "http://www.liuyang.gov.cn/zwgk/zfxxgk/fdzdgknr/qtfdxx/tzgg/", "type": "官方", "mode": "list", "city": True, "district": "浏阳市", "strict": "core"},
    {"name": "浏阳市 · 人事信息", "url": "http://www.liuyang.gov.cn/zwgk/zfxxgk/fdzdgknr/rsxx/", "type": "官方", "mode": "list", "city": True, "district": "浏阳市", "strict": "exam"},
    {"name": "宁乡市 · 部门通知公告", "url": "http://www.nxcity.gov.cn/zw229/fdzdgknr/qtfdxx/tzgg63_1/", "type": "官方", "mode": "list", "city": True, "district": "宁乡市", "strict": "core"},
]
# 长沙县政府门户（www.csx.gov.cn）目前是纯 JS 壳页，无静态可解析列表，如实不纳入扫描。

# ---------- 准入过滤：湖南地域 + 公务员 / 事业单位（2026-12-04 用户要求去噪） ----------
# 用户反馈：自动收录里混进了外省信息，以及不是公务员 / 事业单位的内容。
# 下面这套规则同时用于「抓取时过滤」「自动发布前校验」和「存量清理」，
# 保证清完之后每天 08:00 的定时任务也不会再把噪音带回来。
HUNAN_PLACE = re.compile(
    r"湖南|湘江新区|长沙|株洲|湘潭|衡阳|邵阳|岳阳|常德|张家界|益阳|郴州|"
    r"永州|怀化|娄底|湘西|岳麓|望城|浏阳|宁乡|芙蓉|天心|开福|雨花|长沙县|星沙"
)
# 湖南官方信源（名称或域名）：这些栏目抓到的内容默认属于湖南范围，
# 即使标题里没写「湖南」二字（例：南华大学附属第二医院招聘，来源是省人社厅）。
HUNAN_OFFICIAL_SRC = re.compile(
    r"湖南|长沙|红星网|湘江新区|岳麓|望城|浏阳|宁乡|芙蓉|天心|开福|雨花|"
    r"hunan\.gov\.cn|changsha\.gov\.cn|hxw\.gov\.cn|furong\.gov\.cn|tianxin\.gov\.cn|"
    r"yuelu\.gov\.cn|kaifu\.gov\.cn|yuhua\.gov\.cn|wangcheng\.gov\.cn|"
    r"liuyang\.gov\.cn|nxcity\.gov\.cn|csx\.gov\.cn"
)
# 全国性聚合 / 培训机构：来源名含「湖南」也只算机构，必须靠标题里的湖南地名判定地域
AGENCY_SRC = re.compile(r"高校人才网|中公|易考吧|gaoxiaojob|offcn|etest8")
# 公务员 / 事业单位主体信号（自动收录条目必须命中）
PUBLIC_BODY = re.compile(
    r"公务员|参公|参照公务员|选调生|选调|省考|国考|人民警察|招警|公安|遴选|机关|党校|"
    r"事业单位|事业编|事业编制|编制内|公办|公立|教师招聘|教职工|人才选拔|适岗能力|"
    r"人民医院|附属医院|医院|大学|学院|学校|中学|小学|幼儿园|职业技术学院|职业学院|"
    r"疾控|卫生健康|卫生|研究院|研究所|图书馆|文化馆|博物馆|档案馆|"
    r"街道|乡镇|社区|财政|人社|气象|水文|地质|师范|高等专科学校"
)
# 聚合站条目要求更严格：必须明确写出事业单位 / 公务员 / 公开招聘主体
STRICT_BODY = re.compile(
    r"公务员|参公|选调生|选调|省考|国考|人民警察|招警|公安|遴选|机关|"
    r"事业单位|事业编|编制|公办|公立|直属事业单位|公开招聘"
)
# 招录行为词
RECRUIT_WORD = re.compile(
    r"招聘|招录|招考|录用|公开选调|选调|遴选|资格复审|资格审查|体检|考察|递补|"
    r"拟聘用|拟录用|拟聘|岗位表|职位表|报名|笔试|面试|公示|公告"
)
# 明确不属于公务员 / 事业单位招录的内容，优先级最高
OFF_TOPIC = re.compile(
    # 培训 / 备考资料 / 考务杂项（不是招录公告）
    r"教资|教师资格考试|教师资格认定|教师资格证|面试示范课|逐字稿|知识点|导图|题训|试题汇编|题库|课程|辅导|"
    r"系统班|班次|网校|领取|加群|优惠|手册|真题|备考|考情|题型|预测|解读|"
    # 机构软文 / 备考分析：不是招录公告
    r"何时发布|在哪发布|会涨吗|趋势分析|避坑|选岗|怎么找|时间规律|发布入口|前瞻|"
    r"竞争格局|数据对比|专业需求结构|身份门槛|性别比例|客观呈现|具体特征|"
    r"^(20\d{2})?(湖南|国考|省考).{0,12}(解析|指南|前瞻|分析|解读)|近5年|备考指南|报考指南|"
    r"考点地图|考试纪律|告知书|准考证|成绩查询|合格标准|证书领取|"
    # 职业资格 / 专业技术考试（不是公务员或事业单位招录）
    r"专业技术资格|执业资格|水平考试|职称考试|职称评审|统计专业技术|卫生专业技术|"
    r"护士执业|执业医师|计算机应用能力|外语水平|学业水平|资格考试通知|数字技术应用能力|"
    # 非编 / 非事业编 / 企业化用人
    r"编外|非事业编制|非在编|不在编|劳务派遣|合同制|临聘|项目聘用|非全日制|"
    r"警务辅助人员|辅警|社区专职工作人员|社区工作者|公益性岗位|"
    r"博士后|博后|课题组|助理研究员|研究助理|海外优青|学术新秀|学科带头人|"
    r"教授招聘|系主任|中高层干部|科研助理|年薪|安家费|奖励补贴|"
    # 企业 / 国企 / 校园招聘 / 军队文职
    r"国有企业|央企|国企|校园招聘|宣讲会|双选会|招聘会&|引才活动|求贤公告|"
    r"出海引才|PI大厅|博后活动|需求发布|中小创新型|企业研发|有限公司|集团公司|"
    r"军队文职|文职人员|现役|专职消防员|消防技术服务队|"
    # 政策新闻 / 表彰 / 队伍建设（不是招录公告）
    r"答记者问|修订印发|制度保障|生力军|人民满意的公务员|科学谋划|锻造|"
    r"队伍建设|表彰|专访|综述|答问|管理办法|五个办法|"
    # 栏目导航 / 泛聚合（以这些词开头的都是频道页，不是具体公告）
    r"^招聘会|^双一流院校人才招聘|^本科院校人才招聘|^高职高专人才招聘|"
    r"^党校（行政学院）|^学科带头人|^校长、院长|^教学科研人才招聘|^教辅、行政|"
    r"^中国科学院系统|^人文社科研究机构|^自然与应用科研机构|^企业研发机构|"
    r"^机关与事业单位统一招考|^机关与事业单位自主招聘|^职业学校、中专|"
    r"^卫生系统统一招聘|^医疗单位自主招聘|^医卫院校|^国有（政府）企业|"
    r"^中小创新型企业|^博后公告|^出海引才|^热招|^寻找同路人|^国家公务员招录公告|"
    r"招聘信息$|公告汇总|公告群|公告查看|试题合集|信息汇总|合集"
)
# 纯招录词拼成的短标题（栏目名而非公告），如「事业单位公开招聘（选调）考试」
NAV_TITLE = re.compile(
    r"(?:(?:公开)?(?:招聘|招录|招考|考试|录用|选调|公示|公告|信息|工作|人员|"
    r"事业单位|公务员|教师|人才|岗位|职位|（[^）]*）|[（）、·\s]))+"
)

# ---------- 时效性 / 面向社会招录 / 考点线索（2026-12-05 用户要求） ----------
# ① 只收录近 12 个月的公告：政务站的列表页常把 2022—2024 年的历史归档也吐出来，
#    旧公告被当成新公告发布、还一律标「预告」，这里按发布日期设硬门槛。
NOTICE_WINDOW_DAYS = 365
TOPIC_WINDOW_DAYS = 365
# ② 面向体制内部 / 非面向社会招录：在职遴选、在职选调、职称评审、内部交流等，
#    不属于「公务员 / 事业单位面向大众的招考」，优先级最高。
#    注意：选调生（常规选调 / 定向选调公告）与「公开招聘（选调）」不受影响。
INTERNAL_ONLY = re.compile(
    r"公开遴选|遴选公务员|遴选工作人员|遴选面试|遴选体检|遴选综合成绩|遴选成绩|"
    r"拟调入|拟选调人员|公开选调\s*公务员|选调公务员|"
    r"人才交流|内部交流|内部竞聘|竞聘上岗|竞争上岗|轮岗|转任|跟班学习|挂职锻炼|"
    r"职称评审|职称面试|副高职称|高级职称|专业技术资格|执业资格|"
    r"任前公示|职务任免|干部调整|领导班子成员"
)
# ③ 考点 / 考务类线索：不进招考公告列表，单独沉淀到「热议考点」板块
TOPIC_SIGNAL = re.compile(
    r"考点|大纲|真题|命题|时政|政治理论|申论|行测|公基|公共基础知识|"
    r"备考|复习|模考|题型|高频|考情|常见问题|温馨提醒|考试说明|答题技巧|"
    r"命题趋势|试卷结构|分值分布|素材|热点专题|考试科目|考试内容"
)
TOPIC_NOISE = re.compile(
    r"课程|辅导|系统班|班次|网校|教材|一对一|咨询电话|报名入口|加群|领取|优惠|购课|协议班|"
    r"保过|内部名额|包过|押题|密卷|付费|微信|直播|体验课|题库|试题汇编|"
    r"拟聘用|资格复审|资格审查|体检|递补|公示|岗位表|职位表|公开招聘公告"
)
# 只有官方信源的考点 / 考务信息才自动进入热议考点，机构与社媒研判只作线索，不自动收录
TOPIC_OFFICIAL_SRC = re.compile(
    r"人社|人民政府|政府网|红星网|公务员局|教育部|中国政府网|考试院|人事考试|党校|"
    r"hunan\.gov\.cn|changsha\.gov\.cn|hxw\.gov\.cn|scs\.gov\.cn|gov\.cn"
)


def _today():
    """Asia/Shanghai 当天，供所有时效判定使用（避免依赖本地时区）。"""
    return datetime.now(timezone(timedelta(hours=8))).date()


def _as_date(v):
    """宽松解析 YYYY-MM-DD，解析失败返回 None（不把文案里的日期误判成节点）。"""
    s = str(v or "")[:10]
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except Exception:
        return None


FLOW_ONLY = re.compile(
    r"公示|拟聘用|拟录用|名单|体检|资格复审|资格审查|递补|考察|成绩|入围|"
    r"取消|核减|修改|变更|温馨提醒|温馨提示|常见问题|面试公告|考核公告|实际操作"
)


def auto_status(pub_date, today=None, title=""):
    """自动收录公告的状态：不再一律标「预告 / 待发布」。

    只有真正「公告待发布」的人工条目才用 upcoming；自动条目按发布日期距今天数
    派生，避免 2022 / 2023 年的历史公告仍显示「预告」。公示 / 流程类信息本身
    不是「正在报名」的公告，一律不派生为 open。报名时间以官方原文为准。
    """
    d = _as_date(pub_date)
    if not d:
        return "upcoming"
    days = ((today or _today()) - d).days
    if FLOW_ONLY.search(str(title or "")):
        return "archived" if days > 90 else "closed"
    if days <= 30:
        return "open"
    if days <= 90:
        return "closed"
    return "archived"


def topic_relevance(title, source="", url="", date="", today=None):
    """考点类线索准入：只收湖南官方信源发布的考点 / 考务 / 备考提示。

    机构软文、外省内容、招录公告本身、超出时窗的历史信息一律不收，
    避免把培训广告或旧公告带回「热议考点」。
    """
    t = (title or "").strip()
    if not (8 <= len(t) <= 70):
        return False, "标题长度异常"
    if not TOPIC_SIGNAL.search(t):
        return False, "非考点 / 考务类内容"
    if TOPIC_NOISE.search(t) or INTERNAL_ONLY.search(t):
        return False, "培训软文 / 招录公告 / 内部信息"
    if not (TOPIC_OFFICIAL_SRC.search(source or "") or TOPIC_OFFICIAL_SRC.search(url or "")):
        return False, "非官方信源（机构 / 社媒考点线索不自动收录）"
    if not (HUNAN_PLACE.search(t) or HUNAN_OFFICIAL_SRC.search(source or "")
            or HUNAN_OFFICIAL_SRC.search(url or "")):
        return False, "非湖南地区"
    d = _as_date(date)
    if d:
        delta = ((today or _today()) - d).days
        if delta > TOPIC_WINDOW_DAYS:
            return False, "考点信息超过收录时窗"
        if delta < -30:
            return False, "日期明显超前"
    return True, "湖南官方栏目考点 / 考务信息"


def relevance(title, source="", url="", city=False, date="", manual=False, today=None):
    """准入判定：只保留「湖南地区 + 公务员 / 事业单位招录」条目。

    返回 (是否保留, 原因)。extract_items / auto_publish_inbox / denoise_existing
    共用同一套规则，避免清理完存量后定时任务又把噪音抓回来。
    """
    t = (title or "").strip()
    s, u = source or "", url or ""
    if len(t) < 8:
        return False, "标题过短 / 栏目导航"
    # 面向体制内部（在职遴选 / 在职选调 / 职称评审 / 内部交流）不是面向大众的招录
    if INTERNAL_ONLY.search(t):
        return False, "面向体制内部 / 非面向社会招录"
    if OFF_TOPIC.search(t) or NAV_TITLE.fullmatch(t):
        return False, "非公务员 / 事业单位招录内容"
    if not RECRUIT_WORD.search(t):
        return False, "无招录行为特征"
    # 只收录近 12 个月：拦截政务站历史归档页里的 2022—2024 年旧公告
    d = _as_date(date)
    if d and ((today or _today()) - d).days > NOTICE_WINDOW_DAYS:
        return False, "公告超过收录时窗（仅收录近 12 个月）"
    if manual:
        return True, "人工核验条目（已确认湖南公考范围）"
    agency = bool(AGENCY_SRC.search(s) or AGENCY_SRC.search(u))
    official_hunan = (not agency) and (
        city or bool(HUNAN_OFFICIAL_SRC.search(s) or HUNAN_OFFICIAL_SRC.search(u)))
    # 湖南官方人事栏目本身就是招录栏目，靠 OFF_TOPIC 排除职业资格考试、编外用人、
    # 军队文职、政策新闻等明显噪音即可；聚合站与来源不明的条目仍要卡主体特征。
    if not official_hunan and not PUBLIC_BODY.search(t):
        return False, "缺少公务员 / 事业单位主体特征"
    if agency:
        # 聚合站的「公告汇总 / 招录公告」导航页没有具体年份，一律不收；
        # 日期字段可能只是列表页捕获日，不能当作具体公告的凭证。
        if not re.search(r"20\d{2}", t):
            return False, "全国聚合站栏目导航 / 无具体公告年份"
        if not STRICT_BODY.search(t):
            return False, "聚合站条目未标明事业单位 / 公务员主体"
        if not HUNAN_PLACE.search(t):
            return False, "非湖南地区（聚合站外省信息）"
        return True, "聚合站中明确湖南且属事业单位 / 公务员的条目"
    if official_hunan:
        return True, "湖南官方栏目"
    if HUNAN_PLACE.search(t):
        return True, "标题含湖南地名"
    return False, "非湖南地区"


def classify(title):
    """给线索分类，便于面板只展示「新招考公告」类。"""
    if ALERT_STRONG.search(title):
        return "辟谣"
    if re.search(r"拟聘用|公示|名单|递补|体检结果|考察结果", title):
        return "公示"
    if re.search(r"真题|考点|大纲|考情|题型|备考|高频|预测|解读", title):
        return "考点"
    if re.search(r"公告|招聘|招录|招考|选拔|职位表|岗位表|报名|资格审查|资格复审|体检|考察|递补|笔试|面试|录用|选调|岗位计划", title):
        return "公告"
    return "其他"


def log(msg):
    print(msg, flush=True)


RETRYABLE_STATUS = {403, 418, 429, 500, 502, 503, 504}


def _browser_headers(url):
    """贴近真实浏览器的请求头，降低政务站 WAF 返回 418 / 拦截页的概率。"""
    p = urlparse(url)
    return {
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Accept-Encoding": "gzip, deflate",
        "Cache-Control": "no-cache",
        "Upgrade-Insecure-Requests": "1",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "same-origin",
        "Connection": "keep-alive",
        "Referer": f"{p.scheme}://{p.netloc}/",
    }


def http_get(url):
    """兼容政务站：https 失败降级 http、跳过国密证书校验，并做多轮退避重试。

    GitHub Actions 的境外 runner 访问部分长沙政务站会出现连接重置 / TLS 握手失败 /
    WAF 418 拦截。这里对每个协议做 3 轮退避重试，并把 418/403/429/5xx 视为可重试；
    仍失败则如实记入扫描日志，绝不编造内容。
    """
    variants = [url]
    if url.startswith("https://"):
        variants.append("http://" + url[8:])
    elif url.startswith("http://"):
        variants.append("https://" + url[7:])
    last = None
    for u in variants:
        headers = _browser_headers(u)
        for attempt in range(3):
            try:
                r = requests.get(u, headers=headers, timeout=TIMEOUT, verify=False)
                if r.status_code == 200 and len(r.content) > 500:
                    r.encoding = r.apparent_encoding or "utf-8"
                    return r.text, u, None
                last = f"HTTP {r.status_code} ({len(r.content)} bytes)"
                if r.status_code not in RETRYABLE_STATUS:
                    break
            except Exception as e:
                last = f"{type(e).__name__}: {str(e)[:90]}"
            if attempt < 2:
                time.sleep(0.6 * (attempt + 1))
    return None, url, last


def link_title(a):
    """提取链接文本。

    不少政务站（TRS WCM）写成 <a href="..."/>标题</a> 这种不规范自闭合标签，
    BeautifulSoup 会把 a 解析成空标签、标题落在后面的文本节点里。旧版只取
    a.get_text()，整页链接都会被判成空标题，栏目看上去「一条公告都没有」。
    """
    t = re.sub(r"\s+", " ", a.get_text(" ", strip=True)).strip()
    if t:
        return t
    nxt = a.next_sibling
    if nxt is not None and not getattr(nxt, "name", None):
        t = re.sub(r"\s+", " ", str(nxt)).strip()
        if t:
            return t
    if a.parent:
        t = re.sub(r"\s+", " ", a.parent.get_text(" ", strip=True)).strip()
        # 列表常见结构 <li><span>2026-11-27</span><a .../>标题</a></li>
        t = re.sub(r"^20\d{2}[-/年.]\d{1,2}[-/月.]\d{1,2}日?\s*", "", t).strip()
        return t
    return ""


def extract_items(html, base_url, target):
    """从列表页提取「标题 + 链接 + 日期」候选。

    - mode=alert 的官方目标只收「声明 / 提示」类标题；
    - city=True 的长沙本市栏目走独立的招考词表 + 噪音表，并要求有发布日期、
      链接指向文章页，避免把栏目导航、侧栏、工程招标公告收成招考公告；
    - 其余目标沿用原有招录关键词。
    无论哪种，命中辟谣关键词的官方线索都会标记 autoPublish=false，
    只进入人工核对池，不自动发布到站点。
    """
    source_name = target["name"]
    official = target.get("type") in ("官方", "官方辟谣")
    alert_only = target.get("mode") == "alert"
    city = bool(target.get("city"))
    strict = target.get("strict")
    if alert_only:
        pattern, noise = ALERT_WIDE, NOISE
    elif city:
        pattern = CS_CORE if strict == "core" else CS_KEYWORDS
        noise = CS_NOISE
    else:
        pattern, noise = KEYWORDS, NOISE
    soup = BeautifulSoup(html, "html.parser")
    items, seen = [], set()
    for a in soup.find_all("a", href=True):
        title = link_title(a)
        if not (8 <= len(title) <= 70):
            continue
        if not pattern.search(title) or noise.search(title):
            continue
        href = urljoin(base_url, a["href"])
        if not href.startswith("http") or urlparse(href).netloc == "":
            continue
        # 去掉锚点
        href = href.split("#")[0]
        # 尝试从链接所在行 / 父节点文本里找日期
        ctx = a.parent.get_text(" ", strip=True) if a.parent else title
        date = ""
        m = DATE_RE.search(ctx) or DATE_RE.search(title)
        if m:
            date = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
        # 本市栏目：只收带日期的文章页，过滤栏目导航（目录页通常以 / 结尾）
        if city and (not date or href.endswith("/")):
            continue
        key = (title, href)
        if key in seen:
            continue
        seen.add(key)
        # 准入过滤：外省信息与非公务员 / 事业单位内容不进线索池。
        # alert 模式的官方辟谣哨兵是人工核对池，不适用招录准入规则。
        item_kind = classify(title)
        if not alert_only:
            # 先判考点：官方考点 / 考务信息（大纲、题型、温馨提醒、常见问题等）
            # 不是招录公告，直接进「热议考点」线索池，不再当成招考公告发布，
            # 避免出现「信息流里明明是考点，却没进热议考点」。
            tok, _ = topic_relevance(title, source_name, href, date=date)
            if tok:
                item_kind = "考点"
            else:
                allowed, reason = relevance(title, source_name, href, city=city, date=date)
                if not allowed:
                    continue
        item = {"title": title, "url": href, "date": date, "source": source_name,
                "kind": item_kind,
                "foundAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        if item_kind == "考点":
            item["topicOnly"] = True
        if city:
            item["cityLocal"] = True
            item["district"] = target.get("district", "市直")
        # 官方站点命中辟谣关键词 → 单独标记为「需人工核对的辟谣线索」
        if official and ALERT_STRONG.search(title):
            item["kind"] = "辟谣"
            item["autoPublish"] = False
            item["risk"] = "疑似官方声明 / 防骗提示；需核对发布主体与原文链接后才可进入 antiFraud 区"
        items.append(item)
    return items[:40]


def known_titles():
    """已收录公告 / 考点标题，用于去重。"""
    content = json.loads((DATA / "content.json").read_text(encoding="utf-8"))
    titles = [n["title"] for n in content["notices"]] + [t["title"] for t in content["hotTopics"]]
    # 已收录的辟谣条目也参与去重，避免同一份声明反复进线索池
    titles += [a["title"] for a in (content.get("antiFraud") or [])]
    return titles, content


def norm(s):
    return re.sub(r"[\s（）()【】\[\]·、，,。.:：;；\"'“”‘’]", "", s)


def is_known(title, known):
    t = norm(title)
    for k in known:
        kn = norm(k)
        if kn and (kn in t or t in kn) and min(len(kn), len(t)) >= 10:
            return True
    return False


def _common_prefix(a, b):
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    return i


def _batch_no(s):
    m = re.search(r"第([一二三四五六七八九十\d]+)[批轮次]", s)
    return m.group(1) if m else ""


# 招录流程的不同阶段：招聘公告 / 拟聘用名单公示 / 资格复审通知 不是同一份公告，
# 即使标题前缀完全一致也不能合并（公示标题常沿用招聘公告名称）。
FLOW_STAGE = re.compile(
    r"拟聘用|拟录用|拟聘|拟录|名单|公示|体检|资格复审|资格审查|递补|考察|"
    r"入围|成绩|排名|结果|取消|核减|变更|调整|温馨提醒|温馨提示|常见问题"
)


def _flow_stage(s):
    return tuple(sorted(set(FLOW_STAGE.findall(s))))


def find_duplicate_notice(title, notices, manual_only=True):
    """找与 title 指向同一份公告的已有条目，用于消除「人工版 + 自动版」重复收录。

    保守匹配：规范化标题完全相等，或公共前缀 ≥14 字、占较短标题 ≥80%、长度差 ≤10；
    并额外要求批次 / 轮次一致、招录流程阶段一致，避免把「第二批」「拟聘用名单」
    等不同公告误合并。manual_only=True 时只在人工条目里找主条目。
    """
    t = norm(title or "")
    if len(t) < 10:
        return None
    pool = [n for n in notices
            if (not manual_only or not n.get("autoPublished")) and not n.get("duplicateOf")]
    for n in pool:
        tn = norm(str(n.get("title") or ""))
        if len(tn) < 10:
            continue
        if t == tn:
            return n
        bt, bn = _batch_no(t), _batch_no(tn)
        if bt and bn and bt != bn:
            continue
        if _flow_stage(t) != _flow_stage(tn):
            continue
        cp = _common_prefix(t, tn)
        short = min(len(t), len(tn))
        if cp >= 14 and cp / short >= 0.8 and abs(len(t) - len(tn)) <= 10:
            return n
    return None


def load_inbox():
    p = DATA / "inbox.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"items": []}


def check_anti_fraud_links(content):
    """巡检已收录辟谣条目的原文链接是否仍可访问。

    「官方辟谣」类别里每天真正自动执行、且可验证的动作：只做可达性检查，
    不改写任何条目；结果写入 data/anti-fraud-check.json 供页面展示。
    境外网络不通只如实记录，不视为构建失败。
    """
    out = []
    for a in (content.get("antiFraud") or []):
        url = a.get("sourceUrl") or ""
        rec = {"id": a["id"], "title": a.get("title", ""), "url": url, "ok": False, "status": 0}
        if url:
            try:
                r = requests.get(url, headers={"User-Agent": UA, "Accept": "*/*"},
                                 timeout=8, verify=False, stream=True)
                rec["status"] = r.status_code
                rec["ok"] = r.status_code < 400
                r.close()
            except Exception as e:
                rec["error"] = type(e).__name__
        out.append(rec)
    result = {
        "checkedAt": datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M"),
        "total": len(out),
        "ok": sum(1 for x in out if x["ok"]),
        "items": out,
    }
    (DATA / "anti-fraud-check.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def scan(mode, dry_run):
    known, content = known_titles()
    inbox = load_inbox()
    # 已被去噪规则剔除的 URL 记入黑名单，防止下次扫描又抓回来重新发布
    existing_urls = {i["url"] for i in inbox["items"]} | set(inbox.get("excludedUrls") or [])
    # 长沙本市栏目与原有信源一起纳入每日 / 每周扫描
    all_targets = SCAN_TARGETS + CS_LOCAL_TARGETS
    targets = all_targets if mode == "daily" else [t for t in all_targets if t["mode"] == "list"]
    results, new_items, alert_items = [], 0, 0
    city_targets = sum(1 for t in targets if t.get("city"))
    city_ok, city_new = 0, 0
    seen_titles = set()

    log(f"[{mode}] 开始扫描 {len(targets)} 个目标（长沙本市 {city_targets} 个），快照 {content['meta']['snapshotDate']}")

    # 抓取阶段并发：国内政务站偶发抖动，串行会把总耗时拖到十几分钟；
    # 入库阶段仍按原顺序，保证去重与日志稳定。
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [None if t["mode"] == "manual" else pool.submit(http_get, t["url"]) for t in targets]
    fetched = []
    for t, f in zip(targets, futs):
        if f is None:
            fetched.append(None)
            continue
        try:
            fetched.append(f.result())
        except Exception as e:
            fetched.append((None, t["url"], f"{type(e).__name__}: {str(e)[:90]}"))

    for idx, t in enumerate(targets):
        if t["mode"] == "manual":
            results.append({"name": t["name"], "url": t["url"], "ok": False,
                            "reason": "社媒站点需登录 / 反爬，标记为「人工核验」，不自动抓取"})
            log(f"  · {t['name']} → 人工核验（跳过抓取）")
            continue
        html, final_url, err = fetched[idx]
        if err or not html:
            results.append({"name": t["name"], "url": t["url"], "ok": False,
                            "city": bool(t.get("city")), "reason": err or "空响应"})
            log(f"  ✗ {t['name']} → {err or '空响应'}")
            continue
        if t.get("city"):
            city_ok += 1
        items = extract_items(html, final_url, t)
        added, alerts = 0, 0
        for it in items:
            # 同一轮里不同信源常转载同一份公告（如市政府镜像 vs 人社局），按标题去重
            tk = norm(it["title"])
            if tk in seen_titles:
                continue
            seen_titles.add(tk)
            if it["url"] in existing_urls or is_known(it["title"], known):
                continue
            # 机构站点的无日期泛内容（课程、资讯栏目等）不进入线索池
            if t["type"] == "机构" and not it["date"] and it["kind"] in ("其他", "考点"):
                continue
            # 官方辟谣目标里没命中声明类关键词的普通新闻，不进池
            if t.get("mode") == "alert" and it["kind"] != "辟谣":
                continue
            it["verified"] = False
            it["mode"] = mode
            if it["kind"] == "辟谣":
                it["autoPublish"] = False
                alerts += 1
            it["id"] = "INBOX-" + str(len(inbox["items"]) + 1).zfill(4)
            inbox["items"].append(it)
            existing_urls.add(it["url"])
            added += 1
        new_items += added
        alert_items += alerts
        if t.get("city"):
            city_new += added
        results.append({"name": t["name"], "url": final_url, "ok": True,
                        "city": bool(t.get("city")), "district": t.get("district", ""),
                        "candidates": len(items), "new": added, "alerts": alerts})
        log(f"  ✓ {t['name']} → 候选 {len(items)} 条，新增线索 {added} 条" +
            (f"（其中辟谣线索 {alerts} 条 → 人工核对池，不自动发布）" if alerts else ""))
    log(f"  长沙本市：{city_targets} 个栏目，成功 {city_ok} 个，新增 {city_new} 条公告线索")

    # 官方辟谣类别：每天巡检已收录条目的原文链接可达性（不改写条目）
    link_check = None
    if not dry_run:
        log("巡检已收录辟谣条目的原文链接 …")
        link_check = check_anti_fraud_links(content)
        log("  → %d/%d 条可访问（网络不通如实记录，不影响重建）" % (link_check["ok"], link_check["total"]))

    stamp = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S %z")
    log_entry = {"time": stamp, "mode": mode, "targets": len(targets),
                 "ok": sum(1 for r in results if r["ok"]), "failed": sum(1 for r in results if not r["ok"]),
                 "newCandidates": new_items, "antiFraudCandidates": alert_items,
                 "cityTargets": city_targets, "cityOk": city_ok, "cityNew": city_new,
                 "results": results}
    if link_check:
        log_entry["antiFraudLinks"] = {"total": link_check["total"], "ok": link_check["ok"]}

    if not dry_run:
        (DATA / "inbox.json").write_text(json.dumps(inbox, ensure_ascii=False, indent=2), encoding="utf-8")
        logs = []
        lp = DATA / "scan-log.json"
        if lp.exists():
            logs = json.loads(lp.read_text(encoding="utf-8"))
        logs.append(log_entry)
        (DATA / "scan-log.json").write_text(json.dumps(logs[-60:], ensure_ascii=False, indent=2), encoding="utf-8")
        log(f"\n已写入 inbox.json（累计 {len(inbox['items'])} 条线索）与 scan-log.json")

        # 用户已授权：线索池中的公告直接发布为正式招考条目（按 URL 幂等去重）
        auto_publish_inbox(rebuild=False)

        # 关键：扫描后必须重建页面，否则定时任务跑了站点也不会变。
        # 快照日表示「截至今天已完成一次扫描 + 自动发布」。
        now = datetime.now(timezone(timedelta(hours=8)))
        cp = DATA / "content.json"
        try:
            c = json.loads(cp.read_text(encoding="utf-8"))
            c["meta"]["snapshotDate"] = now.strftime("%Y-%m-%d")
            c["meta"]["snapshotTime"] = now.strftime("%H:%M")
            cp.write_text(json.dumps(c, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:
            log("更新快照时间失败（不影响重建）：%s" % e)

        # 重建步骤必须检查返回码：过去用 check=False 静默吞掉失败，
        # 会导致「工作流显示绿勾，但页面其实没更新」。现在失败即非零退出。
        import subprocess

        def run_step(args, label):
            r = subprocess.run(args, check=False)
            if r.returncode != 0:
                log("[错误] %s 失败（退出码 %s），页面可能未更新" % (label, r.returncode))
                return False
            return True

        ok = True
        # 附件：每日 08:00 打开公告详情页发现附件、解析 xlsx/docx 岗位表（2026-12-05 补齐）。
        # 必须排在 sync_positions.py 之前：已解析出真实岗位的公告不再生成占位记录。
        ok = run_step([sys.executable, str(ROOT / "scripts" / "sync_attachments.py")], "附件发现与岗位表解析") and ok
        # 岗位库：每日 08:00 把信源抓取到的岗位类公告增量并入（2026-12-05）
        ok = run_step([sys.executable, str(ROOT / "scripts" / "sync_positions.py")], "岗位库每日增量") and ok
        # 热议考点：每日增量并入官方考点线索，每周一全量重算窗口 / 热度 / 归档
        try:
            refresh_hot_topics(mode)
        except Exception as e:
            log("[错误] 热议考点刷新失败：%s" % e)
            ok = False
        if mode == "weekly":
            log("[weekly] 重算统计与 Skill 包 …")
            ok = run_step([sys.executable, str(ROOT / "scripts" / "export_positions.py")], "重算岗位表") and ok
            # --bump：升 patch 版本、刷新数据快照、写更新记录、给全部参考文档打周更标记，
            # 再重新打包 zip / SKILL.md。过去只重建两份 references，版本号与日期永远不变，
            # 用户看到的「每周一更新」毫无变化；按 ISO 周幂等，重复跑不会连升版本。
            ok = run_step([sys.executable, str(ROOT / "scripts" / "pack_skill.py"), "--bump"], "周更 Skill（升版本并重新打包）") and ok
        log("重建站点数据 / 信息流 / 单文件 index.html …")
        ok = run_step([sys.executable, str(ROOT / "scripts" / "build_data.py")], "重建站点数据") and ok
        if not ok:
            log("[失败] 重建环节未完成，本次任务以失败退出（避免「绿勾但页面没变」）。")
            sys.exit(1)
        if alert_items:
            log("辟谣线索 %d 条已进人工核对池（autoPublish=false）；核对发布主体与原文链接后才可写入 antiFraud 区。" % alert_items)
        log("完成：扫描 → 自动发布 → 重建 已跑通（辟谣类仍留人工核对池）")
    else:
        log(f"\n[dry-run] 未写文件；本次会新增 {new_items} 条线索（其中辟谣线索 {alert_items} 条）")

    return new_items


def _infer_region(title, source="", url=""):
    """从标题 / 来源推断地域；湖南官方栏目即使标题没写「湖南」也不标成省外。"""
    t = title or ""
    if any(k in t for k in ("长沙", "湘江新区", "湖南", "湘", "岳麓", "望城", "浏阳", "宁乡")):
        return "湖南 / 长沙相关"
    if not AGENCY_SRC.search(source or "") and (
            HUNAN_OFFICIAL_SRC.search(source or "") or HUNAN_OFFICIAL_SRC.search(url or "")):
        return "湖南全省（含长沙）"
    return "省外 / 未标注"


def _infer_source_type(source):
    s = source or ""
    official = ("人社", "人民政府", "红星网", "公务员局", "教育部", "中国政府网", "政府网")
    return "官方" if any(k in s for k in official) else "机构"


def notice_from_inbox(it):
    """把一条信源线索转成页面可渲染的招考公告（不编造未采集到的字段）。"""
    url = str(it.get("url") or "").strip()
    title = str(it.get("title") or "").strip()
    if not url.startswith("http") or len(title) < 6:
        return None
    source = str(it.get("source") or "").strip() or "见原文"
    found = str(it.get("foundAt") or "").strip()
    captured = found[:10]
    pub = str(it.get("date") or "").strip()
    shown_date = pub or captured
    date_note = ("公告发布日期 " + pub) if pub else (
        "页面未标注发布日期，按信源捕获日 " + (captured or "—") + " 展示")
    kind = str(it.get("kind") or "公告")
    # 按公告类型给出可筛选的分类；站内条目均为信源收录，不再单列「自动收录」标签
    category = {"公告": "招录公告", "公示": "招录公示", "其他": "信源资讯"}.get(kind, "信源资讯")
    kind_note = {"公告": "招考公告", "公示": "招录公示",
                 "其他": "政策 / 资讯（非招考公告）"}.get(kind, "信源线索")
    kind_tag = {"公告": "公告", "公示": "公示", "其他": "资讯"}.get(kind, "线索")
    # 长沙本市栏目抓到的线索自带地域，不再靠标题里有没有「长沙」两个字猜测
    city = bool(it.get("cityLocal"))
    district = str(it.get("district") or "").strip()
    city_scope = ("长沙本市 · " + (district or "市直")) if city else ""
    region = city_scope or _infer_region(title, source, url)
    scope_note = (("该条目来自%s官方栏目，属于长沙本市招考信息。" % city_scope) if city
                  else "地域按标题推断，请以官方原文为准。")
    tags = (["长沙本市", district or "市直"] if city else []) + [kind_tag, "原文待核验"]
    return {
        "id": "AUTO-" + hashlib.md5(url.encode("utf-8")).hexdigest()[:10].upper(),
        "title": title,
        "org": source,
        "region": region,
        "cityLocal": city,
        "district": district,
        "category": category,
        "publishDate": shown_date,
        # 自动收录条目不再一律标「预告 / 待发布」：按发布日期派生状态，
        # 真预告只留给「公告待发布」的人工条目。
        "status": auto_status(shown_date, title=title),
        "applyStart": "", "applyEnd": "", "examDate": "",
        "recruits": 0, "positions": 0,
        "itFriendly": False,
        "majorHighlight": "未自动解析岗位表附件；请点击原文核对专业要求与岗位条件。",
        "summary": ("由「%s」收录，类型为%s。%s。%s"
                    "报名时间、招录人数、岗位表与专业要求均以官方原文为准。"
                    % (source, kind_note, date_note, scope_note)),
        "examSubjects": "", "applyMethod": "",
        "sourceName": source,
        "sourceUrl": url,
        "extraSources": [],
        "sourceType": _infer_source_type(source),
        "tags": tags,
        "tip": ((("已确认属于%s；" % city_scope) if city else "请先确认是否属于长沙 / 湖南；") +
                "报考条件请以官方原文为准，核对报名时间、岗位表与专业要求；不要以本页摘要作为报考依据。"),
        "autoPublished": True,
        "capturedAt": found,
    }


def auto_publish_inbox(rebuild=False):
    """把线索池中的公告直接发布为正式招考条目（用户已授权 2026-12-04）。

    幂等：以 sourceUrl 去重，重复运行不会新增重复条目。
    辟谣类（kind=辟谣 / autoPublish=false）保持人工核对，不自动发布。
    """
    inbox = load_inbox()
    cp = DATA / "content.json"
    content = json.loads(cp.read_text(encoding="utf-8"))
    existing = {str(n.get("sourceUrl") or "").strip() for n in content["notices"]}
    excluded = set(inbox.get("excludedUrls") or [])
    added, excluded_added, dup_count = 0, 0, 0
    for it in inbox["items"]:
        kind = str(it.get("kind") or "公告")
        # 考点类线索走 auto_publish_topics()，不发布成招考公告
        if kind in ("辟谣", "考点") or it.get("autoPublish") is False or it.get("excluded"):
            continue
        url = str(it.get("url") or "").strip()
        if not url or url in existing or url in excluded:
            continue
        # 发布前再校验一次：外省 / 非公务员事业单位内容一律不发布
        allowed, reason = relevance(it.get("title", ""), it.get("source", ""), url,
                                    city=bool(it.get("cityLocal")),
                                    date=str(it.get("date") or ""))
        if not allowed:
            excluded.add(url)
            it["excluded"] = True
            it["excludeReason"] = reason
            excluded_added += 1
            continue
        # 同一公告已有人工版（含附件已解析的完整条目）时不再发布自动版，
        # 避免页面上出现「一详一略」的重复卡片；线索仍标记为已处理。
        dup = find_duplicate_notice(it.get("title", ""), content["notices"], manual_only=True)
        if dup:
            it["published"] = True
            it["duplicateOf"] = dup["id"]
            dup_count += 1
            continue
        notice = notice_from_inbox(it)
        if not notice:
            continue
        content["notices"].append(notice)
        existing.add(url)
        it["published"] = True
        it["verified"] = True
        added += 1
    if added or excluded_added or dup_count:
        inbox["excludedUrls"] = sorted(excluded)
        if added:
            cp.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
        (DATA / "inbox.json").write_text(json.dumps(inbox, ensure_ascii=False, indent=2), encoding="utf-8")
    log("自动发布：新增 %d 条招考公告，按准入规则拦截 %d 条，与人工版重复跳过 %d 条（线索池累计 %d 条，按原文 URL 幂等去重）"
        % (added, excluded_added, dup_count, len(inbox["items"])))
    if rebuild and added:
        import subprocess
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_data.py")], check=False)
        if r.returncode != 0:
            log("[错误] 发布后重建失败，退出")
            sys.exit(1)
    return added


def _topic_category(title):
    """从标题推断考点模块，只归类、不编造具体考点内容。"""
    if re.search(r"行测|资料分析|判断推理|言语理解|数量关系|常识判断", title):
        return "行测"
    if re.search(r"申论|大作文|应用文|公文", title):
        return "申论"
    if re.search(r"公共基础知识|公基", title):
        return "公共基础知识"
    if re.search(r"时政|政治理论|十五五|规划|会议精神", title):
        return "时政政治"
    if re.search(r"面试|结构化|无领导", title):
        return "面试"
    if re.search(r"大纲|考试科目|考试内容|试卷结构|分值", title):
        return "考纲与试卷"
    if re.search(r"真题|题型|命题|高频|素材", title):
        return "真题与命题"
    return "考务与备考"


def topic_from_item(it):
    """把一条官方考点 / 考务线索转成「热议考点」条目（字段与人工条目一致）。

    不编造「必考 / 预测 / 命题趋势」：why 与 action 只说明来源与核对方式，
    points 仅从标题里已出现的词提取，未知信息一律留空并指向原文。
    """
    url = str(it.get("url") or it.get("sourceUrl") or "").strip()
    title = str(it.get("title") or "").strip()
    if not url.startswith("http") or len(title) < 8:
        return None
    src = str(it.get("source") or it.get("sourceName") or "").strip() or "见原文"
    pub = (str(it.get("date") or it.get("publishDate") or "").strip()[:10]
           or str(it.get("foundAt") or it.get("capturedAt") or "")[:10])
    years = re.findall(r"20\d{2}", title)
    cat = _topic_category(title)
    keys = ["大纲", "考试科目", "题型", "时政", "政治理论", "申论", "行测", "真题",
            "考务", "备考", "报名", "笔试", "面试", "温馨提醒", "常见问题"]
    points = [k for k in keys if k in title][:4] or ["以官方原文为准"]
    return {
        "id": "HT-AUTO-" + hashlib.md5(url.encode("utf-8")).hexdigest()[:8].upper(),
        "title": title,
        "heat": 72,
        "category": cat,
        "examType": (years[0] + " 年度考试" if years else "湖南公务员 / 事业单位考试"),
        "publishedAt": pub or _today().isoformat(),
        "sourceCount": 1,
        "sources": [{"name": src, "url": url, "type": "官方"}],
        "why": ("由「%s」于 %s 发布，本站按官方信源收录为考点 / 考务线索。"
                "具体内容与适用范围以官方原文为准；本站不作命题预测，也不将其表述为必考。"
                % (src, pub or "近日")),
        "points": points,
        "action": "点击「查看原文」核对考试大纲、科目、题型与时间节点；再结合本站热议考点库按专题复盘。",
        "relatedYears": years[:2] or [str(_today().year)],
        "tags": ["官方原文", cat],
        "autoPublished": True,
        "sourceUrl": url,
        "capturedAt": str(it.get("foundAt") or it.get("capturedAt") or ""),
    }


def auto_publish_topics(rebuild=False):
    """把官方考点 / 考务线索按 URL 幂等并入 content.hotTopics（2026-12-05）。

    只发布 topic_relevance() 通过的官方线索；机构与社媒研判不自动收录，
    避免培训软文混进「热议考点」。
    """
    inbox = load_inbox()
    cp = DATA / "content.json"
    content = json.loads(cp.read_text(encoding="utf-8"))
    topics = content.setdefault("hotTopics", [])
    existing = {str(t.get("sourceUrl") or "").strip() for t in topics}
    titles = {norm(str(t.get("title") or "")) for t in topics}
    excluded = set(inbox.get("excludedUrls") or [])
    added, blocked = 0, 0
    for it in inbox["items"]:
        if it.get("kind") != "考点" or it.get("excluded") or it.get("publishedTopic"):
            continue
        url = str(it.get("url") or "").strip()
        if not url or url in existing or url in excluded:
            continue
        ok, reason = topic_relevance(it.get("title", ""), it.get("source", ""), url,
                                     date=str(it.get("date") or ""))
        if not ok:
            excluded.add(url)
            it["excluded"] = True
            it["excludeReason"] = reason
            blocked += 1
            continue
        title_key = norm(str(it.get("title") or ""))
        if title_key in titles:
            it["publishedTopic"] = True
            continue
        t = topic_from_item(it)
        if not t:
            continue
        topics.append(t)
        existing.add(url)
        titles.add(title_key)
        it["publishedTopic"] = True
        added += 1
    if added or blocked:
        inbox["excludedUrls"] = sorted(excluded)
        cp.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
        (DATA / "inbox.json").write_text(json.dumps(inbox, ensure_ascii=False, indent=2), encoding="utf-8")
    log("热议考点增量：新增 %d 条官方考点 / 考务线索，按准入规则拦截 %d 条" % (added, blocked))
    if rebuild and added:
        import subprocess
        subprocess.run([sys.executable, str(ROOT / "scripts" / "build_data.py")], check=False)
    return added


def refresh_hot_topics(mode="daily"):
    """按设计的时间点维护「热议考点」（2026-12-05）。

      每日 08:00（daily）  ：增量并入官方考点线索 + 滚动更新时间窗 / 最近更新时间
      每周一 09:00（weekly）：额外归档超 1 年的旧考点、对自动条目做热度时间衰减、
                              重算窗口文案，再交给 pack_skill.py 同步 Skill 文档

    过去 hotTopics 是 17 条写死的数据，weekly 只重算岗位表与打包 Skill，
    从未真正更新过考点，这里补上这条链。
    """
    added = auto_publish_topics(rebuild=False)
    cp = DATA / "content.json"
    content = json.loads(cp.read_text(encoding="utf-8"))
    today = _today()
    cutoff = (today - timedelta(days=365)).isoformat()
    archived = 0
    if mode == "weekly":
        kept = []
        for t in content.get("hotTopics", []):
            d = str(t.get("publishedAt") or "")[:10]
            if d and d < cutoff:
                archived += 1
                continue
            # 自动收录条目按时间衰减热度，越旧越低（下限 55）；人工条目保持人工研判分值
            if t.get("autoPublished"):
                age = max(0, (today - (_as_date(d) or today)).days)
                t["heat"] = max(55, round(72 * max(0.75, 1 - age / 900.0)))
            kept.append(t)
        content["hotTopics"] = kept
    # 滚动时间窗与更新节奏，避免页面显示写死的「2025-11-28 起」
    nxt = today + timedelta(days=(7 - today.weekday()) % 7 or 7)
    meta = content["meta"]
    meta["hotWindow"] = "近 1 年（%s 起）" % cutoff
    meta["dataWindow"] = "%s ~ %s（未来 1 年）" % (cutoff, (today + timedelta(days=365)).isoformat())
    meta["knowledgeWindow"] = "近 3 年（%d—%d 职位表 / 大纲 / 真题）" % (today.year - 2, today.year)
    meta["hotTopicsUpdatedAt"] = today.isoformat()
    meta["hotTopicsNextUpdate"] = nxt.isoformat() + " 09:00"
    meta["hotTopicsCron"] = "每日 08:00 增量并入官方考点线索；每周一 09:00 全量重算窗口、热度与归档"
    meta["hotTopicsAutoTotal"] = sum(1 for t in content.get("hotTopics", []) if t.get("autoPublished"))
    meta["hotTopicsArchivedLastWeek"] = archived
    cp.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
    log("热议考点按 %s 节奏刷新：新增 %d 条、归档 %d 条，窗口 %s，下次全量 %s"
        % (mode, added, archived, cutoff, nxt.isoformat()))
    return added


def apply_inbox():
    """把 inbox 中 verified=true 且已补全字段的线索并入 content.json。"""
    inbox = load_inbox()
    # 辟谣线索走独立的人工核对流程，禁止通过 --apply 混进 notices
    blocked = [i for i in inbox["items"] if i.get("kind") == "辟谣" and i.get("autoPublish") is False]
    ready = [i for i in inbox["items"] if i.get("verified") and i.get("notice")]
    if blocked:
        log("跳过 %d 条辟谣线索（autoPublish=false）：需核对发布主体与原文链接后写入 content.json 的 antiFraud 区。" % len(blocked))
    if not ready:
        log("inbox 中没有已核实（verified=true 且含 notice 对象）的线索。")
        log("流程：扫描 → 人工/Agent 打开原文核对 → 在 inbox.json 补全 notice 字段并置 verified=true → --apply")
        return
    content = json.loads((DATA / "content.json").read_text(encoding="utf-8"))
    known = {n["id"] for n in content["notices"]}
    n = 0
    for i in ready:
        notice = i["notice"]
        if notice.get("id") in known or not notice.get("sourceUrl"):
            continue
        notice.setdefault("status", "open")
        notice.setdefault("sourceType", "官方")
        notice.setdefault("tags", [])
        notice.setdefault("tip", "请点击官方原文核对岗位表附件与报名时间。")
        content["notices"].append(notice)
        known.add(notice["id"])
        n += 1
    if n:
        content["meta"]["snapshotDate"] = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
        (DATA / "content.json").write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
        import subprocess
        subprocess.run([sys.executable, str(ROOT / "scripts" / "build_data.py")], check=False)
    log(f"已并入 {n} 条公告并重建站点数据。")


def denoise_existing(dry_run=False):
    """用同一套 relevance() 规则清理存量公告与线索池。

    用户 2026-12-04 要求：外省信息、非公务员 / 事业单位内容都要去掉。
    被剔除条目的原文 URL 写入 inbox.excludedUrls 黑名单，
    scan() 会据此跳过，避免下次扫描又把噪音抓回来发布。
    """
    cp = DATA / "content.json"
    content = json.loads(cp.read_text(encoding="utf-8"))
    inbox = json.loads((DATA / "inbox.json").read_text(encoding="utf-8"))
    excluded = set(inbox.get("excludedUrls") or [])

    kept, removed, migrated_urls = [], [], set()
    today = _today()
    content.setdefault("hotTopics", [])
    topic_urls = {str(t.get("sourceUrl") or "") for t in content["hotTopics"]}
    for n in content["notices"]:
        title = n.get("title", "")
        manual = not bool(n.get("autoPublished"))
        url = str(n.get("sourceUrl") or "").strip()
        # 考点 / 考务类内容不是招考公告：合规的官方线索迁到「热议考点」，
        # 而不是继续混在公告列表里被当成招录信息。
        if not manual and TOPIC_SIGNAL.search(title):
            tok, _ = topic_relevance(title, n.get("sourceName", ""), url,
                                     date=str(n.get("publishDate") or ""), today=today)
            if tok:
                t = topic_from_item(n)
                if t and url and url not in topic_urls:
                    content["hotTopics"].append(t)
                    topic_urls.add(url)
                    migrated_urls.add(url)
                removed.append((title, "考点 / 考务信息 → 迁入热议考点", n.get("sourceName", "")))
                continue
            removed.append((title, "考点 / 考务信息（非招考公告）", n.get("sourceName", "")))
            if url:
                excluded.add(url)
            continue
        ok, reason = relevance(title, n.get("sourceName", ""), url,
                               city=bool(n.get("cityLocal")),
                               date=str(n.get("publishDate") or ""), manual=manual, today=today)
        if ok:
            # 修正历史误标：湖南官方栏目来源却被旧版逻辑标成「省外 / 未标注」
            if n.get("region") == "省外 / 未标注":
                fixed = _infer_region(title, n.get("sourceName", ""), url)
                if fixed != "省外 / 未标注":
                    n["region"] = fixed
            # 修正历史误标：自动收录条目不再一律「预告 / 待发布」
            if n.get("autoPublished"):
                n["status"] = auto_status(n.get("publishDate"), today, title=title)
            kept.append(n)
        else:
            removed.append((title, reason, n.get("sourceName", "")))
            if url:
                excluded.add(url)

    kept_items, removed_items = [], []
    for it in inbox["items"]:
        # 辟谣线索属于人工核对池，不在公告列表，保持原样
        if it.get("kind") == "辟谣":
            kept_items.append(it)
            continue
        u = str(it.get("url") or "").strip()
        # 已迁到热议考点的线索：改归类，避免下次又被当成公告重新发布
        if u in migrated_urls:
            it["kind"] = "考点"
            it["topicOnly"] = True
            it["publishedTopic"] = True
            kept_items.append(it)
            continue
        ok, reason = relevance(it.get("title", ""), it.get("source", ""), u,
                               city=bool(it.get("cityLocal")),
                               date=str(it.get("date") or ""), today=today)
        if ok:
            kept_items.append(it)
        else:
            # 不是招录公告，但属于官方考点 / 考务信息 → 改为考点线索交给热议考点链
            tok, _ = topic_relevance(it.get("title", ""), it.get("source", ""), u,
                                     date=str(it.get("date") or ""), today=today)
            if tok:
                it["kind"] = "考点"
                it["topicOnly"] = True
                if u in topic_urls:
                    it["publishedTopic"] = True
                kept_items.append(it)
                continue
            removed_items.append((it.get("title", ""), reason, it.get("source", "")))
            if u:
                excluded.add(u)

    log("存量去噪（%s）：公告 %d → %d 条（剔除 %d，其中迁入热议考点 %d）；线索 %d → %d 条（剔除 %d）；URL 黑名单累计 %d"
        % ("试跑，不写文件" if dry_run else "写入并重建",
           len(content["notices"]), len(kept), len(removed), len(migrated_urls),
           len(inbox["items"]), len(kept_items), len(removed_items), len(excluded)))
    log("\n公告剔除原因分布：")
    for reason, cnt in Counter(r for _, r, _ in removed).most_common():
        log("  %3d  %s" % (cnt, reason))
    log("\n被剔除的公告标题：")
    for title, reason, src in removed:
        log("  ✗ [%s] %s" % (src[:14], title[:76]))
    if dry_run:
        log("\n[试跑] 未写文件。确认无误后运行：python3 scripts/update_data.py daily --denoise")
        return

    content["notices"] = kept
    content["meta"]["dailyCron"] = (
        "每日 08:00（Asia/Shanghai）扫描 36 个信源（含长沙本市 24 个官方栏目），"
        "仅自动发布近 12 个月湖南地区面向社会的公务员 / 事业单位招录公告；"
        "同时增量更新岗位库与热议考点")
    content["meta"]["weeklyCron"] = (
        "每周一 09:00（Asia/Shanghai）全量重算热议考点窗口 / 热度 / 归档，"
        "重跑职位表统计并重建答疑 Skill")
    content["meta"]["positionsCron"] = (
        "每日 08:00（Asia/Shanghai）把信源抓取到的岗位类公告增量并入岗位库（按原文 URL 幂等）")
    content["meta"]["scopeNote"] = (
        "信息流仅收录近 12 个月湖南地区（省直 + 长沙本市及省内市州）面向社会招录的"
        "公务员、参公与事业单位公告 / 公示；外省信息、职业资格与专业技术考试、编外及非编用人、"
        "企业招聘、面向体制内部的遴选 / 在职选调 / 职称评审 / 内部交流、培训备考资料与政策新闻均不收录。"
        "考点 / 考务类信息单独收录到「热议考点」板块。")
    inbox["items"] = kept_items
    inbox["excludedUrls"] = sorted(excluded)
    cp.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
    (DATA / "inbox.json").write_text(json.dumps(inbox, ensure_ascii=False, indent=2), encoding="utf-8")
    import subprocess
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_data.py")], check=False)
    if r.returncode != 0:
        log("[错误] 去噪后重建失败")
        sys.exit(1)
    log("已写入 content.json / inbox.json 并重建站点。")


def main():
    ap = argparse.ArgumentParser(description="湘考雷达信源扫描器")
    ap.add_argument("mode", choices=["daily", "weekly"], help="daily=每日；weekly=每周")
    ap.add_argument("--apply", action="store_true", help="把已核实的 inbox 线索并入站点（旧人工路径）")
    ap.add_argument("--publish-only", action="store_true", help="不扫描，只把线索池公告自动发布并重建")
    ap.add_argument("--denoise", action="store_true",
                    help="按「湖南地域 + 公务员/事业单位」规则清理存量公告与线索池（可配 --dry-run 试跑）")
    ap.add_argument("--dry-run", action="store_true", help="只扫描 / 只试跑，不写文件")
    args = ap.parse_args()

    if args.denoise:
        denoise_existing(dry_run=args.dry_run)
        return

    if args.publish_only:
        auto_publish_inbox(rebuild=True)
        return

    if args.apply:
        apply_inbox()
        return
    try:
        import urllib3
        urllib3.disable_warnings()
    except Exception:
        pass
    scan(args.mode, args.dry_run)


if __name__ == "__main__":
    main()
