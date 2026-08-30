# -*- coding: utf-8 -*-
"""
看板区块① —— 数据接入总览（企业B·聚氨酯合成革树脂模拟数据集）
================================================================
12 类表 + 研发文档的接入清单、异构差异展示、原始数据预览。
数据为脱敏模拟数据集（竞赛演示用途），清洗层直接从数据集目录读取。
"""
import os

import pandas as pd
import streamlit as st

from app.views.common import load_manifest
from app import ui

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _head(path, n=4, cols=10):
    """读取原始数据前几行、前几列（处理编码差异；限制列数避免宽表横向溢出）"""
    if not os.path.exists(path):
        return pd.DataFrame()
    try:
        df = pd.read_csv(path, encoding="utf-8-sig")
    except Exception:
        try:
            df = pd.read_csv(path, encoding="gbk")
        except Exception:
            df = pd.read_csv(path, encoding="utf-8")
    return df.head(n).iloc[:, :cols]


def render(conn, cfg):
    manifest = load_manifest()
    sources = manifest.get("sources", {})
    src = cfg["data_sources"]

    ui.html(ui.sec_header("数据接入总览",
                          "企业B 脱敏模拟数据集 v1.0（聚氨酯合成革树脂）：12 类表 + 研发文档，唯一真源直接接入，不复制文件"))

    # ---------- 核心数据 KPI 卡 ----------
    k = st.columns(4)
    kpi_kinds = [("products", "产品主数据", "40 个牌号 HD-xxx", "info"),
                 ("experiments", "实验记录", "29 列宽表 · 长周期", "accent"),
                 ("test_results", "性能测试明细", "长表 · 一行一项测试", "danger"),
                 ("cases", "问题案例", "根因按 人机料法环测 打标", "primary")]
    for i, (mkey, name, note, kind) in enumerate(kpi_kinds):
        with k[i]:
            s = sources.get(mkey, {})
            cnt = s.get("count", s.get("rows", "-"))
            ui.html(ui.kpi_card(name, str(cnt), note, kind=kind))

    # ---------- 接入清单 ----------
    ui.html(ui.sec_header("数据集接入清单", "来源追踪：每张知识库表都记录出自数据集内哪个相对路径"))
    rows = []
    for key, s in sources.items():
        rows.append({
            "数据源": s.get("kind", key),
            "格式": " / ".join(s.get("formats", [])),
            "编码": s.get("encoding", ""),
            "记录数": s.get("count", s.get("rows", "-")),
            "异构特征": s.get("异构特征", ""),
        })
    st.dataframe(pd.DataFrame(rows), height=280)

    # ---------- 异构差异 ----------
    ui.html(ui.sec_header("异构差异一览", "真实企业数据工程难点（模拟复现）"))
    c1, c2, c3 = st.columns(3)
    with c1:
        ui.html(ui.card("主键体系不一致", ui.table_html(pd.DataFrame([
            {"源": "① 产品主数据", "主键": "HD-W101（产品编号）"},
            {"源": "② 研发项目", "主键": "PRJ-2025-xxx"},
            {"源": "④ 实验记录", "主键": "EXP-2025-xxx"},
            {"源": "⑧ 问题案例", "主键": "CA-2025-xxx"},
        ]))))
    with c2:
        ui.html(ui.card("结构差异：宽表 vs 长表", ui.table_html(pd.DataFrame([
            {"源": "④ 实验记录", "结构": "宽表（一实验一行·29列）"},
            {"源": "⑤ 性能测试", "结构": "长表（一实验多项测试拆多行）"},
            {"关联方式": "实验编号/批次号", "处理": "透视+关联后归一"},
        ]))))
    with c3:
        ui.html(ui.card("字段风格差异 / 缺失占位", ui.table_html(pd.DataFrame([
            {"示例": "'—' 占位符表示缺失"},
            {"示例": "数值/文本混列（实测值列）"},
            {"示例": "中英混排（NCO/OH摩尔比R、DMF/丁酮=7:3）"},
        ]))))

    # ---------- 原始数据预览 ----------
    ui.html(ui.sec_header("原始数据预览（清洗前）", "展示数据集原始格式；看板统计均来自清洗后的知识库"))
    tab_a, tab_b, tab_c, tab_d = st.tabs(
        ["① 产品主数据", "④ 实验记录(29列宽表)", "⑤ 性能测试(长表)", "⑧ 问题案例"])
    with tab_a:
        p = os.path.join(ROOT, src["products_csv"])
        st.caption(f"products.csv  ({p})")
        st.dataframe(_head(p))
    with tab_b:
        p = os.path.join(ROOT, src["experiments_csv"])
        st.caption(f"experiments.csv  ({p})")
        st.dataframe(_head(p, 3, 12))
    with tab_c:
        p = os.path.join(ROOT, src["test_results_csv"])
        st.caption(f"test_results.csv  ({p})")
        st.dataframe(_head(p))
    with tab_d:
        p = os.path.join(ROOT, src["cases_csv"])
        st.caption(f"cases.csv  ({p})")
        st.dataframe(_head(p, 3, 10))

    # ---------- 数据声明 ----------
    st.info("数据声明：本站全部数据来自「企业B 材料研发脱敏模拟数据集 v1.0」（竞赛演示用途，"
            "数据为模拟生成，非真实企业数据），清洗统计与看板指标均可在 storage/db/rd_knowledge.db 中复核。")
