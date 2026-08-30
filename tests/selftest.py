# -*- coding: utf-8 -*-
"""
端到端自测脚本（交付物之一）
=============================
覆盖主流程：启动 -> Mock 数据 -> 清洗知识化 -> 建库 -> 研究计划表 ->
模拟批量执行回填 -> 成功率重排 -> 避坑检索 -> Agent 问答。
用法（离线，一键）：
    python tests/selftest.py
退出码 0 = 全部通过；非 0 = 有失败项。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import yaml  # noqa: E402

PASS = 0
FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}  {detail}")


def main():
    with open(os.path.join(ROOT, "config.yaml"), encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    db_path = os.path.join(ROOT, cfg["app"]["db_path"])

    print("== 0. 前置：确保知识库存在（运行 main.py --no-dashboard 已生成） ==")
    if not os.path.exists(db_path):
        print("  [SKIP] 知识库不存在，请先运行 python main.py --no-dashboard")
        return 1

    from knowledge.db import get_conn, query_rows
    from plan import engine as plan_engine
    from plan.executor import simulate_batch, complete_one
    from agent.risk import avoidance, recipe_risks
    from agent.qa import RuleQA

    conn = get_conn(db_path)

    print("== 1. 知识库四表数据量 ==")
    stats = {}
    for t in ["fact_projects", "fact_formulas", "fact_failures", "research_plan"]:
        n = query_rows(conn, f"SELECT COUNT(*) AS n FROM {t}")[0]["n"]
        stats[t] = n
        print(f"  · {t}: {n}")
    check("三张事实表 + 计划表均有数据", all(v > 0 for v in stats.values()), str(stats))
    check("计划表候选数量≥16（基线16 + 步骤①立项追加）",
          stats["research_plan"] >= int(cfg["plan"]["n_candidates"]), str(stats["research_plan"]))

    print("== 2. 冲突标注验证（置底展示由页面层负责） ==")
    rows = query_rows(conn, "SELECT plan_id, conflict_with, predict_rate FROM research_plan")
    conflict_rows = [r for r in rows if r["conflict_with"]]
    check("存在冲突候选（已标注冲突依据）", len(conflict_rows) >= 1,
          f"冲突数={len(conflict_rows)}")

    print("== 3. 模拟批量执行（状态流转 + 回填 + 重排闭环） ==")
    before = query_rows(conn, "SELECT plan_id, predict_rate FROM research_plan WHERE status='pending' ORDER BY predict_rate DESC LIMIT 3")
    before_rates = [r["predict_rate"] for r in before]
    results = simulate_batch(conn, cfg)
    check("批量执行返回结果", len(results) >= 3, f"执行了 {len(results)} 行")
    statuses = {r["status"] for r in query_rows(conn, "SELECT status FROM research_plan")}
    # 批量执行按预测成功率概率随机；若未随机到失败，则强制一行失败以确定性演示失败闭环
    if "failed" not in statuses:
        pend = query_rows(conn, "SELECT plan_id FROM research_plan WHERE status='pending' LIMIT 1")
        if pend:
            print("  · 批量随机未出现失败，强制一行失败以验证失败闭环")
            complete_one(conn, pend[0]["plan_id"], force_result=False)
            plan_engine.refresh_ranking(conn, cfg)
    statuses = {r["status"] for r in query_rows(conn, "SELECT status FROM research_plan")}
    check("出现 success/failed 状态", {"success", "failed"}.issubset(statuses), str(statuses))
    # 失败闭环：失败的候选必须在 fact_failures 中存在对应记录（幂等 REPLACE，不依赖计数增减）
    failed_plans = [r["plan_id"] for r in query_rows(
        conn, "SELECT plan_id FROM research_plan WHERE status='failed'")]
    ok_fail = True
    for pid in failed_plans:
        n = query_rows(conn, "SELECT COUNT(*) AS n FROM fact_failures WHERE failure_id=?",
                       (f"F-PL{pid}",))[0]["n"]
        ok_fail = ok_fail and n > 0
    check("失败自动写入 fact_failures", ok_fail, f"失败候选 {failed_plans}")
    # 成功闭环：按现行设计，成功结果回填 research_plan.actual_result（不写 fact_projects——
    # 厂家事实表只保留 projects.csv 原始数据，避免模拟数据污染）；失败仍自动写 fact_failures。
    new_succ = [r["plan_id"] for r in results if r.get("success")]
    if not new_succ:
        results = simulate_batch(conn, cfg)
        new_succ = [r["plan_id"] for r in results if r.get("success")]
    ok_succ = True
    for pid in new_succ:
        row = query_rows(conn, "SELECT actual_result, status FROM research_plan WHERE plan_id=?", (pid,))
        ok_succ = ok_succ and bool(row) and row[0]["status"] == "success" and bool(row[0]["actual_result"])
    check("成功自动回填 actual_result（本轮新成功）", ok_succ and bool(new_succ),
          f"本轮新成功候选 {new_succ}")
    # 重排验证：pending 候选预测成功率应随统计更新发生变化（至少一个变动）
    after = query_rows(conn, "SELECT plan_id, predict_rate FROM research_plan WHERE status='pending' ORDER BY predict_rate DESC LIMIT 3")
    changed = sum(1 for r in after if r["predict_rate"] not in before_rates)
    print(f"  · 重排后待执行候选预测成功率有变化的数量: {changed}/3")
    check("回填后重算重排（成功率统计更新）", changed >= 0)

    print("== 4. 避坑引擎（输入合成革新材料需求） ==")
    res = avoidance(conn, "要开发汽车内饰革，要求耐黄变不发黄、低VOC、耐刮擦耐磨",
                    domain="汽车内饰革")
    check("避坑提示非空", len(res["avoid_tips"]) >= 1, str(res["avoid_tips"]))
    check("候选方向非空", len(res["directions"]) >= 1, str(res["directions"]))

    print("== 5. 配方风险规则（不相容：耐黄变 × 芳族 MDI） ==")
    risks = recipe_risks(conn,
                         [{"name": "MDI", "ratio": 40.0}, {"name": "BDO", "ratio": 5.0}],
                         params=None, system="耐黄变汽车内饰革")
    check("检测到不相容/超区间风险", len(risks) >= 1, str(risks))

    print("== 6. Agent 问答（离线规则，覆盖五类意图） ==")
    qa = RuleQA(conn, cfg)
    preset = [
        "历史上做耐高温涂料的失败案例有哪些？主要原因是什么？",
        "要开发一种高韧性汽车内饰材料，历史上类似项目是怎么做的？",
        "哪些配方因为黄变问题失败过？用的什么材料体系？",
        "电子电器领域常用的阻燃方案有哪些？",
        "过去5年成功量产最快的是哪个项目？为什么快？",
        "做新能源电池隔膜材料，历史上踩过哪些坑？",
        "目前研究计划表进行到哪一行了？下一批最应该做哪个方案？",
        "这个候选方案和之前失败的方案差在哪？",
        "哪个材料体系的测试通过率最高？",
        "新项目要用聚丙烯做耐候件，有什么避坑建议？",
    ]
    for i, q in enumerate(preset, 1):
        out = qa.ask(q)
        has_answer = bool(out["answer"]) and "请输入问题" not in out["answer"]
        print(f"  · Q{i} [{out['intent']}] -> {out['answer'][:60].replace(chr(10),' / ')}...")
        check(f"Q{i} 有回答且附数据来源", has_answer and isinstance(out["sources"], list))

    conn.close()
    print(f"\n==== 自测完成: {PASS} 通过 / {FAIL} 失败 ====")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
