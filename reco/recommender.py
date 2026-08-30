# -*- coding: utf-8 -*-
"""配方推荐模块 —— 蓝图(RD-2026-004)建设内容第 3 项。

"给定客户需求指标，检索相似历史配方并按预测模型排序"

实现：
1. 从 dim_requirements 取一条客户需求（应用领域 / 剥离 / 耐水解 / 耐磨 / 环保要求）；
2. 对 fact_formulas 全部历史配方计算需求匹配度：
   - 应用领域匹配 + 材料体系匹配 + 环保路线匹配 + 指标达成比例（需求三指标 vs 实测性能）；
3. 对每个候选调 ml.model.predict 还原配方 16 特征，得到 ML 达标概率与模量预测；
4. 综合分 = 0.45×需求匹配度 + 0.55×ML 达标概率，取 Top-K 附推荐理由。

仅依赖 stdlib + pandas + ml.model，不引入新三方库。
"""
import json

import pandas as pd

import ml.model as ml_model

# fact_formulas 需要的列
_COLS = ["formula_id", "material_system", "domain", "main_component", "components",
         "process_route", "process_params", "properties", "result",
         "product_id", "exp_type", "record_date"]

# 需求指标列 -> properties 中对应键（值越大越好的量纲差异大，做相对比较）
_REQ_TO_PROP = [
    ("peel_req", "剥离强度", "≥"),
    ("hydrolysis_req", "耐水解", "≥"),
    ("abrasion_req", "耐磨", "≥"),
]


def _jparse(text):
    """安全解析 JSON 字符串 -> dict/list，失败返回空。"""
    if not text:
        return {}
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return {}


def _features_from_formula(row):
    """把 fact_formulas 一行还原成 ml.model.predict 可用的 16 特征 dict。"""
    comps = _jparse(row.get("components"))
    if isinstance(comps, dict):
        comps = comps.get("components", [])
    proc = _jparse(row.get("process_params"))

    feats = {}

    def comp_val(role):
        for c in comps or []:
            if isinstance(c, dict) and c.get("role") == role:
                return c.get("name")
        return None

    def comp_num(name):
        for c in comps or []:
            if isinstance(c, dict) and c.get("name") == name:
                return c.get("ratio")
        return None

    def proc_val(key):
        v = (proc or {}).get(key)
        if isinstance(v, dict):
            return v.get("value")
        return v

    feats["多元醇类型"] = comp_val("多元醇") or row.get("main_component")
    feats["异氰酸酯类型"] = comp_val("异氰酸酯")
    feats["扩链剂类型"] = comp_val("扩链剂")
    feats["溶剂体系"] = row.get("process_route")
    feats["实验类型"] = row.get("exp_type")
    feats["多元醇用量(份)"] = comp_num("多元醇用量")
    feats["扩链剂用量(份)"] = comp_num("扩链剂用量")
    feats["催化剂用量(%)"] = comp_num("催化剂用量")
    feats["抗水解剂用量(%)"] = comp_num("抗水解剂用量")
    feats["亲水扩链剂DMPA用量(%)"] = comp_num("亲水扩链剂DMPA用量")
    feats["NCO/OH摩尔比R"] = proc_val("R值")
    feats["预聚温度(℃)"] = proc_val("预聚温度")
    feats["预聚时间(h)"] = proc_val("预聚时间")
    feats["扩链温度(℃)"] = proc_val("扩链温度")
    feats["搅拌转速(rpm)"] = proc_val("搅拌转速")
    feats["目标固含量(%)"] = proc_val("目标固含量")
    return feats


def _prop_value(props, key):
    """properties 键值兼容 {"value":x} 与裸数值两种存储。"""
    v = (props or {}).get(key)
    if isinstance(v, dict):
        return v.get("value")
    return v


def match_score(req, row):
    """需求匹配度 0~1：领域 0.30 + 体系 0.15 + 环保路线 0.15 + 指标达成 0.40。"""
    score = 0.0
    # ① 应用领域
    if req.get("application") and row.get("domain") == req["application"]:
        score += 0.30
    # ② 材料体系（需求无体系列，用环保要求间接推断：水性/无溶剂/溶剂型）
    eco = (req.get("eco_req") or "")
    route = (row.get("process_route") or "")
    if ("水性" in eco and "水性" in route) or ("无溶剂" in eco and "无溶剂" in route):
        score += 0.15
    elif not eco:
        score += 0.075  # 无环保要求时不惩罚
    # ③ 溶剂型需求与溶剂体系弱匹配
    if ("低VOC" in eco or "DMF" in eco) and route:
        score += 0.0
    # ④ 指标达成比例（剥离/耐水解/耐磨）
    props = _jparse(row.get("properties"))
    hit, total = 0, 0
    for req_col, prop_key, _op in _REQ_TO_PROP:
        need = req.get(req_col)
        got = _prop_value(props, prop_key)
        if need is None:
            continue
        total += 1
        try:
            if got is not None and float(got) >= float(need):
                hit += 1
        except (TypeError, ValueError):
            pass
    if total:
        score += 0.40 * (hit / total)
    else:
        score += 0.20  # 需求无数值指标时给中性分
    # ⑤ 历史实测达标加分（bona fide 证据）
    if row.get("result") == "PASS":
        score += 0.10
    return round(min(score, 1.0), 3)


def _reason(req, row, m_score, pred):
    """生成一句人话推荐理由。"""
    parts = []
    if req.get("application") and row.get("domain") == req["application"]:
        parts.append("同领域")
    props = _jparse(row.get("properties"))
    hit = []
    for req_col, prop_key, _op in _REQ_TO_PROP:
        need = req.get(req_col)
        got = _prop_value(props, prop_key)
        if need is None or got is None:
            continue
        try:
            if float(got) >= float(need):
                hit.append(prop_key)
        except (TypeError, ValueError):
            pass
    if hit:
        parts.append("实测已满足" + "/".join(hit))
    if row.get("result") == "PASS":
        parts.append("历史达标")
    if pred["pass_prob"] >= 0.6:
        parts.append(f"ML达标概率{round(pred['pass_prob']*100)}%")
    if not parts:
        parts.append(f"综合匹配{round(m_score*100)}%")
    return " · ".join(parts[:3])


def recommend(conn, req, top_k=5):
    """主接口：需求 dict（dim_requirements 一行）-> Top-K 推荐列表。

    返回 list[dict]：
      formula_id / material_system / domain / main_component / process_route /
      product_id / record_date / result / match(0~1) / pass_prob / modulus_mpa / reason
    """
    try:
        df = pd.read_sql_query(
            f"SELECT {','.join(_COLS)} FROM fact_formulas", conn)
    except Exception:
        return []
    if df.empty:
        return []

    items = []
    for _, row in df.iterrows():
        m = match_score(req, row)
        feats = _features_from_formula(row)
        try:
            pred = ml_model.predict(feats)
        except Exception:
            pred = {"modulus_mpa": None, "pass_prob": 0.0}
        items.append({
            "formula_id": row["formula_id"],
            "material_system": row["material_system"],
            "domain": row["domain"],
            "main_component": row["main_component"],
            "process_route": row["process_route"],
            "product_id": row["product_id"],
            "record_date": row["record_date"],
            "result": row["result"],
            "match": m,
            "pass_prob": round(pred["pass_prob"], 3),
            "modulus_mpa": (round(pred["modulus_mpa"], 1)
                            if pred.get("modulus_mpa") is not None else None),
            "_pred": pred,
        })

    # 综合分：需求匹配度 0.45 + ML 达标概率 0.55
    for it in items:
        it["total"] = round(0.45 * it["match"] + 0.55 * it["pass_prob"], 3)
    items.sort(key=lambda x: (-x["total"], -x["match"]))

    top = []
    for it in items[:top_k]:
        row = df[df["formula_id"] == it["formula_id"]].iloc[0].to_dict()
        it["reason"] = _reason(req, row, it["match"], it["_pred"])
        it.pop("_pred", None)
        top.append(it)
    return top


def get_formula_row(conn, formula_id):
    """取一条历史配方全列数据（供代入预测 / 立项）。"""
    try:
        df = pd.read_sql_query(
            f"SELECT {','.join(_COLS)} FROM fact_formulas WHERE formula_id = ?",
            conn, params=(formula_id,))
    except Exception:
        return None
    return df.iloc[0].to_dict() if len(df) else None


def formula_features(row):
    """fact_formulas 一行 -> ml.model.predict 可用的 16 特征 dict（公开接口）。"""
    return _features_from_formula(row)


def load_requirements(conn):
    """读全部客户需求（下拉选择器数据源），带摘要列。"""
    try:
        df = pd.read_sql_query("""
            SELECT req_id, customer, application, key_requirements,
                   peel_req, hydrolysis_req, abrasion_req, eco_req,
                   target_price, status
            FROM dim_requirements ORDER BY req_id
        """, conn)
    except Exception:
        return pd.DataFrame()
    if not df.empty:
        def _brief(r):
            m = []
            if pd.notna(r.get("peel_req")):
                m.append(f"剥离≥{r['peel_req']:g}N/3cm")
            if pd.notna(r.get("hydrolysis_req")):
                m.append(f"耐水解≥{r['hydrolysis_req']:g}周")
            if pd.notna(r.get("abrasion_req")):
                m.append(f"耐磨≥{r['abrasion_req']:g}次")
            brief = "；".join(m) if m else "无数值指标"
            return f"{r['req_id']} {r['customer']} · {r['application']} · {brief}"
        df["label"] = df.apply(_brief, axis=1)
    return df
