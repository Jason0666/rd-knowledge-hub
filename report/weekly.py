# -*- coding: utf-8 -*-
"""研发周报模块 —— 蓝图(RD-2026-004)建设内容第 4 项。

"实验知识沉淀：自动归档实验记录，生成周报"

实现：
1. 以 fact_formulas.record_date 最新日期所在周为"最新一期"，向前各生成 N 期；
2. 每期汇总：实验动态（数量/达标率/体系分布）、亮点实验、失败案例与根因、
   批次生产（含不合格批）、知识沉淀说明；
3. Markdown 落盘 storage/reports/weekly_YYYY-Wnn.md，供看板渲染与下载。

仅依赖 stdlib + pandas。
"""
import datetime
import os
from collections import Counter

import pandas as pd

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPORT_DIR = os.path.join(BASE_DIR, "storage", "reports")


def _week_key(dt):
    """date/datetime -> (iso_year, week_no, 周一日期)。"""
    if isinstance(dt, datetime.datetime):
        dt = dt.date()
    iso = dt.isocalendar()
    monday = dt - datetime.timedelta(days=dt.weekday())
    return iso[0], iso[1], monday


def _fetch(conn):
    """一次取出三期报表需要的最小数据集。"""
    def q(sql):
        try:
            return pd.read_sql_query(sql, conn)
        except Exception:
            return pd.DataFrame()

    exp = q("SELECT formula_id, material_system, domain, properties, result, "
            "record_date, product_id FROM fact_formulas")
    fail = q("SELECT failure_id, project_name, root_cause, root_cause_tags, "
             "lesson, severity, case_date FROM fact_failures")
    batch = q("SELECT batch_id, produce_date, judge_result, yield_pct "
              "FROM fact_batches")
    return exp, fail, batch


def _pct(a, b):
    return round(a / b * 100, 1) if b else 0.0


def build_week_md(conn, week_monday):
    """生成某一周（周一日期起 7 天）的周报 Markdown 文本。"""
    week_start = pd.Timestamp(week_monday)
    week_end = week_start + pd.Timedelta(days=6)
    prev_start = week_start - pd.Timedelta(days=7)
    exp, fail, batch = _fetch(conn)

    L = []
    _, wno, _ = _week_key(week_start.date())
    L.append(f"# 研发周报 {week_start.year}-W{int(wno):02d}")
    L.append("")
    L.append(f"- 报告期：{week_start.date()} ~ {week_end.date()}（数据来源：SQLite 知识库，自动归档生成）")
    L.append(f"- 生成时间：{datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}")
    L.append("")

    # ---------- ① 实验动态 ----------
    e = exp.copy()
    e["__d"] = pd.to_datetime(e["record_date"], errors="coerce")
    cur = e[(e["__d"] >= week_start) & (e["__d"] <= week_end)]
    prev = e[(e["__d"] >= prev_start) & (e["__d"] < week_start)]
    n_cur, n_prev = len(cur), len(prev)
    ok_cur = int((cur["result"] == "PASS").sum())
    ok_prev = int((prev["result"] == "PASS").sum())
    L.append("## ① 实验动态")
    L.append("")
    trend = ""
    if n_prev:
        d = n_cur - n_prev
        trend = f"（上期 {n_prev} 条，{'↑' if d >= 0 else '↓'}{abs(d)}）"
    L.append(f"- 本周实验 **{n_cur} 条**{trend}，达标 {ok_cur} 条"
             f"（达标率 **{_pct(ok_cur, n_cur)}%**，上期 {_pct(ok_prev, n_prev)}%）")
    if n_cur:
        dist = Counter(cur["material_system"].fillna("未知"))
        L.append("- 按体系分布：" + " · ".join(f"{k} {v}" for k, v in dist.most_common()))
    L.append("")

    # ---------- ② 亮点实验 ----------
    L.append("## ② 亮点实验（本周达标 TOP3，按 100%模量）")
    L.append("")
    if n_cur:
        cur = cur.copy()
        cur["__mod"] = cur["properties"].map(
            lambda s: _extract_prop(s, "100%模量"))
        good = cur[(cur["result"] == "PASS") & cur["__mod"].notna()]
        good = good.sort_values("__mod", ascending=False).head(3)
        if len(good):
            for _, r in good.iterrows():
                L.append(f"- {r['formula_id']}（{r['material_system']}/{r['domain']}，"
                         f"{r['product_id']}）：100%模量 {r['__mod']:g} MPa，达标")
        else:
            L.append("- 本周无带模量数据的达标实验")
    else:
        L.append("- 本周无实验记录")
    L.append("")

    # ---------- ③ 失败案例与根因 ----------
    f = fail.copy()
    f["__d"] = pd.to_datetime(f["case_date"], errors="coerce")
    fcur = f[(f["__d"] >= week_start) & (f["__d"] <= week_end)]
    L.append("## ③ 问题案例（本周新增）")
    L.append("")
    if len(fcur):
        causes = Counter()
        for tags in fcur["root_cause_tags"].fillna("[]"):
            try:
                import json as _json
                for t in _json.loads(tags):
                    causes[t] += 1
            except (TypeError, ValueError):
                pass
        if causes:
            L.append("- 根因分布：" + " · ".join(f"{k} {v}" for k, v in causes.most_common()))
        for _, r in fcur.head(5).iterrows():
            lesson = (r["lesson"] or "").strip()
            L.append(f"- {r['failure_id']} {r['project_name']}："
                     f"根因[{r['root_cause']}]，{lesson[:50]}")
    else:
        L.append("- 本周无新增问题案例 ✅")
    L.append("")

    # ---------- ④ 批次生产 ----------
    b = batch.copy()
    b["__d"] = pd.to_datetime(b["produce_date"], errors="coerce")
    bcur = b[(b["__d"] >= week_start) & (b["__d"] <= week_end)]
    L.append("## ④ 批次生产")
    L.append("")
    if len(bcur):
        bad = int((bcur["judge_result"] == "不合格").sum())
        avg_yield = pd.to_numeric(bcur["yield_pct"], errors="coerce").mean()
        L.append(f"- 投产 **{len(bcur)} 批**，不合格 {bad} 批"
                 f"（不合格率 {_pct(bad, len(bcur))}%），平均收率 {avg_yield:.1f}%")
    else:
        L.append("- 本周无批次生产记录")
    L.append("")

    # ---------- ⑤ 知识沉淀 ----------
    L.append("## ⑤ 知识沉淀")
    L.append("")
    L.append("- 本周实验已自动归档入 SQLite 知识库（fact_formulas，含配方/工艺/性能全字段）；")
    L.append("- 问题案例含 8D 根因标签，已可供 RAG 检索与根因归因模型复用；")
    L.append("- 研究计划回填的失败实验同步进入 fact_failures，形成「方案→实验→结果→教训」飞轮。")
    return "\n".join(L)


def _extract_prop(props_json, key):
    """从 properties JSON 取数值（兼容 {value:..} 与裸值）。"""
    import json as _json
    try:
        p = _json.loads(props_json or "{}")
    except (TypeError, ValueError):
        return None
    v = p.get(key)
    if isinstance(v, dict):
        v = v.get("value")
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def generate_recent(conn, weeks=4):
    """生成最近 N 期周报（以数据最新日期所在周为终点），返回文件路径列表。"""
    exp, _, _ = _fetch(conn)
    if exp.empty or exp["record_date"].dropna().empty:
        return []
    latest = pd.to_datetime(exp["record_date"], errors="coerce").max()
    if pd.isna(latest):
        return []
    _, _, monday = _week_key(latest.date())
    os.makedirs(REPORT_DIR, exist_ok=True)
    paths = []
    for i in range(weeks - 1, -1, -1):
        wk = monday - datetime.timedelta(days=7 * i)
        _, wno, _ = _week_key(wk)
        fname = f"weekly_{wk.year}-W{int(wno):02d}.md"
        path = os.path.join(REPORT_DIR, fname)
        md = build_week_md(conn, wk)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(md)
        paths.append(path)
    return paths


def list_reports():
    """列出已归档周报（新→旧）。"""
    if not os.path.isdir(REPORT_DIR):
        return []
    files = [f for f in os.listdir(REPORT_DIR) if f.startswith("weekly_") and f.endswith(".md")]
    return sorted(files, reverse=True)


def read_report(fname):
    path = os.path.join(REPORT_DIR, os.path.basename(fname))
    if not os.path.isfile(path):
        return ""
    with open(path, encoding="utf-8") as fh:
        return fh.read()
