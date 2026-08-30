# -*- coding: utf-8 -*-
"""
研究计划表 —— 候选方案生成（规则化组合，禁止机器学习）—— 聚氨酯合成革树脂版
================================================================================
五种生成策略（以历史成功配方为锚）：
  1) 多元醇体系替换  2) 异氰酸酯替换  3) 工艺参数变化（R值/预聚温度/转速...）
  4) 抗水解剂添加  5) 全新组合(无历史，低置信)
输入：历史配方(fact_formulas) + 产品维表(dim_products) + 目标需求（PU 应用场景）
"""
import json
import random

from knowledge.db import query_rows

# 配方不相容/风险规则（同时供"冲突置底"与"配方风险规则"使用）
# 格式: (体系或目标关键词, 成分关键词, 风险说明)
INCOMPATIBLE_RULES = [
    ("水性", "DMF", "水性体系不应引入 DMF 溶剂：与水相分散工艺相斥，易破乳分层"),
    ("无溶剂", "DMF", "无溶剂体系要求近零 VOC，严禁引入 DMF 有机溶剂"),
    ("无溶剂", "MEK", "无溶剂体系要求近零 VOC，严禁引入 MEK 有机溶剂"),
    ("耐黄变", "MDI", "耐黄变需求下选用芳族异氰酸酯 MDI 易黄变，应改用脂肪族 IPDI/H12MDI"),
    ("耐黄变", "TDI", "耐黄变需求下选用芳族异氰酸酯 TDI 易黄变，应改用脂肪族 IPDI/H12MDI"),
    ("耐水解", "聚酯", "耐水解场景以聚酯型多元醇为主易水解断链，需加碳化二亚胺类抗水解剂或改用聚醚/PCDL"),
]

# 各应用场景候选需求主题（目标性能描述，对齐 dim_requirements 应用方向）
DEMAND_THEMES = [
    {"domain": "鞋面革", "target": "剥离强度≥35N/3cm；耐磨(马丁代尔)≥5万次；耐水解≥8周",
     "systems": ["湿法", "干法", "TPU"]},
    {"domain": "汽车内饰革", "target": "低VOC(雾化/TVOC达标)；耐黄变(500h ΔE≤3)；耐刮擦",
     "systems": ["水性", "无溶剂", "TPU"]},
    {"domain": "服装革", "target": "透湿量≥2000g/(m2·24h)；手感柔软；耐水解≥5周",
     "systems": ["水性", "湿法"]},
    {"domain": "沙发革", "target": "耐黄变(300h ΔE≤4)；耐折≥10万次；耐刮擦",
     "systems": ["干法", "湿法", "水性"]},
]

# 系列 -> 默认溶剂体系（无历史锚时使用）
_SERIES_ROUTE = {
    "湿法": "DMF", "干法": "DMF/丁酮=7:3", "水性": "去离子水",
    "无溶剂": "无", "TPU": "无(熔融法)",
}

_ISO_POOL = ["MDI", "IPDI", "H12MDI"]


def _load_anchors(conn):
    """每个产品系列挑一条历史成功配方作为"锚"（含成分/工艺）"""
    sql = """
        SELECT * FROM fact_formulas WHERE result='PASS'
        ORDER BY formula_id
    """
    anchors = {}
    for r in query_rows(conn, sql):
        sys = r["material_system"]
        if sys and sys not in anchors:
            anchors[sys] = r
    return anchors


def _load_polyol_systems(conn):
    """从产品维表取全部多元醇体系（用于"多元醇体系替换"）。"""
    rows = query_rows(conn, """
        SELECT DISTINCT polyol_system FROM dim_products
        WHERE polyol_system IS NOT NULL AND polyol_system != ''
    """)
    return [r["polyol_system"] for r in rows]


def _anchor_components(anchor):
    try:
        comps = json.loads(anchor["components"]) if anchor["components"] else []
    except Exception:
        comps = []
    return comps or [{"name": anchor["main_component"], "role": "多元醇"}]


def _anchor_params(anchor):
    try:
        return json.loads(anchor["process_params"]) if anchor["process_params"] else {}
    except Exception:
        return {}


def _random_params(rng):
    """无历史锚时的合理工艺窗口（对照 dim_process_params 常见范围）"""
    return {
        "R值": {"value": round(rng.uniform(1.02, 1.08), 3), "unit": ""},
        "预聚温度": {"value": round(rng.uniform(70, 80), 1), "unit": "℃"},
        "预聚时间": {"value": round(rng.uniform(2.0, 4.0), 1), "unit": "h"},
        "扩链温度": {"value": round(rng.uniform(50, 70), 1), "unit": "℃"},
        "搅拌转速": {"value": round(rng.uniform(60, 100), 0), "unit": "rpm"},
        "目标固含量": {"value": round(rng.uniform(30, 40), 1), "unit": "%"},
    }


def generate_candidates(conn, cfg, seed=7):
    """生成候选方案原始列表（未打分）"""
    rng = random.Random(seed)
    anchors = _load_anchors(conn)
    polyols = _load_polyol_systems(conn)
    n = int(cfg["plan"]["n_candidates"])
    candidates = []
    strategy_cycle = ["多元醇体系替换", "异氰酸酯替换", "工艺参数变化", "抗水解剂添加", "全新组合"]
    theme_idx = 0

    while len(candidates) < n:
        theme = DEMAND_THEMES[theme_idx % len(DEMAND_THEMES)]
        theme_idx += 1
        for system in theme["systems"]:
            if len(candidates) >= n:
                break
            strategy = strategy_cycle[(len(candidates) + theme_idx) % len(strategy_cycle)]
            anchor = anchors.get(system)
            cand = _make_candidate(rng, theme, system, anchor, polyols, strategy)
            if cand:
                candidates.append(cand)
    return candidates


def _make_candidate(rng, theme, system, anchor, polyols, strategy):
    cand = {
        "material_system": system,
        "domain": theme["domain"],
        "target_properties": theme["target"],
        "process_route": anchor["process_route"] if anchor else _SERIES_ROUTE.get(system, "DMF"),
        "process_params": _anchor_params(anchor) if anchor else _random_params(rng),
        "strategy": strategy,
    }

    if strategy == "全新组合" or anchor is None:
        # 全新组合：随机多元醇+异氰酸酯（可能无历史数据 -> 低置信）
        comps = [{"name": rng.choice(polyols), "role": "多元醇"}] if polyols else []
        comps.append({"name": rng.choice(_ISO_POOL), "role": "异氰酸酯"})
        if "耐水解" in theme["target"] and rng.random() < 0.6:
            comps.append({"name": "抗水解剂(碳化二亚胺)", "ratio": round(rng.uniform(1.0, 2.0), 2)})
        cand["components"] = comps
        return cand

    # 基于锚配方的改造
    comps = [dict(c) for c in _anchor_components(anchor)]

    if strategy == "多元醇体系替换":
        # 替换多元醇体系（如 PEA-2000 -> PCDL-2000，提升耐水解/模量）
        alts = [p for p in polyols if comps and p != comps[0].get("name")]
        if alts and comps:
            comps[0] = {"name": rng.choice(alts), "role": "多元醇"}
        cand["components"] = comps

    elif strategy == "异氰酸酯替换":
        # 芳族/脂肪族异氰酸酯替换（耐黄变需求优先脂肪族）
        iso_idx = next((i for i, c in enumerate(comps) if c.get("role") == "异氰酸酯"), None)
        if "耐黄变" in theme["target"]:
            pool = ["IPDI", "H12MDI"]
        else:
            pool = _ISO_POOL
        alt = rng.choice(pool)
        if iso_idx is not None:
            comps[iso_idx]["name"] = alt
        else:
            comps.append({"name": alt, "role": "异氰酸酯"})
        cand["components"] = comps

    elif strategy == "工艺参数变化":
        # 在历史锚的工艺窗口附近微调（R值/预聚温度/转速）
        params = {k: dict(v) if isinstance(v, dict) else v
                  for k, v in _anchor_params(anchor).items()}
        if "R值" in params and isinstance(params["R值"], dict):
            params["R值"]["value"] = round(params["R值"]["value"] + rng.choice([-0.02, -0.01, 0.01, 0.02]), 3)
        if "预聚温度" in params and isinstance(params["预聚温度"], dict):
            params["预聚温度"]["value"] = round(
                params["预聚温度"]["value"] + rng.choice([-5, -3, 3, 5]), 1)
        if "搅拌转速" in params and isinstance(params["搅拌转速"], dict):
            params["搅拌转速"]["value"] = round(
                params["搅拌转速"]["value"] * rng.choice([0.85, 0.9, 1.1, 1.15]), 0)
        cand["components"] = comps
        cand["process_params"] = params or cand["process_params"]

    elif strategy == "抗水解剂添加":
        # 聚酯型体系 + 耐水解需求 -> 添加/上调碳化二亚胺类抗水解剂
        if "耐水解" in theme["target"]:
            added = False
            for c in comps:
                if "抗水解" in c.get("name", ""):
                    c["ratio"] = round((c.get("ratio") or 1.0) * rng.choice([1.3, 1.5]), 2)
                    added = True
            if not added:
                comps.append({"name": "抗水解剂(碳化二亚胺)", "ratio": round(rng.uniform(1.0, 2.0), 2)})
        cand["components"] = comps

    else:
        cand["components"] = comps

    if not cand.get("components"):
        cand["components"] = [{"name": "聚碳酸酯二醇(PCDL-2000)", "role": "多元醇"},
                              {"name": "MDI", "role": "异氰酸酯"}]
    return cand
