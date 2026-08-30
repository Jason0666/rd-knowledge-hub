# -*- coding: utf-8 -*-
"""
清洗/知识化层 —— 实体抽取（企业B·聚氨酯合成革树脂语境）
==========================================================
从研发 MD 文档中抽取聚氨酯领域实体：
  材料/产品系列(湿法/水性/TPU...) / 多元醇·异氰酸酯等成分 / 目标性能 /
  工艺参数(R值/预聚温度...) / 测试结果(GB/T 方法+实测值)
供清洗统计（实体抽取量）与看板展示使用。
"""
import re

# 系列/体系别名 -> 标准名
SYSTEM_ALIAS_TO_STD = {
    "湿法聚氨酯": "湿法", "湿法树脂": "湿法", "湿法PU": "湿法", "湿法": "湿法",
    "干法聚氨酯": "干法", "干法树脂": "干法", "干法": "干法",
    "水性聚氨酯": "水性", "水性树脂": "水性", "水性PU": "水性", "水性": "水性",
    "无溶剂聚氨酯": "无溶剂", "无溶剂树脂": "无溶剂", "无溶剂": "无溶剂",
    "TPU": "TPU", "热塑性聚氨酯": "TPU",
    "聚氨酯": "聚氨酯",
}
_SYSTEM_KEYS = sorted(set(SYSTEM_ALIAS_TO_STD.keys()), key=len, reverse=True)

# 成分关键词（多元醇/异氰酸酯/助剂）
_COMPONENT_PATTERNS = [
    r"多元醇[（(][A-Z]+-?\d*[）)]?",
    r"PCDL(?:-?\d+)?", r"PTMEG(?:-?\d+)?", r"PCL(?:-?\d+)?",
    r"PPG(?:-?\d+)?", r"PBA(?:-?\d+)?", r"PEA(?:-?\d+)?",
    r"聚己二酸(?:乙二醇|1,4-丁二醇|新戊二醇)?(?:酯二醇)?[（(][A-Z]+-?\d*[）)]?",
    r"聚四亚甲基醚二醇", r"聚醚多元醇", r"聚酯多元醇",
    r"MDI(?:-100|-50)?", r"TDI(?:-80)?", r"HDI", r"IPDI", r"H12MDI", r"NDI",
    r"预聚体", r"扩链剂", r"EG", r"BDO", r"TEDA", r"SnOct", r"DBTDL",
    r"抗水解剂", r"碳化二亚胺", r"DMPA", r"DMF", r"MEK", r"乙酸乙酯",
]
_COMPONENT_RE = re.compile("|".join(_COMPONENT_PATTERNS))

# 目标性能: "剥离强度≥35N/3cm" "耐水解≥5周" "100%模量2.5±0.5MPa"
TARGET_PATTERNS = [
    re.compile(r"(剥离强度|耐水解|耐磨|耐黄变|耐折|模量|拉伸强度|伸长率|透湿量|固含量|粘度|NCO含量)"
               r"[≥≤>＜ ]{0,2}[\d.]+\s*(?:%|周|次|h|万次|MPa|mPa·s|N/\d*cm|ΔE)?"
               r"(?:\s*[±~]\s*[\d.]+)?"),
]

# 工艺参数: "预聚温度75℃" "R值1.05" "搅拌转速80rpm" "预聚时间3h"
PROCESS_PATTERNS = [
    re.compile(r"(预聚温度|预聚时间|扩链温度|搅拌转速|R值|NCO/OH摩尔比|固含量|真空度|转相温度)"
               r"[:：]?\s*([\d.]+)\s*(℃|h|hr|小时|rpm|MPa|%|)?"),
]

# 测试结果: "按GB/T 528测得拉伸强度25.2MPa" "GB/T 2794 粘度 148787mPa·s"
TEST_RESULT_PATTERNS = [
    re.compile(r"(GB/T\s*\d+|DIN\s*\d+|ASTM\s*[A-Z]\d+)[^\n。]{0,40}?"
               r"(拉伸强度|剥离强度|100%模量|伸长率|撕裂强度|粘度|固含量|耐水解|耐磨)"
               r"[^\n。]{0,10}?([\d.]+)\s*(MPa|N/\d*cm|%|周|mPa·s|次)"),
]


def extract_material_systems(text):
    """系列/体系实体"""
    found, out = set(), []
    for k in _SYSTEM_KEYS:
        if k in text and SYSTEM_ALIAS_TO_STD[k] not in found:
            found.add(SYSTEM_ALIAS_TO_STD[k])
            out.append({"name": SYSTEM_ALIAS_TO_STD[k]})
    return out


def extract_components(text):
    """成分实体（多元醇/异氰酸酯/助剂）"""
    found, out = set(), []
    for m in _COMPONENT_RE.finditer(text):
        name = m.group(0).strip()
        if name not in found:
            found.add(name)
            out.append({"name": name})
    return out[:20]


def extract_target_properties(text):
    """目标性能实体"""
    out = []
    for pat in TARGET_PATTERNS:
        for m in pat.finditer(text):
            out.append({"name": m.group(1), "target": m.group(0)[len(m.group(1)):].strip()})
    return out[:10]


def extract_process_params(text):
    """工艺参数实体"""
    out = []
    for pat in PROCESS_PATTERNS:
        for m in pat.finditer(text):
            out.append({"name": m.group(1), "value": float(m.group(2)), "unit": m.group(3) or ""})
    return out[:12]


def extract_test_results(text):
    """测试结果实体（标准号+项目+数值）"""
    out = []
    for pat in TEST_RESULT_PATTERNS:
        for m in pat.finditer(text):
            out.append({"method": m.group(1).replace(" ", ""), "item": m.group(2),
                        "value": float(m.group(3)), "unit": m.group(4)})
    return out[:12]


def extract_all(text):
    """一次抽取全部实体类型"""
    return {
        "material_systems": extract_material_systems(text),
        "components": extract_components(text),
        "target_properties": extract_target_properties(text),
        "process_params": extract_process_params(text),
        "test_results": extract_test_results(text),
    }
