#!/usr/bin/env bash
# ============================================================
# 研发知识中枢 R&D Knowledge Hub —— Linux / macOS 一键启动
# 流程：检查Python3 -> 创建虚拟环境 -> 安装依赖(优先离线vendor)
#        -> 生成Mock数据 -> 清洗知识化 -> 建库 -> 研究计划表
#        -> 启动 Streamlit 看板
# ============================================================
set -e
cd "$(dirname "$0")"

echo "[run.sh] 检查 Python 环境..."
command -v python3 >/dev/null 2>&1 || { echo "[ERROR] 未检测到 python3，请先安装 Python 3.9+"; exit 1; }

echo "[run.sh] 检查虚拟环境..."
if [ ! -f ".venv/bin/python" ]; then
    echo "[run.sh] 首次运行，创建虚拟环境 .venv ..."
    python3 -m venv .venv
fi
PY=".venv/bin/python"

echo "[run.sh] 检查依赖..."
if ! "$PY" -c "import streamlit, pandas, yaml" >/dev/null 2>&1; then
    echo "[run.sh] 安装依赖（优先使用 vendor/ 离线包）..."
    "$PY" -m pip install --no-index --find-links=vendor -r requirements.txt \
        || "$PY" -m pip install -r requirements.txt
fi

echo "[run.sh] 一键启动：Mock数据 - 清洗知识化 - 建库 - 研究计划表 - Streamlit看板"
"$PY" main.py
