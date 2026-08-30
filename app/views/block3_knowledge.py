# -*- coding: utf-8 -*-
"""
看板区块③ —— 研发知识看板
项目分布 / 失败根因 Top / 成功率统计 / 历史项目清单
"""
import pandas as pd
import streamlit as st

from app.views.common import table_df, jparse
from app import ui

# 柱状图统一柱宽（像素）：四张图传同一值 => 柱子粗细完全一致
BAR_WIDTH = 20


def _weekly_report_block(conn, cfg):
    """研发周报（蓝图 RD-2026-004 第 4 项）：一键按邮件模板推送当周周报。"""
    ui.html(ui.sec_header(
        "研发周报（邮件推送）",
        "按周汇总实验动态 / 问题案例 / 批次生产 / 计划进展，"
        "一键按邮件模板发送至邮箱（不在此展示周报正文）"))

    from report import mailer
    ecfg = cfg.get("email") or {}
    rcpts = ecfg.get("recipients") or []
    default_rcpt = rcpts[0] if rcpts else ""
    sender = ecfg.get("sender") or "未配置"

    c1, c2 = st.columns([2, 3])
    with c1:
        rcpt = st.text_input("收件邮箱（默认取配置，可修改）", value=default_rcpt,
                             key="weekly_mail_to")
    with c2:
        st.write("")
        send_btn = st.button("📧 按邮件模板发送本周周报", key="weekly_mail_send")

    if send_btn:
        if not rcpt.strip():
            st.error("请先填写收件邮箱")
        else:
            with st.spinner("正在汇总当周数据并发送邮件 ..."):
                ok, msg = mailer.send_weekly(cfg, conn, recipients=[rcpt.strip()])
            (st.success if ok else st.error)(msg)

    st.caption(f"报告期以数据最新实验日期所在周为准；SMTP 配置见 config.yaml → email"
               f"（当前发件账号：{sender}）")


def _bar_chart(series, color, height=250,
               label_font_size=9, label_limit=8):
    """柱状图：横轴标签横排小字+自动换行；固定柱宽保持各图统一。"""
    df = pd.DataFrame({
        "类别": [str(i) for i in series.index],
        "数值": list(series.values),
    })
    ui.bar_chart(df, "类别", ["数值"], colors=[color], height=height,
                 label_font_size=label_font_size, label_limit=label_limit,
                 bar_size=BAR_WIDTH)


def render(conn, cfg):
    ui.html(ui.sec_header("研发知识看板", "清洗后的企业研发资产：项目 · 配方 · 失败案例 · 成功率统计"))

    projects = table_df(conn, "fact_projects")
    formulas = table_df(conn, "fact_formulas")
    failures = table_df(conn, "fact_failures")

    # ---------- KPI 条 ----------
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        ui.html(ui.kpi_card("历史项目", len(projects), "fact_projects", kind="info"))
    with c2:
        ui.html(ui.kpi_card("实验配方记录", len(formulas), "fact_formulas", kind="primary"))
    with c3:
        ui.html(ui.kpi_card("失败案例", len(failures), "fact_failures", kind="danger"))
    with c4:
        if len(projects):
            ok = (projects["result"] == "success").sum()
            ui.html(ui.kpi_card("项目成功率", f"{round(ok / len(projects) * 100, 1)}%",
                                f"成功 {ok} / 总数 {len(projects)}", kind="success"))
        else:
            ui.html(ui.kpi_card("项目成功率", "—", kind="success"))

    col_l, col_r = st.columns(2)
    with col_l:
        ui.html(ui.sec_header("项目分布（按应用领域）"))
        if len(projects):
            _bar_chart(projects["domain"].value_counts(), ui.CHART_BLUE)
        else:
            st.info("暂无数据")
    with col_r:
        ui.html(ui.sec_header("项目状态分布"))
        if len(projects):
            _bar_chart(projects["result"].value_counts(), ui.CHART_GREEN)
        else:
            st.info("暂无数据")

    # ---------- 失败根因 Top & 各材料体系测试通过率 并排 ----------
    # 只统计根因分类维度（tags 第 1 位 = 人·机·料·法·环·测），
    # 第 2 位是"问题发现环节"（客诉/过程异常等），不属于根因，不混入统计
    CAUSE_LABELS = {
        "人": "人 · 人为操作", "机": "机 · 设备问题", "料": "料 · 原材料问题",
        "法": "法 · 工艺方法", "环": "环 · 环境/储运", "测": "测 · 检测化验",
    }
    tag_cnt = {}
    for _, r in failures.iterrows():
        tags = jparse(r["root_cause_tags"], [])
        if tags:
            key = CAUSE_LABELS.get(str(tags[0]).strip(), str(tags[0]).strip())
            tag_cnt[key] = tag_cnt.get(key, 0) + 1
    col_l, col_r = st.columns(2)
    with col_l:
        ui.html(ui.sec_header("失败根因 Top", "按「人·机·料·法·环·测」六类归因 → 避坑依据"))
        if tag_cnt:
            s = pd.Series(tag_cnt).sort_values(ascending=False)
            _bar_chart(s, ui.CHART_RED, height=230)
        else:
            st.info("暂无失败根因数据")
    with col_r:
        ui.html(ui.sec_header("各材料体系测试通过率", "用于研究计划预测成功率"))
        if len(formulas):
            grp = formulas.groupby("material_system")["result"] \
                .apply(lambda x: round((x == "PASS").mean() * 100, 1))
            _bar_chart(grp.sort_values(ascending=False), ui.CHART_AMBER,
                       height=230)
        else:
            st.info("暂无配方数据")

    with st.expander("查看历史项目清单（来源追踪）"):
        show = projects[["project_id", "project_name", "material_system", "domain",
                         "result", "status", "duration_days", "source_file"]] \
            if len(projects) else pd.DataFrame()
        st.dataframe(show)

    # ---------- 研发周报（蓝图第 4 项：实验知识沉淀 · 邮件推送） ----------
    _weekly_report_block(conn, cfg)
