# -*- coding: utf-8 -*-
"""
看板统一 UI 主题与组件
========================
设计语言：工业深蓝 + 紧凑专业（贴合传统制造企业看板习惯，但更高级）
- 页面浅灰蓝底、白色卡片、深蓝主色 + 琥珀强调色
- 组件：品牌头 / KPI 卡 / 区块标题 / 状态徽标 / 聊天框 / 柱状图
- 全部通过注入 CSS + HTML 实现，兼容 Streamlit 1.12（无需新版 API）
"""
import streamlit as st
import pandas as pd

# ---------------- 设计令牌 ----------------
PRIMARY = "#1B3A5B"       # 主色：工业深蓝
PRIMARY_2 = "#2F6F9F"     # 辅蓝
ACCENT = "#E8A33D"        # 强调：琥珀（CTA/高亮）
BG = "#EDF1F5"            # 页面底色（浅灰蓝）
TEXT = "#22303C"
TEXT_SUB = "#5B6B79"
BORDER = "#D9E0E8"
SUCCESS = "#2E8B57"
DANGER = "#C0392B"
WARNING = "#D68910"

# 图表配色（BI 四图统一使用的柔和专业色板，互相协调）
CHART_BLUE = "#4E79A7"    # 钢青蓝
CHART_GREEN = "#59A14F"   # 叶绿
CHART_RED = "#E15759"     # 绛红（柔化）
CHART_AMBER = "#F28E2B"   # 暖橙
CHART_TEAL = "#76B7B2"    # 青瓷

FONT = ("'Segoe UI','Microsoft YaHei','PingFang SC','Helvetica Neue',"
        "Arial,sans-serif")


def theme_css():
    """全局主题 CSS（一次注入到看板顶部）"""
    return f"""<style>
:root {{ --primary:{PRIMARY}; --accent:{ACCENT}; --bg:{BG}; --border:{BORDER}; }}
html, body, [class*="css"] {{ font-family:{FONT}; }}
/* 页面背景 */
[data-testid="stAppViewContainer"] {{ background:{BG}; }}
/* 隐藏默认工具条/页脚，收紧内边距 */
#MainMenu, footer, [data-testid="stToolbar"], [data-testid="stDecoration"] {{ visibility:hidden; height:0; }}
[data-testid="stHeader"] {{ background:transparent; height:0; }}
.block-container {{ padding-top:0.8rem; padding-left:1.2rem; padding-right:1.2rem; padding-bottom:1rem; max-width:1500px; overflow-x:hidden; }}
/* 细滚动条 */
::-webkit-scrollbar {{ width:8px; height:8px; }}
::-webkit-scrollbar-thumb {{ background:#C3CCD6; border-radius:4px; }}
::-webkit-scrollbar-track {{ background:transparent; }}

/* ---------- 品牌头 ---------- */
.brand {{ background:linear-gradient(135deg,#142E4A 0%, {PRIMARY} 55%, #24557A 100%);
    color:#fff; border-radius:10px; padding:14px 20px;
    display:flex; align-items:center; justify-content:space-between;
    box-shadow:0 2px 10px rgba(20,40,70,.20); margin-bottom:12px; }}
.brand .b-left {{ display:flex; align-items:center; gap:12px; }}
.brand .b-mark {{ background:{ACCENT}; color:#142E4A; width:38px; height:38px;
    border-radius:9px; display:flex; align-items:center; justify-content:center;
    font-weight:800; font-size:17px; letter-spacing:.5px; }}
.brand .b-title {{ font-size:19px; font-weight:700; letter-spacing:.5px; }}
.brand .b-sub {{ color:#C9DAE8; font-size:12px; margin-top:2px; }}
.brand .b-right {{ text-align:right; }}
.brand .b-chip {{ display:inline-block; background:rgba(255,255,255,.12);
    border:1px solid rgba(255,255,255,.25); border-radius:16px;
    padding:4px 12px; font-size:12px; color:#EAF2FA; margin-left:6px; }}
.brand .b-ver {{ color:#9FBFDA; font-size:11px; margin-top:4px; }}

/* ---------- KPI 卡 ---------- */
.kpi {{ background:#fff; border:1px solid {BORDER}; border-left:4px solid {PRIMARY};
    border-radius:8px; padding:12px 14px; box-sizing:border-box;
    box-shadow:0 1px 3px rgba(20,40,70,.06);
    display:flex; flex-direction:column; justify-content:center;
    width:100%; }}
.kpi .k-label {{ font-size:12px; color:{TEXT_SUB}; letter-spacing:.4px; }}
.kpi .k-value {{ font-size:25px; font-weight:800; color:{PRIMARY};
    line-height:1.2; margin-top:2px; font-variant-numeric:tabular-nums; }}
.kpi .k-sub {{ font-size:11px; color:#8A97A5; margin-top:2px; }}
.kpi.k-accent  {{ border-left-color:{ACCENT}; }} .kpi.k-accent .k-value {{ color:#B96A00; }}
.kpi.k-success {{ border-left-color:{SUCCESS}; }} .kpi.k-success .k-value {{ color:{SUCCESS}; }}
.kpi.k-danger  {{ border-left-color:{DANGER}; }} .kpi.k-danger .k-value {{ color:{DANGER}; }}
.kpi.k-info    {{ border-left-color:{PRIMARY_2}; }} .kpi.k-info .k-value {{ color:{PRIMARY_2}; }}

/* ---------- 区块标题 ---------- */
.sec {{ display:flex; align-items:center; gap:8px; margin:14px 0 8px; }}
.sec .sec-bar {{ width:4px; height:17px; background:{PRIMARY}; border-radius:2px; }}
.sec .sec-t {{ font-size:15px; font-weight:700; color:{PRIMARY}; }}
.sec .sec-s {{ font-size:12px; color:#8A97A5; margin-left:2px; }}

/* ---------- 徽标 ---------- */
.badge {{ display:inline-block; padding:1px 9px; border-radius:10px;
    font-size:11px; font-weight:600; line-height:1.7; white-space:nowrap; }}
.b-info    {{ background:#E7F0F8; color:{PRIMARY}; }}
.b-success {{ background:#E3F2E9; color:{SUCCESS}; }}
.b-danger  {{ background:#FCE8E6; color:{DANGER}; }}
.b-warning {{ background:#FDF1DC; color:#B96A00; }}
.b-muted   {{ background:#EEF1F4; color:{TEXT_SUB}; }}

/* ---------- Tab 下划线式 ---------- */
[role="tablist"] {{ gap:2px; border-bottom:2px solid {BORDER}; }}
[role="tab"] {{ background:transparent !important; border:none !important;
    color:{TEXT_SUB}; font-size:13px; font-weight:600; padding:7px 13px;
    border-bottom:2px solid transparent; margin-bottom:-2px; }}
[role="tab"]:hover {{ color:{PRIMARY}; }}
[role="tab"][aria-selected="true"] {{ color:{PRIMARY} !important;
    border-bottom-color:{ACCENT} !important; background:transparent !important; }}
[data-baseweb="tab-highlight"], [data-baseweb="tab-bar"] {{ display:none !important; }}

/* ---------- 按钮 / 输入 ---------- */
.stButton button {{ border-radius:6px; border:1px solid #C9D2DC;
    background:#fff; color:{PRIMARY}; font-weight:600; padding:4px 14px;
    font-size:13px; min-height:0; line-height:1.4; }}
.stButton button:hover {{ border-color:{PRIMARY};
    box-shadow:0 1px 4px rgba(20,40,70,.16); }}
.btn-sm button {{ padding:2px 10px; font-size:12px; height:auto; min-height:0; }}
.btn-sm .stButton button {{ padding:2px 10px; font-size:12px; }}
.stTextInput input {{ border-radius:6px; border:1px solid #C9D2DC; }}
.stSelectbox > div > div {{ border-radius:6px; border:1px solid #C9D2DC; }}
.stNumberInput input {{ border-radius:6px; }}
.stFormSubmitButton button, .stFormSubmitButton > div > button {{
    background:{PRIMARY} !important; color:#fff !important;
    border:none !important; font-weight:600 !important; }}
.stFormSubmitButton button:hover {{ background:#142E4A !important; }}

/* ---------- 表格 / 图容器 ---------- */
.stDataFrame {{ width:100% !important; max-width:100% !important;
    border:1px solid {BORDER}; border-radius:8px; overflow:hidden; }}
.stDataFrame > div {{ width:100% !important; max-width:100% !important; }}
.dvn-scroll-inner {{ max-width:100% !important; }}
.dvn-scroll-inner.hidden {{ visibility:visible !important; }}
[data-testid="stTable"] {{ width:100%; max-width:100%; border:1px solid {BORDER};
    border-radius:8px; overflow:hidden; }}
[data-testid="stTable"] table {{ width:100%; max-width:100%; word-break:break-word; }}
[data-testid="stMetric"] {{ background:#fff; border:1px solid {BORDER};
    border-radius:8px; padding:6px 12px; }}
[data-testid="stAlert"] {{ border-radius:8px; padding:8px 12px; }}
[data-testid="stCode"] pre {{ border-radius:6px; }}

/* ---------- 列等高对齐 ----------
   浅层容器纵向 flex 传导高度；深层容器 min-width:auto，
   防止 flex 压缩把表格/图表宽度挤塌。链深限制在 4 层以内。 */
.kpi, .card {{ box-sizing:border-box; }}
[data-testid="stHorizontalBlock"] {{ align-items:stretch; }}
[data-testid="stHorizontalBlock"] > div {{ display:flex; flex-direction:column; }}
[data-testid="stHorizontalBlock"] > div > div,
[data-testid="stHorizontalBlock"] > div > div > div,
[data-testid="stHorizontalBlock"] > div > div > div > div {{
    display:flex; flex-direction:column; flex:1 1 auto; min-width:auto; }}
[data-testid="stHorizontalBlock"] .card,
[data-testid="stHorizontalBlock"] .kpi {{ flex:1 1 auto; }}

/* ---------- 卡片 ---------- */
.card {{ background:#fff; border:1px solid {BORDER}; border-radius:8px;
    padding:12px 14px; box-shadow:0 1px 3px rgba(20,40,70,.06);
    width:100%; box-sizing:border-box; }}
.card table {{ width:100%; max-width:100%; table-layout:auto; border-collapse:collapse;
    font-size:12px; margin-top:8px; }}
.card table th {{ background:#F0F4F8; color:{PRIMARY}; font-weight:600;
    text-align:left; padding:6px 10px; border-bottom:2px solid {BORDER}; }}
.card table td {{ padding:6px 10px; border-bottom:1px solid #EDF1F5; color:{TEXT};
    word-break:break-word; }}
.card table tr:last-child td {{ border-bottom:none; }}
.card pre.code-block {{ background:#F5F7FA; border:1px solid #E3E8EF;
    border-radius:6px; padding:10px 12px; overflow-x:auto;
    font-size:12px; line-height:1.55; margin:8px 0 0; color:{TEXT}; }}
.card pre.code-block code {{ font-family:Consolas,'Courier New',monospace; }}
.card p {{ margin:0 0 6px; font-size:13px; color:{TEXT}; line-height:1.6; }}
.card p:last-child {{ margin-bottom:0; }}
.card ul {{ margin:8px 0 0; padding-left:18px; }}
.card ul li {{ font-size:13px; color:{TEXT}; line-height:1.7; }}
.card code {{ background:#EEF2F6; border-radius:4px; padding:1px 5px;
    font-family:Consolas,'Courier New',monospace; font-size:12px; color:{PRIMARY}; }}

/* ---------- Agent 问答 · 微信风聊天 ----------
   记录高度自然增长，不设内部滚动条；整页统一滚动。 */
.chat-phone {{ max-width:420px;margin:0 auto;background:#EDEDED;border-radius:16px;
    box-shadow:0 4px 20px rgba(0,0,0,.12);overflow:hidden;border:6px solid #2B2B2B; }}
.chat-header {{ background:#2F6F9F;color:#fff;padding:10px 14px;display:flex;
    align-items:center;gap:10px;font-weight:600;font-size:14px; }}
.chat-header .avatar {{ width:28px;height:28px;background:{ACCENT};border-radius:50%;
    display:flex;align-items:center;justify-content:center;font-weight:800;font-size:13px; }}
.chat-body {{ padding:14px 12px;min-height:120px; }}
.msg-row {{ display:flex;margin-bottom:14px;align-items:flex-start;gap:8px; }}
.msg-row.user {{ flex-direction:row-reverse; }}
.msg-row .msg-avatar {{ width:32px;height:32px;border-radius:6px;
    display:flex;align-items:center;justify-content:center;flex-shrink:0;
    font-weight:700;font-size:13px;color:#fff; }}
.msg-row.agent .msg-avatar {{ background:{PRIMARY_2}; }}
.msg-row.user .msg-avatar {{ background:{ACCENT};color:#3a2a00; }}
.msg-bubble {{ max-width:75%;padding:8px 12px;border-radius:10px;
    font-size:13px;line-height:1.55;word-break:break-word;position:relative; }}
.msg-row.agent .msg-bubble {{ background:#fff;color:{TEXT};
    border:1px solid #E0E6ED;border-top-left-radius:3px; }}
.msg-row.user .msg-bubble {{ background:#95EC69;color:#1a3800;
    border-top-right-radius:3px; }}
.msg-bubble .msg-source {{ font-size:11px;color:#8A97A5;margin-top:6px; }}
.msg-bubble .msg-source b {{ color:{PRIMARY_2}; }}
.chat-desktop {{ background:#fff;border:1px solid #D9E0E8;border-radius:10px;
    overflow:hidden;box-shadow:0 2px 8px rgba(20,40,70,.06); }}
.chat-desktop .chat-header {{ border-radius:0; }}

/* ---------- 气泡字号统一 ----------
   所有正文一律 13px；仅来源/引擎角标 11px。
   LLM 返回的标题/段落不再出现忽大忽小的字号。 */
.msg-bubble {{ font-size:13px !important; line-height:1.6; }}
.msg-bubble b {{ font-size:13px !important; }}
.msg-bubble code {{ font-size:12px !important; background:#EEF2F6;
    border-radius:4px; padding:0 4px; }}
.msg-bubble .msg-source {{ font-size:11px !important; color:#8A97A5; }}
.msg-bubble .msg-source a.src-link, .msg-bubble .msg-source a {{
    color:{PRIMARY_2} !important; font-weight:600; text-decoration:none;
    border-bottom:1px dashed {PRIMARY_2}; }}
.msg-bubble .msg-source a.src-link:hover {{ text-decoration:none;
    border-bottom-style:solid; }}

/* ---------- 预置提问（两列按钮 · 文字左对齐） ----------
   真实 DOM：.chat-desktop 位于 element-container 内，与后续
   stHorizontalBlock 同为 stVerticalBlock 的子节点；
   故用 :has() 提升到容器层再做 "~" 兄弟匹配。
   手动输入/风险表单内无 .stButton，不受影响。 */
.element-container:has(.chat-desktop) ~ [data-testid="stHorizontalBlock"] .stButton > button {{
    justify-content:flex-start !important;
    text-align:left !important;
    width:100% !important;
}}
.element-container:has(.chat-desktop) ~ [data-testid="stHorizontalBlock"] .stButton > button p {{
    width:100%;
    text-align:left !important;
    margin:0;
}}

/* ---------- 手动输入条（微信底部风格） ---------- */
.qa-anchor + div {{ margin-top:-6px; }}
.qa-anchor ~ .stFormSubmitButton button,
.qa-anchor + div .stFormSubmitButton button {{ background:#07C160 !important;
    color:#fff !important; border:none !important; border-radius:16px !important;
    padding:5px 16px !important; font-size:13px !important; font-weight:600 !important; }}
.qa-anchor + div .stTextInput input {{ border-radius:18px !important;
    border:1px solid #CFD8E2 !important; }}
</style>"""


def html(html_str):
    """渲染一段 HTML（统一入口）"""
    st.markdown(html_str, unsafe_allow_html=True)


def brand_header(title, sub, chips=None, version="v1.0.0"):
    """顶部品牌栏：logo + 标题 + 右侧系统状态 chips"""
    right = ""
    for c in (chips or []):
        right += f'<span class="b-chip">{c}</span>'
    right = f'<div class="b-right">{right}<div class="b-ver">知识飞轮 · 越用越准 · {version}</div></div>'
    return (f'<div class="brand">'
            f'<div class="b-left">'
            f'<div class="b-mark">研</div>'
            f'<div><div class="b-title">{title}</div>'
            f'<div class="b-sub">{sub}</div></div></div>{right}</div>')


def kpi_card(label, value, sub="", kind="info"):
    """KPI 指标卡（kind: info/primary/accent/success/danger）"""
    cls = {"primary": "k-accent", "accent": "k-accent", "success": "k-success",
           "danger": "k-danger", "info": "k-info"}.get(kind, "")
    sub_html = f'<div class="k-sub">{sub}</div>' if sub else ""
    return (f'<div class="kpi {cls}">'
            f'<div class="k-label">{label}</div>'
            f'<div class="k-value">{value}</div>{sub_html}</div>')


def sec_header(title, sub=""):
    """区块小标题（左侧深蓝竖条 + 标题 + 灰色说明）"""
    s = f'<span class="sec-s">{sub}</span>' if sub else ""
    return f'<div class="sec"><span class="sec-bar"></span><span class="sec-t">{title}</span>{s}</div>'


def badge(text, kind="info"):
    """状态/来源徽标"""
    return f'<span class="badge b-{kind}">{text}</span>'


def status_badge(status):
    """研究计划状态 -> 徽标"""
    m = {"pending": ("待执行", "info"), "running": ("执行中", "warning"),
         "success": ("成功", "success"), "failed": ("失败", "danger"),
         "cancelled": ("取消", "muted")}
    t, k = m.get(status, (status, "muted"))
    return badge(t, k)


def card(title=None, inner_html=""):
    """完整卡片：标题 + 内容一次性输出为单个 HTML 块。

    重要：Streamlit 会把每次 markdown 渲染为独立 DOM 子树，因此
    「先 <div class=card> 打开、中间插入 st.* 组件、再 </div> 关闭」
    的写法无法让卡片包住组件内容。所有卡片内容必须用纯 HTML 拼装，
    表格用 table_html、代码用 code_html、富文本用 md_html。"""
    t = (f'<div class="sec"><span class="sec-bar"></span>'
         f'<span class="sec-t">{title}</span></div>') if title else ""
    return f'<div class="card">{t}{inner_html}</div>'


def table_html(df, columns=None):
    """DataFrame → 卡片内 HTML 表格（自动转义，可指定展示列）"""
    if columns:
        df = df[columns]
    return '<table>' + df.to_html(index=False, border=0, escape=True) + '</table>'


def code_html(code, language="", height=None):
    """代码 → 卡片内 <pre><code>（自动转义，横向滚动）"""
    import html as _html
    style = f"max-height:{height}px;overflow-y:auto;" if height else ""
    return (f'<pre class="code-block" style="{style}"><code class="language-{language}">'
            f'{_html.escape(code)}</code></pre>')


def md_html(text):
    """卡片内极简 Markdown → HTML（仅支持 **加粗** / `行内代码` / - 列表 / 换行）。"""
    import re as _re
    from html import escape as _esc
    text = _esc(text)
    lines, out, in_ul = text.split("\n"), [], False
    for ln in lines:
        if ln.strip().startswith("- "):
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            out.append(f"<li>{ln.strip()[2:]}</li>")
        else:
            if in_ul:
                out.append("</ul>")
                in_ul = False
            if ln.strip():
                out.append(f"<p>{ln}</p>")
    if in_ul:
        out.append("</ul>")
    html = "\n".join(out)
    html = _re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", html)
    html = _re.sub(r"`([^`]+)`", r"<code>\1</code>", html)
    return html


def bar_chart(df, x_col, y_cols, colors=None, height=300,
              label_font_size=9, label_limit=8, bar_size=None,
              band_padding=0.6):
    """统一柱状图。
    - 横轴标签横排、小字号、超长自动换行不截断（保证每个表头都可见）
    - bar_size: 固定柱宽像素值；各图传同一数值即可得到完全统一的柱子粗细
    - band_padding: 同类目间距比例（仅未指定 bar_size 时生效）"""
    import altair as alt

    def _wrap(s):
        s = str(s)
        if len(s) <= label_limit:
            return s
        return "\n".join(s[i:i + label_limit] for i in range(0, len(s), label_limit))

    mark_kwargs = dict(cornerRadiusTopLeft=2, cornerRadiusTopRight=2, opacity=0.95)
    if bar_size:
        mark_kwargs["size"] = bar_size

    x_kwargs = dict(sort=None,
                    axis=alt.Axis(labelAngle=0, title=None,
                                  labelFontSize=label_font_size,
                                  labelLimit=0,
                                  labelOverlap=False))

    if len(y_cols) == 1:
        data = pd.DataFrame({
            "类别": [_wrap(v) for v in df[x_col]],
            "数值": list(df[y_cols[0]]),
        })
        chart = alt.Chart(data).mark_bar(**mark_kwargs).encode(
            x=alt.X("类别:N", **x_kwargs),
            y=alt.Y("数值:Q", axis=alt.Axis(title=None, grid=True,
                                           labelFontSize=label_font_size)),
            color=alt.value(colors[0] if colors else CHART_BLUE),
            tooltip=[alt.Tooltip("类别:N", title="类别"),
                     alt.Tooltip("数值:Q", format=",.1f", title="数值")],
        )
    else:
        rows = []
        for _, r in df.iterrows():
            for col in y_cols:
                rows.append({"类别": _wrap(r[x_col]), "系列": col,
                             "数值": r[col]})
        data = pd.DataFrame(rows)
        chart = alt.Chart(data).mark_bar(**mark_kwargs).encode(
            x=alt.X("类别:N", **x_kwargs),
            y=alt.Y("数值:Q", axis=alt.Axis(title=None, grid=True,
                                           labelFontSize=label_font_size)),
            color=alt.Color("系列:N", scale=alt.Scale(
                range=colors or [CHART_BLUE, CHART_AMBER])),
            tooltip=[alt.Tooltip("类别:N", title="类别"),
                     "系列:N",
                     alt.Tooltip("数值:Q", format=",.1f", title="数值")],
        )
    st.altair_chart(
        chart.properties(height=height, background="transparent")
             .configure_view(strokeWidth=0)
             .configure_scale(bandPaddingInner=band_padding),
        use_container_width=True)
