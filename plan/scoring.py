# -*- coding: utf-8 -*-
"""
研究计划表 —— 预测成功率三维加权打分（聚氨酯合成革树脂版）
========================================
预测成功率 = 0.5×R(同产品系列) + 0.3×R(含相同多元醇体系) + 0.2×R(同溶剂体系)
- R 来自历史实验数据(fact_formulas)的达标通过率统计
- 无历史数据的新组合 -> 用所属系列/全局平均成功率兜底，标注"低置信度"
- 每个候选输出"排序依据说明"，透明可解释
"""
from knowledge.db import query_rows


def _rate_map(conn, group_col):
    """按维度统计通过率：返回 {key: {'pass': n, 'total': n, 'rate': float}}"""
    sql = f"""
        SELECT {group_col} AS g, result, COUNT(*) AS n
        FROM fact_formulas GROUP BY {group_col}, result
    """
    rows = query_rows(conn, sql)
    out = {}
    for r in rows:
        key = r["g"]
        if key is None:
            continue
        item = out.setdefault(str(key).strip(), {"pass": 0, "total": 0})
        item["total"] += r["n"]
        if str(r["result"]).upper() == "PASS":
            item["pass"] += r["n"]
    for v in out.values():
        v["rate"] = round(v["pass"] / max(v["total"], 1), 4)
    return out


def build_rate_lookups(conn):
    return {
        "system": _rate_map(conn, "material_system"),
        "component": _rate_map(conn, "main_component"),
        "process": _rate_map(conn, "process_route"),
    }


def predict(conn, candidate, lookups, weights, min_high, min_mid):
    """对单个候选方案计算预测成功率 + 置信度 + 排序依据说明"""
    system = (candidate.get("material_system") or "").strip()
    comps = candidate.get("components") or []
    main = (comps[0].get("name") if comps else "") or ""
    route = (candidate.get("process_route") or "").strip()

    dims = [
        ("同产品系列", "system", system, weights["system"]),
        ("含相同多元醇体系", "component", main, weights["component"]),
        ("同溶剂体系", "process", route, weights["process"]),
    ]

    available = []
    for label, key, value, w in dims:
        info = lookups[key].get(str(value).strip()) if value else None
        available.append((label, key, value, w, info))

    # 至少一个维度有历史样本才用加权；否则全局兜底
    has_data = [a for a in available if a[4] and a[4]["total"] > 0]
    if not has_data:
        total_pass, total_n = 0, 0
        for v in lookups["system"].values():
            total_pass += v["pass"]; total_n += v["total"]
        for v in lookups["component"].values():
            total_pass += v["pass"]; total_n += v["total"]
        for v in lookups["process"].values():
            total_pass += v["pass"]; total_n += v["total"]
        overall = total_pass / max(total_n, 1)
        reason = (f"候选组合在历史库中无直接样本，采用全局平均成功率 "
                  f"{round(overall*100,1)}% 兜底（低置信度，建议先做小样验证）")
        return round(overall, 4), "低", reason

    # 加权（仅对有样本的维度；权重按可用维度归一）
    used = [a for a in available if a[4] and a[4]["total"] > 0]
    total_w = sum(a[3] for a in used)
    acc = 0.0
    parts = []
    n_with_samples = 0
    min_samples = min(a[4]["total"] for a in used)
    for label, key, value, w, info in used:
        eff_w = w / total_w
        rate = info["rate"]
        acc += eff_w * rate
        parts.append(f"{label}[{value}] 通过率{round(rate*100,1)}%({info['pass']}/{info['total']})×{round(eff_w,2)}")
        n_with_samples += 1
    score = round(acc, 4)

    if min_samples >= min_high:
        conf = "高"
    elif min_samples >= min_mid:
        conf = "中"
    else:
        conf = "低"
    reason = " + ".join(parts) + f" = 预测成功率 {round(score*100,1)}%（置信度{conf}）"
    return score, conf, reason
