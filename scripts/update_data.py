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


def relevance(title, source="", url="", city=False, date="", manual=False):
    """准入判定：只保留「湖南地区 + 公务员 / 事业单位招录」条目。

    返回 (是否保留, 原因)。extract_items / auto_publish_inbox / denoise_existing
    共用同一套规则，避免清理完存量后定时任务又把噪音抓回来。
    """
    t = (title or "").strip()
    s, u = source or "", url or ""
    if len(t) < 8:
        return False, "标题过短 / 栏目导航"
    if OFF_TOPIC.search(t) or NAV_TITLE.fullmatch(t):
        return False, "非公务员 / 事业单位招录内容"
    if not RECRUIT_WORD.search(t):
        return False, "无招录行为特征"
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
        if not alert_only:
            allowed, reason = relevance(title, source_name, href, city=city, date=date)
            if not allowed:
                continue
        item = {"title": title, "url": href, "date": date, "source": source_name,
                "kind": classify(title),
                "foundAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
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
        if mode == "weekly":
            log("[weekly] 重算统计与 Skill 包 …")
            ok = run_step([sys.executable, str(ROOT / "scripts" / "export_positions.py")], "重算岗位表") and ok
            ok = run_step([sys.executable, str(ROOT / "scripts" / "pack_skill.py")], "重建 Skill 包") and ok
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
    # 政策新闻 / 表彰类不是招考公告，单独归类，避免混进公告列表被误读
    category = "自动收录" if kind in ("公告", "公示") else "信源资讯"
    kind_note = {"公告": "招考公告", "公示": "招录公示",
                 "其他": "政策 / 资讯（非招考公告）"}.get(kind, "信源线索")
    kind_tag = {"公告": "公告", "公示": "公示", "其他": "资讯"}.get(kind, "线索")
    # 长沙本市栏目抓到的线索自带地域，不再靠标题里有没有「长沙」两个字猜测
    city = bool(it.get("cityLocal"))
    district = str(it.get("district") or "").strip()
    city_scope = ("长沙本市 · " + (district or "市直")) if city else ""
    region = city_scope or _infer_region(title, source, url)
    scope_note = (("该条目来自%s官方栏目，属于长沙本市招考信息。" % city_scope) if city
                  else "该条目由信源自动收录，地域按标题推断，请以官方原文为准。")
    tags = (["长沙本市", district or "市直"] if city else []) + ["自动收录", kind_tag, "原文待核验"]
    return {
        "id": "AUTO-" + hashlib.md5(url.encode("utf-8")).hexdigest()[:10].upper(),
        "title": title,
        "org": source,
        "region": region,
        "cityLocal": city,
        "district": district,
        "category": category,
        "publishDate": shown_date,
        "status": "upcoming",
        "applyStart": "", "applyEnd": "", "examDate": "",
        "recruits": 0, "positions": 0,
        "itFriendly": False,
        "majorHighlight": "未自动解析岗位表附件；请点击原文核对专业要求与岗位条件。",
        "summary": ("由「%s」每日自动扫描收录，类型为%s。%s。%s"
                    "本条未经人工核对，报名时间、招录人数、岗位表与专业要求均以官方原文为准。"
                    % (source, kind_note, date_note, scope_note)),
        "examSubjects": "", "applyMethod": "",
        "sourceName": source,
        "sourceUrl": url,
        "extraSources": [],
        "sourceType": _infer_source_type(source),
        "tags": tags,
        "tip": ("本条由信源自动收录、未经人工核对。" +
                (("已确认属于%s；" % city_scope) if city else "请先确认是否属于长沙 / 湖南；") +
                "再点击官方原文核对报名时间、岗位表与专业要求；不要以本页摘要作为报考依据。"),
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
    added, excluded_added = 0, 0
    for it in inbox["items"]:
        kind = str(it.get("kind") or "公告")
        if kind == "辟谣" or it.get("autoPublish") is False or it.get("excluded"):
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
        notice = notice_from_inbox(it)
        if not notice:
            continue
        content["notices"].append(notice)
        existing.add(url)
        it["published"] = True
        it["verified"] = True
        added += 1
    if added or excluded_added:
        inbox["excludedUrls"] = sorted(excluded)
        if added:
            cp.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
        (DATA / "inbox.json").write_text(json.dumps(inbox, ensure_ascii=False, indent=2), encoding="utf-8")
    log("自动发布：新增 %d 条招考公告，按准入规则拦截 %d 条（线索池累计 %d 条，按原文 URL 幂等去重）"
        % (added, excluded_added, len(inbox["items"])))
    if rebuild and added:
        import subprocess
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_data.py")], check=False)
        if r.returncode != 0:
            log("[错误] 发布后重建失败，退出")
            sys.exit(1)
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

    kept, removed = [], []
    for n in content["notices"]:
        manual = not bool(n.get("autoPublished"))
        ok, reason = relevance(n.get("title", ""), n.get("sourceName", ""),
                               str(n.get("sourceUrl") or ""),
                               city=bool(n.get("cityLocal")),
                               date=str(n.get("publishDate") or ""), manual=manual)
        if ok:
            # 修正历史误标：湖南官方栏目来源却被旧版逻辑标成「省外 / 未标注」
            if n.get("region") == "省外 / 未标注":
                fixed = _infer_region(n.get("title", ""), n.get("sourceName", ""),
                                      str(n.get("sourceUrl") or ""))
                if fixed != "省外 / 未标注":
                    n["region"] = fixed
            kept.append(n)
        else:
            removed.append((n.get("title", ""), reason, n.get("sourceName", "")))
            u = str(n.get("sourceUrl") or "").strip()
            if u:
                excluded.add(u)

    kept_items, removed_items = [], []
    for it in inbox["items"]:
        # 辟谣线索属于人工核对池，不在公告列表，保持原样
        if it.get("kind") == "辟谣":
            kept_items.append(it)
            continue
        ok, reason = relevance(it.get("title", ""), it.get("source", ""),
                               str(it.get("url") or ""),
                               city=bool(it.get("cityLocal")),
                               date=str(it.get("date") or ""))
        if ok:
            kept_items.append(it)
        else:
            removed_items.append((it.get("title", ""), reason, it.get("source", "")))
            u = str(it.get("url") or "").strip()
            if u:
                excluded.add(u)

    log("存量去噪（%s）：公告 %d → %d 条（剔除 %d）；线索 %d → %d 条（剔除 %d）；URL 黑名单累计 %d"
        % ("试跑，不写文件" if dry_run else "写入并重建",
           len(content["notices"]), len(kept), len(removed),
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
        "仅自动发布湖南地区公务员 / 事业单位招录公告")
    content["meta"]["scopeNote"] = (
        "信息流仅收录湖南地区（省直 + 长沙本市及省内市州）公务员、参公与事业单位招录公告 / 公示；"
        "外省信息、职业资格与专业技术考试、编外及非编用人、企业招聘、培训备考资料、政策新闻均不收录。")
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
