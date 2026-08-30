# -*- coding: utf-8 -*-
"""
研究计划表 —— 计划引擎
========================
- build_plan：生成候选 -> 打分 -> 冲突置底 -> 排序 -> 落库
- refresh_ranking：回填后重算所有 pending 候选的预测成功率并重新排序
- query_plan：看板读取（pending 优先，按预测成功率降序）
"""
import datetime
import json

from knowledge.db import query_rows, execute
from plan.generator import generate_candidates, INCOMPATIBLE_RULES
from plan.scoring import build_rate_lookups, predict


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def find_conflict(conn, cand):
    """候选与失败案例已知不相容组合冲突检测 -> 返回冲突说明（空=无冲突）
    规则格式: (体系或目标关键词, 成分关键词, 风险说明)"""
    system = cand.get("material_system") or ""
    target = cand.get("target_properties") or ""
    comp_names = [c.get("name", "") for c in (cand.get("components") or [])]
    for kw1, kw2, desc in INCOMPATIBLE_RULES:
        if (kw1 in system or kw1 in target) and any(kw2 in n for n in comp_names):
            # 优先引用真实失败案例（根因/现象/教训中同时出现两个关键词）
            fail = query_rows(conn, """
                SELECT failure_id FROM fact_failures
                WHERE (root_cause LIKE ? OR failure_phenomenon LIKE ? OR lesson LIKE ?)
                  AND (root_cause LIKE ? OR failure_phenomenon LIKE ? OR lesson LIKE ?)
                LIMIT 1
            """, (f"%{kw1}%", f"%{kw1}%", f"%{kw1}%", f"%{kw2}%", f"%{kw2}%", f"%{kw2}%"))
            if fail:
                return f"与失败案例 {fail[0]['failure_id']} 冲突：{desc}"
            return f"配方风险规则冲突：{desc}"
    return ""


def build_plan(conn, cfg, seed=7, log=True):
    """重建研究计划表：生成 + 打分 + 冲突 + 排序 + 落库。
    注意：保留配方推荐立项行（plan_id 以 PL-R 开头），只重建模板候选。"""
    if log:
        print("[计划层] 生成候选方案并计算预测成功率 ...")
    execute(conn, "DELETE FROM research_plan WHERE plan_id NOT LIKE 'PL-R%'")
    candidates = generate_candidates(conn, cfg, seed=seed)
    lookups = build_rate_lookups(conn)
    weights = cfg["plan"]["weights"]
    min_high = cfg["plan"]["min_samples_high"]
    min_mid = cfg["plan"]["min_samples_mid"]

    rows = []
    for i, cand in enumerate(candidates):
        rate, conf, reason = predict(conn, cand, lookups, weights, min_high, min_mid)
        conflict = find_conflict(conn, cand)
        rows.append({
            "plan_id": f"PL-{i+1:04d}",
            "material_system": cand["material_system"],
            "domain": cand["domain"],
            "components": cand["components"],
            "process_route": cand["process_route"],
            "process_params": cand["process_params"],
            "target_properties": cand["target_properties"],
            "predict_rate": rate,
            "rank_reason": reason,
            "confidence": conf,
            "status": "pending",
            "conflict_with": conflict,
            "strategy": cand.get("strategy", ""),
        })

    # 冲突置底 + 按预测成功率降序（稳定排序）
    rows.sort(key=lambda r: (1 if r["conflict_with"] else 0, -r["predict_rate"]))

    now = _now()
    for i, r in enumerate(rows):
        r["plan_id"] = f"PL-{i+1:04d}"   # 排序后重编 ID，体现"排序结果"
        r["created_at"] = now
        execute(conn, """
            INSERT OR REPLACE INTO research_plan
            (plan_id, material_system, domain, components, process_route, process_params,
             target_properties, predict_rate, rank_reason, confidence, status,
             conflict_with, actual_result, failure_tags, created_at, finished_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            r["plan_id"], r["material_system"], r["domain"],
            json.dumps(r["components"], ensure_ascii=False), r["process_route"],
            json.dumps(r["process_params"], ensure_ascii=False),
            r["target_properties"], r["predict_rate"], r["rank_reason"], r["confidence"],
            r["status"], r["conflict_with"], None, None, r["created_at"], None,
        ))
    if log:
        n_conflict = sum(1 for r in rows if r["conflict_with"])
        print(f"[计划层] 生成 {len(rows)} 个候选方案, 其中 {n_conflict} 个冲突置底")
        for r in rows[:5]:
            print(f"    {r['plan_id']} {r['material_system']} 预测成功率 "
                  f"{round(r['predict_rate']*100,1)}% [{r['confidence']}] {r['status']}")
    return rows


def _insert_cand(conn, cfg, cand, source_note):
    """候选打分 + 冲突检测 + 落库（PL-R 编号，不随 build_plan 重建清除）。
    返回 (plan_id, predict_rate, confidence)。"""
    import json as _json

    lookups = build_rate_lookups(conn)
    weights = cfg["plan"]["weights"]
    min_high = cfg["plan"]["min_samples_high"]
    min_mid = cfg["plan"]["min_samples_mid"]
    rate, conf, reason = predict(conn, cand, lookups, weights, min_high, min_mid)
    conflict = find_conflict(conn, cand)

    row = query_rows(conn, "SELECT COUNT(*) AS n FROM research_plan WHERE plan_id LIKE 'PL-R%'")
    seq = int(row[0]["n"]) + 1
    plan_id = f"PL-R{seq:03d}"
    reason = (source_note or "来源：配方推荐") + "；" + reason

    execute(conn, """
        INSERT OR REPLACE INTO research_plan
        (plan_id, material_system, domain, components, process_route, process_params,
         target_properties, predict_rate, rank_reason, confidence, status,
         conflict_with, actual_result, failure_tags, created_at, finished_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, (
        plan_id, cand["material_system"], cand["domain"],
        _json.dumps(cand["components"], ensure_ascii=False), cand["process_route"],
        _json.dumps(cand["process_params"], ensure_ascii=False),
        cand["target_properties"], rate, reason, conf,
        "pending", conflict, None, None, _now(), None,
    ))
    return plan_id, rate, conf


def create_from_formula(conn, cfg, formula, req_brief, source_note=""):
    """配方推荐 → 立项：把一条历史配方注册为研究计划候选（PL-R 编号，不随重建清除）。

    formula: fact_formulas 一行 dict；req_brief: 需求摘要（写入目标性能）；
    source_note: 推荐来源说明（写入排序依据）。
    返回 (plan_id, predict_rate, confidence)。
    """
    import json as _json

    def _p(text):
        try:
            return _json.loads(text) if text else None
        except (TypeError, ValueError):
            return None

    cand = {
        "material_system": formula.get("material_system") or "未知",
        "domain": formula.get("domain") or "未知",
        "components": _p(formula.get("components")) or [],
        "process_route": formula.get("process_route"),
        "process_params": _p(formula.get("process_params")) or {},
        "target_properties": req_brief,
    }
    return _insert_cand(conn, cfg, cand, source_note)


def create_from_params(conn, cfg, rec, req_brief, source_note=""):
    """性能预测 → 立项：按预测记录（手动微调/一键预测的参数）注册研究计划候选。

    rec: 预测记录 dict（block4_plan 预测卡），含 params（8 项参数）、
         可选 material_system/domain/process_route（来源配方携带，优先使用）。
    返回 (plan_id, predict_rate, confidence)。
    """
    p = rec.get("params") or {}
    solvent = str(p.get("solvent") or "")
    if solvent == "去离子水":
        sys_fb, route_fb = "水性聚氨酯", "水性成型"
    elif solvent.startswith("无"):
        sys_fb, route_fb = "无溶剂聚氨酯", "熔融成型"
    else:
        sys_fb, route_fb = "溶剂型聚氨酯", "湿法成型"
    cand = {
        "material_system": rec.get("material_system") or sys_fb,
        "domain": rec.get("domain") or "革用树脂",
        "components": [
            {"name": p.get("polyol"), "parts": p.get("polyol_amt")},
            {"name": p.get("iso")},
            {"name": p.get("chain"), "parts": p.get("chain_amt")},
        ],
        "process_route": rec.get("process_route") or route_fb,
        "process_params": {"R值": p.get("r"), "目标固含量": p.get("solid"), "溶剂体系": solvent},
        "target_properties": req_brief or "客户需求（性能预测立项）",
    }
    return _insert_cand(conn, cfg, cand, source_note)


def refresh_ranking(conn, cfg, log=True):
    """回填后重算所有 pending 候选的预测成功率 + 排序依据 + 冲突（看板可见排序变化）"""
    if log:
        print("[计划层] 成功率统计更新 -> 重算所有候选预测成功率并重排 ...")
    lookups = build_rate_lookups(conn)
    weights = cfg["plan"]["weights"]
    min_high = cfg["plan"]["min_samples_high"]
    min_mid = cfg["plan"]["min_samples_mid"]
    pending = query_rows(conn, "SELECT * FROM research_plan WHERE status='pending'")
    changed = 0
    for r in pending:
        try:
            comps = json.loads(r["components"]) if r["components"] else []
            params = json.loads(r["process_params"]) if r["process_params"] else {}
        except Exception:
            comps, params = [], {}
        cand = {
            "material_system": r["material_system"],
            "components": comps,
            "process_route": r["process_route"],
            "process_params": params,
        }
        rate, conf, reason = predict(conn, cand, lookups, weights, min_high, min_mid)
        conflict = find_conflict(conn, cand)
        if abs(rate - (r["predict_rate"] or 0)) > 1e-6 or conf != r["confidence"] or conflict != r["conflict_with"]:
            changed += 1
        execute(conn, """
            UPDATE research_plan SET predict_rate=?, rank_reason=?, confidence=?, conflict_with=?
            WHERE plan_id=?
        """, (rate, reason, conf, conflict, r["plan_id"]))
    if log:
        print(f"[计划层] 重算完成: {len(pending)} 个候选, {changed} 个预测成功率/排序依据有变化")
    return changed


def query_plan(conn):
    """读取研究计划表：pending 优先，按预测成功率降序（冲突置底）"""
    sql = """
        SELECT * FROM research_plan
        ORDER BY CASE status WHEN 'pending' THEN 0 WHEN 'running' THEN 1
                 WHEN 'success' THEN 2 WHEN 'failed' THEN 3 ELSE 4 END,
                 predict_rate DESC
    """
    return query_rows(conn, sql)
