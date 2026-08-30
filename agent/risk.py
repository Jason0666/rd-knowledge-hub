# -*- coding: utf-8 -*-
"""
研发辅助层 —— 避坑引擎 + 配方风险规则
========================================
- 避坑引擎：输入新材料需求（目标性能 + 应用领域）
  -> 检索相似历史与失败案例
  -> 输出【避坑提示】(同类失败原因 + 失败占比) +【候选方向】(成功项目配方思路参考)
- 配方风险规则：成分不相容提示 + 参数超出历史成功区间提醒（风格为"研发风险提示"）
纯规则/离线实现，区别于设备告警。
"""
import re

from knowledge.db import query_rows
from plan.generator import INCOMPATIBLE_RULES

# 目标性能关键词 -> 检索维度（失败现象/根因关键词，聚氨酯合成革树脂语境）
TARGET_KEYWORDS = {
    "剥离|附着|粘接|粘合|脱层": ["脱层", "剥离", "附着"],
    "耐水解|水解|耐水": ["水解", "脆化"],
    "耐磨|磨耗|马丁代尔": ["磨耗", "磨损"],
    "耐黄变|黄变|发黄|变色": ["黄变", "变色"],
    "模量|偏软|偏硬": ["模量"],
    "拉伸|断裂|强度|力学": ["强度", "拉伸", "断裂"],
    "透湿|透气|闷湿": ["透湿"],
    "耐折|弯折|折叠|龟裂": ["耐折", "龟裂", "开裂"],
    "VOC|气味|环保|低VOC": ["VOC", "气味"],
    "气泡|泡沫|缩孔|表面": ["气泡", "表面"],
    "水分|含水|干燥": ["水分", "含水"],
    "粘度|凝胶|浑浊|结块": ["粘度", "凝胶"],
}

# 应用领域 -> 常用产品系列（对齐 dim_products.series）
_DOMAIN_SYSTEMS = {
    "汽车内饰革": ["水性", "无溶剂", "湿法", "TPU"],
    "鞋面革": ["湿法", "干法", "TPU"],
    "运动鞋面革": ["湿法", "TPU"],
    "鞋底": ["TPU"],
    "服装革": ["水性", "湿法"],
    "沙发革": ["干法", "湿法", "水性"],
    "箱包革": ["干法", "湿法"],
    "球革": ["湿法", "TPU"],
    "电子包装革": ["水性", "TPU"],
    "薄膜": ["TPU"],
    "密封件": ["TPU"],
    "管材": ["TPU"],
}


def _match_dims(text):
    """从需求文本提取检索维度（根因标签/属性/领域）"""
    dims = set()
    for pattern, tags in TARGET_KEYWORDS.items():
        if re.search(pattern, text):
            dims.update(tags)
    return dims


def avoidance(conn, target_text, domain=None, top=3):
    """
    避坑引擎主入口
    返回：{"avoid_tips": [...], "directions": [...], "rate": {...}}
    """
    dims = _match_dims(target_text)
    clauses, params = [], []
    # 按领域/体系筛选（领域精确匹配 + 同系列匹配）
    systems = None
    if domain and domain in _DOMAIN_SYSTEMS:
        systems = _DOMAIN_SYSTEMS[domain]
        marks = ",".join("?" * len(systems))
        clauses.append(f"(domain=? OR material_system IN ({marks}))")
        params.append(domain)
        params.extend(systems)
    elif domain:
        clauses.append("domain=?")
        params.append(domain)
    # 按维度（根因标签 JSON / 现象 / 根因文本）
    dim_clauses = []
    for d in dims:
        dim_clauses.append("(root_cause_tags LIKE ? OR failure_phenomenon LIKE ? OR root_cause LIKE ?)")
        params.extend((f"%{d}%", f"%{d}%", f"%{d}%"))
    if dim_clauses:
        clauses.append("(" + " OR ".join(dim_clauses) + ")")
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""

    rows = query_rows(conn, f"""
        SELECT * FROM fact_failures {where} ORDER BY created_at DESC LIMIT {top * 5}
    """, params)

    # 失败根因 Top（结构化：根因标签 -> 案例数/占比）
    from collections import Counter
    tag_cnt = Counter()
    for r in rows:
        try:
            for t in eval(r["root_cause_tags"] or "[]"):
                tag_cnt[t] += 1
        except Exception:
            pass
    total_fail = query_rows(conn, "SELECT COUNT(*) AS n FROM fact_failures")[0]["n"] or 1
    avoid_tips = [{"tag": t, "count": c, "share": round(c / max(total_fail, 1) * 100, 1)}
                  for t, c in tag_cnt.most_common(3)]
    sample_failures = rows[:3]

    # 候选方向：同领域成功项目配方思路
    dir_clauses, dir_params = [], []
    if domain:
        dir_clauses.append("domain=?")
        dir_params.append(domain)
    if systems:
        marks = ",".join("?" * len(systems))
        dir_clauses.append(f"material_system IN ({marks})")
        dir_params.extend(systems)
    dir_where = (" WHERE result='success' AND " + " AND ".join(dir_clauses)) if dir_clauses else " WHERE result='success'"
    directions = query_rows(conn, f"""
        SELECT project_id, project_name, material_system, formula_idea, process_route, source_file
        FROM fact_projects {dir_where} ORDER BY duration_days LIMIT 3
    """, dir_params)
    for d in directions:
        try:
            idea = eval(d["formula_idea"] or "{}")
            d["idea_text"] = idea.get("idea_text", "") or str(idea.get("components", []))
        except Exception:
            d["idea_text"] = ""

    return {
        "dims": sorted(dims),
        "avoid_tips": avoid_tips,
        "sample_failures": sample_failures,
        "directions": directions,
    }


def recipe_risks(conn, components, params=None, system=None, target=None):
    """
    配方风险规则
    返回：[{"level": "error|warn", "title": ..., "detail": ...}]
    """
    risks = []
    comp_names = [c.get("name", "") for c in (components or [])]
    system = system or (comp_names[0] if comp_names else "")

    # 1) 成分不相容/风险提示（规则格式: (体系或目标关键词, 成分关键词, 风险说明)）
    for kw1, kw2, desc in INCOMPATIBLE_RULES:
        if ((kw1 in (system or "") or kw1 in (target or "")) and any(kw2 in n for n in comp_names)):
            fail = query_rows(conn, """
                SELECT failure_id FROM fact_failures
                WHERE (root_cause LIKE ? OR failure_phenomenon LIKE ?)
                  AND (root_cause LIKE ? OR failure_phenomenon LIKE ?) LIMIT 1
            """, (f"%{kw1}%", f"%{kw1}%", f"%{kw2}%", f"%{kw2}%"))
            src = f"失败案例 {fail[0]['failure_id']}" if fail else "配方风险规则库"
            risks.append({"level": "error", "title": f"配方风险：{kw1} × {kw2}",
                          "detail": f"{desc}（依据：{src}）"})

    # 2) 参数超出历史成功区间
    for pname, pv in (params or {}).items():
        val = pv.get("value") if isinstance(pv, dict) else pv
        unit = pv.get("unit", "") if isinstance(pv, dict) else ""
        if val is None:
            continue
        rows = query_rows(conn, """
            SELECT process_params FROM fact_formulas
            WHERE material_system=? AND result='PASS'
        """, (system,))
        vals = []
        for r in rows:
            try:
                pp = json_loads(r["process_params"])
                v = pp.get(pname, {}).get("value")
                if v is not None:
                    vals.append(float(v))
            except Exception:
                continue
        if vals:
            lo, hi = min(vals), max(vals)
            if not (lo <= float(val) <= hi):
                risks.append({
                    "level": "warn",
                    "title": f"{pname} 超出历史成功区间",
                    "detail": f"当前 {val}{unit}，历史该体系成功配方的{pname}区间为 {lo}~{hi}{unit}",
                })
    return risks


def json_loads(s):
    import json
    return json.loads(s or "{}")
