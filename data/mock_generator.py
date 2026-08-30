# -*- coding: utf-8 -*-
"""
数据接入层 —— 4 个异构研发数据源的仿真生成器
================================================
刻意制造的"整合难点"（体现数据工程价值）：
  ① 研发文档库   PDF / Word / Markdown 混合；中英混排、目录混乱、命名随意
  ② 实验数据     CSV x2：字段中英混用、单位不统一(MPa vs kPa、℃ vs K)、
                 有缺失、有重复；一份 UTF-8、一份 GBK；时间戳风格不一致
  ③ 失败案例库   CSV(GBK) + JSON 半结构化；根因描述非标准化、字段长短不一、
                 主键风格与②不同（F-YYYY-xxx）
  ④ 物料/配方库  Excel 中文表头；主键为"中文名+牌号"，与②③完全不同
另外输出 manifest.json：各源的编码 / 单位 / 主键 / 时间戳风格说明（供清洗层与看板展示）

关键词：企业黑客松演示 / 完全离线 / 无外部 API
"""
import os
import json
import random
import datetime

import pandas as pd

# ---------------------------------------------------------------
# 领域 / 材料体系定义（覆盖消费品、汽车、新能源、电子电器）
# ---------------------------------------------------------------
DOMAINS = ["消费品", "汽车", "新能源", "电子电器"]

# 各领域的常用材料体系
MATERIAL_SYSTEMS = {
    "消费品":   ["PP", "ABS", "PC", "PMMA", "有机硅涂层"],
    "汽车":     ["PP/EPDM", "PA66/GF30", "PC/ABS", "POM", "PA6/GF30"],
    "新能源":   ["PE隔膜", "PP隔膜", "PVDF", "PPS", "阻燃PC", "PEEK"],
    "电子电器": ["阻燃PC", "PBT/GF30", "环氧树脂", "阻燃PA66", "阻燃ABS"],
}

# 材料体系 -> 历史成功率基值（模拟"有的体系天生好做"）
SYSTEM_BASE_RATE = {
    "PP": 0.72, "ABS": 0.65, "PC": 0.70, "PMMA": 0.55, "有机硅涂层": 0.50,
    "PP/EPDM": 0.68, "PA66/GF30": 0.62, "PC/ABS": 0.66, "POM": 0.58, "PA6/GF30": 0.60,
    "PE隔膜": 0.74, "PP隔膜": 0.70, "PVDF": 0.56, "PPS": 0.52, "阻燃PC": 0.64, "PEEK": 0.85,
    "阻燃ABS": 0.60, "PBT/GF30": 0.63, "环氧树脂": 0.61, "阻燃PA66": 0.59,
}

# 归一映射（简称 -> 标准中文名），供清洗层与生成器共用
MATERIAL_NAME_MAP = {
    "PP": "聚丙烯", "聚丙烯": "聚丙烯",
    "ABS": "ABS", "丙烯腈-丁二烯-苯乙烯": "ABS",
    "PC": "聚碳酸酯", "聚碳酸酯": "聚碳酸酯",
    "PA66": "尼龙66", "尼龙66": "尼龙66", "PA66/GF30": "尼龙66/玻纤30",
    "PA6": "尼龙6", "尼龙6": "尼龙6", "PA6/GF30": "尼龙6/玻纤30",
    "PBT": "PBT", "PBT/GF30": "PBT/玻纤30",
    "POM": "POM", "聚甲醛": "POM",
    "PPS": "PPS", "聚苯硫醚": "PPS",
    "PVDF": "PVDF", "聚偏氟乙烯": "PVDF",
    "PE": "聚乙烯", "聚乙烯": "聚乙烯",
    "PMMA": "PMMA", "聚甲基丙烯酸甲酯": "PMMA",
    "PEEK": "PEEK", "聚醚醚酮": "PEEK",
    "环氧树脂": "环氧树脂",
    "PP/EPDM": "PP/EPDM", "阻燃PC": "阻燃PC", "阻燃ABS": "阻燃ABS",
    "阻燃PA66": "阻燃PA66", "PE隔膜": "PE隔膜", "PP隔膜": "PP隔膜",
    "有机硅涂层": "有机硅涂层",
}

# ---------------------------------------------------------------
# 物料/配方库定义（Excel 数据源④：中文表头、主键=中文名+牌号）
# ---------------------------------------------------------------
# (名称, 牌号, 类型, 供应商, 关键物性, 合规, 单价, 库存)
MATERIAL_ROWS = [
    ("聚丙烯PP", "K8003", "基料", "中石化", "MFR 2.8g/10min; 密度0.90g/cm3", "RoHS", 9.5, 120000),
    ("ABS树脂", "750A", "基料", "台化", "冲击强度21KJ/m2; 光泽度92", "RoHS/REACH", 12.8, 80000),
    ("聚碳酸酯PC", "141R", "基料", "SABIC", "透光率88%; 冲击65KJ/m2", "RoHS/UL94V-2", 28.0, 45000),
    ("尼龙66", "EPR27", "基料", "神马", "熔点260℃; 吸水率1.2%", "REACH", 21.5, 60000),
    ("尼龙6", "1013B", "基料", "帝斯曼", "熔点220℃; 吸水率1.8%", "RoHS", 18.0, 55000),
    ("PBT树脂", "4200", "基料", "三菱化学", "耐漏电起痕CTI600V", "RoHS/UL94HB", 24.0, 30000),
    ("POM聚甲醛", "M90", "基料", "杜邦", "耐磨; 尺寸稳定", "RoHS", 16.5, 28000),
    ("PPS聚苯硫醚", "A504", "基料", "东丽", "耐温240℃; 阻燃V-0", "RoHS/REACH", 62.0, 15000),
    ("PVDF聚偏氟乙烯", "HSV900", "基料", "苏威", "介电常数8; 耐化学", "RoHS", 88.0, 9000),
    ("HDPE隔膜级", "6098", "基料", "中石化", "分子量分布窄; 破膜温度>140℃", "RoHS", 11.0, 70000),
    ("PMMA亚克力", "CM-205", "基料", "奇美", "透光率92%; 耐候优异", "RoHS", 14.2, 22000),
    ("环氧树脂E44", "E-44", "基料", "蓝星", "环氧值0.44; 耐热150℃", "REACH", 19.8, 35000),
    ("PEEK聚醚醚酮", "450G", "基料", "威格斯", "耐温260℃; 力学优异", "RoHS", 480.0, 4000),
    ("十溴二苯乙烷DBDPE", "8010", "阻燃剂", "雅克科技", "溴含量82%; 阻燃V-0协同", "RoHS", 42.0, 20000),
    ("三氧化二锑", "99.8%", "阻燃剂", "湖南闪星", "与卤素协效", "RoHS", 56.0, 18000),
    ("聚磷酸铵APP", "Ⅱ型", "阻燃剂", "山东泰星", "磷含量>30%; 膨胀型阻燃", "RoHS", 15.0, 25000),
    ("红磷母粒", "90%", "阻燃剂", "华南新材", "阻燃PA用", "REACH", 38.0, 12000),
    ("氢氧化铝ATH", "AH-1", "阻燃剂", "山东铝业", "分解温度200℃; 吸热", "RoHS", 6.5, 40000),
    ("氢氧化镁MDH", "LH-3", "阻燃剂", "辽宁大石桥", "分解温度340℃", "RoHS", 7.2, 36000),
    ("抗氧剂1010", "IRG1010", "抗氧剂", "巴斯夫", "抗热氧老化", "RoHS/REACH", 88.0, 8000),
    ("抗氧剂168", "IRG168", "抗氧剂", "巴斯夫", "加工稳定", "RoHS/REACH", 75.0, 8500),
    ("抗氧剂1076", "AO1076", "抗氧剂", "利安隆", "抗热氧", "RoHS", 64.0, 7000),
    ("UV-326", "UV326", "光稳定剂", "利安隆", "苯并三唑类; 抗UV", "RoHS", 96.0, 5000),
    ("UV-531", "UV531", "光稳定剂", "利安隆", "二苯甲酮类", "RoHS", 92.0, 4800),
    ("受阻胺光稳定剂HALS", "HALS770", "光稳定剂", "巴斯夫", "自由基捕获", "RoHS", 120.0, 4200),
    ("POE-g-MAH", "GPM800", "增韧剂", "茂名石化", "马来酸酐接枝; 增韧", "RoHS", 16.8, 30000),
    ("EPDM-g-MAH", "EP-710", "增韧剂", "台塑", "增韧PP/PA", "RoHS", 18.5, 26000),
    ("MBS增韧剂", "MBS-530", "增韧剂", "钟渊化学", "增韧透明PC/ABS", "RoHS", 22.0, 18000),
    ("无碱玻纤GF", "ECS301HP", "填料", "巨石集团", "单丝13μm; 强度高", "RoHS", 8.5, 90000),
    ("滑石粉", "1250目", "填料", "广西龙广", "刚性/尺寸稳定", "RoHS", 3.2, 60000),
    ("硫酸钡", "沉淀型", "填料", "河南焦作", "耐酸耐碱", "RoHS", 4.0, 30000),
    ("硬脂酸钙", "SA-Ca", "润滑剂", "青岛迈高", "内外润滑", "RoHS", 12.0, 15000),
    ("聚乙烯蜡PE蜡", "PEW-2A", "润滑剂", "上海精科", "外润滑", "RoHS", 13.5, 12000),
    ("黑色色母粒", "MB-6800", "着色剂", "上海精料", "高黑度", "RoHS", 16.0, 20000),
    ("成核剂NX8000", "NX8000", "成核剂", "美利肯", "提高结晶度/透光", "RoHS", 150.0, 3000),
]

# ---------------------------------------------------------------
# 失败案例模板（根因描述刻意"非标准化"长文本，供清洗层打标签）
# (失败现象, 根因分析, 归一化根因标签, 教训)
# ---------------------------------------------------------------
FAILURE_TEMPLATES = [
    ("样板注塑出来边角就开裂了，脱模时直接碎成几片",
     "主成分和增韧剂相容性差，界面结合力不足，脱模应力一上来就崩了",
     ["材料不相容", "应力集中开裂"], "高玻纤或结晶体系必须加相容剂并做干燥处理"),
    ("放了三周的样板表面发黄得没法看，客户直接拒收",
     "光稳定剂加量不够，加上抗氧剂体系选型不对，紫外和热氧双重老化",
     ["光老化", "氧化降解", "助剂用量不足"], "户外件必须按气候带校核UV剂量，抗氧/光稳协同"),
    ("UL94垂直燃烧烧了两次都没过，第二次还把样品烧穿了",
     "阻燃剂与基材分解温度不匹配，磷卤协同没建立起来，滴落加剧",
     ["阻燃协同失效", "配方过量"], "阻燃剂要与基材分解温度匹配，验证协同配比"),
    ("开机两个小时螺杆段就析出一层白粉，产品表面全是白点",
     "助剂与树脂相容性差、加量超溶解度，高温加工时析出喷霜",
     ["助剂析出", "材料不相容"], "助剂加量不能超溶解度，必要时换高分子量牌号"),
    ("高低温循环-40℃/85℃做完，壳体翘得像香蕉，装不上机",
     "玻纤取向导致收缩各向异性，加上结晶度不一致，内应力释放翘曲",
     ["玻纤取向", "结晶度不足", "工艺窗口窄"], "薄壁玻纤件要控制浇口位置与模具温度"),
    ("用酒精擦了两下表面就发白开裂，耐化学性太差了",
     "基材本身耐溶剂性差，配方里没加抗应力开裂助剂，表面层被溶解溶胀",
     ["耐化学开裂", "应力集中开裂"], "溶剂接触场景要评估耐化学性，或做表面硬化"),
    ("打磨后发现玻纤全都露在外面，表面像毛玻璃一样粗糙",
     "玻纤没有上胶处理，与树脂界面润湿差，成型时浮纤外露",
     ["界面结合差", "玻纤取向"], "玻纤要用表面处理牌号，控制剪切与模具温度"),
    ("水煮两小时整个发白膨胀，强度掉了一半",
     "尼龙吸湿严重，配方干燥不彻底，水分子进到界面破坏氢键",
     ["水分超标", "界面结合差"], "PA类必须严格干燥，必要时封端或加耐水解剂"),
    ("VOC检测TVOC超标两倍，被主机厂整车退货，损失惨重",
     "低分子助剂和滑石粉里杂质挥发，配方VOC管控缺失",
     ["VOC超标", "助剂析出"], "内饰件必须做VOC源头管控与烘烤脱挥工艺"),
    ("焊接强度不够，汽车件一掰就断，整车厂投诉",
     "玻纤在熔接线处取向平行，焊接区没有玻纤桥接，强度骤降",
     ["玻纤取向", "界面结合差"], "熔接线区域要优化浇口设计，或换短玻纤牌号"),
    ("放置一年后表面出现肉眼可见的粉化掉渣",
     "户外耐候不足，UV降解导致表面树脂降解粉化",
     ["光老化", "氧化降解"], "户外长寿命件要复配HALS+UV吸收剂并加厚"),
    ("做第二遍测试拉伸强度波动特别大，同一批料忽高忽低",
     "工艺温度窗口太窄，剪切历史不一致导致分子量降解差异",
     ["工艺窗口窄", "热降解"], "窄窗口体系要锁定温控精度，评估热历史敏感性"),
    ("阻燃等级勉强V-0但一摸就掉粉，阻燃剂析出严重",
     "阻燃剂加量过大超过相容性上限，析出喷霜且强度下降",
     ["助剂析出", "配方过量"], "阻燃剂要有上限验证，超量会牺牲力学与外观"),
    ("客户反馈用了半年变脆，从高空跌落直接碎",
     "长期热氧老化使分子链断裂，冲击性能持续衰减",
     ["氧化降解", "光老化"], "长期服役件要验证热氧老化寿命，选对抗氧体系"),
    ("注塑时料筒温度低一点就打不满，高一点就发黄降解",
     "热稳定剂不足，加工窗口过窄，稍微过温就降解变色",
     ["热降解", "工艺窗口窄", "氧化降解"], "提高热稳定剂等级，扩展加工窗口"),
    ("改配方后翘曲反而更严重了，尺寸公差根本保不住",
     "成核剂加量改变结晶速率，与冷却工艺不匹配导致残余应力",
     ["结晶度不足", "工艺窗口窄"], "结晶型材料要协同设计成核与模温"),
]

# 助剂名称 -> 供配方组合使用的搭配表
# 主成分 -> (可选的助剂集合, 合理配比范围)
ADDITIVE_POOL = {
    "PP": [("POE-g-MAH", 5, 15), ("UV-326", 0.2, 0.8), ("UV-531", 0.2, 0.6),
           ("抗氧剂1010", 0.1, 0.5), ("抗氧剂168", 0.1, 0.5), ("滑石粉", 10, 30),
           ("十溴二苯乙烷DBDPE", 8, 18), ("三氧化二锑", 3, 8), ("氢氧化镁MDH", 20, 45),
           ("硬脂酸钙", 0.2, 1.0), ("聚乙烯蜡PE蜡", 0.1, 0.5), ("成核剂NX8000", 0.05, 0.2)],
    "ABS": [("MBS增韧剂", 3, 10), ("UV-326", 0.2, 0.6), ("抗氧剂1076", 0.1, 0.4),
            ("十溴二苯乙烷DBDPE", 8, 18), ("三氧化二锑", 3, 8), ("聚乙烯蜡PE蜡", 0.1, 0.5),
            ("黑色色母粒", 1, 3)],
    "PC": [("MBS增韧剂", 3, 10), ("抗氧剂168", 0.1, 0.4), ("UV-531", 0.2, 0.6),
           ("十溴二苯乙烷DBDPE", 8, 16), ("三氧化二锑", 3, 6), ("聚乙烯蜡PE蜡", 0.1, 0.4)],
    "PMMA": [("抗氧剂1010", 0.1, 0.3), ("UV-326", 0.2, 0.5), ("聚乙烯蜡PE蜡", 0.1, 0.3)],
    "有机硅涂层": [("抗氧剂1010", 0.1, 0.3), ("UV-326", 0.2, 0.6)],
    "PP/EPDM": [("EPDM-g-MAH", 5, 15), ("UV-326", 0.2, 0.6), ("抗氧剂1010", 0.1, 0.4),
                ("滑石粉", 5, 20), ("黑色色母粒", 1, 3)],
    "PA66/GF30": [("无碱玻纤GF", 25, 35), ("POE-g-MAH", 3, 8), ("抗氧剂1010", 0.2, 0.5),
                  ("硬脂酸钙", 0.2, 0.6), ("红磷母粒", 8, 15)],
    "PA6/GF30": [("无碱玻纤GF", 25, 35), ("POE-g-MAH", 3, 8), ("抗氧剂1010", 0.2, 0.5),
                 ("滑石粉", 5, 15)],
    "PC/ABS": [("MBS增韧剂", 3, 10), ("抗氧剂168", 0.2, 0.5), ("UV-326", 0.2, 0.5),
               ("十溴二苯乙烷DBDPE", 8, 15), ("三氧化二锑", 3, 6)],
    "POM": [("聚乙烯蜡PE蜡", 0.1, 0.5), ("抗氧剂1010", 0.1, 0.4)],
    "阻燃PC": [("十溴二苯乙烷DBDPE", 8, 16), ("三氧化二锑", 3, 6), ("抗氧剂168", 0.1, 0.4),
               ("UV-531", 0.2, 0.6)],
    "PBT/GF30": [("无碱玻纤GF", 25, 35), ("十溴二苯乙烷DBDPE", 8, 15), ("三氧化二锑", 3, 6),
                 ("抗氧剂1010", 0.1, 0.4)],
    "环氧树脂": [("氢氧化铝ATH", 30, 60), ("红磷母粒", 5, 12), ("硅烷偶联剂KH-550", 0.5, 1.5)],
    "阻燃PA66": [("红磷母粒", 8, 15), ("无碱玻纤GF", 10, 30), ("抗氧剂1010", 0.2, 0.5)],
    "阻燃ABS": [("十溴二苯乙烷DBDPE", 8, 18), ("三氧化二锑", 3, 8), ("UV-326", 0.2, 0.5)],
    "PE隔膜": [("成核剂NX8000", 0.05, 0.2), ("抗氧剂1010", 0.1, 0.3)],
    "PP隔膜": [("成核剂NX8000", 0.05, 0.2), ("抗氧剂1010", 0.1, 0.3)],
    "PVDF": [("氢氧化铝ATH", 5, 15), ("抗氧剂1010", 0.1, 0.3)],
    "PPS": [("无碱玻纤GF", 30, 40), ("抗氧剂168", 0.1, 0.4)],
    "PEEK": [("无碱玻纤GF", 20, 30), ("抗氧剂1010", 0.1, 0.3)],
}

# 工艺路线池
PROCESS_ROUTES = ["注塑成型", "挤出成型", "压延成型", "流延成膜", "反应注射RIM", "模压成型"]

# 目标性能词池（用于项目/候选方案）
TARGET_POOL = [
    ("拉伸强度", "≥%sMPa", (18, 90)), ("缺口冲击强度", "≥%sKJ/m2", (8, 60)),
    ("维卡软化温度", "≥%s℃", (85, 260)), ("阻燃等级", "UL94 %s", ["V-0", "V-1", "V-2"]),
    ("耐候(QUV 1000h ΔE)", "ΔE≤%s", (1.5, 4.0)), ("耐热老化150℃", "%sh无粉化", (500, 2000)),
    ("低VOC", "TVOC≤%sμgC/g", (10, 80)), ("耐化学试剂", "酒精擦拭%s次无开裂", (20, 100)),
    ("熔体流动速率", "%s±%sg/10min", (5, 40)), ("介电强度", "≥%s kV/mm", (15, 35)),
]

# 性能指标 -> (标准单位, 体系参考范围) 用于按体系生成实测值
PROP_SPECS = {
    "拉伸强度": ("MPa", (18, 90)),
    "缺口冲击强度": ("KJ/m2", (6, 60)),
    "维卡软化温度": ("℃", (85, 260)),
    "UL94阻燃等级": ("等级", ["HB", "V-2", "V-1", "V-0"]),
    "QUV耐候ΔE": ("ΔE", (0.6, 5.5)),
    "熔体流动速率": ("g/10min", (2, 40)),
    "密度": ("g/cm3", (0.9, 1.9)),
    "耐热老化150℃": ("h", (500, 2000)),
}

# 主成分中文名 -> 标准体系名（生成时随机混用别名制造异构）
SYSTEM_ALIAS = {
    "PP": ["PP", "聚丙烯", "聚丙烯(PP)", "PP（聚丙烯）"],
    "ABS": ["ABS", "ABS树脂", "丙烯腈-丁二烯-苯乙烯"],
    "PC": ["PC", "聚碳酸酯", "聚碳酸酯(PC)"],
    "PA66/GF30": ["PA66/GF30", "尼龙66+玻纤30%", "PA66-GF30"],
    "PA6/GF30": ["PA6/GF30", "尼龙6+玻纤", "PA6-GF30"],
    "PBT/GF30": ["PBT/GF30", "PBT+玻纤30%"],
    "POM": ["POM", "聚甲醛(POM)"],
    "PPS": ["PPS", "聚苯硫醚PPS"],
    "PVDF": ["PVDF", "聚偏氟乙烯PVDF"],
    "PE隔膜": ["PE隔膜", "HDPE隔膜", "聚乙烯隔膜"],
    "PP隔膜": ["PP隔膜", "聚丙烯隔膜"],
    "PMMA": ["PMMA", "亚克力PMMA"],
    "PEEK": ["PEEK", "聚醚醚酮PEEK"],
    "环氧树脂": ["环氧树脂", "EP(环氧)"],
    "阻燃PC": ["阻燃PC", "FR-PC"],
    "阻燃ABS": ["阻燃ABS", "FR-ABS"],
    "阻燃PA66": ["阻燃PA66", "FR-PA66"],
    "PP/EPDM": ["PP/EPDM", "PP+EPDM", "聚丙烯/EPDM"],
    "有机硅涂层": ["有机硅涂层", "有机硅(涂层)"],
}

# ---------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------
def _seed_rng(seed):
    rng = random.Random(seed)
    return rng


def _norm_system(raw):
    """把别名体系名转成标准体系名"""
    for std, aliases in SYSTEM_ALIAS.items():
        if raw in aliases:
            return std
    return raw


def _choose_targets(rng, system, domain):
    """按体系/领域挑选目标性能（2~3 个）"""
    pool = {
        "消费品": [("拉伸强度", 0.8), ("缺口冲击强度", 0.6), ("耐候(QUV 1000h ΔE)", 0.7),
                   ("熔体流动速率", 0.4), ("维卡软化温度", 0.3)],
        "汽车": [("拉伸强度", 0.9), ("缺口冲击强度", 0.9), ("耐热老化150℃", 0.7),
                 ("低VOC", 0.6), ("耐化学试剂", 0.5), ("维卡软化温度", 0.5)],
        "新能源": [("维卡软化温度", 0.8), ("阻燃等级", 0.8), ("拉伸强度", 0.7),
                   ("介电强度", 0.6), ("耐热老化150℃", 0.5)],
        "电子电器": [("阻燃等级", 0.9), ("维卡软化温度", 0.7), ("拉伸强度", 0.7),
                     ("介电强度", 0.6), ("熔体流动速率", 0.4)],
    }[domain]
    chosen = []
    for name, prob in pool:
        if rng.random() < prob:
            chosen.append(name)
    if not chosen:
        chosen = ["拉伸强度"]
    return chosen[:3]


def _render_target(target_name):
    """把目标性能名渲染成 '>=25MPa' 这类可读文本"""
    if target_name == "阻燃等级":
        return "UL94 V-0"
    if target_name == "低VOC":
        return "TVOC<=50ugC/g"
    if target_name == "耐化学试剂":
        return "酒精擦拭50次无开裂"
    if target_name == "耐热老化150℃":
        return "150℃ 1000h无粉化"
    if target_name == "介电强度":
        return ">=20 kV/mm"
    if target_name == "耐候(QUV 1000h ΔE)":
        return "QUV 1000h ΔE<=3.0"
    if target_name == "拉伸强度":
        return ">=25 MPa"
    if target_name == "缺口冲击强度":
        return ">=35 KJ/m2"
    if target_name == "维卡软化温度":
        return ">=180 ℃"
    if target_name == "熔体流动速率":
        return "15±3 g/10min"
    return target_name


def _gen_components(rng, system):
    """按体系生成一个配方成分组合 [{'name':..., 'ratio':...}]"""
    comps = [{"name": system, "ratio": round(rng.uniform(55, 80), 1)}]
    pool = ADDITIVE_POOL.get(_norm_system(system), [])
    n_add = rng.randint(1, 3)
    chosen = rng.sample(pool, min(n_add, len(pool)))
    for name, lo, hi in chosen:
        comps.append({"name": name, "ratio": round(rng.uniform(lo, hi), 2)})
    return comps


# ---------------------------------------------------------------
# ① 研发文档库：PDF / Word / Markdown
# ---------------------------------------------------------------
def _make_pdf(path, title, lines):
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import A4
    try:
        pdfmetrics.registerFont(UnicodeCIDFont('STSong-Light'))
        font = 'STSong-Light'
    except Exception:
        font = 'Helvetica'
    c = canvas.Canvas(path, pagesize=A4)
    y = 780
    c.setFont('Helvetica-Bold', 14)
    c.drawString(60, y, title)
    y -= 34
    c.setFont(font, 10.5)
    for line in lines:
        # 简单折行（按 42 个字符）
        while len(line) > 42:
            c.drawString(60, y, line[:42])
            line = line[42:]
            y -= 16
        c.drawString(60, y, line)
        y -= 16
        if y < 50:
            c.showPage()
            c.setFont(font, 10.5)
            y = 780
    c.showPage()
    c.save()


def _make_docx(path, title, lines):
    from docx import Document
    from docx.shared import Pt
    doc = Document()
    doc.add_heading(title, level=1)
    for line in lines:
        if line.startswith("#"):
            doc.add_heading(line.lstrip("#").strip(), level=2)
        elif line.startswith("-"):
            doc.add_paragraph(line[1:].strip(), style='List Bullet')
        else:
            doc.add_paragraph(line)
    doc.save(path)


def _make_md(path, title, lines):
    with open(path, "w", encoding="utf-8") as f:
        f.write("# " + title + "\n\n")
        for line in lines:
            f.write(line + "\n")


def _gen_docs(rng, projects, out_dir):
    """按项目生成 14 篇研发文档（PDF/Word/MD 混合，目录混乱、命名随意）"""
    doc_style = ["pdf", "docx", "md", "pdf", "docx", "md", "pdf", "docx", "md",
                 "pdf", "pdf", "docx", "md", "pdf"]
    name_noise = ["", "v2", "最终版", "改", "终稿", "_final", "(2024)", "备份", "_新", ""]
    created = []
    for i, proj in enumerate(projects[:len(doc_style)]):
        ext = doc_style[i % len(doc_style)]
        base = rng.choice(name_noise)
        fname = f"{proj['project_name']}{base}.{ext}"
        # 个别文档中文/英文随意命名
        if rng.random() < 0.3:
            fname = f"PRJ_{proj['project_id']}{base}.{ext}"
        path = os.path.join(out_dir, fname)
        title = f"{proj['project_name']} —— 研发结项/技术方案报告"
        target_txt = "、".join(_render_target(t) for t in proj["target_properties"])
        lines = [
            "# 一、项目概述",
            f"项目编号：{proj['project_id']}；项目名称：{proj['project_name']}",
            f"所属领域：{proj['domain']}；材料体系：{proj['material_system']}；立项时间：{proj['start_date']}",
            "# 二、技术目标",
            f"目标性能：{target_txt}。",
            f"项目周期要求：{proj['duration_days']}天，需一次打样通过率≥60%。",
            "# 三、配方与技术路线",
            f"配方思路：{proj['formula_idea']}",
            f"工艺路线：{proj['process_route']}；关键工艺参数见附件《实验记录》。",
            "# 四、试验与结果",
            f"共开展{proj['n_trials']}轮配方试验，最终{proj['conclusion']}。",
            f"主要性能测试结果：{proj['result_summary']}",
            "# 五、经验沉淀",
            f"本次研发沉淀要点：{proj['lesson']}。建议归档至研发知识库供后续复用。",
            f"签字：{rng.choice(['张工','李工','王工','陈工','刘工','赵工'])}　日期：{proj['start_date']}",
        ]
        if ext == "pdf":
            _make_pdf(path, title, lines)
        elif ext == "docx":
            _make_docx(path, title, lines)
        else:
            _make_md(path, title, lines)
        created.append({"file": fname, "format": ext, "project_id": proj["project_id"],
                        "title": title, "encoding": "utf-8"})
    return created


# ---------------------------------------------------------------
# ② 实验数据：两份 CSV（UTF-8 中英混排 / GBK 纯英文+单位不一致）
# ---------------------------------------------------------------
def _gen_experiments(rng, projects, exp_path1, exp_path2):
    rows1, rows2 = [], []
    dup = 0
    for p in range(len(projects) * 2):  # 约两倍项目数
        proj = projects[rng.randrange(len(projects))]
        system = proj["material_system"]
        comps = _gen_components(rng, system)
        pid = f"EXP-{2021 + rng.randint(0, 4)}-{rng.randint(1000, 9999)}"
        # 实测性能
        ts = round(rng.uniform(18, 85), 1)
        imp = round(rng.uniform(6, 55), 1)
        vicat = round(rng.uniform(85, 260), 1)
        ul94 = rng.choices(["V-0", "V-1", "V-2", "HB"], weights=[0.45, 0.2, 0.2, 0.15])[0]
        quv = round(rng.uniform(0.6, 5.5), 2)
        mfr = round(rng.uniform(3, 35), 1)
        # 通过与否：按体系基值概率
        base = SYSTEM_BASE_RATE.get(_norm_system(system), 0.6)
        passed = rng.random() < base
        result = "PASS" if passed else "FAIL"
        date = rng.choice([
            f"{2021 + rng.randint(0, 4)}/{rng.randint(1, 12):02d}/{rng.randint(1, 28):02d}",
            f"{2021 + rng.randint(0, 4)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}",
            f"{2021 + rng.randint(0, 4)}.{rng.randint(1, 12):02d}.{rng.randint(1, 28):02d}",
        ])
        batch = f"B{rng.randint(1, 6)}-{2021 + rng.randint(0, 4)}"
        # 配方成分文本（中英混排）
        main_alias = rng.choice(SYSTEM_ALIAS.get(_norm_system(system), [system]))
        add_str = " + ".join(f"{c['name']}:{c['ratio']}phr" for c in comps[1:3])
        # 文件1：中文表头 + 中英混排值
        r1 = {
            "序号": p + 1,
            "配方编号": pid,
            "配方名称": f"{system}系列-{rng.randint(1, 50)}号样",
            "材料体系": main_alias,               # 别名体系名（制造异构）
            "主成分": comps[0]["name"],
            "主成分含量%": comps[0]["ratio"],
            "助剂组合": add_str,
            "工艺_注塑温度_℃": rng.randint(180, 300),
            "工艺_压力_MPa": round(rng.uniform(40, 120), 1),
            "工艺_保压时间_s": rng.randint(2, 20),
            "拉伸强度_MPa": ts,
            "缺口冲击_KJ_m2": imp,
            "维卡温度_℃": vicat,
            "UL94_阻燃等级": ul94,
            "QUV_耐候ΔE": quv,
            "MFR_g_10min": mfr,
            "测试结果": result,
            "测试批次": batch,
            "测试日期": date,
        }
        rows1.append(r1)
        # 文件2：纯英文表头 + 单位不一致（拉伸 kPa、维卡 K）+ GBK 编码
        r2 = {
            "Seq": p + 1,
            "Formula_ID": pid,
            "Formula_Name": f"{system}-{rng.randint(1, 99)}",
            "System": _norm_system(system),
            "Main_Component": comps[0]["name"],
            "Main_Ratio": comps[0]["ratio"],
            "Additive": add_str,
            "Injection_Temp": rng.randint(180, 300),        # ℃
            "Pressure": round(rng.uniform(40, 120), 1),     # MPa
            "Hold_Time_s": rng.randint(2, 20),
            "Tensile_Strength_kPa": round(ts * 1000, 0),    # 单位 kPa
            "Impact_KJ_m2": imp,
            "Vicat_Temp_K": round(vicat + 273.15, 1),       # 单位 K
            "UL94_Rating": ul94,
            "QUV_DeltaE": quv,
            "MFR": mfr,
            "Result": result,
            "Batch": batch,
            "Test_Date": f"{2021 + rng.randint(0, 4)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}",
        }
        rows2.append(r2)
        # 制造重复（去重演示）
        if rng.random() < 0.05 and len(rows1) > 2:
            rows1.append(dict(r1))
            rows2.append(dict(r2))
            dup += 1
    df1 = pd.DataFrame(rows1)
    df2 = pd.DataFrame(rows2)
    # 制造缺失（清洗演示）
    for col in ["拉伸强度_MPa", "缺口冲击_KJ_m2", "维卡温度_℃", "QUV_耐候ΔE"]:
        idx = rng.sample(range(len(df1)), int(len(df1) * 0.08))
        df1.loc[idx, col] = None
    for col in ["Tensile_Strength_kPa", "Impact_KJ_m2", "Vicat_Temp_K"]:
        idx = rng.sample(range(len(df2)), int(len(df2) * 0.08))
        df2.loc[idx, col] = None
    df1.to_csv(exp_path1, index=False, encoding="utf-8-sig")
    df2.to_csv(exp_path2, index=False, encoding="gbk")
    return {
        "path": exp_path1, "encoding": "utf-8-sig", "rows": len(df1),
        "path2": exp_path2, "encoding2": "gbk", "rows2": len(df2), "duplicates": dup,
    }


# ---------------------------------------------------------------
# ③ 失败案例库：CSV(GBK) + JSON 半结构化
# ---------------------------------------------------------------
# 配方不相容失败案例（供"研究计划冲突置底"引用真实 F-编号）
INCOMPAT_FAILURES = [
    ("阻燃PC", "PC料里加了红磷母粒，打样就发黄降解，冲击掉了一半",
     "红磷在PC加工温度下与聚碳酸酯发生降解反应，分子量骤降",
     ["热降解", "材料不相容"], "PC体系禁用红磷类阻燃，改用磷系阻燃剂替代"),
    ("POM", "POM料里加了溴系阻燃剂，一开机就冒白烟有刺鼻味",
     "POM高温遇卤素阻燃剂分解出甲醛，腐蚀螺杆且毒性大",
     ["热降解", "材料不相容"], "POM体系严禁卤系阻燃剂"),
    ("PP", "PP里直接混了玻纤，表面浮纤粗糙一掰就断",
     "玻纤未做偶联处理，与PP界面结合差，浮纤且强度不足",
     ["界面结合差", "材料不相容"], "PP加玻纤必须用偶联剂处理或选用包覆型玻纤"),
    ("阻燃PC", "阻燃PC里加了氢氧化镁，制品全是气泡",
     "MDH分解温度低于PC加工温度，提前分解产生气体",
     ["热降解", "配方过量"], "PC体系避免高温分解型无机阻燃剂"),
]

def _gen_failures(rng, projects, csv_path, json_path):
    rows = []
    for i in range(rng.randint(30, 38)):
        proj = projects[rng.randrange(len(projects))]
        sys_std = _norm_system(proj["material_system"])
        templ = rng.choice(FAILURE_TEMPLATES)
        fid = f"F-{2021 + rng.randint(0, 4)}-{rng.randint(100, 999)}"
        rows.append({
            "案例编号": fid,
            "项目名称": proj["project_name"],
            "材料体系": rng.choice(SYSTEM_ALIAS.get(sys_std, [sys_std])),
            "目标性能": "、".join(_render_target(t) for t in proj["target_properties"]),
            "失败现象": templ[0],
            "根因分析": templ[1],
            "教训": templ[3],
            "发生阶段": rng.choice(["配方试验", "打样验证", "中试放大", "客户试用", "量产初期"]),
            "发生日期": f"{2021 + rng.randint(0, 4)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}",
            "严重度": rng.choice(["一般", "严重", "重大"]),
        })
    # 追加"配方不相容"失败案例（保证研究计划冲突可引用真实 F-编号）
    for sys_std, phen, cause, tags, lesson in INCOMPAT_FAILURES:
        fid = f"F-{2021 + rng.randint(0, 4)}-{rng.randint(100, 999)}"
        rows.append({
            "案例编号": fid,
            "项目名称": f"{sys_std}体系阻燃/增强改造",
            "材料体系": sys_std,
            "目标性能": "UL94 V-0 或 拉伸增强",
            "失败现象": phen,
            "根因分析": cause,
            "教训": lesson,
            "发生阶段": "配方试验",
            "发生日期": f"{2021 + rng.randint(0, 4)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}",
            "严重度": "重大",
        })
    df = pd.DataFrame(rows)
    df.to_csv(csv_path, index=False, encoding="gbk")
    # JSON 半结构化：字段命名不同、长短不一，部分嵌套
    json_rows = []
    for r in rows:
        json_rows.append({
            "id": r["案例编号"],
            "project": r["项目名称"],
            "system": r["材料体系"],
            "target": r["目标性能"],
            "phenomenon": r["失败现象"],
            "root_cause": r["根因分析"],
            "lesson": r["教训"],
            "meta": {"phase": r["发生阶段"], "date": r["发生日期"], "severity": r["严重度"]},
        })
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(json_rows, f, ensure_ascii=False, indent=2)
    return {"csv_path": csv_path, "json_path": json_path, "rows": len(rows)}


# ---------------------------------------------------------------
# ④ 物料/配方库：Excel（中文表头）
# ---------------------------------------------------------------
def _gen_materials(rng, xlsx_path):
    data = []
    for name, grade, mtype, supplier, prop, comp, price, stock in MATERIAL_ROWS:
        data.append({
            "原料名称": name, "牌号": grade, "原料类型": mtype, "供应商": supplier,
            "关键物性": prop, "合规认证": comp, "单价(元/kg)": price,
            "库存(kg)": stock, "安全库存(kg)": int(stock * 0.2),
            "到货周期(天)": rng.randint(5, 30),
            "是否进口": "是" if rng.random() < 0.35 else "否",
        })
    df = pd.DataFrame(data)
    df.to_excel(xlsx_path, index=False, sheet_name="物料清单")
    return {"path": xlsx_path, "rows": len(df)}


# ---------------------------------------------------------------
# 项目主数据（供文档/实验/失败案例复用，保证数据互相咬合）
# ---------------------------------------------------------------
def _gen_projects(rng):
    projects = []
    n = rng.randint(50, 58)
    used = set()
    for i in range(n):
        domain = rng.choice(DOMAINS)
        system = rng.choice(MATERIAL_SYSTEMS[domain])
        pid = f"P-{2021 + rng.randint(0, 4)}-{rng.randint(100, 999)}"
        while pid in used:
            pid = f"P-{2021 + rng.randint(0, 4)}-{rng.randint(100, 999)}"
        used.add(pid)
        targets = _choose_targets(rng, system, domain)
        base = SYSTEM_BASE_RATE.get(_norm_system(system), 0.6)
        roll = rng.random()
        if roll < base:      # 成功
            result, status = "success", rng.choice(["已量产", "已量产", "试产成功", "已结项"])
        elif roll < base + (1 - base) * 0.6:   # 失败
            result, status = "failed", "已终止"
        else:                # 进行中
            result, status = "in_progress", "进行中"
        projects.append({
            "project_id": pid,
            "project_name": f"{rng.choice(['高韧','阻燃','耐高温','高耐候','低VOC','高透','增强','抗静电','耐磨','高光泽'])}"
                            f"{system.replace('/','')}材料研发-{rng.randint(1, 99)}期",
            "domain": domain,
            "material_system": system,
            "target_properties": targets,
            "formula_idea": rng.choice([
                "以国产基料替代进口料，降本的同时保持性能",
                "通过相容剂/增韧剂复配提升冲击与韧性",
                "磷-氮阻燃体系替代卤系，兼顾环保与V-0",
                "添加成核剂与模温协同，提升结晶度与尺寸稳定",
                "主成分更换为高熔指牌号，改善薄壁充模",
                "引入HALS+UV吸收剂双稳定体系，延长户外寿命",
                "玻纤+偶联剂处理改善界面结合与力学",
                "采用高流动基料+低VOC助剂方案，满足内饰法规",
            ]),
            "process_route": rng.choice(PROCESS_ROUTES),
            "duration_days": rng.randint(30, 180),
            "result": result,
            "status": status,
            "start_date": f"{2021 + rng.randint(0, 4)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}",
            "n_trials": rng.randint(3, 12),
            "conclusion": "按计划完成全部验证，性能达标，进入量产" if result == "success" else
                          ("多轮试验后仍不达标，项目终止归档" if result == "failed" else "试验进行中，已完成2/3轮次"),
            "result_summary": (f"拉伸强度{round(rng.uniform(22, 80), 1)}MPa、冲击{round(rng.uniform(10, 50), 1)}KJ/m2、"
                               f"UL94 {rng.choice(['V-0', 'V-1', 'V-2'])}" if result != "failed" else
                               f"拉伸强度仅{round(rng.uniform(8, 18), 1)}MPa，未达目标"),
            "lesson": rng.choice([
                "经验证：该体系必须做严格干燥与相容剂复配",
                "关键教训：阻燃剂与基材分解温度必须匹配",
                "沉淀：窄加工窗口体系需锁定温控精度±3℃",
                "复用要点：成核剂加量直接影响结晶与翘曲",
            ]),
        })
    return projects


# ---------------------------------------------------------------
# manifest：异构源元数据（供清洗层与看板"异构差异展示"）
# ---------------------------------------------------------------
def _write_manifest(manifest_path, meta):
    manifest = {
        "生成时间": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "说明": "4 个异构研发数据源的接入元数据：编码 / 单位 / 主键 / 时间戳风格",
        "sources": meta,
    }
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    return manifest


# ---------------------------------------------------------------
# 入口
# ---------------------------------------------------------------
def generate(cfg):
    """生成全部 4 个异构数据源 + manifest.json

    返回：(manifest, 各源文件路径字典)
    """
    rng = _seed_rng(cfg["generator"]["seed"])
    base = os.path.dirname(os.path.abspath(__file__))
    src = cfg["data_sources"]
    root = os.path.dirname(base)          # 项目根目录
    for rel in list(src.values()):
        p = os.path.join(root, rel)
        # 无扩展名 -> 目录（如 docs_dir）；否则 -> 文件，创建其父目录
        if not os.path.splitext(rel)[1]:
            os.makedirs(p, exist_ok=True)
        else:
            os.makedirs(os.path.dirname(p), exist_ok=True)

    print("[接入层] 生成历史项目主数据 ...")
    projects = _gen_projects(rng)
    print(f"[接入层] 项目主数据: {len(projects)} 个 (成功/失败/进行中 混合)")

    print("[接入层] ① 生成研发文档库 (PDF/Word/MD 混合, 目录混乱) ...")
    docs_meta = _gen_docs(rng, projects, os.path.join(root, src["docs_dir"]))

    print("[接入层] ② 生成实验数据 CSV x2 (UTF-8 中英混排 + GBK 英文表头, 单位/缺失/重复) ...")
    exp_meta = _gen_experiments(rng, projects,
                                os.path.join(root, src["experiments_csv"]),
                                os.path.join(root, src["experiments_csv2"]))

    print("[接入层] ③ 生成失败案例库 (CSV GBK + JSON 半结构化) ...")
    fail_meta = _gen_failures(rng, projects,
                              os.path.join(root, src["failures_csv"]),
                              os.path.join(root, src["failures_json"]))

    print("[接入层] ④ 生成物料/配方库 Excel (中文表头) ...")
    mat_meta = _gen_materials(rng, os.path.join(root, src["materials_xlsx"]))

    meta = {
        "docs": {"kind": "研发文档库", "formats": ["pdf", "docx", "md"], "count": len(docs_meta),
                 "files": docs_meta, "encoding": "utf-8",
                 "异构特征": "中英混排、目录混乱、命名随意、主键=项目编号P-YYYY-xxx"},
        "experiments": {"kind": "实验数据", "formats": ["csv", "csv"],
                        "path": os.path.join(root, src["experiments_csv"]),
                        "path2": os.path.join(root, src["experiments_csv2"]),
                        "encoding": "utf-8-sig + gbk",
                        "rows": exp_meta["rows"], "rows2": exp_meta["rows2"],
                        "duplicates": exp_meta["duplicates"],
                        "异构特征": "字段中英混用、单位不统一(MPa/kPa、℃/K)、有缺失、有重复、主键=EXP-YYYY-xxxx"},
        "failures": {"kind": "失败案例库", "formats": ["csv", "json"],
                     "encoding": "gbk + utf-8", "rows": fail_meta["rows"],
                     "异构特征": "根因描述非标准化、字段长短不一、主键=F-YYYY-xxx"},
        "materials": {"kind": "物料/配方库", "formats": ["xlsx"],
                      "path": os.path.join(root, src["materials_xlsx"]),
                      "encoding": "xlsx(openpyxl)", "rows": mat_meta["rows"],
                      "异构特征": "中文表头、主键=中文名+牌号，与②③主键体系完全不同"},
    }
    _write_manifest(os.path.join(root, "data", "sources", "manifest.json"), meta)
    print("[接入层] 生成完成: manifest.json 已写入 data/sources/")
    return meta


if __name__ == "__main__":
    import sys
    import yaml
    _cfg = yaml.safe_load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                            "..", "config.yaml"), encoding="utf-8"))
    generate(_cfg)
    print("[OK] Mock 数据生成完毕")
