# -*- coding: utf-8 -*-
"""
研究计划表 —— 状态流转与闭环执行器（研发知识飞轮的"齿"）
========================================================
状态流转：pending -> running -> success / failed / cancelled
- 失败：回填失败现象+根因标签 -> 自动写入 fact_failures，更新体系/成分/工艺成功率
- 成功：自动归档进 fact_projects
- 每次回填后调用 engine.refresh_ranking 重算所有候选预测成功率并重排（看板可见排序变化）
"""
import datetime
import json
import random

from knowledge.db import query_rows, execute
from plan import engine as plan_engine

_LOGGED = set()


def _log(msg):
    print(f"[执行器] {msg}")


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


_CAUSE_FULL = {
    "人": "人 · 人为操作", "机": "机 · 设备问题", "料": "料 · 原材料问题",
    "法": "法 · 工艺方法", "环": "环 · 环境/储运", "测": "测 · 检测化验",
}


def _likely_failure_tags(conn, system, rng):
    """预测最可能的失败根因：只统计同系列失败案例的六类根因位（tags 第 1 位），
    "客诉/过程异常"等属于问题发现环节，不混入统计。
    返回 (根因简称, 详细标签文本) 二元组。"""
    rows = query_rows(conn, """
        SELECT root_cause_tags FROM fact_failures WHERE material_system=?
    """, (system,))
    from collections import Counter
    cnt = Counter()
    for r in rows:
        try:
            tags = json.loads(r["root_cause_tags"] or "[]")
        except Exception:
            continue
        if tags:
            cnt[str(tags[0]).strip()] += 1
    if cnt:
        cause, n = cnt.most_common(1)[0]
        return cause, f"{_CAUSE_FULL.get(cause, cause)}（同系列历史 {n} 条失败中最常见）"
    cause = rng.choice(["料", "法", "环", "机"])
    return cause, f"{_CAUSE_FULL[cause]}（无同系列历史，按通用经验标注）"


def _simulate_success_result(cand, rng):
    """按目标性能模拟一组"实测达标"数据（聚氨酯合成革树脂演示回填效果）"""
    props = {
        "剥离强度": {"value": round(rng.uniform(25, 45), 1), "unit": "N/3cm"},
        "100%模量": {"value": round(rng.uniform(4, 12), 1), "unit": "MPa"},
        "拉伸强度": {"value": round(rng.uniform(20, 45), 1), "unit": "MPa"},
        "耐水解": {"value": round(rng.uniform(5, 12), 1), "unit": "周"},
        "耐黄变ΔE": {"value": round(rng.uniform(1.5, 4.5), 2), "unit": "ΔE"},
    }
    return props


def mark_running(conn, plan_id):
    execute(conn, "UPDATE research_plan SET status='running' WHERE plan_id=?", (plan_id,))
    _log(f"{plan_id} 状态 -> running")


def complete_one(conn, plan_id, force_result=None):
    """完成一行实验：按预测成功率概率随机成功/失败（force_result 可强制）"""
    rng = random.Random()
    row = query_rows(conn, "SELECT * FROM research_plan WHERE plan_id=?", (plan_id,))
    if not row:
        return None
    r = row[0]
    try:
        comps = json.loads(r["components"] or "[]")
    except Exception:
        comps = []
    try:
        cand = {"material_system": r["material_system"], "components": comps,
                "process_route": r["process_route"]}
    except Exception:
        cand = {"material_system": r["material_system"], "components": [], "process_route": ""}

    rate = r["predict_rate"] or 0.5
    success = (rng.random() < rate) if force_result is None else bool(force_result)
    finished = _now()

    if success:
        actual = _simulate_success_result(cand, rng)
        execute(conn, """
            UPDATE research_plan SET status='success', actual_result=?, finished_at=?
            WHERE plan_id=?
        """, (json.dumps(actual, ensure_ascii=False), finished, plan_id))
        # 说明：模拟执行产物不写入 fact_projects（厂家事实表只保留 projects.csv 原始 24 条），
        # 结果保留在 research_plan.actual_result 中，避免污染事实表。
        _log(f"{plan_id} 实验成功（预测成功率{round(rate*100,1)}%）-> 结果已回填 research_plan")
    else:
        cause, tags_text = _likely_failure_tags(conn, r["material_system"], rng)
        tags = [cause]                       # 根因简称（六类），与 fact_failures 统计口径一致
        execute(conn, """
            UPDATE research_plan SET status='failed', failure_tags=?, finished_at=?
            WHERE plan_id=?
        """, (json.dumps([tags_text], ensure_ascii=False), finished, plan_id))
        # 失败 -> 自动写入 fact_failures
        execute(conn, """
            INSERT OR REPLACE INTO fact_failures
            (failure_id, project_name, material_system, domain, target_properties,
             failure_phenomenon, root_cause, root_cause_tags, lesson, phase, severity,
             source_file, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            f"F-PL{plan_id}", f"研究计划实验失败-{plan_id}", r["material_system"], r["domain"],
            r["target_properties"], "模拟实验未达标，具体现象见原始记录",
            "；".join([cause]), json.dumps(tags, ensure_ascii=False),
            "建议复盘根因标签后调整配方再试", "配方试验", "严重", "research_plan", finished,
        ))
        _log(f"{plan_id} 实验失败（预测成功率{round(rate*100,1)}%）-> 根因标签 "
             f"{tags} 已写入 fact_failures")
    return {"plan_id": plan_id, "success": success, "predict_rate": rate, "tags": tags if not success else None}


def simulate_batch(conn, cfg, n=None):
    """一键模拟批量执行：选前 n 个 pending -> 逐行执行 -> 回填 -> 重排"""
    n = n or int(cfg["plan"]["batch_execute"])
    pending = query_rows(conn, """
        SELECT plan_id, predict_rate FROM research_plan
        WHERE status='pending' ORDER BY predict_rate DESC LIMIT ?
    """, (n,))
    if not pending:
        _log("当前无 pending 候选可执行")
        return []
    _log(f"开始模拟批量执行 {len(pending)} 行 ...")
    results = []
    for p in pending:
        mark_running(conn, p["plan_id"])
        out = complete_one(conn, p["plan_id"])
        if out:
            results.append(out)
    # 回填后：成功率统计更新 -> 重算重排（知识飞轮闭环）
    plan_engine.refresh_ranking(conn, cfg)
    return results


def cancel_one(conn, plan_id):
    execute(conn, "UPDATE research_plan SET status='cancelled', finished_at=? WHERE plan_id=?",
            (_now(), plan_id))
    _log(f"{plan_id} 状态 -> cancelled")
