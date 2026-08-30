# -*- coding: utf-8 -*-
"""
看板区块⑤ —— Agent 问答
微信风格聊天界面：一问一答式对话，左侧 Agent 白气泡、右侧用户绿气泡；
预置提问样例左对齐，点击即问；支持历史检索 / 对比 / 统计 / 计划表 / 避坑。
回答附数据来源，来源文件可点击直接打开（本地静态服务）。
"""
import os
import html as _h

import streamlit as st

from agent.qa import RuleQA
from app import ui, fileserver

# 数据集前缀（render 时设置，供来源链接 tooltip 显示完整相对路径）
_DATASET_PREFIX = ""

# 预置提问（贴合 qa_pairs.jsonl 格式，含分类标签）
PRESET_QUESTIONS = [
    # 工艺排障
    ("工艺排障", "湿法聚氨酯树脂粘度偏高的常见原因有哪些？"),
    ("工艺排障", "水性聚氨酯乳化失败(絮凝、粒径粗)怎么排查？"),
    # 配方设计
    ("配方设计", "如何提高合成革用聚氨酯树脂的耐水解性能？"),
    ("配方设计", "浅色/白色革为什么必须用脂族异氰酸酯体系？"),
    ("配方设计", "研发一款汽车内饰革用树脂，关键设计点有哪些？"),
    # 质量分析
    ("质量分析", "客户反馈成品革DMF残留超标，怎么分析？"),
    ("质量分析", "本数据集问题案例的根因主要集中在哪些类别？"),
    # 产品选型
    ("产品选型", "做服装革的客户要选型，有哪些牌号可以推荐？"),
    ("产品选型", "湿法系列目前有哪些产品？"),
    # 成本分析
    ("成本分析", "纯MDI近两年的价格走势如何？"),
    # AI应用
    ("AI应用", "用机器学习预测树脂性能，特征工程怎么做？"),
    # 研发管理
    ("研发管理", "项目RD-2024-001的目标是什么？"),
]


def _md_inline(text):
    """轻量净化 + 行内格式化：转义后仅保留 加粗/行内代码/换行，
    保证所有回答在气泡中字号一致、不出现突兀的大字段落。"""
    import re
    import html as _h
    t = _h.escape(str(text))
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    return t.replace("\n", "<br>")


def _source_html(sources):
    """来源行 HTML：同一文件只出现一次（去重），链接 tooltip 显示完整相对路径。"""
    if not sources:
        return ""
    # 按 file 分组去重：同一文件的多条 label 合并，只渲染一个链接
    by_file = {}   # file -> [labels]
    no_file = []   # 无 file 的来源（如 research_plan 统计）
    for s in sources:
        if isinstance(s, dict):
            label = s.get("label", "")
            f = str(s.get("file", "") or "").strip()
            if f:
                by_file.setdefault(f, []).append(label)
            else:
                no_file.append(_h.escape(label))
        else:
            no_file.append(_h.escape(str(s)))
    parts = list(no_file)
    for f, labels in by_file.items():
        labels_str = _h.escape("；".join(labels))
        u = fileserver.url_for(f)
        if u:
            name = _h.escape(os.path.basename(f))
            tooltip = _h.escape(f"{_DATASET_PREFIX}/{f}" if _DATASET_PREFIX else f)
            parts.append(f'{labels_str} '
                         f'<a class="src-link" href="{u}" target="_blank" '
                         f'title="{tooltip}">📄 {name}</a>')
        else:
            parts.append(labels_str)
    return f'<div class="msg-source">📎 来源：{"；".join(parts)}</div>'


def _chat_frame(msgs):
    """生成桌面聊天框架 HTML（微信风格气泡）"""
    rows = []
    for m in msgs:
        if m["role"] == "user":
            rows.append(
                f'<div class="msg-row user">'
                f'<div class="msg-avatar">我</div>'
                f'<div class="msg-bubble">{_md_inline(m["content"])}</div></div>')
        else:
            badge = m.get("badge") or "离线规则引擎"
            src = _source_html(m.get("sources"))
            rows.append(
                f'<div class="msg-row agent">'
                f'<div class="msg-avatar">研</div>'
                f'<div class="msg-bubble">'
                f'{_md_inline(m["content"])}{src}'
                f'<div class="msg-source">🤖 {badge}</div>'
                f'</div></div>')
    body = "\n".join(rows) if rows else \
        '<div style="text-align:center;color:#B0B8C0;padding:40px 20px;font-size:13px;">' \
        '对话尚未开始，点击下方预置问题或输入你的问题开始问答 ✨</div>'
    return (
        f'<div class="chat-desktop">'
        f'<div class="chat-header">'
        f'<div class="avatar">研</div>'
        f'<div>研发知识中枢 · Agent 智能问答</div>'
        f'</div>'
        f'<div class="chat-body">{body}</div>'
        f'</div>')


def render(conn, cfg):
    global _DATASET_PREFIX
    _DATASET_PREFIX = cfg.get("data_sources", {}).get("dataset_dir", "")
    qa = RuleQA(conn, cfg)
    llm_on = cfg.get("qa", {}).get("llm_enabled", False)
    model = cfg.get("qa", {}).get("llm_model", "")

    if "qa_msgs" not in st.session_state:
        st.session_state["qa_msgs"] = []

    ui.html(ui.sec_header("Agent 问答", "微信聊天式一问一答 · 回答附数据来源 · 不编造"))
    status_chips = []
    if llm_on:
        status_chips.append(ui.badge(f"LLM: {model}", "success"))
    else:
        status_chips.append(ui.badge("离线规则", "muted"))
    ui.html("<div style='margin-bottom:8px;'>" + " ".join(status_chips) +
            "<span style='color:#8A97A5;font-size:12px;margin-left:8px;'>回答必附数据来源</span>" +
            "</div>")

    # ---------- 聊天框架（桌面版） ----------
    chat_html = _chat_frame(st.session_state["qa_msgs"])
    ui.html(chat_html)

    # ---------- 预置提问（按分类分组，点击即问） ----------
    # 注意：必须用顶层 if st.button(...) 调用；on_click 回调运行在独立线程，
    # 会触发 SQLite "objects created in a thread" 跨线程错误。
    ui.html(ui.sec_header("预置提问（点击即问）· 贴合 QA 语料分类"))
    
    # 按分类分组
    cat_groups = {}
    for cat, q in PRESET_QUESTIONS:
        cat_groups.setdefault(cat, []).append(q)
    
    # 分类颜色映射
    cat_colors = {
        "工艺排障": "#E74C3C",
        "配方设计": "#3498DB",
        "质量分析": "#F39C12",
        "产品选型": "#27AE60",
        "成本分析": "#9B59B6",
        "AI应用": "#1ABC9C",
        "研发管理": "#E67E22",
        "行业知识": "#34495E",
        "应用支持": "#16A085",
        "工艺基础": "#2E86C1",
        "市场分析": "#D35400",
    }
    
    # 渲染每个分类
    for cat, questions in cat_groups.items():
        color = cat_colors.get(cat, "#7F8C8D")
        ui.html(f'<div style="margin:8px 0 4px;"><span style="background:{color};color:#fff;padding:2px 10px;border-radius:10px;font-size:12px;font-weight:600;">{cat}</span></div>')
        cols = st.columns(2)
        for i, q in enumerate(questions):
            with cols[i % 2]:
                if st.button(q, key=f"preset_{cat}_{i}"):
                    _ask(qa, q)

    # ---------- 手动输入（微信底部输入条风格） ----------
    ui.html('<div id="qa-anchor" class="qa-anchor"></div>')
    with st.form("qa_form"):
        question = st.text_input("", placeholder="输入你的问题，回车或点击发送...",
                                 key="qa_input")
        submitted = st.form_submit_button("发送")
    if submitted and question:
        _ask(qa, question)


def _ask(qa, question):
    st.session_state["qa_msgs"].append({"role": "user", "content": question})
    with st.spinner("Agent 正在检索知识库 ..."):
        res = qa.ask(question)
    content = res['answer']
    if res.get("llm_used"):
        badge = f"DeepSeek 增强（{qa.cfg.get('qa', {}).get('llm_model', '')}）"
    else:
        badge = "离线规则引擎"
    st.session_state["qa_msgs"].append({
        "role": "assistant",
        "content": content,
        "sources": res.get("sources", []),
        "badge": badge,
    })
    st.experimental_rerun()
