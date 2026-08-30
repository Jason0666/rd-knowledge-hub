# -*- coding: utf-8 -*-
"""
看板区块④ —— 研究计划管理（线性交互版 v2.3，逐块对齐 demo_UI_设计稿_研究计划管理_v2.html）
①配方推荐(卡片) → 流转条 → ②性能预测(表单+候选配方清单) → 流转条 → ③研究计划(卡片队列) → 数据飞轮

状态流（session_state 串联）：
  ①查询 reco_top → 点「代入预测」→ _do_apply_pred 写 pd_* → ②显示来源配方 → 点「开始预测」
  → pd_last_pred + 候选配方清单（好坏都有说明，被排雷的在此拦截）→ 卡上「按此配方立项」
  → pred_created + plan_created → 「✓ 立项成功」→ ③队列出现「来自步骤②」(PL-R) 新方案
底层功能与数据字段不动：recommender / ml.model / plan.engine / plan.executor 原样调用。

样式实现要点（Streamlit 1.12）：
- 空 div 会被 st.markdown 丢弃 → 所有锚点标记带零宽空格（&#8203;）并用 .mk 折叠为 0 高；
- 原生控件无法被 HTML 包裹 → 用「:has 精确层级」把锚点后一个元素容器 / 列容器渲染为设计稿样式；
- 推荐卡按钮用负 margin 拉入卡片底部预留区，视觉上位于卡内（设计稿 r3 右侧按钮）。
"""
import re
import datetime
from collections import Counter

import streamlit as st

from app.views.common import jparse, fmt_components
from app import ui
from plan import executor
from plan.engine import query_plan

_CAUSETAG_FULL = {
    "人": "人 · 人为操作", "机": "机 · 设备问题", "料": "料 · 原材料问题",
    "法": "法 · 工艺方法", "环": "环 · 环境/储运", "测": "测 · 检测化验",
}

# 状态大白话映射（pending→待开始 等，仅展示层）
_STATUS_LABEL = {
    "pending": ("待开始", "st-wait"),
    "running": ("实验中", "st-run"),
    "success": ("已达标", "st-done"),
    "failed": ("已失败 · 已归因", "st-done2"),
    "cancelled": ("已取消", "st-wait"),
}

# 需求指标 -> fact_formulas.properties 键（与 reco.recommender._REQ_TO_PROP 对齐）
_METRICS = [("peel_req", "剥离强度", "N/3cm"),
            ("hydrolysis_req", "耐水解", "周"),
            ("abrasion_req", "耐磨", "次")]

# ZWS：零宽空格 —— 空 div 会被 Streamlit markdown 丢弃，必须带内容
_ZWS = "&#8203;"


def _fmt_failure_tags(raw):
    """failure_tags JSON -> 展示文本；旧数据的单字简称映射为全称"""
    tags = jparse(raw, [])
    return "、".join(_CAUSETAG_FULL.get(str(t).strip(), str(t).strip()) for t in tags) or ""


def _short(text, n):
    text = str(text or "")
    return text if len(text) <= n else text[:n] + "…"


def _formula_owner(conn, formula_id):
    """读取实验员（created_by）。数据源：fact_formulas 表（experiments.csv「实验员」列，
    郑凯/王芳等真实人名经清洗管线落库）；兼容回退 formula 表；均无则返回 None（回退显示日期）。"""
    for tbl in ("fact_formulas", "formula"):
        try:
            row = conn.execute(
                f"SELECT created_by FROM {tbl} WHERE formula_id = ?", (formula_id,)
            ).fetchone()
            if row and row["created_by"]:
                return str(row["created_by"])
        except Exception:
            continue
    return None


def _person_html(conn, t):
    """推荐卡片展示：负责人（若有）+ 实验日期 + 产品号 —— 经验沉淀的直观感受"""
    owner = _formula_owner(conn, t["formula_id"])
    date = t["record_date"] or "日期未知"
    if owner:
        return f'👤 <b>{owner}</b> · {date} · {t["product_id"]}'
    return f'📅 {date} · {t["product_id"]}'


def _fmt_qty(v, unit):
    """指标数量格式化：耐磨大数转「万次」，其余保留原精度。"""
    if unit == "次" and v >= 10000:
        return f"{v / 10000:.1f} 万{unit}"
    return f"{v:g} {unit}"


def _r2_html(conn, t):
    """推荐卡 r2：设计稿式「实测指标 vs 需求」对比。
    PASS 卡：剥离 33.2 ✓ · 耐水解 8 周 ✓ —— 全部满足本次需求；
    失败卡：耐水解仅 3 周 < 需求 6 周 —— 系统已标记「大概率不行」；
    无指标数据时回退匹配率/ML概率。"""
    from reco import recommender
    req = st.session_state.get("reco_req_row") or {}
    if not req:
        return (f'需求匹配 <span class="m">{round(t["match"]*100)}%</span> · '
                f'ML 达标概率 <span class="m">{round(t["pass_prob"]*100)}%</span> '
                f'—— {_short(t["reason"], 46)}')
    row = recommender.get_formula_row(conn, t["formula_id"])
    props = jparse(row.get("properties"), {}) if row else {}

    def _val(k):
        v = props.get(k)
        return v.get("value") if isinstance(v, dict) else v

    parts, fails, softs = [], [], []
    for req_key, name, unit in _METRICS:
        need, got = req.get(req_key), _val(name)
        if need is None or got is None:
            continue
        try:
            needf, gotf = float(need), float(got)
        except (TypeError, ValueError):
            continue
        if gotf >= needf:
            parts.append(f'{name} <span class="m">{_fmt_qty(gotf, unit)} ✓</span>')
        elif t["result"] != "PASS":
            fails.append(f'{name}仅 <span style="color:#B3261E;font-weight:700;">'
                         f'{_fmt_qty(gotf, unit)}</span> &lt; 需求 {_fmt_qty(needf, unit)}')
        else:
            # 历史达标但低于本次需求：不标「大概率不行」（排雷只针对历史失败卡）
            softs.append(f'{name} {_fmt_qty(gotf, unit)}（低于需求 {_fmt_qty(needf, unit)}）')
    if fails:
        return " · ".join(fails) + ' —— 系统已标记「大概率不行」，避免您重复踩坑'
    if softs:
        return " · ".join(parts + softs) + " —— 历史达标配方，供参考"
    if parts:
        if t["result"] != "PASS":
            return (" · ".join(parts) + " —— 各项实测满足需求，但历史综合判定未达标："
                    + _short(t["reason"], 34))
        return " · ".join(parts) + " —— 全部满足本次需求"
    return (f'需求匹配 <span class="m">{round(t["match"]*100)}%</span> · '
            f'ML 达标概率 <span class="m">{round(t["pass_prob"]*100)}%</span> '
            f'—— {_short(t["reason"], 46)}')


def _record_bar(conn, t):
    """实验记录沉淀条（设计稿 picked 卡内嵌 flow-done）：配方设计 → 小试打样 → 测试 → 结论入库"""
    owner = _formula_owner(conn, t["formula_id"])
    who = f"{owner} " if owner else ""
    date = t["record_date"] or "日期未知"
    return (f'<div class="flow flow-done" style="margin-top:12px;">📋 {who}{date} '
            f'实验记录已沉淀入库 · 配方设计 → 小试打样 → 性能测试 → 结论入库'
            f'（{_short(t["reason"], 44)}）</div>')


def _exp_timeline(conn, t):
    """「查看详情」展开：该配方在推荐卡下方的完整实验档案时间线（叙事式四步）。
    达标卡绿色主题 / 失败卡红色主题；数据全部来自 fact_formulas 真实字段。"""
    from reco import recommender
    fid = t["formula_id"]
    full = recommender.get_formula_row(conn, fid) or {}
    props = jparse(full.get("properties"), {})
    proc = jparse(full.get("process_params"), {})

    def _pv(k):
        v = proc.get(k)
        return v.get("value") if isinstance(v, dict) else v

    def _prop(k):
        v = props.get(k)
        return v.get("value") if isinstance(v, dict) else v

    bad = t["result"] != "PASS"
    owner = _formula_owner(conn, fid)
    who = f" · 实验员 {owner}" if owner else ""

    proc_bits = []
    r_v = _pv("R值")
    if r_v is not None:
        proc_bits.append(f"R={r_v}")
    for k, lab, unit in (("预聚温度", "预聚温度", "℃"), ("目标固含量", "固含量", "%"),
                         ("熟化时间", "熟化", "h")):
        v = _pv(k)
        if v is not None:
            proc_bits.append(f"{lab} {v}{unit}")
    proc_txt = " · ".join(proc_bits) if proc_bits else (t["process_route"] or "按标准工艺执行")

    prop_bits = []
    for _, name, unit in _METRICS:
        v = _prop(name)
        if v is not None:
            prop_bits.append(f"{name} {_fmt_qty(float(v), unit)}")
    prop_txt = " · ".join(prop_bits) if prop_bits else "详见测试报告"

    # 归因标签（失败卡：research_plan 失败记录；无则提示回填）
    tags = ""
    try:
        row = conn.execute(
            "SELECT failure_tags FROM research_plan WHERE status='failed' "
            "AND (components LIKE ? OR plan_id LIKE ?) LIMIT 1",
            (f"%{fid}%", f"%{fid}%")).fetchone()
        if row:
            tags = _fmt_failure_tags(row["failure_tags"])
    except Exception:
        pass
    cd_tags = "".join(f'<span class="cd-tag">{tag}</span>' for tag in tags.split("、")) if tags else ""

    if bad:
        head = (f'📄 失败案例 {fid} · {t["domain"]}/{t["material_system"]}'
                f'<span>{t["record_date"] or "日期未知"} 入库{who} · 已被排雷逻辑引用</span>')
        test_body = f'<b>实测 ✗ 未达标</b>：{prop_txt} —— {t["reason"]}'
        end_body = ((f'6 类归因标签：{cd_tags}' if cd_tags else '归因标签待回填（实验回填后自动打标）')
                    + '<br><b>排雷影响</b>：同主成分 / 同工艺的候选将自动标红「大概率不行」')
        conclusion = '结论：未达标，标记「大概率不行」→ 同主成分配方自动避让'
        theme = ""
    else:
        head = (f'📄 实验档案 {fid} · {t["domain"]}/{t["material_system"]}'
                f'<span>{t["record_date"] or "日期未知"} 入库{who} · 历史达标配方</span>')
        test_body = f'<b>实测 ✓ 达标</b>：{prop_txt}'
        end_body = ('实验记录已沉淀入库，成为推荐与排雷的依据'
                    '<br><b>复用价值</b>：同需求场景优先推荐本配方，直接复用已验证经验')
        conclusion = '结论：达标 ✓ · 经验已沉淀，可直接复用'
        theme = "gd"
    line_c = "#BFE3CD" if not bad else "#E2B3B3"
    txt_c = "#1E7A46" if not bad else "#B3261E"
    return (
        f'<div class="case-detail {theme}" style="margin-top:8px;">'
        f'<div class="cd-h">{head}</div>'
        f'<div class="tl {"tl-g" if not bad else ""}">'
        '<div class="tl-row"><div class="tl-dot"></div><div class="tl-date">配方设计</div>'
        f'<div class="tl-body"><b>{full.get("main_component") or t["material_system"]}</b>'
        f' · {t["process_route"]} · 需求匹配 {round(t["match"]*100)}%</div></div>'
        '<div class="tl-row"><div class="tl-dot"></div><div class="tl-date">小试打样</div>'
        f'<div class="tl-body">{proc_txt}</div></div>'
        '<div class="tl-row"><div class="tl-dot"></div><div class="tl-date">性能测试</div>'
        f'<div class="tl-body">{test_body}</div></div>'
        '<div class="tl-row"><div class="tl-dot"></div><div class="tl-date">归因入库</div>'
        f'<div class="tl-body">{end_body}</div></div>'
        '</div>'
        f'<div style="font-size:12px;font-weight:700;color:{txt_c};margin-top:8px;'
        f'border-top:1px dashed {line_c};padding-top:8px;">{conclusion}</div>'
        '</div>')


# ============================================================
# 页面 CSS（设计稿类名 + :has 锚点，全部经浏览器核实可用）
# ============================================================
def _A(cls):
    """锚点选择器：标记 div 所在的 markdown 元素容器（精确层级，不会误伤祖先容器）"""
    return 'div.element-container:has(> div.stMarkdown .' + cls + ')'


def _rule(sel, body):
    return sel + "{" + body + "}"


def _build_css():
    p = []
    a = p.append
    # ---- 标记锚点：折叠为 0 高（空 div 会被丢弃，标记必须带 ZWS） ----
    a(".mk{height:0!important;line-height:0!important;font-size:0!important;"
      "overflow:hidden!important;margin:0!important;}")
    a(_rule('div.element-container:has(> div.stMarkdown .mk)',
            "height:0;margin:0;overflow:hidden;"))
    # ---- 区块白卡（st.container 内容块，设计稿 .card） ----
    a(_rule('div[data-testid="stVerticalBlock"]:has(> div.element-container '
            '> div.stMarkdown .scmk)',
            "background:#fff;border:1px solid #D9E0E8;border-radius:10px;padding:14px 20px;"))
    # ---- 三步流程条 ----
    a(".wv-card{background:#fff;border:1px solid #D9E0E8;border-radius:10px;padding:14px 20px;margin:4px 0 0;}")
    a(".wv-steps{display:flex;align-items:center;}")
    a(".wv-step{flex:1;display:flex;align-items:center;gap:10px;}")
    a(".wv-step .no{width:28px;height:28px;border-radius:50%;background:#B9C4D0;color:#fff;"
      "font-weight:800;display:flex;align-items:center;justify-content:center;font-size:13px;flex-shrink:0;}")
    a(".wv-step.done .no{background:#1E7A46;}")
    a(".wv-step.now .no{background:#E8A33D;}")
    a(".wv-step .tt{font-size:13.5px;font-weight:700;color:#22303C;}")
    a(".wv-step .ds{font-size:11px;color:#7A8699;margin-top:2px;}")
    a(".wv-arrow{width:40px;text-align:center;color:#B9C4D0;font-size:16px;font-weight:800;flex-shrink:0;}")
    # ---- 区块标题 ----
    a(".sec-h2{display:flex;align-items:center;gap:8px;margin:22px 0 12px;}")
    a(".sec-h2 .bar{width:4px;height:16px;background:#1B3A5B;border-radius:2px;}")
    a(".sec-h2 .t{font-size:15px;font-weight:700;color:#1B3A5B;}")
    a(".sec-h2 .s{font-size:11.5px;color:#7A8699;margin-left:4px;}")
    # ---- 流转条 ----
    a(".flow{display:flex;align-items:center;gap:8px;background:#E8F1FA;border:1px solid #C4DCF2;"
      "border-radius:8px;padding:9px 16px;margin-top:12px;font-size:12.5px;color:#2E6DA4;}")
    a(".flow b{color:#1B3A5B;}")
    a(".flow .ok{margin-left:auto;color:#1E7A46;font-weight:800;font-size:12.5px;white-space:nowrap;}")
    a(".flow-done{background:#E6F4EC;border-color:#BFE3CD;color:#1E7A46;}")
    a(".flow-done b{color:#155724;}")
    # ---- ① 推荐卡片 ----
    a(".reco{border:1.5px solid #D9E0E8;border-radius:10px;padding:14px 18px;background:#fff;}")
    a(".reco.hasbtns{padding-bottom:64px;}")  # 卡底预留区：原生按钮行经负 margin 拉入
    a(".reco.picked{border-color:#E8A33D;background:#FFFBEF;box-shadow:0 0 0 2px rgba(232,163,61,.25);}")
    a(".reco.bad{border-color:#E28A8A;background:#FDF8F8;}")
    a(".reco .r1{display:flex;align-items:center;gap:8px;flex-wrap:wrap;}")
    a(".reco .r1 .id{font-size:14px;font-weight:800;color:#1B3A5B;}")
    a(".reco .r1 .pick{font-size:11px;font-weight:800;color:#B07C1F;background:#FFF0E0;"
      "border-radius:4px;padding:1px 8px;}")
    a(".tag{font-size:11px;font-weight:700;border-radius:4px;padding:1px 8px;white-space:nowrap;}")
    a(".tag-ok{background:#E6F4EC;color:#1E7A46;border:1px solid #BFE3CD;}")
    a(".tag-person{background:#E8F1FA;color:#2E6DA4;border:1px solid #C4DCF2;}")
    a(".tag-fail{background:#FDECEC;color:#B3261E;border:1px solid #E28A8A;}")
    a(".reco .r2{font-size:12.5px;color:#3A4756;margin-top:7px;line-height:1.75;}")
    a(".reco .r2 .m{color:#1E7A46;font-weight:700;}")
    a(".reco .r3{display:flex;align-items:center;gap:8px;margin-top:9px;flex-wrap:wrap;}")
    a(".reco .r3 .person{font-size:12px;color:#5B6B79;background:#F0F4F8;border-radius:14px;padding:3px 12px;}")
    a(".reco .r3 .person b{color:#2E6DA4;}")
    a(".reco .r3 .acts{margin-left:auto;display:flex;gap:8px;}")
    a(".acts2{display:inline-block;font-size:12px;font-weight:800;border-radius:6px;"
      "padding:6px 14px;white-space:nowrap;}")
    a(".acts2.pri{background:#1B3A5B;color:#fff;}")
    a(".acts2.done{background:#E8A33D;color:#16324F;}")
    # ---- 卡内按钮：拉入卡片底部预留区（紧随卡片之后的按钮行元素） ----
    a(_rule(_A("reco.hasbtns") + " + div", "margin-top:-58px;"))
    # 查看类按钮 = 白底描边（设计稿 .act）；代入/主操作 = 深蓝（.act.pri）
    for cls in ("reco.okb", "reco.bad"):
        a(_rule(_A(cls) + " + div .stButton button",
                "background:#fff;border:1px solid #B9C4D0;color:#3A4756;"))
        a(_rule(_A(cls) + " + div .stButton button:hover",
                "background:#F0F4F8;border-color:#9FB0C0;color:#3A4756;"))
        a(_rule(_A(cls) + " + div .stButton button:focus",
                "color:#3A4756;border-color:#B9C4D0;"))
    # PASS / FAIL 卡按钮行第 2 个按钮列 =「代入预测」主按钮深蓝
    # （st.columns 的 stHorizontalBlock 是锚点的直接下一兄弟 div，无 element-container 包裹）
    _pri = "background:#1B3A5B;border-color:#1B3A5B;color:#fff;"
    _pri_h = "background:#24466B;border-color:#24466B;color:#fff;"
    for _card in ("reco.okb", "reco.bad"):
        for _sfx in (' + div > div:nth-child(3)',
                     ' + div[data-testid="stHorizontalBlock"] > div:nth-child(3)',
                     ' + div [data-testid="stHorizontalBlock"] > div:nth-child(3)'):
            a(_rule(_A(_card) + _sfx + " .stButton button", _pri))
            a(_rule(_A(_card) + _sfx + " .stButton button:hover", _pri_h))
            a(_rule(_A(_card) + _sfx + " .stButton button:focus", _pri))
    # ---- 需求栏（设计稿 req-bar 浅灰圆角条） ----
    bar = "background:#F7F9FC;border:1px solid #E2E8F0;border-radius:8px;padding:8px 14px 10px;"
    a(_rule(_A("mk-req") + ' + div[data-testid="stHorizontalBlock"]', bar))
    a(_rule(_A("mk-req") + ' + div [data-testid="stHorizontalBlock"]', bar))
    # ---- 预测栏（设计稿 pred-bar + 琥珀色主按钮） ----
    pbar = "background:#F4F7FA;border:1px solid #E2E8F0;border-radius:8px;padding:10px 16px;"
    a(_rule(_A("mk-pred") + ' + div[data-testid="stHorizontalBlock"]', pbar))
    a(_rule(_A("mk-pred") + ' + div [data-testid="stHorizontalBlock"]', pbar))
    a(_rule(_A("mk-pred") + " + div .stButton button",
            "background:#E8A33D;border-color:#E8A33D;color:#16324F;font-weight:800;"))
    a(_rule(_A("mk-pred") + " + div .stButton button:hover",
            "background:#D6952C;border-color:#D6952C;color:#16324F;"))
    a(_rule(_A("mk-pred") + " + div .stButton button:focus",
            "color:#16324F;border-color:#B07C1F;"))
    # ---- 参数盒（设计稿 .param：每格浅灰圆角盒） ----
    pbox = "background:#F7F9FC;border:1px solid #E2E8F0;border-radius:8px;padding:10px 12px;"
    a(_rule(_A("mk-pa") + ' + div [data-testid="stColumn"]', pbox))
    a(_rule(_A("mk-pb") + ' + div [data-testid="stColumn"]', pbox))
    # ---- ② 参数来源标签（设计稿 .src-tag） ----
    a(".src-tag{display:inline-flex;align-items:center;gap:6px;background:#F0F4F8;"
      "border:1px solid #D9E0E8;border-radius:6px;padding:6px 12px;font-size:12px;"
      "color:#5B6B79;margin-bottom:10px;}")
    a(".src-tag b{color:#2E6DA4;}")
    # ---- 「查看详情」实验档案时间线（推荐卡下展开；达标绿色 gd / 失败红色） ----
    a(".case-detail{margin-top:10px;border:1px dashed #E28A8A;background:#FDF5F5;border-radius:8px;padding:12px 16px;}")
    a(".case-detail .cd-h{font-size:12.5px;font-weight:800;color:#B3261E;margin-bottom:8px;}")
    a(".case-detail .cd-h span{font-weight:400;color:#7A8699;font-size:11.5px;margin-left:6px;}")
    a(".cd-tag{display:inline-block;font-size:11px;font-weight:700;background:#FDECEC;color:#B3261E;"
      "border:1px solid #E28A8A;border-radius:4px;padding:1px 8px;margin:2px 6px 0 0;}")
    a(".tl{display:flex;flex-direction:column;gap:0;}")
    a(".tl-row{display:flex;gap:12px;position:relative;padding-bottom:10px;}")
    a('.tl-row::before{content:"";position:absolute;left:5px;top:14px;bottom:0;width:1.5px;background:#E2B3B3;}')
    a(".tl-row:last-child::before{display:none;}")
    a(".tl-dot{width:12px;height:12px;border-radius:50%;background:#B3261E;flex-shrink:0;margin-top:3px;z-index:1;}")
    a(".tl-date{width:52px;font-size:11.5px;color:#7A8699;flex-shrink:0;padding-top:1px;font-weight:700;}")
    a(".tl-body{font-size:12px;color:#3A4756;line-height:1.6;}")
    a(".tl-body b{color:#22303C;}")
    # 达标卡（绿色主题时间线）
    a(".case-detail.gd{border-color:#BFE3CD;background:#F4FAF6;}")
    a(".case-detail.gd .cd-h{color:#1E7A46;}")
    a(".case-detail.gd .cd-h span{color:#7A8699;}")
    a(".tl-g .tl-row::before{background:#BFE3CD;}")
    a(".tl-g .tl-dot{background:#1E7A46;}")
    # ---- ② 候选配方卡（5 列 = 原生列容器经 :has 渲染；1.12 列 testid 是 column） ----
    for cls, bd, bg in (("pd-ok", "#7FBF9B", "#F0F7F2"),
                        ("pd-bad", "#E28A8A", "#FDF0F0"),
                        ("pd-done", "#E8A33D", "#FFFBEF")):
        shadow = "box-shadow:0 0 0 2px rgba(232,163,61,.2);" if cls == "pd-done" else ""
        a(_rule('div[data-testid="column"]:has(.' + cls + ")",
                "border:1.5px solid " + bd + ";background:" + bg + ";" + shadow +
                "border-radius:10px;padding:10px 14px;"))
    a(_rule('div[data-testid="column"]:has(.pd-card) .stButton button',
            "font-size:11.5px;padding:5px 10px;border-radius:5px;"))
    a(_rule('div[data-testid="column"]:has(.pd-card) .stButton button:hover',
            "background:#24466B;border-color:#24466B;color:#fff;"))
    a(".pd-hd{display:flex;align-items:center;gap:6px;flex-wrap:wrap;}")
    a(".pd-bd{display:inline-block;font-size:10.5px;font-weight:800;"
      "border-radius:4px;padding:2px 8px;margin-left:auto;white-space:nowrap;}")
    a(".pd-pp{font-size:11px;color:#5B6B79;margin-top:6px;line-height:1.6;}")
    a(".pd-rs{font-size:12px;color:#22303C;margin-top:6px;}")
    a(".pd-note{font-size:10.5px;line-height:1.55;margin-top:5px;"
      'font-family:"Microsoft YaHei","PingFang SC",sans-serif;}')
    a(".pd-note.good{color:#1E7A46;}")
    a(".pd-note.bad{color:#B3261E;}")
    # 卡内字段标签（配方：/ 预测结果：/ 说明：）
    a(".pd-lb{font-weight:700;color:#3A4756;}")
    a("div.pd-lb{font-size:10.5px;margin-top:6px;}")
    # 卡内文字防溢出（长编号/公式断行）
    a(".pd-pp,.pd-rs,.pd-note{word-break:break-word;overflow-wrap:anywhere;}")
    # 说明折叠（>2 条时收进 <details>）
    a('.pd-more summary{font-size:10.5px;color:#2E6DA4;cursor:pointer;margin-top:4px;list-style:none;'
      'font-family:"Microsoft YaHei","PingFang SC",sans-serif;}')
    a(".pd-more summary::-webkit-details-marker{display:none;}")
    a(".pd-more[open] summary{color:#7A8699;}")
    # 卡片同行等高 + 「按此配方立项」贴卡底对齐（1.12：column > flex容器 > stVerticalBlock > element-container）
    a(_rule('div[data-testid="stHorizontalBlock"]:has(.pd-card)', "align-items:stretch;"))
    a(_rule('div[data-testid="column"]:has(.pd-card)',
            "display:flex;flex-direction:column;overflow:hidden;"))
    a(_rule('div[data-testid="column"]:has(.pd-card) [data-testid="stVerticalBlock"]',
            "flex:1 1 auto;display:flex;flex-direction:column;"))
    a(_rule('div[data-testid="column"]:has(.pd-card) .element-container:has(.stButton)',
            "flex:1 1 0%;display:flex;flex-direction:column;justify-content:flex-end;padding-top:8px;"))
    # ---- 节省条 ----
    a(".save-bar{display:flex;align-items:center;gap:10px;margin-top:14px;background:#16324F;color:#fff;"
      "border-radius:8px;padding:12px 18px;flex-wrap:wrap;}")
    a(".save-bar .big{font-size:15px;font-weight:800;color:#FFD98A;}")
    a(".save-bar .sub{font-size:12px;opacity:.9;}")
    a(".save-bar .sp{margin-left:auto;font-size:12px;font-weight:700;color:#FFD98A;white-space:nowrap;}")
    # ---- ③ 研究计划卡片 ----
    a(".ov{display:flex;gap:10px;margin-top:8px;flex-wrap:wrap;}")
    a(".ov-item{flex:1;min-width:130px;background:#F7F9FC;border:1px solid #E2E8F0;border-radius:8px;"
      "padding:10px 14px;text-align:center;}")
    a(".ov-item .v{font-size:20px;font-weight:800;color:#1B3A5B;}")
    a(".ov-item .l{font-size:11px;color:#7A8699;margin-top:2px;}")
    a(".ov-item.g .v{color:#1E7A46;}.ov-item.r .v{color:#B3261E;}.ov-item.y .v{color:#B07C1F;}")
    a(".plan-list{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-top:12px;}")
    a(".p-card{border:1.5px solid #D9E0E8;border-radius:10px;padding:14px 16px;background:#fff;}")
    a(".p-card.run{border-color:#2E6DA4;}")
    a(".p-card .p1{display:flex;align-items:center;gap:8px;flex-wrap:wrap;}")
    a(".p-card .p1 .nm{font-size:13px;font-weight:800;color:#1B3A5B;}")
    a(".p-card .p1 .src{font-size:10px;font-weight:700;color:#B07C1F;background:#FFF0E0;"
      "border-radius:3px;padding:1px 6px;}")
    a('.p-card .p1 .st{margin-left:auto;font-size:10.5px;font-weight:700;border-radius:10px;'
      "padding:2px 10px;white-space:nowrap;}")
    a(".st-run{background:#E8F1FA;color:#2E6DA4;}.st-wait{background:#F0F4F8;color:#5B6B79;}")
    a(".st-done{background:#E6F4EC;color:#1E7A46;}")
    a(".st-done2{background:#E6F4EC;color:#1E7A46;}")
    a(".p-card .p2{font-size:12px;color:#5B6B79;margin-top:8px;line-height:1.7;}")
    a(".p-card .p3{display:flex;align-items:center;gap:6px;margin-top:10px;}")
    a('.p-card .p3 .who{font-size:11px;color:#7A8699;background:#F0F4F8;border-radius:12px;padding:2px 10px;}')
    a(".p-card .p3 .rate{margin-left:auto;font-size:13px;font-weight:800;color:#1E7A46;}")
    a(".prog{height:6px;background:#EDF1F5;border-radius:3px;margin-top:8px;overflow:hidden;}")
    a(".prog i{display:block;height:100%;background:#2E6DA4;border-radius:3px;}")
    a(".prog i.r{background:#E28A8A;}")
    a(".prog i.g{background:#1E7A46;}")
    a(".p-card .p4{font-size:11px;color:#8A97A5;margin-top:5px;line-height:1.6;}")
    # ---- 数据飞轮 ----
    a(".flywheel{margin-top:16px;background:linear-gradient(135deg,#16324F,#1B3A5B);border-radius:12px;"
      "padding:20px 24px;color:#fff;display:flex;align-items:center;gap:20px;flex-wrap:wrap;}")
    a(".flywheel .fw-t{font-size:14px;font-weight:800;letter-spacing:.5px;white-space:nowrap;}")
    a(".flywheel .fw-t small{display:block;font-size:11px;font-weight:400;color:#b8c4dc;margin-top:4px;}")
    a(".fw-chain{flex:1;display:flex;align-items:center;gap:6px;flex-wrap:wrap;min-width:520px;}")
    a(".fw-node{background:rgba(255,255,255,.1);border:1px solid rgba(255,255,255,.3);border-radius:8px;"
      "padding:8px 12px;font-size:12px;text-align:center;line-height:1.5;}")
    a(".fw-node b{color:#FFD98A;display:block;font-size:13px;}")
    a(".fw-node.hl{background:#E8A33D;border-color:#E8A33D;color:#16324F;}")
    a(".fw-node.hl b{color:#16324F;}")
    a(".fw-arrow{color:#E8A33D;font-weight:800;font-size:14px;}")
    a(".fw-loop{font-size:11.5px;color:#FFD98A;border:1px dashed #E8A33D;border-radius:20px;"
      "padding:4px 12px;white-space:nowrap;}")
    # ---- 原生按钮统一深蓝实心（查询/立项/模拟执行等） ----
    a('.stButton button{background:#1B3A5B;color:#fff;border:1px solid #1B3A5B;border-radius:6px;'
      'padding:8px 20px;font-weight:700;font-size:13px;width:100%;'
      'font-family:"Microsoft YaHei","PingFang SC",sans-serif;transition:all .15s;}')
    a('div[data-testid="stHorizontalBlock"]{gap:10px;}')
    a('.stButton button:hover{background:#24466B;border-color:#24466B;color:#fff;}')
    a('.stButton button:active{transform:translateY(1px);}')
    a('.stButton button:focus{color:#fff;border-color:#E8A33D;}')
    a('.stSelectbox label,.stSlider label,.stButton label'
      '{font-family:"Microsoft YaHei","PingFang SC",sans-serif;}')
    return "<style>" + "".join(p) + "</style>"


_PAGE_CSS = _build_css()


def _sec_h(title, sub):
    ui.html(f'<div class="sec-h2"><div class="bar"></div><div class="t">{title}</div>'
            f'<div class="s">{sub}</div></div>')


def _flow_bar(main_html, ok_text, done=False):
    cls = "flow flow-done" if done else "flow"
    ui.html(f'<div class="{cls}">{main_html}<span class="ok">✓ {ok_text}</span></div>')


# ============================================================
# 三步流程条（白卡包裹；状态随操作推进）
# ============================================================
def _steps_bar():
    s1 = bool(st.session_state.get("reco_top"))
    s2 = bool(st.session_state.get("pd_last_pred"))
    c1 = "done" if s1 else "now"
    c2 = "done" if s2 else ("now" if s1 else "")
    c3 = "now" if s2 else ""
    n1 = "✓" if s1 else "1"
    n2 = "✓" if s2 else "2"
    ui.html(
        '<div class="wv-card"><div class="wv-steps">'
        f'<div class="wv-step {c1}"><div class="no">{n1}</div><div>'
        '<div class="tt">① 配方推荐</div>'
        '<div class="ds">找到做过类似配方的历史记录</div></div></div>'
        '<div class="wv-arrow">›</div>'
        f'<div class="wv-step {c2}"><div class="no">{n2}</div><div>'
        '<div class="tt">② 性能预测 · 排雷</div>'
        '<div class="ds">先标出大概率不行的，少做实验</div></div></div>'
        '<div class="wv-arrow">›</div>'
        f'<div class="wv-step {c3}"><div class="no">3</div><div>'
        '<div class="tt">③ 研究计划</div>'
        '<div class="ds">排期 → 执行 → 结果回填</div></div></div>'
        '</div></div>')


# ============================================================
# 步骤① 配方推荐（卡片化）：客户需求 → 检索历史配方 Top5 → 代入预测
# ============================================================
def _reco_block(conn, cfg):
    _sec_h("① 配方推荐", "第 1 步：输入客户需求，找出「历史上做过的」配方")

    from reco import recommender
    reqs = recommender.load_requirements(conn)
    if reqs.empty:
        ui.html('<div style="color:#B3475A;font-size:13px;">需求库为空，无法推荐。</div>')
        return ""

    ui.html(f'<div class="mk scmk">{_ZWS}</div>')
    with st.container():
        # 需求栏（设计稿 req-bar：锚点 + :has 把原生控件行渲染为浅灰圆角条）
        ui.html(f'<div class="mk mk-req">{_ZWS}</div>')
        c_sel, c_btn = st.columns([4, 1.2])
        with c_sel:
            idx = st.selectbox(
                "客户需求",
                range(len(reqs)),
                format_func=lambda i: reqs.iloc[i]["label"],
                key="reco_req")
        with c_btn:
            ui.html(f'<div style="height:24px;line-height:0;font-size:0;">{_ZWS}</div>')
            go = st.button("查询最接近的 Top5", key="reco_go")

        if go:
            req_row = reqs.iloc[idx].to_dict()
            with st.spinner("正在检索 636 条历史配方并用 ML 模型排序 ..."):
                top = recommender.recommend(conn, req_row, top_k=5)
            st.session_state["reco_top"] = top
            st.session_state["reco_req_brief"] = reqs.iloc[idx]["label"]
            st.session_state["reco_req_id"] = str(req_row.get("req_id") or "")

            def _f(v):
                try:
                    import math
                    f = float(v)
                    return None if math.isnan(f) else f
                except (TypeError, ValueError):
                    return None
            # 存需求三项指标（推荐卡 r2 的「实测 vs 需求」对比数据源）
            st.session_state["reco_req_row"] = {
                "peel_req": _f(req_row.get("peel_req")),
                "hydrolysis_req": _f(req_row.get("hydrolysis_req")),
                "abrasion_req": _f(req_row.get("abrasion_req")),
            }

        top = st.session_state.get("reco_top")
        req_brief = st.session_state.get("reco_req_brief", "")
        if not top:
            ui.html('<div style="font-size:12px;color:#8A97A5;background:#F7F9FC;'
                    'border:1px dashed #C9D4DF;border-radius:8px;padding:12px 16px;margin-top:12px;">'
                    '▲ 选择一条需求后点击「查询最接近的 Top5」。系统优先推荐<b style="color:#1E7A46;">历史已达标</b>配方，'
                    '避免重复实验。首次点击需几秒训练 ML 模型。</div>')
            return req_brief
        applied = st.session_state.get("pd_applied")

        # ---------- 推荐卡片（按钮行经负 margin 拉入卡底预留区，视觉在卡内） ----------
        for i, t in enumerate(top):
            picked = (applied == t["formula_id"])
            hasbtns = not picked
            res_tag = ('<span class="tag tag-ok">历史达标 ✓</span>' if t["result"] == "PASS"
                       else '<span class="tag tag-fail">历史未达标 ✗</span>')
            pick_tag = '<span class="pick">已选中</span>' if picked else ""
            cls = "reco"
            if picked:
                cls += " picked"
            if t["result"] != "PASS":
                cls += " bad"
            if hasbtns:
                cls += " hasbtns"
                if t["result"] == "PASS":
                    cls += " okb"
            # r3 右侧状态标记（设计稿：选中=深蓝）
            acts = '<span class="acts2 pri">✓ 已代入预测</span>' if picked else ""
            ui.html(
                f'<div class="{cls}">'
                f'<div class="r1"><span class="id">配方 {t["formula_id"]}</span>{pick_tag}{res_tag}'
                f'<span class="tag tag-person">{t["domain"]}</span>'
                f'<span class="tag tag-person">{t["material_system"]}</span></div>'
                f'<div class="r2">{_r2_html(conn, t)}</div>'
                f'<div class="r3"><span class="person">{_person_html(conn, t)}</span>'
                f'<span class="acts">{acts}</span></div>'
                + (_record_bar(conn, t) if picked else "")
                + '</div>')
            # 卡内按钮行（右对齐）：「查看详情」+「代入预测」（达标/未达标均可代入，微调后预测）
            if hasbtns:
                _, b1, b2 = st.columns([2.9, 1.15, 1.15])
                with b1:
                    if st.button("查看详情", key=f"reco_exp_{i}",
                                 help="在下方展开该配方的完整实验时间线"
                                      "（配方设计 → 小试打样 → 性能测试 → 结论入库）"):
                        _k = f"exp_open_{t['formula_id']}"
                        st.session_state[_k] = not st.session_state.get(_k, False)
                with b2:
                    if st.button("代入预测", key=f"reco_pick_{i}",
                                 help="把该历史配方的真实参数填入步骤②的性能预测表单"):
                        _do_apply_pred(conn, t)
            # 「查看详情」展开：卡下实验档案时间线（达标绿色 / 失败红色）
            if st.session_state.get(f"exp_open_{t['formula_id']}") and not picked:
                ui.html(_exp_timeline(conn, t))
        return req_brief


def _do_apply_pred(conn, item):
    """把推荐配方的真实参数写入步骤②预测表单（含超范围裁剪、步长对齐与选项扩充）。
    注意：本页步骤①先于步骤②渲染，执行时 pd_* 控件尚未实例化，session_state 赋值合法。"""
    from reco import recommender
    row = recommender.get_formula_row(conn, item["formula_id"])
    if not row:
        return
    feats = recommender.formula_features(row)

    def _set_select(key, base_opts, extra_key, value):
        if value is None or value == "":
            return
        value = str(value)
        if value not in base_opts:
            extra = st.session_state.get(extra_key) or []
            if value not in extra:
                extra = extra + [value]
            st.session_state[extra_key] = extra
        st.session_state[key] = value

    def _clip(v, lo, hi, default, step=0.01):
        try:
            x = min(max(float(v), lo), hi)
            # 对齐 slider 步长网格，避免 Streamlit 赋值报错
            steps = round((x - lo) / step)
            return round(lo + steps * step, 6)
        except (TypeError, ValueError):
            return default

    _set_select("pd_polyol", _MULTIDIOL_OPTS, "pd_polyol_extra", feats.get("多元醇类型"))
    _set_select("pd_iso", _ISO_OPTS, "pd_iso_extra", feats.get("异氰酸酯类型"))
    _set_select("pd_chain", _CHAIN_OPTS, "pd_chain_extra", feats.get("扩链剂类型"))
    _set_select("pd_solvent", _SOLVENT_OPTS, "pd_solvent_extra", feats.get("溶剂体系"))
    st.session_state["pd_r"] = _clip(feats.get("NCO/OH摩尔比R"), 1.0, 2.2, 1.35, 0.01)
    st.session_state["pd_polyol_amt"] = _clip(feats.get("多元醇用量(份)"), 60.0, 120.0, 100.0, 1.0)
    st.session_state["pd_chain_amt"] = _clip(feats.get("扩链剂用量(份)"), 2.0, 10.0, 5.8, 0.1)
    st.session_state["pd_solid"] = _clip(feats.get("目标固含量(%)"), 30.0, 60.0, 45.0, 0.5)
    st.session_state["pd_applied"] = item["formula_id"]
    # 立即重跑：本次运行中推荐卡先于按钮处理器渲染，须重跑才能显示「已选中/已代入预测」态
    st.experimental_rerun()


# ============================================================
# 候选配方（性能预测的每次结果累积为候选清单）：构造、说明、卡片渲染、立项
# ============================================================
def _short_mat(name):
    """聚四氢呋喃醚二醇(PTMEG-2000) -> PTMEG-2000（无括号回退原名）"""
    m = re.search(r"[（(]([^（）()]+)[）)]", str(name or ""))
    return m.group(1) if m else str(name or "")


def _sys_route(solvent):
    """溶剂体系 -> (材料体系, 工艺路线) 兜底映射（无来源配方时）"""
    solvent = str(solvent or "")
    if solvent == "去离子水":
        return "水性聚氨酯", "水性成型"
    if solvent.startswith("无"):
        return "无溶剂聚氨酯", "熔融成型"
    return "溶剂型聚氨酯", "湿法成型"


def _params_from(p):
    """16 特征 dict / 表单值 -> 立项用参数快照（8 项）"""
    return {
        "polyol": p.get("多元醇类型"), "iso": p.get("异氰酸酯类型"),
        "chain": p.get("扩链剂类型"), "solvent": p.get("溶剂体系"),
        "r": p.get("NCO/OH摩尔比R"), "polyol_amt": p.get("多元醇用量(份)"),
        "chain_amt": p.get("扩链剂用量(份)"), "solid": p.get("目标固含量(%)"),
    }


def _new_rec(conn, src_label, fid, params, mod, prob, hard, src_t=None):
    """构造候选配方记录并放入历史（最新在上），返回 rec。
    说明（好坏都给）：
    - 正面 notes：来源配方历史达标 / ML 达标概率 ≥50% / 排雷规则扫描通过；
    - 风险 reasons：① 来源配方历史未达标 ② ML 达标概率 <50% ③ 与失败案例不相容冲突。
    引用库内数据时注明出处（历史配方库 EXP 编号 / 失败案例库）。"""
    from plan import engine
    reasons, notes = [], []
    if src_t is not None and src_t.get("result") != "PASS":
        reasons.append(f"来源配方 {src_t['formula_id']} 历史实测未达标：{_short(src_t['reason'], 56)}"
                       f"（出处：历史配方库 {src_t['formula_id']}）")
    if prob is not None and prob < 0.5:
        reasons.append(f"ML 模型达标概率仅 {round(prob*100)}%，低于 50% 经验阈值")
    sys_fb, route_fb = _sys_route(params.get("solvent"))
    conflict = engine.find_conflict(conn, {
        "material_system": (src_t or {}).get("material_system") or sys_fb,
        "target_properties": st.session_state.get("reco_req_brief", ""),
        "components": [{"name": params.get("polyol")},
                       {"name": params.get("iso")},
                       {"name": params.get("chain")}],
    })
    if conflict:
        reasons.append(conflict)
    else:
        notes.append("已通过库内失败案例排雷规则扫描，无不兼容组合（出处：失败案例库）")
    if src_t is not None and src_t.get("result") == "PASS":
        notes.append(f"来源配方 {src_t['formula_id']} 历史实测达标：{_short(src_t['reason'], 48)}"
                     f"（出处：历史配方库 {src_t['formula_id']}）")
    if prob is not None and prob >= 0.5:
        notes.append(f"ML 模型预测达标概率 {round(prob*100)}%，高于 50% 经验阈值"
                     f"（出处：配方-性能预测模型，R² 0.899）")
    seq = st.session_state.get("pd_seq", 0) + 1
    st.session_state["pd_seq"] = seq
    rec = {
        "uid": f"p{seq}", "no": seq, "src_label": src_label, "fid": fid,
        "params": params, "mod": mod, "prob": prob, "hard": hard,
        "risk": bool(reasons), "reasons": reasons, "notes": notes,
        "ts": datetime.datetime.now().strftime("%H:%M"),
        "material_system": (src_t or {}).get("material_system") or sys_fb,
        "domain": (src_t or {}).get("domain") or "革用树脂",
        "process_route": (src_t or {}).get("process_route") or route_fb,
    }
    st.session_state["pred_history"] = [rec] + (st.session_state.get("pred_history") or [])
    return rec


def _cand_id(rec):
    """候选配方编号：CAND-001"""
    return f"CAND-{rec['no']:03d}"


def _pred_card_html(rec, plan_id):
    """候选配方卡内容（外框由 stColumn 容器经 :has 渲染为设计稿卡片样式）。
    结构：候选配方编号 + 状态徽章 / 配方内容 / 模型预测结果 / 说明（好坏都有，注明出处）/ 立项按钮。"""
    p = rec["params"]
    if plan_id:
        cls = "pd-done"
        badge = f'<span class="pd-bd" style="background:#E8A33D;color:#16324F;">✓ 已立项 {plan_id}</span>'
    elif rec["risk"]:
        cls = "pd-bad"
        badge = ('<span class="pd-bd" style="background:#FDECEC;color:#B3261E;'
                 'border:1px solid #E28A8A;">⚠ 大概率不行</span>')
    else:
        cls = "pd-ok"
        badge = ('<span class="pd-bd" style="background:#E6F4EC;color:#1E7A46;'
                 'border:1px solid #BFE3CD;">✓ 建议做</span>')
    prob_v = rec["prob"] or 0
    prob_c = "#1E7A46" if prob_v >= 0.5 else "#B3261E"
    params_txt = (f'R={p["r"]:g} · {_short_mat(p["polyol"])} + {p["iso"]} · '
                  f'{p["chain"]} {p["chain_amt"]:g}phr · {p["solvent"]} · 固含量 {p["solid"]:g}%')
    # 说明：好卡正面说明（绿色）；坏卡红色展示全部判断依据（注明出处）。
    # 超过 2 条折叠：默认显示前 2 条，其余收进「展开其余 N 条」，避免文字撑出卡片。
    if rec["risk"]:
        items, sign, cls_n = rec["reasons"], "✗", "bad"
    else:
        items, sign, cls_n = rec["notes"], "✓", "good"
    note_html = "".join(f'<div class="pd-note {cls_n}">{sign} {t}</div>' for t in items[:2])
    if len(items) > 2:
        rest = "".join(f'<div class="pd-note {cls_n}">{sign} {t}</div>' for t in items[2:])
        note_html += (f'<details class="pd-more"><summary>▸ 展开其余 {len(items) - 2} 条</summary>'
                      f'{rest}</details>')
    label_html = '<div class="pd-lb">说明：</div>' if items else ''
    return (
        f'<div class="pd-card {cls}">'
        f'<div class="pd-hd"><span style="font-size:12.5px;font-weight:800;color:#1B3A5B;">'
        f'{_cand_id(rec)}</span>{badge}</div>'
        f'<div class="pd-pp"><b class="pd-lb">配方：</b>{params_txt}</div>'
        f'<div class="pd-rs"><b class="pd-lb">预测结果：</b>模量 <b>{round(rec["mod"], 1)}</b> MPa（{rec["hard"]}）· '
        f'达标概率 <b style="color:{prob_c};">{round(prob_v*100)}%</b></div>'
        f'{label_html}{note_html}'
        f'</div>')


def _pred_history_block(conn, cfg, req_brief):
    """步骤②候选配方清单：5 列卡片、最新在上，最多 3 行（15 张），其余折叠。
    每张卡：候选配方编号 / 配方内容 / 模型预测结果 / 说明（注明出处）/ 立项按钮。"""
    history = st.session_state.get("pred_history") or []
    ui.html('<div style="display:flex;align-items:baseline;gap:8px;margin:18px 0 2px;">'
            '<div style="font-size:13.5px;font-weight:800;color:#1B3A5B;">📋 候选配方</div>'
            f'<div style="font-size:11.5px;color:#7A8699;">累计 {len(history)} 条 · 最新在上 · '
            '好坏都有说明（引用库内数据注明出处）；确认可行可直接立项</div></div>')
    if not history:
        ui.html('<div style="font-size:11.5px;color:#8A97A5;background:#F7F9FB;'
                'border:1px dashed #C9D4DF;border-radius:8px;padding:10px 14px;">'
                '还没有候选配方：在步骤①点击「代入预测」代入历史配方参数（可微调），'
                '再点「▶ 开始预测」，每次预测结果都会作为候选配方累积在这里。</div>')
        return
    created = st.session_state.get("pred_created") or {}

    def _grid(items):
        for row_start in range(0, len(items), 5):
            cols = st.columns(5)
            for j, rec in enumerate(items[row_start:row_start + 5]):
                with cols[j]:
                    ui.html(_pred_card_html(rec, created.get(rec["uid"])))
                    if rec["uid"] not in created:
                        if st.button("按此配方立项", key=f"pd_go_{rec['uid']}",
                                     help="以该候选配方注册研究计划（PL-R 编号），自动进入步骤③队列"):
                            _do_pred_plan(conn, cfg, rec, req_brief)

    show, rest = history[:15], history[15:]
    _grid(show)
    if rest:
        with st.expander(f"▾ 展开更早的 {len(rest)} 条候选配方（共 {len(history)} 条）"):
            _grid(rest)


def _do_pred_plan(conn, cfg, rec, req_brief):
    """按预测记录参数立项 -> PL-R（卡面转「已立项」）。"""
    from plan import engine
    plan_id, rate, conf = engine.create_from_params(
        conn, cfg, rec, req_brief,
        source_note=(f"来源：性能预测（{rec['src_label']} · 模量 {round(rec['mod'],1)} MPa"
                     f" · 达标概率 {round((rec['prob'] or 0)*100)}%）"))
    created = st.session_state.setdefault("pred_created", {})
    created[rec["uid"]] = plan_id
    st.session_state["plan_created"] = (
        f"{plan_id}（预测参数立项，预测成功率 {round(rate*100,1)}% / {conf}）")
    st.session_state["plan_logs"] = (
        [f"预测立项：{plan_id} ← {rec['src_label']}"
         f"（R={rec['params'].get('r'):g}）预测成功率 {round(rate*100,1)}%"]
        + st.session_state.get("plan_logs", []))[:30]
    st.experimental_rerun()


# ============================================================
# 步骤② 性能预测（参数表单 + 候选配方清单）
# ============================================================
_MULTIDIOL_OPTS = [
    "聚四氢呋喃醚二醇(PTMEG-2000)", "聚己二酸乙二醇酯二醇(PEA-2000)",
    "聚己二酸-1,4-丁二醇酯二醇(PBA-2000)", "聚丙二醇(PPG-2000)",
    "聚己内酯二醇(PCL-2000)", "聚碳酸酯二醇(PCDL-2000)",
]
_ISO_OPTS = ["MDI", "IPDI", "H12MDI", "HDI", "TDI-80"]
_CHAIN_OPTS = ["BDO", "EG", "HDO", "EDA"]
_SOLVENT_OPTS = ["DMF", "DMF/丁酮=7:3", "DMF/丁酮=6:4", "DMF/甲苯=8:2", "去离子水", "无(熔融法)"]


def _merged_opts(key, base):
    """基础选项 + 代入配方时动态加入的额外选项（保序去重）。"""
    extra = st.session_state.get(key) or []
    seen, out = set(), []
    for v in list(base) + list(extra):
        if v not in seen:
            seen.add(v)
            out.append(v)
    return out


def _prediction_demo(conn, cfg, req_brief):
    _sec_h("② 性能预测 · 排雷筛选", "第 3 步：点击「开始预测」，系统先标出「大概率不行」的")

    applied = st.session_state.get("pd_applied")
    ui.html(f'<div class="mk scmk">{_ZWS}</div>')
    with st.container():
        if applied:
            owner = _formula_owner(conn, applied)
            who = f"（{owner}）" if owner else ""
            ui.html(f'<div class="src-tag">参数来源：<b>{applied}{who}（历史配方真实参数）</b> · 可修改后预测</div>')
        else:
            ui.html('<div class="src-tag">参数来源：<b>手动输入</b> · 也可在步骤①点击「代入预测」自动填入</div>')

        # 参数区（每格浅灰盒，设计稿 .param）：第一行 4 个下拉框（类型 + 溶剂体系）
        ui.html(f'<div class="mk mk-pa">{_ZWS}</div>')
        r1a, r1b, r1c, r1d = st.columns(4)
        with r1a:
            polyol = st.selectbox("多元醇类型", _merged_opts("pd_polyol_extra", _MULTIDIOL_OPTS),
                                  key="pd_polyol")
        with r1b:
            iso = st.selectbox("异氰酸酯类型", _merged_opts("pd_iso_extra", _ISO_OPTS),
                               key="pd_iso")
        with r1c:
            chain = st.selectbox("扩链剂类型", _merged_opts("pd_chain_extra", _CHAIN_OPTS),
                                 key="pd_chain")
        with r1d:
            if "pd_solvent" not in st.session_state:
                st.session_state["pd_solvent"] = "DMF"
            solvent = st.selectbox("溶剂体系", _merged_opts("pd_solvent_extra", _SOLVENT_OPTS),
                                   key="pd_solvent")
        # 第二行 R 值 + 用量/固含量（slider）
        ui.html(f'<div class="mk mk-pb">{_ZWS}</div>')
        r2a, r2b, r2c, r2d = st.columns(4)
        with r2a:
            # 「默认值」只在缺失时初始化；控件本身不传 value，避免与 Session State 赋值冲突
            if "pd_r" not in st.session_state:
                st.session_state["pd_r"] = 1.35
            r_val = st.slider("NCO/OH 摩尔比 R（越大越硬）", 1.0, 2.2, step=0.01, key="pd_r")
        with r2b:
            if "pd_polyol_amt" not in st.session_state:
                st.session_state["pd_polyol_amt"] = 100.0
            polyol_amt = st.slider("多元醇用量（份）", 60.0, 120.0, step=1.0, key="pd_polyol_amt")
        with r2c:
            if "pd_chain_amt" not in st.session_state:
                st.session_state["pd_chain_amt"] = 5.8
            chain_amt = st.slider("扩链剂用量（phr）", 2.0, 10.0, step=0.1, key="pd_chain_amt")
        with r2d:
            if "pd_solid" not in st.session_state:
                st.session_state["pd_solid"] = 45.0
            solid = st.slider("目标固含量（%）", 30.0, 60.0, step=0.5, key="pd_solid")

        # 预测栏（设计稿 pred-bar：琥珀主按钮 + 灰条）
        ui.html(f'<div class="mk mk-pred">{_ZWS}</div>')
        c_b, c_t = st.columns([1, 3])
        with c_b:
            clicked = st.button("▶ 开始预测", key="btn_pred")
        with c_t:
            ui.html('<div class="pred-tip" style="padding-top:9px;">基于 636 条历史实验数据 + ML 模型，'
                    '约 3 秒出结果（首次需几秒训练模型）</div>')

        if clicked:
            from ml.model import predict as ml_predict
            features = {
                "NCO/OH摩尔比R": r_val,
                "多元醇用量(份)": polyol_amt,
                "扩链剂用量(份)": chain_amt,
                "催化剂用量(%)": 0.07,
                "抗水解剂用量(%)": 1.5,
                "亲水扩链剂DMPA用量(%)": 0.0,
                "目标固含量(%)": solid,
                "预聚温度(℃)": 75.0,
                "预聚时间(h)": 2.0,
                "扩链温度(℃)": 45.0,
                "搅拌转速(rpm)": 400.0,
                "多元醇类型": polyol,
                "异氰酸酯类型": iso,
                "扩链剂类型": chain,
                "溶剂体系": solvent,
                "实验类型": "小试",
            }
            try:
                out = ml_predict(features)
                hardness = "偏软" if out["modulus_mpa"] < 4 else (
                    "偏硬" if out["modulus_mpa"] > 9 else "适中")
                st.session_state["pd_last_pred"] = {
                    "mod": out["modulus_mpa"], "prob": out["pass_prob"], "hard": hardness}
                # 每次预测都累积为记录（最新在上）：来源 = 代入配方微调 / 手动输入
                fid = st.session_state.get("pd_applied")
                src_t = None
                if fid:
                    src_t = next((x for x in (st.session_state.get("reco_top") or [])
                                  if x["formula_id"] == fid), None)
                _new_rec(conn,
                         f"手动微调 · 基于 {fid}" if fid else "手动输入",
                         fid, _params_from(features),
                         out["modulus_mpa"], out["pass_prob"], hardness,
                         src_t=src_t)
            except Exception as e:
                st.error(f"预测失败：{e}")

        pred = st.session_state.get("pd_last_pred")
        if not pred and not (st.session_state.get("pred_history")):
            ui.html('<div style="background:#F7F9FB;border:1px dashed #C9D4DF;border-radius:10px;'
                    'padding:14px 18px;margin:10px 0;font-size:12px;color:#8A97A5;line-height:1.8;">'
                    '点击「开始预测」查看效果：模型会即时给出<b>预测模量</b>（软硬程度）和<b>达标概率</b>，'
                    '每次结果都作为一条候选配方累积在下方「候选配方」清单。<br>'
                    '提示：把 R 值从 1.35 拖到 1.8 再预测一次，观察预测模量如何变化——'
                    '模型学到的规律与行业经验一致（R 值越大树脂越硬）。</div>')
            return

        # ---------- 候选配方清单（每次预测结果累积，好坏都有说明，可直接立项） ----------
        _pred_history_block(conn, cfg, req_brief)

        # ---------- 节省条（设计稿 save-bar 文案；不达标候选已在清单标红拦截） ----------
        top = st.session_state.get("reco_top") or []
        n_bad = sum(1 for t in top if t["result"] != "PASS")
        ui.html(f'<div class="save-bar"><span class="big">少做 {n_bad} 轮实验 = 省 {n_bad*10}% 实验时间</span>'
                f'<span class="sub">快一步交样，就快一步进验证序列</span>'
                f'<span class="sp">→ 人工审核后立项 ›</span></div>')


# ============================================================
# 步骤③ 研究计划（卡片队列，排序/冲突/回填逻辑不变）
# ============================================================
def _plan_owner(conn, r):
    """PL-R 方案：从 rank_reason 提取来源配方号 → 查实验员；普通方案无负责人。"""
    if not str(r["plan_id"]).startswith("PL-R"):
        return None
    m = re.search(r"EXP-[A-Za-z0-9\-]+", str(r.get("rank_reason") or ""))
    if not m:
        return None
    return _formula_owner(conn, m.group(0))


def _plan_card(conn, r):
    """研究计划卡：标题直接用 plan_id 编号（如 PL-R001 / PL-0003）。
    被排雷的候选已在步骤②候选配方清单拦截，不进入研究计划队列。"""
    status = "cancelled" if r["status"] not in _STATUS_LABEL else r["status"]
    label, st_cls = _STATUS_LABEL[status]

    from_pl_r = str(r["plan_id"]).startswith("PL-R")
    src = '<span class="src">来自步骤②</span>' if from_pl_r else ""

    if status == "failed":
        card_cls, rate, prog = "", "已沉淀", ('<i class="r" style="width:100%;"></i>')
    elif status == "success":
        card_cls, rate, prog = "", f'成功率 {round(r["predict_rate"]*100)}%', ('<i class="g" style="width:100%;"></i>')
    elif status == "running":
        card_cls, rate, prog = "run", f'成功率 {round(r["predict_rate"]*100)}%', '<i style="width:55%;"></i>'
    else:
        card_cls, rate, prog = "", f'成功率 {round(r["predict_rate"]*100)}%', '<i style="width:0;"></i>'

    comps = _short(fmt_components(jparse(r["components"], [])), 40)
    p2 = f'{r["material_system"]}/{r["domain"]} · {comps} · {r["process_route"]}'

    if status == "failed":
        tags = _fmt_failure_tags(r["failure_tags"])
        p4 = (f'失败原因已记录：<b style="color:#B3261E;">{tags or "已归因"}</b>'
              ' → 自动入库，下次推荐自动避让')
    elif status == "success":
        p4 = "✓ 结果已回填数据库，成为下次推荐/排雷的依据"
    else:
        p4 = "↻ 完成后结果自动回填数据库"

    # 负责人（设计稿：周工 · 本周 / 待指派 / 刘工 · 上轮）
    owner = _plan_owner(conn, r)
    if owner:
        who = f"{owner} · 推荐"
    elif status in ("pending", "running"):
        who = "待指派"
    else:
        who = "系统执行"

    return (
        f'<div class="p-card {card_cls}">'
        f'<div class="p1"><span class="nm">{r["plan_id"]} · {_short(r["target_properties"], 12)}</span>{src}'
        f'<span class="st {st_cls}">{label}</span></div>'
        f'<div class="p2">{p2}</div>'
        f'<div class="prog">{prog}</div>'
        f'<div class="p3"><span class="who">{who}</span><span class="rate">{rate}</span></div>'
        f'<div class="p4">{p4}</div>'
        f'</div>')


def _plan_section(conn, cfg):
    # 流转条 ②→③（设计稿位置：②卡片与 ③标题之间）
    created = st.session_state.get("plan_created")
    if created:
        _flow_bar(f'<b>↳ 第 4 步：人工审核通过，</b><b>{_short(created, 60)}</b> 已自动进入研究计划队列',
                  "已入队", done=True)

    _sec_h("③ 研究计划 · 执行与回填", "第 5 步：实验执行，成功 / 失败都自动记录，失败记原因")

    ui.html(f'<div class="mk scmk">{_ZWS}</div>')
    with st.container():
        # 被排雷的候选已在步骤②候选配方清单拦截，队列只保留可实验方案
        rows = [r for r in query_plan(conn) if not r["conflict_with"]]
        sc = Counter(r["status"] for r in rows)

        # ---------- 统计（4 项大白话） ----------
        n_pend = sc.get("pending", 0)
        eta = f"约 {max(2, (n_pend + 2) // 3)} 周" if n_pend else "已出全"
        ov = (
            f'<div class="ov-item"><div class="v">{len(rows)}</div><div class="l">进入实验队列</div></div>'
            f'<div class="ov-item g"><div class="v">{sc.get("running", 0)}</div><div class="l">实验中</div></div>'
            f'<div class="ov-item"><div class="v">{n_pend}</div><div class="l">待开始</div></div>'
            f'<div class="ov-item y"><div class="v">{eta}</div><div class="l">预计全部出结果</div></div>')
        ui.html(f'<div class="ov">{ov}</div>')

        # ---------- 卡片队列（排序沿用 query_plan；最多展示 12 张=4列×3行，其余折叠） ----------
        if rows:
            _SHOW_MAX = 12
            visible, rest = rows[:_SHOW_MAX], rows[_SHOW_MAX:]
            cards = "".join(_plan_card(conn, r) for r in visible)
            ui.html(f'<div class="plan-list">{cards}</div>')
            if rest:
                with st.expander(f"▾ 展开剩余 {len(rest)} 条候选方案（共 {len(rows)} 条，点击展开查看）"):
                    rest_cards = "".join(_plan_card(conn, r) for r in rest)
                    ui.html(f'<div class="plan-list">{rest_cards}</div>')
        else:
            st.info("研究计划队列为空，请先运行管线生成")

        # ---------- 模拟执行（演示入口，置于队列下方，功能不变） ----------
        n_default = int(cfg.get("plan", {}).get("batch_execute", 3))
        _executed = st.button(f"▶ 模拟执行（自动执行 {n_default} 条待开始候选，成功/失败自动回填 → 全表重排）",
                              key="btn_batch_exec",
                              help=f"自动执行 {n_default} 条待开始候选，演示失败入库和成功率重排")
        if _executed:
            results = executor.simulate_batch(conn, cfg, n=n_default)
            log_lines = [f"批量执行完成：{len(results)} 行实验"]
            for r in results:
                tag = f" 失败标签:{','.join(r['tags'])}" if r.get("tags") else ""
                log_lines.append(f"  · {r['plan_id']} 预测成功率 "
                                 f"{round(r['predict_rate']*100,1)}% -> "
                                 f"{'成功' if r['success'] else '失败'}{tag}")
            st.session_state["plan_logs"] = (log_lines +
                                             st.session_state.get("plan_logs", []))[:30]
            st.experimental_rerun()

    # ---------- 工程师模式（技术细节全部折叠，置于白卡之外） ----------
    with st.expander("🛠 工程师模式（预测公式 / 排序依据 / 运行日志）"):
        st.markdown(
            "**预测成功率公式**：0.5 × 同材料体系通过率 + 0.3 × 含相同主成分通过率 "
            "+ 0.2 × 同工艺路线通过率；无历史数据用体系平均兜底并标注低置信度；"
            "与失败案例不相容组合标红置底。")
        st.markdown(
            "说明：这里有意用「历史统计加权」而非黑盒 AI 模型——每个分数都能拆出"
            "「历史多少批次、通过多少」，专家可核查；AI 模型（配方-性能预测 R² 0.899）"
            "用于预测具体性能值，见上方步骤②「性能预测」。")
        st.markdown("---")
        for r in rows:
            conf = ui.badge(f"置信度 {r['confidence']}", "warning" if r["confidence"] == "低" else "info")
            ui.html(f'<div style="font-size:13px;color:#1B3A5B;margin-bottom:4px;">'
                    f'<b>{r["plan_id"]}</b> {r["material_system"]} '
                    f'(预测成功率 {round(r["predict_rate"]*100,1)}% / {conf})</div>')
            ui.html(f'<div style="font-size:12px;color:#5B6B79;margin-bottom:10px;padding-left:12px;">'
                    f'{r["rank_reason"]}</div>')
        logs = st.session_state.get("plan_logs", [])
        if logs:
            st.markdown("**运行日志（知识飞轮动态）**")
            for line in logs:
                ui.html(f'<div style="font-size:12px;color:#5B6B79;line-height:1.6;">{line}</div>')


# ============================================================
# 数据飞轮（页面底部固定）
# ============================================================
def _flywheel(conn):
    n_backfill = 0
    try:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM research_plan WHERE status IN ('success','failed')"
        ).fetchone()
        n_backfill = int(row["n"]) if row else 0
    except Exception:
        pass
    ui.html(
        '<div class="flywheel">'
        '<div class="fw-t">数据飞轮<small>第 6 步：越用越准的闭环 · 已回填 '
        f'{n_backfill} 轮实验结果</small></div>'
        '<div class="fw-chain">'
        '<div class="fw-node hl"><b>实验回填</b>成功/失败自动入库</div>'
        '<div class="fw-arrow">→</div>'
        '<div class="fw-node"><b>模型重训</b>每周自动更新</div>'
        '<div class="fw-arrow">→</div>'
        '<div class="fw-node"><b>推荐 / 排雷更准</b>少做没必要的实验</div>'
        '<div class="fw-arrow">→</div>'
        '<div class="fw-node"><b>研发更快</b>快一步抢市场</div>'
        '<div class="fw-arrow">→</div>'
        '<div class="fw-node hl"><b>更多实验回填</b>数据越滚越厚</div>'
        '</div>'
        '<div class="fw-loop">↻ 闭环 · 数据是您的，护城河也是您的</div>'
        '</div>')


# ============================================================
# 页面编排（线性交互：① → 流转条 → ② → 流转条 → ③ → 飞轮）
# ============================================================
def render(conn, cfg):
    ui.html(_PAGE_CSS)
    _steps_bar()

    # ============ 步骤① 配方推荐 ============
    req_brief = _reco_block(conn, cfg)

    # 流转条 ①→②
    applied = st.session_state.get("pd_applied")
    if applied:
        _flow_bar(f'<b>↳ 第 2 步：已把 <b>{applied}</b> 的配方参数代入性能预测</b>，'
                  '您可以微调后开始排雷', "自动带入")

    # ============ 步骤② 性能预测 · 排雷 ============
    _prediction_demo(conn, cfg, req_brief or "")

    # ============ 步骤③ 研究计划 ============
    _plan_section(conn, cfg)

    # ============ 数据飞轮（固定页底） ============
    _flywheel(conn)
