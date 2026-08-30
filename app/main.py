# -*- coding: utf-8 -*-
"""
研发知识中枢 R&D Knowledge Hub —— Streamlit 看板主入口
场景：合成革用聚氨酯树脂制造企业（湿法/干法/水性/无溶剂/TPU）
页面结构：
  顶部品牌栏
  数据应用：a. 研究计划  b. BI 看板  c. Agent 问答
启动方式：python main.py  （先跑管线再启动本看板）
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import streamlit as st
import yaml

from knowledge.db import get_conn
from knowledge.schema import DB_SCHEMA, db_file
from app import ui

st.set_page_config(page_title="研发知识中枢 R&D Knowledge Hub", layout="wide")

cfg = yaml.safe_load(open(os.path.join(ROOT, "config.yaml"), encoding="utf-8"))
conn = get_conn(db_file(cfg))
try:
    conn.executescript(DB_SCHEMA)
    conn.commit()
except Exception:
    pass

# ---------- 自举：研究计划表为空时自动重建（云端部署免跑清洗管线） ----------
try:
    from knowledge.db import query_rows
    from plan.engine import build_plan
    if not query_rows(conn, "SELECT COUNT(*) AS n FROM research_plan")[0]["n"]:
        build_plan(conn, cfg)
except Exception:
    pass

# ---------- 启动来源文件静态服务 ----------
from app import fileserver
fileserver.start(cfg, ROOT)

# ---------- 注入全局主题 CSS ----------
ui.html(ui.theme_css())

# ---------- 顶部品牌栏 ----------
ui.html(ui.brand_header(
    "研发知识中枢 R&D Knowledge Hub",
    "把企业多年研发积累沉淀为可检索、可排序、可回填的知识资产，"
    "数字化管理「设计方案 → 做实验 → 记结果」流程，形成研发知识飞轮。",
    version=cfg.get("app", {}).get("version", "v2.0.0"),
))

# ---------- 页面主体 ----------
from app.views import block3_knowledge, block4_plan, block5_qa

a1, a2, a3 = st.tabs([
    "a. 研究计划管理",
    "b. BI 看板",
    "c. Agent 问答",
])
with a1:
    block4_plan.render(conn, cfg)
with a2:
    block3_knowledge.render(conn, cfg)
with a3:
    block5_qa.render(conn, cfg)

# ---------- 页脚免责声明（不显眼样式） ----------
ui.html(
    '<div style="margin-top:18px;padding:10px 4px 6px;border-top:1px solid rgba(150,160,175,.25);'
    'font-size:11px;color:#9AA5B1;line-height:1.6;text-align:center;">'
    '本看板基于《汇得 AI 辅助研发模拟数据集 v1.0》构建，全部数据均为虚构，'
    '仅用于 AI 学习与演示，不构成任何真实配方或工艺依据。</div>'
)
