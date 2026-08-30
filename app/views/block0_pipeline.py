# -*- coding: utf-8 -*-
"""
看板区块①-a —— 数据处理链路
设计稿：数据处理链路.html（恢复原设计风格，数据用最新）
布局：链路总览（三源汇聚 → 解析 → 清洗 → 存储）→ 知识库表清单
"""
import pandas as pd
import streamlit as st

from app.views.common import pipeline_meta, table_df
from app import ui


# ─────────────────── 字段中文映射（全部 14 张表） ───────────────────
KB_TABLES = [
    # —— 事实表（7） ——
    {"name": "fact_projects", "cmt": "历史项目表", "group": "事实表", "fields": [
        "项目编号", "项目名称", "项目类型", "负责人", "材料体系",
        "应用领域", "目标性能", "配方思路", "工艺路线", "关联产品",
        "预算万元", "周期天", "结果", "状态", "来源文件"]},
    {"name": "fact_formulas", "cmt": "配方-性能表", "group": "事实表", "fields": [
        "配方编号", "材料体系", "应用领域", "主成分", "配方成分",
        "工艺路线", "工艺参数", "性能指标", "测试结果", "关联项目",
        "实验类型", "实验日期", "来源文件", "数据批次"]},
    {"name": "fact_failures", "cmt": "失败案例表", "group": "事实表", "fields": [
        "案例ID", "项目名称", "材料体系", "应用领域", "目标性能",
        "失败现象", "根因分析", "根因标签", "经验教训", "试验阶段",
        "严重程度", "损失金额", "发生日期", "来源文件"]},
    {"name": "fact_tests", "cmt": "性能测试明细表", "group": "事实表", "fields": [
        "测试ID", "关联编号", "样品类型", "产品编号", "测试项目",
        "单位", "测试方法", "测试环境", "实测值", "判定标准",
        "判定结果", "来源文件"]},
    {"name": "fact_materials", "cmt": "原材料价格表", "group": "事实表", "fields": [
        "月份", "原材料名称", "类别", "价格元/吨", "环比%", "来源文件"]},
    {"name": "fact_batches", "cmt": "批次生产记录", "group": "事实表", "fields": [
        "批次号", "生产日期", "产品编号", "生产线", "投料量kg",
        "预聚温度℃", "预聚时间h", "最高温度℃", "搅拌转速rpm", "真空度MPa",
        "NCO%", "粘度mPa·s", "固含量%", "收率%", "操作员", "判定结果", "来源文件"]},
    {"name": "fact_product_costs", "cmt": "产品成本表", "group": "事实表", "fields": [
        "产品编号", "核算期间", "原料成本", "溶剂成本", "助剂成本",
        "能源成本", "人工成本", "制造费用", "包装成本", "合计成本",
        "售价元/kg", "毛利率%", "来源文件"]},
    # —— 维表（5） ——
    {"name": "dim_products", "cmt": "产品主数据", "group": "维表", "fields": [
        "产品编号", "产品名称", "产品系列", "应用方向", "多元醇体系",
        "异氰酸酯类型", "固含量%", "粘度mPa·s", "100%模量MPa", "硬度",
        "环保类别", "生产状态", "投产年份", "来源文件"]},
    {"name": "dim_requirements", "cmt": "客户需求表", "group": "维表", "fields": [
        "需求编号", "客户名称", "客户类型", "应用领域", "关键性能要求",
        "剥离要求N/3cm", "耐水解周", "耐磨马丁代尔次", "环保要求", "目标价格元/kg",
        "月用量吨", "接收日期", "状态", "转化产品", "对接项目", "来源文件"]},
    {"name": "dim_process_params", "cmt": "工艺参数基线", "group": "维表", "fields": [
        "产品编号", "工序步骤", "参数名称", "标准值", "上限",
        "下限", "单位", "控制等级", "监控方式", "来源文件"]},
    {"name": "dim_standards", "cmt": "行业标准表", "group": "维表", "fields": [
        "标准ID", "标准号", "名称", "类别", "适用范围", "关联说明", "来源文件"]},
    {"name": "dim_literature", "cmt": "公开技术资料", "group": "维表", "fields": [
        "文献ID", "类型", "标题", "来源", "年份", "主题标签", "摘要", "相关性", "来源文件"]},
    # —— 计划表（1） ——
    {"name": "research_plan", "cmt": "研究计划表", "group": "计划表", "fields": [
        "方案ID", "材料体系", "应用领域", "配方成分", "工艺路线",
        "工艺参数", "目标性能", "预测成功率", "排序依据", "置信度",
        "状态", "冲突依据", "实际结果", "失败标签", "创建时间", "完成时间"]},
    # —— 元数据表（1） ——
    {"name": "pipeline_meta", "cmt": "管道元数据表", "group": "元数据表", "fields": [
        "统计键", "统计值"]},
]


def _css():
    """数据处理链路页专用样式（源自设计稿，适配系统主题令牌）"""
    return """<style>
/* ===== 链路流程图 ===== */
.dp-pipeline-wrap { background:#fff; border:1px solid #D9E0E8; border-radius:8px;
    padding:26px 28px; margin-bottom:24px; box-shadow:0 2px 8px rgba(27,58,91,.05); }
.dp-pipeline { display:flex; align-items:center; gap:0; min-height:300px; }

/* 左列：数据源（竖排） */
.dp-col-src { flex:1; display:flex; flex-direction:column; justify-content:space-evenly; gap:14px; height:100%; }
.dp-node { background:#fff; border-radius:6px; padding:14px 16px; }
.dp-node-title { font-size:14.5px; font-weight:700; display:flex; align-items:center; gap:8px; white-space:nowrap; }
.dp-tagline { margin-top:6px; display:flex; }
.dp-node-tag { font-size:11px; font-weight:400; padding:1px 9px; border-radius:10px; color:#fff; white-space:nowrap; }
.dp-node-desc { font-size:12px; color:#5B6B79; margin-top:5px; line-height:1.6; }
.dp-num { color:#B96A00; font-weight:700; }
.dp-src { border:1.5px solid #0E8BA3; }
.dp-src .dp-node-title { color:#0E8BA3; }
.dp-src .dp-node-tag { background:#0E8BA3; }
.dp-src .dp-big { font-size:13.5px; margin-top:7px; }

/* 汇聚箭头 */
.dp-col-merge { width:56px; position:relative; align-self:stretch; }
.dp-col-merge .ln { position:absolute; left:0; width:52%; height:2px;
    background:repeating-linear-gradient(90deg,#1B3A5B 0 6px,transparent 6px 10px); }
.dp-col-merge .ln1 { top:16%; } .dp-col-merge .ln2 { top:50%; } .dp-col-merge .ln3 { top:84%; }
.dp-col-merge .vl { position:absolute; right:24%; top:16%; bottom:16%; width:2px;
    background:repeating-linear-gradient(180deg,#1B3A5B 0 6px,transparent 6px 10px); }
.dp-col-merge .tip { position:absolute; right:0; top:50%; transform:translateY(-50%);
    width:0; height:0; border-left:9px solid #1B3A5B; border-top:5px solid transparent; border-bottom:5px solid transparent; }

/* 右列：3 步骤横排 */
.dp-col-steps { flex:3.2; display:flex; align-items:stretch; gap:0; }
.dp-step { border:1.5px solid #1B3A5B; flex:1; display:flex; flex-direction:column;
    justify-content:flex-start; min-width:0; background:#fff; }
.dp-step .dp-node-title { color:#1B3A5B; }
.dp-step .dp-node-tag { background:#1B3A5B; }
.dp-step .tech { font-size:11px; color:#B96A00; font-family:Consolas,'Courier New',monospace; margin-top:5px; }
.dp-step .dp-big { font-size:13px; margin-top:8px; line-height:1.6; color:#5B6B79; }
.dp-step.out { border-width:2px; flex:1.35; }

/* 横向箭头（步骤间） */
.dp-h-arrow { width:34px; position:relative; flex-shrink:0; }
.dp-h-arrow::before { content:''; position:absolute; top:50%; left:2px; right:15px;
    border-top:2px dashed #1B3A5B; transform:translateY(-50%); }
.dp-h-arrow::after { content:''; position:absolute; top:50%; right:0; width:0; height:0;
    border-left:9px solid #1B3A5B; border-top:5px solid transparent; border-bottom:5px solid transparent; transform:translateY(-50%); }

/* ===== 知识库表清单 ===== */
.dp-kb-wrap { background:#fff; border:1px solid #D9E0E8; border-radius:8px; overflow:hidden;
    box-shadow:0 2px 6px rgba(27,58,91,.04); }
table.dp-kb { width:100%; border-collapse:collapse; font-size:13px; }
.dp-kb th { background:#1B3A5B; color:#fff; padding:10px 12px; text-align:left;
    font-weight:600; border:1px solid #24466A; white-space:nowrap; }
.dp-kb td { padding:10px 12px; border:1px solid #E3EAF2; vertical-align:top; }
.dp-kb tr:hover td { background:#F6F8FC; }
.dp-kb .tbl-name { font-family:Consolas,monospace; color:#1B3A5B; font-weight:700; white-space:nowrap; }
.dp-kb .tbl-cmt { white-space:nowrap; color:#3A4756; }
.dp-kb .tbl-fields { font-size:12px; color:#44505E; line-height:1.8; }
.dp-kb .tbl-cnt { text-align:center; font-weight:700; color:#B96A00; white-space:nowrap; }
.dp-field-tag { display:inline-block; background:#EEF2FA; color:#1B3A5B; border-radius:3px;
    padding:1px 7px; margin:1px 4px 1px 0; font-size:11px; }

/* 分组表头行 */
.dp-group-row td { background:#EAF6F8; font-weight:700; color:#0E8BA3; font-size:12px; padding:8px 12px; }
</style>"""


def _short(v, n=12):
    """截断字符串"""
    s = " ".join(str(v).split()) if v is not None else ""
    return s if len(s) <= n else s[:n - 1] + "…"


def render(conn, cfg):
    meta = pipeline_meta(conn)
    st.markdown(_css(), unsafe_allow_html=True)

    # ---------- 实时统计 ----------
    raw_rows = int(meta.get("exp_raw_rows", 0))
    clean_rows = int(meta.get("exp_cleaned_rows", 0))
    dup_rows = int(meta.get("exp_duplicates", 0)) or max(0, raw_rows - clean_rows)
    docs_ok = int(meta.get("docs_parsed", 0))
    docs_bad = int(meta.get("docs_failed", 0))
    docs_all = docs_ok + docs_bad
    rate = meta.get("parse_success_rate", 0)
    ent_total = sum((meta.get("entity_total", {}) or {}).values())

    # 各表记录数
    kb_cnt = {}
    for t in KB_TABLES:
        try:
            kb_cnt[t["name"]] = table_df(conn, t["name"]).shape[0]
        except Exception:
            kb_cnt[t["name"]] = 0
    store_total = sum(kb_cnt.values())

    # ---------- ① 数据处理链路 ----------
    ui.html(ui.sec_header(
        "数据处理链路",
        "多源异构数据 → 智能解析 → 清洗归一 → 结构化存储（SQLite 知识库）"))

    ui.html(f'''
<div class="dp-pipeline-wrap"><div class="dp-pipeline">

  <div class="dp-col-src">
    <div class="dp-node dp-src">
      <div class="dp-node-title">CSV <span class="dp-node-tag">实验数据 · 测试明细</span></div>
      <div class="dp-node-desc">结构化 · 编码不一 · 字段中英混用 · 日期格式混乱</div>
      <div class="dp-node-desc dp-big">原始数据 <span class="dp-num">{raw_rows} 行</span> · 测试 <span class="dp-num">{kb_cnt.get("fact_tests", 0)}</span> 条</div>
    </div>
    <div class="dp-node dp-src">
      <div class="dp-node-title">Markdown <span class="dp-node-tag">研发文档库</span></div>
      <div class="dp-node-desc">非结构化 · 中英混排 · 项目结项报告 / 技术方案</div>
      <div class="dp-node-desc dp-big">文档 <span class="dp-num">{docs_all} 个</span> · 解析成功率 <span class="dp-num">{rate}%</span></div>
    </div>
    <div class="dp-node dp-src">
      <div class="dp-node-title">CSV <span class="dp-node-tag">案例/价格/批次/成本/标准/文献</span></div>
      <div class="dp-node-desc">半结构化 · 根因为自然语言描述 · 字段层级不一</div>
      <div class="dp-node-desc dp-big">案例 <span class="dp-num">{kb_cnt.get("fact_failures", 0)}</span> · 价格 <span class="dp-num">{kb_cnt.get("fact_materials", 0)}</span> · 批次 <span class="dp-num">{kb_cnt.get("fact_batches", 0)}</span></div>
    </div>
  </div>

  <div class="dp-col-merge">
    <div class="ln ln1"></div><div class="ln ln2"></div><div class="ln ln3"></div>
    <div class="vl"></div><div class="tip"></div>
  </div>

  <div class="dp-col-steps">
    <div class="dp-node dp-step">
      <div class="dp-node-title">智能解析</div>
      <div class="dp-tagline"><span class="dp-node-tag">格式识别 + 文本提取</span></div>
      <div class="tech">pandas / python-docx / markdown</div>
      <div class="dp-big">承接 <span class="dp-num">3 类异构数据源</span>，抽取实体 <span class="dp-num">{ent_total} 个</span></div>
    </div>
    <div class="dp-h-arrow"></div>
    <div class="dp-node dp-step">
      <div class="dp-node-title">清洗归一</div>
      <div class="dp-tagline"><span class="dp-node-tag">编码 / 单位 / 主键 / 材料名统一</span></div>
      <div class="dp-big">关键转换：<span class="dp-num">{raw_rows} 行 → {clean_rows} 行</span>（去重 {dup_rows}）</div>
    </div>
    <div class="dp-h-arrow"></div>
    <div class="dp-node dp-step out">
      <div class="dp-node-title">结构化存储</div>
      <div class="dp-tagline"><span class="dp-node-tag">实体抽取 · 关系映射 · SQLite</span></div>
      <div class="dp-big">产出 <span class="dp-num">{len(KB_TABLES)} 张表 · {store_total:,} 条记录</span></div>
    </div>
  </div>

</div></div>''')

    # ---------- ② 知识库表清单 ----------
    ui.html(ui.sec_header(
        "知识库表清单",
        f"清洗后落库 · {len(KB_TABLES)} 张表 · {store_total:,} 条记录"))

    # 按分组渲染
    groups_order = ["事实表", "维表", "计划表", "元数据表"]
    kb_html = '<div class="dp-kb-wrap"><table class="dp-kb">'
    kb_html += '<thead><tr>'
    kb_html += '<th style="width:150px;">表名</th>'
    kb_html += '<th style="width:120px;">表注释名</th>'
    kb_html += '<th>字段列表（中文）</th>'
    kb_html += '<th style="width:90px;">数据量</th>'
    kb_html += '</tr></thead><tbody>'

    for group in groups_order:
        tables_in_group = [t for t in KB_TABLES if t["group"] == group]
        if not tables_in_group:
            continue
        # 分组小计
        group_total = sum(kb_cnt.get(t["name"], 0) for t in tables_in_group)
        kb_html += f'<tr class="dp-group-row"><td colspan="4">▎{group} · {len(tables_in_group)} 表 · {group_total:,} 条</td></tr>'
        for t in tables_in_group:
            tags = "".join(f'<span class="dp-field-tag">{f}</span>' for f in t["fields"])
            cnt = kb_cnt.get(t["name"], 0)
            kb_html += (
                f'<tr><td class="tbl-name">{t["name"]}</td>'
                f'<td class="tbl-cmt">{t["cmt"]}</td>'
                f'<td class="tbl-fields">{tags}</td>'
                f'<td class="tbl-cnt">{cnt:,} 条</td></tr>'
            )

    kb_html += '</tbody></table></div>'
    ui.html(kb_html)
