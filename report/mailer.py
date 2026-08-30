# -*- coding: utf-8 -*-
"""研发周报邮件推送 —— 按邮件模板（精炼版）汇总当周数据并发送。

模板结构对应 研发周报_2026-W34_邮件模板_精炼版.html：
报告头 / KPI×4 / 本周关注 / 亮点 / 问题案例 / 质量·成本·客户·计划速览 / 下周计划 / 页脚

期数口径与 report/weekly.py 一致：以 fact_formulas.record_date 最新日期所在周为「当周」。
仅依赖 stdlib + pandas；SMTP 配置读取 config.yaml → email 段。
"""
import datetime
import json
import smtplib
from email.header import Header
from email.mime.text import MIMEText
from email.utils import formataddr

import pandas as pd

# 三大 AI 能力实测指标（tests/eval_*.py 评测结论，随模板固定展示）
AI_METRICS = {"r2": "0.899", "hit3": "75.5%", "attr": "98.8%"}


def _week_key(dt):
    """date/datetime -> (iso_year, week_no, 周一日期)。"""
    if isinstance(dt, datetime.datetime):
        dt = dt.date()
    iso = dt.isocalendar()
    monday = dt - datetime.timedelta(days=dt.weekday())
    return iso[0], iso[1], monday


def _pct(a, b):
    return round(a / b * 100, 1) if b else 0.0


def _esc(s):
    return (str(s) if s is not None else "").replace("&", "&amp;") \
        .replace("<", "&lt;").replace(">", "&gt;")


# ---------------------------------------------------------------- 数据汇总
def collect_week_stats(conn):
    """汇总邮件模板所需的当周数据（数据最新实验日期所在周）。"""
    def q(sql):
        return pd.read_sql_query(sql, conn)

    exp = q("SELECT formula_id, material_system, domain, product_id, result, record_date FROM fact_formulas")
    fail = q("SELECT failure_id, project_name, material_system, failure_phenomenon, root_cause, "
             "root_cause_tags, lesson, severity, loss_amount, phase, case_date, close_status FROM fact_failures")
    batch = q("SELECT batch_id, produce_date, product_id, judge_result, yield_pct FROM fact_batches")
    plan = q("SELECT plan_id, material_system, domain, target_properties, predict_rate, status, conflict_with FROM research_plan")
    tests = q("SELECT test_item, judge_result FROM fact_tests")
    req = q("SELECT req_id, customer, application, monthly_volume, target_price, status FROM dim_requirements")
    mat = q("SELECT month, material_name, category, price, mom_pct FROM fact_materials")
    costs = q("SELECT c.product_id, d.product_name, c.period, c.total_cost, c.sale_price, c.gross_margin "
              "FROM fact_product_costs c LEFT JOIN dim_products d ON d.product_id = c.product_id")
    proj = q("SELECT project_id, project_name, budget, status FROM fact_projects")

    if exp.empty or exp["record_date"].dropna().empty:
        return None

    latest = pd.to_datetime(exp["record_date"], errors="coerce").max()
    _, wno, monday = _week_key(latest.date())
    ws = pd.Timestamp(monday)
    we = ws + pd.Timedelta(days=6)
    ps = ws - pd.Timedelta(days=7)
    s = {
        "week_label": f"{ws.year}-W{int(wno):02d}",
        "week_start": str(ws.date()), "week_end": str(we.date()),
    }

    # ---- 实验 ----
    e = exp.copy()
    e["__d"] = pd.to_datetime(e["record_date"], errors="coerce")
    cur, prev = e[(e["__d"] >= ws) & (e["__d"] <= we)], e[(e["__d"] >= ps) & (e["__d"] < ws)]
    n_cur, n_prev = len(cur), len(prev)
    ok_cur, ok_prev = int((cur["result"] == "PASS").sum()), int((prev["result"] == "PASS").sum())
    rate_cur, rate_prev = _pct(ok_cur, n_cur), _pct(ok_prev, n_prev)
    s["exp"] = {"n": n_cur, "ok": ok_cur, "rate": rate_cur,
                "delta_pp": round(rate_cur - rate_prev, 1), "up": rate_cur >= rate_prev}
    good = cur[cur["result"] == "PASS"]
    s["exp_dirs"] = [f"{r.material_system}{r.domain}" for r in
                     good[["material_system", "domain"]].drop_duplicates().itertuples(index=False)][:3]

    # ---- 批次 ----
    b = batch.copy()
    b["__d"] = pd.to_datetime(b["produce_date"], errors="coerce")
    bcur = b[(b["__d"] >= ws) & (b["__d"] <= we)]
    bad = int((bcur["judge_result"] == "不合格").sum())
    s["batch"] = {"n": len(bcur), "bad": bad,
                  "yield": round(pd.to_numeric(bcur["yield_pct"], errors="coerce").mean(), 1)
                  if len(bcur) else 0.0}

    # ---- 问题案例 ----
    f = fail.copy()
    f["__d"] = pd.to_datetime(f["case_date"], errors="coerce")
    fcur = f[(f["__d"] >= ws) & (f["__d"] <= we)].sort_values("__d", ascending=False)
    s["fail_week"] = fcur.head(1).to_dict("records")
    s["fail_total"] = len(f)
    tags, first_tag_cnt = [], {}
    for t in f["root_cause_tags"].fillna("[]"):
        try:
            arr = json.loads(t)
        except (TypeError, ValueError):
            continue
        if arr:
            tags.extend(arr)
            k = str(arr[0]).strip()
            first_tag_cnt[k] = first_tag_cnt.get(k, 0) + 1
    top_tag, top_cnt = (max(first_tag_cnt.items(), key=lambda kv: kv[1])
                        if first_tag_cnt else ("—", 0))
    s["fail_top_tag"] = (top_tag, _pct(top_cnt, len(f)))
    s["fail_loss_wan"] = round(pd.to_numeric(f["loss_amount"], errors="coerce").sum() / 10000, 2)
    closed = f[f["close_status"] == "已关闭"].sort_values("__d", ascending=False)
    s["fail_closed_latest"] = closed.head(1).to_dict("records")

    # ---- 测试合格率 ----
    tj = tests[tests["judge_result"].isin(["合格", "不合格"])]
    item = tj.groupby("test_item")["judge_result"].agg(n="count", ok=lambda x: (x == "合格").sum())
    item = item[item["n"] >= 50]
    item["rate"] = (item["ok"] / item["n"] * 100).round(1)
    worst = item.sort_values("rate").head(2)
    s["test_overall"] = _pct(int((tj["judge_result"] == "合格").sum()), len(tj))
    s["test_worst"] = [(idx, r["rate"]) for idx, r in worst.iterrows()]

    # ---- 客户需求 ----
    big = req[(req["status"] == "评估中") & (pd.to_numeric(req["monthly_volume"], errors="coerce") >= 100)]
    big = big.sort_values("monthly_volume", ascending=False)
    s["req_big"] = big.head(2).to_dict("records")

    # ---- 研究计划 ----
    pend = plan[plan["status"] == "pending"].sort_values("predict_rate", ascending=False)
    s["plan"] = {
        "pending": len(pend),
        "avg_rate": round(pd.to_numeric(plan["predict_rate"], errors="coerce").mean() * 100, 1)
        if len(plan) else 0.0,
        "top3": pend.head(3).to_dict("records"),
        "success_n": int((plan["status"] == "success").sum()),
        "failed_n": int((plan["status"] == "failed").sum()),
        "conflicts": plan[plan["conflict_with"].fillna("") != ""].to_dict("records"),
    }

    # ---- 原料价格 ----
    m = mat.copy()
    mm = m["month"].max()
    mcur = m[m["month"] == mm].sort_values("mom_pct", ascending=False)
    risers = mcur[pd.to_numeric(mcur["mom_pct"], errors="coerce") > 0].head(3).to_dict("records")
    s["mat_month"] = mm
    s["mat_risers"] = risers

    # ---- 成本毛利（取最新核算期间，与周报素材口径一致） ----
    latest_cost = costs[costs["period"] == costs["period"].max()]
    s["cost_avg_margin"] = round(pd.to_numeric(latest_cost["gross_margin"], errors="coerce").mean(), 2)
    cmin = latest_cost.sort_values("gross_margin").head(1).to_dict("records")
    s["cost_min"] = cmin[0] if cmin else None

    # ---- 在研最大项目 ----
    za = proj[proj["status"] == "在研"].sort_values("budget", ascending=False)
    s["proj_top"] = za.head(1).to_dict("records")
    return s


# ---------------------------------------------------------------- HTML 构建
def build_email_html(s):
    """按「精炼版」模板结构生成周报邮件 HTML（数据动态填充）。"""
    exp, bat = s["exp"], s["batch"]
    week_range = f"{s['week_start']} ~ {s['week_end'][5:]}"

    # ---- KPI 副标题 ----
    arrow = "↑" if exp["up"] else "↓"
    delta_txt = f"达标率 {arrow}{abs(exp['delta_pp'])}pp"
    delta_color = "#1E7A46" if exp["up"] else "#C0392B"
    if bat["bad"]:
        batch_sub, batch_color = f"不合格 {bat['bad']} 批", "#C0392B"
    else:
        batch_sub, batch_color = "全部合格 ✅", "#5B6B79"
    if s["fail_week"]:
        fc0 = s["fail_week"][0]
        fail_sub = f"{fc0['phase']}，{fc0['close_status'] or '处理中'}"
    else:
        fail_sub = "无新增 ✅"

    # ---- 本周关注 4 项 ----
    if s["mat_risers"]:
        r = s["mat_risers"]
        r_txt = "、".join(f"{_esc(x['material_name'])} <b style='color:#C0392B;'>+{x['mom_pct']:g}%</b>"
                          for x in r)
        focus1 = f"① <b>成本压力</b>：{r_txt} 领涨，下游配方成本承压"
    else:
        focus1 = f"① <b>成本压力</b>：{s['mat_month']} 原材料价格总体平稳"
    w = s["test_worst"]
    focus2 = (f"② <b>质量短板</b>：{_esc(w[0][0])}合格率 <b style='color:#C0392B;'>{w[0][1]}%</b>、"
              f"{_esc(w[1][0])} <b style='color:#C0392B;'>{w[1][1]}%</b>，为主要改进方向") if w else \
             "② <b>质量短板</b>：暂无低合格率测试项"
    if s["fail_closed_latest"]:
        cc = s["fail_closed_latest"][0]
        measure = (cc["lesson"] or "").split("；")[0][:40]
        focus3 = (f"③ <b>客诉跟踪</b>：{cc['failure_id']} 已关闭，需验证「{_esc(measure)}」措施有效性")
    else:
        focus3 = "③ <b>客诉跟踪</b>：近期无已关闭客诉案例"
    conf = s["plan"]["conflicts"]
    if conf:
        reason = conf[0]["conflict_with"][:38]
        focus4 = f"④ <b>计划冲突</b>：{conf[0]['plan_id']} {_esc(reason)}…，已置底待改配方"
    else:
        focus4 = "④ <b>计划冲突</b>：当前候选无配方规则冲突"

    # ---- 亮点 ----
    dirs = "、".join(s["exp_dirs"]) if s["exp_dirs"] else "—"
    hl1 = (f"<b style='color:#1B3A5B;'>达标率{'回升' if exp['up'] else '回落'}至 {exp['rate']}%</b>"
           f"（{arrow}{abs(exp['delta_pp'])}pp），本周达标方向：{_esc(dirs)}")
    hl2 = ("<b style='color:#1B3A5B;'>AI 辅助配方设计平台（RD-2026-004）持续跑通闭环</b>："
           "配方推荐 → 性能预测 → 研究计划回填，三项 AI 能力实测达标"
           f"（预测 R²={AI_METRICS['r2']} · 检索命中 {AI_METRICS['hit3']} · 根因归因 {AI_METRICS['attr']}）")

    # ---- 问题案例卡 ----
    if s["fail_week"]:
        fc = s["fail_week"][0]
        try:
            tag_list = json.loads(fc["root_cause_tags"] or "[]")
        except (TypeError, ValueError):
            tag_list = []
        case_html = (
            "<table width=\"100%\" cellpadding=\"0\" cellspacing=\"0\" "
            "style=\"background:#FFF9F8;border:1px solid #F2CDD1;border-left:5px solid #C0392B;border-radius:8px;\">"
            "<tr><td style=\"padding:10px 14px;font-size:12px;color:#5B3B45;line-height:1.9;\">"
            f"<b style=\"color:#B3475A;\">{fc['failure_id']} · {_esc(fc['project_name'])}"
            f"（{_esc(fc['failure_phenomenon'])}）</b><br>"
            f"根因：{_esc(fc['root_cause'])}（{'、'.join(_esc(t) for t in tag_list)}，系统自动归因）<br>"
            f"→ 措施：{_esc((fc['lesson'] or '').split('；')[0][:60])}"
            f" → <b>损失 {fc['loss_amount'] or 0:,.0f} 元 · {fc['close_status'] or '处理中'}</b>"
            "</td></tr></table>")
    else:
        case_html = ("<table width=\"100%\" cellpadding=\"0\" cellspacing=\"0\" "
                     "style=\"background:#F4FAF6;border:1px solid #CDE7D8;border-radius:8px;\">"
                     "<tr><td style=\"padding:12px 14px;font-size:12px;color:#1E7A46;\">"
                     "本周无新增问题案例 ✅</td></tr></table>")
    tag, share = s["fail_top_tag"]
    fail_total_line = (f"累计 {s['fail_total']} 条案例，根因以「{_esc(tag)}」（{share}%）为主；"
                       f"累计损失 {s['fail_loss_wan']:,.2f} 万元。")

    # ---- 四行速览 ----
    big = s["req_big"]
    if big:
        vol = int(big[0]["monthly_volume"])
        apps = "、".join(f"{x['application']} {x['req_id']}" for x in big)
        cust_line = f"{len(big)} 条 {vol} 吨/月重点需求评估中（{apps}）"
    else:
        cust_line = "本周无大额待评估需求"
    p = s["plan"]
    plan_line = (f"待执行 {p['pending']} 条；飞轮闭环验证：{p['success_n']} 条预测成功实测达标，"
                 f"{p['failed_n']} 条失败自动归因入库")
    wline = "、".join(f"{_esc(k)} <b style='color:#C0392B;'>{v}%</b>" for k, v in w) if w else "—"
    riser0 = s["mat_risers"][0] if s["mat_risers"] else None
    cost_line = (f"{_esc(riser0['material_name'])} 涨价 <b style='color:#C0392B;'>+{riser0['mom_pct']:g}%</b> 领涨；"
                 f"平均毛利率 {s['cost_avg_margin']}%") if riser0 else \
                f"原料价格平稳；平均毛利率 {s['cost_avg_margin']}%"
    if s["cost_min"]:
        cm = s["cost_min"]
        cost_line += f"，最低 {_esc(cm['product_name'] or cm['product_id'])}（<b style='color:#C0392B;'>{cm['gross_margin']}%</b>）"

    # ---- 下周计划 ----
    top3 = p["top3"]
    todo1 = ("、".join(f"{x['plan_id']} {_esc(x['material_system'])}{_esc(x['domain'])}"
                       f"（{round(x['predict_rate'] * 100, 1)}%）" for x in top3)
             if top3 else "本周候选已清空，待新候选生成")
    todo2 = (f"跟进 {len(big)} 条 {int(big[0]['monthly_volume'])} 吨/月重点需求（"
             + "、".join(x["application"] for x in big) + "）" if big else "维护客户需求池，跟进送样反馈")
    todo3 = (f"{riser0['material_name']} 涨价应对：评估替代方案（当前 +{riser0['mom_pct']:g}%）"
             if riser0 else "持续跟踪原材料价格走势")
    todo4 = (f"{w[0][0]} 专项提升（当前合格率 {w[0][1]}%）" if w else "质量专项：维持现有合格率水平")
    if s["proj_top"]:
        pj = s["proj_top"][0]
        todo5 = f"在研最大项目 {pj['project_id']}（{_esc(pj['project_name'])}，{pj['budget']:g} 万）周推进"
    else:
        todo5 = "在研项目周推进"

    # ---- 页面拼装（结构对齐邮件模板精炼版） ----
    H = []
    H.append("<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"UTF-8\">"
             "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\"></head>"
             "<body style=\"margin:0;padding:0;background:#EEF1F5;"
             "font-family:'Microsoft YaHei','PingFang SC','Segoe UI',Arial,sans-serif;\">"
             "<center><table width=\"100%\" cellpadding=\"0\" cellspacing=\"0\" "
             "style=\"background:#EEF1F5;padding:20px 0;\"><tr><td align=\"center\">"
             "<table width=\"680\" cellpadding=\"0\" cellspacing=\"0\" "
             "style=\"max-width:680px;width:100%;\">")

    # 报告头
    H.append("<tr><td style=\"background:linear-gradient(135deg,#16324F 0%,#1B3A5B 55%,#24466B 100%);"
             "border-radius:12px 12px 0 0;padding:20px 28px;\"><table width=\"100%\" cellpadding=\"0\" "
             "cellspacing=\"0\"><tr><td><div style=\"font-size:11px;color:#9FBFDA;letter-spacing:2px;\">"
             "R&amp;D WEEKLY REPORT</div>"
             f"<div style=\"font-size:22px;font-weight:bold;color:#fff;margin-top:3px;\">"
             f"研发周报 {s['week_label']}</div></td>"
             "<td align=\"right\" style=\"color:#C9DAE8;font-size:11px;line-height:1.8;\">"
             f"报告期：{week_range}<br>自动生成 · 研发知识中枢</td></tr></table></td></tr>")

    # KPI×4
    def kpi(color, label, value, sub, sub_color):
        return ("<td width=\"25%\" style=\"padding:0 5px 10px;\"><table width=\"100%\" cellpadding=\"0\" "
                "cellspacing=\"0\" style=\"border:1px solid #D9E0E8;border-radius:8px;"
                f"border-left:4px solid {color};\"><tr><td style=\"padding:8px 12px;\">"
                f"<div style=\"font-size:10.5px;color:#5B6B79;\">{label}</div>"
                f"<div style=\"font-size:18px;font-weight:800;color:{color};margin-top:2px;\">{value}</div>"
                f"<div style=\"font-size:10px;color:{sub_color};\">{sub}</div>"
                "</td></tr></table></td>")

    H.append("<tr><td style=\"background:#fff;padding:16px 20px 12px;\"><table width=\"100%\" "
             "cellpadding=\"0\" cellspacing=\"0\"><tr>")
    H.append(kpi("#1B3A5B", "实验 / 达标率", f"{exp['n']} 条 / {exp['rate']}%", delta_txt, delta_color))
    H.append(kpi("#1E7A46", "投产 / 收率", f"{bat['n']} 批 / {bat['yield']}%", batch_sub, batch_color))
    H.append(kpi("#C0392B", "新增问题案例", f"{len(s['fail_week'])} 条", fail_sub, "#C0392B" if s["fail_week"] else "#1E7A46"))
    H.append(kpi("#B07C1F", "待执行研究计划", f"{p['pending']} 条", f"平均成功率 {p['avg_rate']}%", "#5B6B79"))
    H.append("</tr></table></td></tr>")

    # 本周关注
    H.append("<tr><td style=\"background:#fff;padding:0 20px 16px;\"><table width=\"100%\" cellpadding=\"0\" "
             "cellspacing=\"0\" style=\"background:#FFF9E8;border:1.5px solid #E5C363;"
             "border-left:5px solid #B07C1F;border-radius:8px;\"><tr><td style=\"padding:12px 16px;\">"
             "<div style=\"font-size:12.5px;font-weight:700;color:#8A6D1C;margin-bottom:6px;\">"
             "⚠ 本周需要关注（4 项）</div>"
             f"<div style=\"font-size:12px;color:#7A5B12;line-height:2;\">{focus1}<br>{focus2}<br>"
             f"{focus3}<br>{focus4}</div></td></tr></table></td></tr>")

    # 亮点
    H.append("<tr><td style=\"background:#fff;padding:0 20px 16px;\"><table width=\"100%\" cellpadding=\"0\" "
             "cellspacing=\"0\"><tr><td style=\"border-left:4px solid #1E7A46;padding:2px 10px;"
             "font-size:14px;font-weight:700;color:#1E7A46;\">✅ 本周亮点</td></tr>"
             "<tr><td style=\"padding:8px 14px;font-size:12px;color:#3A4756;line-height:2;\">"
             f"{hl1}<br>{hl2}</td></tr></table></td></tr>")

    # 问题案例
    H.append("<tr><td style=\"background:#fff;padding:0 20px 16px;\"><table width=\"100%\" cellpadding=\"0\" "
             "cellspacing=\"0\"><tr><td style=\"border-left:4px solid #C0392B;padding:2px 10px;"
             "font-size:14px;font-weight:700;color:#C0392B;\">"
             f"问题案例 · 本周新增 {len(s['fail_week'])} 条</td></tr>"
             f"<tr><td style=\"padding:8px 0 4px;\">{case_html}</td></tr>"
             "<tr><td style=\"padding:4px 2px 2px;font-size:11.5px;color:#5B6B79;\">"
             f"{fail_total_line}</td></tr></table></td></tr>")

    # 四行速览
    def row(icon, title, text):
        return ("<tr><td width=\"14%\" style=\"padding:8px 10px;border:1px solid #E3EAF2;"
                f"background:#F0F4F8;font-weight:700;color:#1B3A5B;\">{icon} {title}</td>"
                "<td style=\"padding:8px 10px;border:1px solid #E3EAF2;color:#3A4756;"
                f"line-height:1.7;\">{text}</td></tr>")

    H.append("<tr><td style=\"background:#fff;padding:0 20px 16px;\"><table width=\"100%\" cellpadding=\"0\" "
             "cellspacing=\"0\" style=\"border-collapse:collapse;font-size:12px;\">")
    H.append(row("📊", "质量", f"总体测试合格率 {s['test_overall']}%；短板：{wline}"))
    H.append(row("💰", "成本", cost_line))
    H.append(row("👥", "客户", cust_line))
    H.append(row("🎯", "计划", plan_line))
    H.append("</table></td></tr>")

    # 下周计划
    H.append("<tr><td style=\"background:#fff;padding:0 20px 18px;\"><table width=\"100%\" cellpadding=\"0\" "
             "cellspacing=\"0\"><tr><td style=\"border-left:4px solid #2E6DA4;padding:2px 10px;"
             "font-size:14px;font-weight:700;color:#2E6DA4;\">📅 下周计划</td></tr>"
             "<tr><td style=\"padding:8px 2px 2px;font-size:12px;color:#3A4756;line-height:2.1;\">"
             f"☐ 执行待办计划 TOP3（{todo1}）<br>"
             f"☐ {todo2}<br>☐ {todo3}<br>☐ {todo4}<br>☐ {todo5}"
             "</td></tr></table></td></tr>")

    # 页脚
    H.append("<tr><td style=\"background:#1B3A5B;border-radius:0 0 12px 12px;padding:14px 28px;"
             "text-align:center;\"><div style=\"font-size:10.5px;color:#9FBFDA;line-height:1.8;\">"
             "研发知识中枢 R&amp;D Knowledge Hub 自动生成 · 每周自动发送<br>"
             "基于《汇得 AI 辅助研发模拟数据集 v1.0》· 全部数据为虚构演示数据</div>"
             "</td></tr></table></td></tr></table></center></body></html>")
    return "\n".join(H)


# ---------------------------------------------------------------- 邮件发送
def send_weekly(cfg, conn, recipients=None):
    """汇总当周数据 → 生成模板 HTML → SMTP 发送。返回 (ok, message)。"""
    stats = collect_week_stats(conn)
    if stats is None:
        return False, "暂无实验数据，无法生成周报"
    html = build_email_html(stats)

    ecfg = dict(cfg.get("email") or {})
    # 密钥读取：Streamlit Secrets 优先，回退 config.yaml（云端部署密钥不入仓库）
    try:
        import streamlit as st
        sec = st.secrets.get("email", {})
        for k in ("sender", "auth_code", "smtp_host", "smtp_port"):
            if sec.get(k):
                ecfg[k] = sec[k]
        if sec.get("recipients"):
            ecfg["recipients"] = sec["recipients"]
    except Exception:
        pass
    sender = (ecfg.get("sender") or "").strip()
    auth = (ecfg.get("auth_code") or "").strip()
    host = ecfg.get("smtp_host") or "smtp.qq.com"
    port = int(ecfg.get("smtp_port") or 465)
    rcpts = recipients or ecfg.get("recipients") or []
    if isinstance(rcpts, str):
        rcpts = [rcpts]
    rcpts = [r.strip() for r in rcpts if r and r.strip()]
    if not rcpts:
        return False, "未配置收件邮箱（config.yaml → email.recipients）"
    if not sender or not auth:
        return False, ("发件邮箱或 SMTP 授权码未配置：请在 config.yaml → email 段填入 sender 与 auth_code"
                       "（QQ 邮箱：设置 → 账户 → 开启 SMTP 服务 → 生成授权码）")

    msg = MIMEText(html, "html", "utf-8")
    msg["Subject"] = Header(f"研发周报 {stats['week_label']}", "utf-8")
    msg["From"] = formataddr(("研发知识中枢", sender))
    msg["To"] = ", ".join(rcpts)
    try:
        smtp = smtplib.SMTP_SSL(host, port, timeout=20)
        smtp.login(sender, auth)
        smtp.sendmail(sender, rcpts, msg.as_string())
        smtp.quit()
        return True, f"周报 {stats['week_label']} 已发送至 {'、'.join(rcpts)}"
    except Exception as e:
        return False, f"发送失败：{e}"
