# -*- coding: utf-8 -*-
"""
清洗/知识化层 —— 归一化与去重
================================
解决四源异构问题的核心：主键统一、字段归一、单位归一、日期归一、材料名称归一、去重。
"""
import re
import datetime

# ---------------------------------------------------------------
# 材料体系：别名 -> 标准体系名（聚氨酯合成革树脂：湿法/干法/水性/无溶剂/TPU）
# ---------------------------------------------------------------
SYSTEM_ALIAS_TO_STD = {
    "湿法聚氨酯": "湿法", "湿法树脂": "湿法", "湿法PU": "湿法", "湿法": "湿法",
    "干法聚氨酯": "干法", "干法树脂": "干法", "干法PU": "干法", "干法": "干法",
    "水性聚氨酯": "水性", "水性树脂": "水性", "水性PU": "水性", "水性": "水性",
    "无溶剂聚氨酯": "无溶剂", "无溶剂树脂": "无溶剂", "无溶剂PU": "无溶剂", "无溶剂": "无溶剂",
    "TPU": "TPU", "热塑性聚氨酯": "TPU", "热塑性聚氨酯TPU": "TPU",
    "聚氨酯": "聚氨酯", "PU": "聚氨酯", "PU树脂": "聚氨酯",
}

# 主成分/助剂：别名 -> 标准名
COMPONENT_ALIAS_TO_STD = {
    "玻纤": "无碱玻纤GF", "无碱玻纤GF": "无碱玻纤GF", "GF": "无碱玻纤GF",
    "十溴二苯乙烷": "十溴二苯乙烷DBDPE", "十溴二苯乙烷DBDPE": "十溴二苯乙烷DBDPE",
    "三氧化二锑": "三氧化二锑", "聚磷酸铵": "聚磷酸铵APP", "聚磷酸铵APP": "聚磷酸铵APP",
    "氢氧化铝": "氢氧化铝ATH", "氢氧化铝ATH": "氢氧化铝ATH",
    "氢氧化镁": "氢氧化镁MDH", "氢氧化镁MDH": "氢氧化镁MDH",
    "POE-g-MAH": "POE-g-MAH", "EPDM-g-MAH": "EPDM-g-MAH", "MBS": "MBS增韧剂",
    "MBS增韧剂": "MBS增韧剂", "UV-326": "UV-326", "UV-531": "UV-531",
    "HALS": "受阻胺光稳定剂HALS", "受阻胺光稳定剂HALS": "受阻胺光稳定剂HALS",
    "硬脂酸钙": "硬脂酸钙", "聚乙烯蜡": "聚乙烯蜡PE蜡", "聚乙烯蜡PE蜡": "聚乙烯蜡PE蜡",
    "成核剂": "成核剂NX8000", "成核剂NX8000": "成核剂NX8000",
    "滑石粉": "滑石粉", "碳酸钙": "碳酸钙", "硫酸钡": "硫酸钡",
    "抗氧剂1010": "抗氧剂1010", "抗氧剂168": "抗氧剂168", "抗氧剂1076": "抗氧剂1076",
    "红磷母粒": "红磷母粒", "黑色色母粒": "黑色色母粒",
    "硅烷偶联剂KH-550": "硅烷偶联剂KH-550",
}

# ---------------------------------------------------------------
# 字段归一：实验列名 -> (标准属性, 标准单位, 值换算函数)
# 处理"字段中英混用"与"单位不统一(MPa/kPa、℃/K)"
# ---------------------------------------------------------------
def _kpa_to_mpa(v):
    try:
        return round(float(v) / 1000.0, 3)
    except Exception:
        return None


def _k_to_c(v):
    try:
        return round(float(v) - 273.15, 1)
    except Exception:
        return None


COLUMN_MAP = {
    "拉伸强度_MPa": ("拉伸强度", "MPa", None),
    "拉伸强度": ("拉伸强度", "MPa", None),
    "Tensile_Strength_kPa": ("拉伸强度", "MPa", _kpa_to_mpa),
    "Tensile_Strength": ("拉伸强度", "MPa", None),
    "缺口冲击_KJ_m2": ("缺口冲击强度", "KJ/m2", None),
    "缺口冲击强度": ("缺口冲击强度", "KJ/m2", None),
    "Impact_KJ_m2": ("缺口冲击强度", "KJ/m2", None),
    "维卡温度_℃": ("维卡软化温度", "℃", None),
    "维卡软化温度": ("维卡软化温度", "℃", None),
    "Vicat_Temp_K": ("维卡软化温度", "℃", _k_to_c),
    "Vicat_Temp": ("维卡软化温度", "℃", None),
    "UL94_阻燃等级": ("UL94阻燃等级", "等级", None),
    "UL94_Rating": ("UL94阻燃等级", "等级", None),
    "QUV_耐候ΔE": ("QUV耐候ΔE", "ΔE", None),
    "QUV_DeltaE": ("QUV耐候ΔE", "ΔE", None),
    "MFR_g_10min": ("熔体流动速率", "g/10min", None),
    "MFR": ("熔体流动速率", "g/10min", None),
    "密度": ("密度", "g/cm3", None),
    "Density": ("密度", "g/cm3", None),
}

# 工艺字段归一
PROCESS_COLUMN_MAP = {
    "工艺_注塑温度_℃": ("注塑温度", "℃"),
    "Injection_Temp": ("注塑温度", "℃"),
    "工艺_压力_MPa": ("注塑压力", "MPa"),
    "Pressure": ("注塑压力", "MPa"),
    "工艺_保压时间_s": ("保压时间", "s"),
    "Hold_Time_s": ("保压时间", "s"),
}

# ---------------------------------------------------------------
# 失败根因 -> 归一化标签（根因描述非标准化 => 结构化打标）
# ---------------------------------------------------------------
ROOT_CAUSE_TAG_RULES = [
    ("不相容|相容性差|界面结合|界面润湿|不粘|脱粘", "材料不相容"),
    ("析出|喷霜|喷粉|白粉|泛白", "助剂析出"),
    ("分解|降解|断链|热历史|过温", "热降解"),
    ("氧化|生锈|老化变脆|分子链断裂", "氧化降解"),
    ("老化|紫外|UV|光照|粉化", "光老化"),
    ("开裂|翘曲|应力|取向|熔接", "应力/开裂/翘曲"),
    ("水分|吸湿|干燥不彻底|水煮", "水分超标"),
    ("过量|超标|过多|超量", "配方过量"),
    ("窗口|波动|忽高忽低|不稳定", "工艺窗口窄"),
    ("结晶|成核|结晶度", "结晶度不足"),
    ("VOC|挥发|TVOC|气味", "VOC超标"),
    ("阻燃|UL94|滴落|烧穿|燃烧", "阻燃协同失效"),
    ("溶剂|耐化学|溶胀|酒精", "耐化学开裂"),
]

def normalize_system(name):
    """材料体系名称归一：'聚丙烯' -> 'PP'"""
    if not name:
        return None
    key = str(name).strip()
    return SYSTEM_ALIAS_TO_STD.get(key, key)


def normalize_component(name):
    """配方成分名称归一"""
    if not name:
        return name
    key = str(name).strip()
    return COMPONENT_ALIAS_TO_STD.get(key, key)


def normalize_date(s):
    """日期归一：2024/03/12、2024.03.12、2024年3月 -> 2024-03-12"""
    if not s or pd_isna(s):
        return None
    s = str(s).strip()
    m = re.match(r"(\d{4})\s*[/.\-年]\s*(\d{1,2})\s*[/.\-月]\s*(\d{1,2})", s)
    if m:
        return "%04d-%02d-%02d" % (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.match(r"(\d{4})[/.\-](\d{1,2})[/.\-](\d{1,2})", s)
    if m:
        return "%04d-%02d-%02d" % (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.match(r"(\d{4})\s*年\s*(\d{1,2})月", s)
    if m:
        return "%04d-%02d-01" % (int(m.group(1)), int(m.group(2)))
    return s


def pd_isna(v):
    try:
        import math
        if isinstance(v, float) and math.isnan(v):
            return True
    except Exception:
        pass
    return v is None or (isinstance(v, str) and v.strip() == "")


def normalize_unit(value, col):
    """按列名解析单位并换算为标准单位，返回 (标准属性, 标准单位, 换算后值)"""
    key = str(col).strip()
    if key in COLUMN_MAP:
        prop, unit, conv = COLUMN_MAP[key]
        try:
            if conv:
                return prop, unit, conv(value)
            return prop, unit, value
        except Exception:
            return prop, unit, None
    return key, "", value


def tag_root_cause(text):
    """把非标准化的根因描述打上结构化标签（返回标签列表）"""
    if not text:
        return []
    tags = []
    for pattern, tag in ROOT_CAUSE_TAG_RULES:
        if re.search(pattern, str(text)):
            if tag not in tags:
                tags.append(tag)
    return tags


def dedup_rows(rows, keys):
    """按主键去重（保留第一条），返回 (去重后, 去重数)"""
    seen, out = set(), []
    dup = 0
    for r in rows:
        k = tuple(str(r.get(kk, "")).strip() for kk in keys)
        if k in seen:
            dup += 1
            continue
        seen.add(k)
        out.append(r)
    return out, dup


def compute_field_completeness(records, fields):
    """统计字段完整率（清洗后可展示）"""
    if not records:
        return {f: 0.0 for f in fields}
    n = len(records)
    return {f: round(sum(1 for r in records if not pd_isna(r.get(f))) / n * 100, 1) for f in fields}
