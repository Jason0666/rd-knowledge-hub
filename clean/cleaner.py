# -*- coding: utf-8 -*-
"""
清洗/知识化层 —— 清洗编排（企业B·聚氨酯模拟数据集版）
======================================================
把企业B模拟数据集（12 类表 + 研发 MD 文档）统一清洗为结构化记录：
  ① 产品主数据 / 研发项目 / 客户需求 / 实验记录 / 性能测试 / 工艺参数 / 问题案例 / 原材料价格
  ② 研发文档（.md）：解析 + 实体抽取（供解析成功率与实体统计展示）
同时产出"清洗前后对比"统计（解析成功率 / 字段完整率 / 去重数量），供看板展示。
"""
import os
import json
import re
import glob

import pandas as pd

from clean import doc_parser, entity_extract
from clean.normalizer import (normalize_date, tag_root_cause,
                              dedup_rows, compute_field_completeness, pd_isna)

# 产品系列 / 应用方向 标准词表（数据集语义）
SERIES = ["湿法", "干法", "水性", "无溶剂", "TPU"]

# 数据集根目录（run() 时设置；source_file 记录相对它的路径，供来源链接服务直达文件）
_DS_ROOT = ""


def _set_ds_root(cfg, root):
    global _DS_ROOT
    _DS_ROOT = os.path.join(root, cfg["data_sources"]["dataset_dir"])


def read_csv_smart(path):
    """智能读取 CSV：优先 UTF-8-BOM（数据集规范），回退 GBK/UTF-8"""
    for enc in ("utf-8-sig", "gbk", "utf-8"):
        try:
            return pd.read_csv(path, encoding=enc), enc
        except Exception:
            continue
    return None, "unknown"


def _rel(path, root=None):
    """数据集内相对路径（作为 source_file 落库，供来源链接直达文件）"""
    base = _DS_ROOT or (root or os.getcwd())
    return os.path.relpath(path, base).replace("\\", "/")


def _s(v):
    """安全字符串"""
    return "" if pd_isna(v) else str(v).strip()


def _f(v):
    """安全 float"""
    try:
        return None if pd_isna(v) else float(v)
    except Exception:
        return None


def _pick(df, *names):
    """按候选列名取列（兼容全/半角括号差异）"""
    cols = {str(c).strip(): c for c in df.columns}
    for n in names:
        for c, orig in cols.items():
            if n in c or n.replace("(", "(") in c.replace("（", "(").replace("）", ")"):
                return orig
    return None


# ---------------------------------------------------------------
# ① 结构化表清洗（8 张核心表）
# ---------------------------------------------------------------
def clean_products(cfg, root):
    path = os.path.join(root, cfg["data_sources"]["products_csv"])
    df, enc = read_csv_smart(path)
    records = []
    for _, row in df.iterrows():
        records.append({
            "product_id": _s(row.get("产品编号")),
            "product_name": _s(row.get("产品名称")),
            "series": _s(row.get("系列")),
            "application": _s(row.get("应用方向")),
            "polyol_system": _s(row.get("多元醇体系")),
            "iso_type": _s(row.get("异氰酸酯类型")),
            "solid_content": _f(row.get("典型固含量%")),
            "viscosity": _f(row.get("典型粘度mPa·s(25℃)")),
            "modulus_100": _f(row.get("典型100%模量MPa")),
            "hardness": _s(row.get("硬度")),
            "eco_class": _s(row.get("环保类别")),
            "prod_status": _s(row.get("量产状态")),
            "launch_year": _f(row.get("上市年份")),
            "source_file": _rel(path, root),
        })
    return {"records": records, "raw_rows": len(df), "cleaned_rows": len(records),
            "duplicates": 0, "encoding": enc, "source_file": _rel(path, root)}


def clean_projects(cfg, root):
    path = os.path.join(root, cfg["data_sources"]["projects_csv"])
    df, enc = read_csv_smart(path)
    records = []
    for _, row in df.iterrows():
        start = normalize_date(row.get("立项日期"))
        end = normalize_date(row.get("计划完成日期"))
        duration = None
        if start and end:
            try:
                duration = max((pd.Timestamp(end) - pd.Timestamp(start)).days, 0)
            except Exception:
                duration = None
        status = _s(row.get("状态"))
        result = ("success" if status in ("已结题", "已完成") else
                  "in_progress" if status in ("进行中", "中试") else "failed")
        records.append({
            "project_id": _s(row.get("项目编号")),
            "project_name": _s(row.get("项目名称")),
            "project_type": _s(row.get("项目类别")),
            "owner": _s(row.get("负责人")),
            "material_system": "",       # 经关联产品反查（loader 阶段补全）
            "domain": "",
            "target_properties": _s(row.get("目标指标")),
            "formula_idea": [],
            "formula_idea_text": _s(row.get("成果摘要")),
            "process_route": "",
            "related_product": _s(row.get("关联产品编号")),
            "budget": _f(row.get("预算(万元)")),
            "duration_days": duration,
            "result": result,
            "status": status,
            "source_file": _rel(path, root),
        })
    return {"records": records, "raw_rows": len(df), "cleaned_rows": len(records),
            "duplicates": 0, "encoding": enc, "source_file": _rel(path, root)}


def clean_requirements(cfg, root):
    path = os.path.join(root, cfg["data_sources"]["requirements_csv"])
    df, enc = read_csv_smart(path)
    records = []
    for _, row in df.iterrows():
        records.append({
            "req_id": _s(row.get("需求编号")),
            "customer": _s(row.get("客户名称(虚构)")) or _s(row.get("客户名称（虚构）")),
            "customer_type": _s(row.get("客户类型")),
            "application": _s(row.get("应用领域")),
            "key_requirements": _s(row.get("关键性能要求")),
            "peel_req": _f(row.get("剥离要求(N/3cm)")),
            "hydrolysis_req": _f(row.get("耐水解要求(周)")),
            "abrasion_req": _f(row.get("耐磨要求(马丁代尔次)")),
            "eco_req": _s(row.get("环保/认证要求")),
            "target_price": _f(row.get("目标价格(元/kg)")),
            "monthly_volume": _f(row.get("预计月用量(吨)")),
            "recv_date": normalize_date(row.get("收到日期")),
            "status": _s(row.get("状态")),
            "product_id": _s(row.get("转化产品编号")),
            "project_id": _s(row.get("对接项目编号")),
            "source_file": _rel(path, root),
        })
    return {"records": records, "raw_rows": len(df), "cleaned_rows": len(records),
            "duplicates": 0, "encoding": enc, "source_file": _rel(path, root)}


# 数值型配方/工艺列（列名 -> (内部键, 单位)）
_COMP_COLS = [("多元醇类型", None), ("异氰酸酯类型", None), ("扩链剂类型", None),
              ("催化剂种类", None)]
_COMP_NUM = [("多元醇用量(份)", "份"), ("扩链剂用量(份)", "份"), ("催化剂用量(%)", "%"),
             ("抗水解剂用量(%)", "%"), ("亲水扩链剂DMPA用量(%)", "%")]
_PROC_COLS = [("NCO/OH摩尔比R", "R值", ""), ("预聚温度(℃)", "预聚温度", "℃"),
              ("预聚时间(h)", "预聚时间", "h"), ("扩链温度(℃)", "扩链温度", "℃"),
              ("搅拌转速(rpm)", "搅拌转速", "rpm"), ("目标固含量(%)", "目标固含量", "%")]
_PROP_COLS = [("实测NCO%", "实测NCO%", "%"), ("实测固含量(%)", "实测固含量", "%"),
              ("实测粘度(mPa·s)", "实测粘度", "mPa·s")]


def _experiments_df(cfg, root):
    path = os.path.join(root, cfg["data_sources"]["experiments_csv"])
    df, enc = read_csv_smart(path)
    return df, path, enc


def _tests_pivot(cfg, root):
    """test_results 长表 -> 按实验编号透视关键性能（数值型）"""
    path = os.path.join(root, cfg["data_sources"]["test_results_csv"])
    df, enc = read_csv_smart(path)
    if df is None:
        return {}, [], path, enc
    df["__exp"] = df[_pick(df, "实验编号/批次号")].astype(str).str.extract(r"(EXP-[\d-]+)",
                                                                          expand=False)
    df["__num"] = pd.to_numeric(df[_pick(df, "实测值")], errors="coerce")
    pivot = {}
    item_col = _pick(df, "测试项目")
    for (exp, item), g in df.dropna(subset=["__exp"]).groupby(["__exp", item_col]):
        v = g["__num"].dropna()
        if len(v):
            unit = _s(g.iloc[0].get("单位")) if "单位" in g.columns else ""
            pivot.setdefault(exp, {})[str(item)] = {"value": round(float(v.iloc[0]), 3),
                                                    "unit": unit}
    return pivot, df, path, enc


def clean_experiments(cfg, root):
    df, path, enc = _experiments_df(cfg, root)
    if df is None:
        return {"records": [], "raw_rows": 0, "cleaned_rows": 0, "duplicates": 0,
                "before_completeness": {}, "encoding": "unknown",
                "source_file": ""}
    pivot, tests_df, _, _ = _tests_pivot(cfg, root)
    before = {}
    for col in ("抗水解剂用量(%)", "亲水扩链剂DMPA用量(%)", "实测粘度(mPa·s)"):
        if col in df.columns:
            before[col] = round(df[col].notna().mean() * 100, 1)

    records = []
    for _, row in df.iterrows():
        fid = _s(row.get("实验编号"))
        if not fid:
            continue
        comps = []
        for col, _u in _COMP_COLS:
            name = _s(row.get(col))
            if name:
                comps.append({"name": name, "role": col.replace("类型", "").replace("种类", "")})
        for col, unit in _COMP_NUM:
            v = _f(row.get(col))
            if v is not None:
                comps.append({"name": col.split("(")[0], "ratio": v, "unit": unit})
        proc = {}
        for col, key, unit in _PROC_COLS:
            v = _f(row.get(col))
            if v is not None:
                proc[key] = {"value": v, "unit": unit}
        props = {}
        for col, key, unit in _PROP_COLS:
            v = _f(row.get(col))
            if v is not None:
                props[key] = {"value": v, "unit": unit}
        for k, v in (pivot.get(fid) or {}).items():
            props[k] = v
        ok = _s(row.get("是否达标"))
        records.append({
            "formula_id": fid,
            "product_id": _s(row.get("目标产品")),
            "material_system": "",       # 经产品反查系列（loader 阶段补全）
            "domain": "",
            "main_component": _s(row.get("多元醇类型")),
            "components": comps,
            "process_route": _s(row.get("溶剂体系")),
            "process_params": proc,
            "properties": props,
            "result": "PASS" if ok == "达标" else "FAIL",
            "is_partial": ok == "部分达标",
            "project_id": "" if _s(row.get("关联项目")) in ("", "—") else _s(row.get("关联项目")),
            "exp_type": _s(row.get("实验类型")),
            "record_date": normalize_date(row.get("实验日期")),
            "created_by": _s(row.get("实验员")),
            "conclusion": _s(row.get("结论")),
            "source_file": _rel(path, root),
        })
    records, dup = dedup_rows(records, ["formula_id"])
    return {"records": records, "raw_rows": len(df), "cleaned_rows": len(records),
            "duplicates": dup, "before_completeness": before, "encoding": enc,
            "source_file": _rel(path, root), "tests": None, "tests_count": len(tests_df) if tests_df is not None else 0}


def clean_tests(cfg, root):
    path = os.path.join(root, cfg["data_sources"]["test_results_csv"])
    df, enc = read_csv_smart(path)
    records = []
    if df is None:
        return {"records": [], "raw_rows": 0, "cleaned_rows": 0, "encoding": enc,
                "source_file": _rel(path, root)}
    import pandas as _pd
    for _, row in df.iterrows():
        raw_v = row.get("实测值")
        records.append({
            "test_id": _s(row.get("记录编号")),
            "ref_id": _s(row.get("实验编号/批次号")),
            "sample_type": _s(row.get("样品类型")),
            "product_id": _s(row.get("产品编号")),
            "test_item": _s(row.get("测试项目")),
            "unit": _s(row.get("单位")),
            "test_method": _s(row.get("测试方法")),
            "test_env": _s(row.get("测试环境")),
            "value_num": _pd.to_numeric(raw_v, errors="coerce") if not pd_isna(raw_v) else None,
            "value_text": _s(raw_v),
            "judge_standard": _s(row.get("判定标准")),
            "judge_result": _s(row.get("判定结果")),
            "source_file": _rel(path, root),
        })
    return {"records": records, "raw_rows": len(df), "cleaned_rows": len(records),
            "duplicates": 0, "encoding": enc, "source_file": _rel(path, root)}


def clean_cases(cfg, root):
    path = os.path.join(root, cfg["data_sources"]["cases_csv"])
    df, enc = read_csv_smart(path)
    records = []
    col_tag = _pick(df, "根因类别") if df is not None else None
    for _, row in df.iterrows():
        fid = _s(row.get("案例编号"))
        if not fid:
            continue
        tag = _s(row.get(col_tag)) if col_tag else ""
        records.append({
            "failure_id": fid,
            "related_product": _s(row.get("涉及产品")),
            "related_batch": _s(row.get("涉及批次")),
            "project_name": "",          # 经产品反查产品名（loader 阶段补全）
            "material_system": "",
            "domain": "",
            "target_properties": "",
            "failure_phenomenon": _s(row.get("问题现象")),
            "root_cause": _s(row.get("根因描述")),
            "root_cause_tags": [t for t in (tag, _s(row.get("类型"))) if t],
            "lesson": _s(row.get("根本/预防措施")),
            "correction": _s(row.get("临时/纠正措施")),
            "phase": _s(row.get("类型")),
            "severity": _s(row.get("严重度")),
            "loss_amount": _f(row.get("损失金额(元)")),
            "case_date": normalize_date(row.get("发生日期")),
            "close_status": _s(row.get("关闭状态")),
            "source_file": _rel(path, root),
        })
    return {"records": records, "raw_rows": len(records), "cleaned_rows": len(records),
            "duplicates": 0, "encoding": enc, "source_file": _rel(path, root)}


def clean_prices(cfg, root):
    path = os.path.join(root, cfg["data_sources"]["material_prices_csv"])
    df, enc = read_csv_smart(path)
    records = []
    for _, row in df.iterrows():
        records.append({
            "month": _s(row.get("月份")),
            "material_name": _s(row.get("原材料名称")),
            "category": _s(row.get("类别")),
            "price": _f(row.get("含税价(元/吨)")),
            "mom_pct": _f(row.get("环比%")),
            "source_file": _rel(path, root),
        })
    return {"records": records, "raw_rows": len(df), "cleaned_rows": len(records),
            "duplicates": 0, "encoding": enc, "source_file": _rel(path, root)}


def clean_batches(cfg, root):
    path = os.path.join(root, cfg["data_sources"]["batches_csv"])
    df, enc = read_csv_smart(path)
    records = []
    seen_ids = {}
    dup_count = 0
    for _, row in df.iterrows():
        batch_id = _s(row.get("批次号"))
        # 厂家数据存在少量重复批次号（同号不同日期/参数），加 -R2 后缀保留全部记录
        if batch_id in seen_ids:
            dup_count += 1
            batch_id = f"{batch_id}-R{seen_ids[batch_id] + 1}"
        seen_ids[batch_id] = seen_ids.get(batch_id, 1)
        records.append({
            "batch_id": batch_id,
            "produce_date": _s(row.get("生产日期")),
            "product_id": _s(row.get("产品编号")),
            "production_line": _s(row.get("生产线(反应釜)")),
            "feed_amount_kg": _f(row.get("投料量(kg)")),
            "pre_temp_real": _f(row.get("预聚温度实测(℃)")),
            "pre_time_h": _f(row.get("预聚时间(h)")),
            "max_temp": _f(row.get("最高温度(℃)")),
            "stir_rpm": _f(row.get("搅拌转速(rpm)")),
            "vacuum_mpa": _f(row.get("真空度(MPa)")),
            "nco_content": _f(row.get("中控NCO%")),
            "viscosity": _f(row.get("成品粘度(mPa·s)")),
            "solid_content": _f(row.get("成品固含量(%)")),
            "appearance": _s(row.get("外观")),
            "yield_pct": _f(row.get("收率(%)")),
            "operator": _s(row.get("操作员")),
            "judge_result": _s(row.get("判定")),
            "remark": _s(row.get("备注")),
            "source_file": _rel(path, root),
        })
    return {"records": records, "raw_rows": len(df), "cleaned_rows": len(records),
            "duplicates": dup_count, "encoding": enc, "source_file": _rel(path, root)}


def clean_product_costs(cfg, root):
    path = os.path.join(root, cfg["data_sources"]["product_costs_csv"])
    df, enc = read_csv_smart(path)
    records = []
    for _, row in df.iterrows():
        records.append({
            "product_id": _s(row.get("产品编号")),
            "period": _s(row.get("核算期间")),
            "raw_cost": _f(row.get("原料成本(元/kg)")),
            "solvent_cost": _f(row.get("溶剂成本(元/kg)")),
            "additive_cost": _f(row.get("助剂成本(元/kg)")),
            "energy_cost": _f(row.get("能源(元/kg)")),
            "labor_cost": _f(row.get("人工(元/kg)")),
            "mfg_cost": _f(row.get("制造费用(元/kg)")),
            "package_cost": _f(row.get("包装(元/kg)")),
            "total_cost": _f(row.get("合计成本(元/kg)")),
            "sale_price": _f(row.get("当期售价(元/kg)")),
            "gross_margin": _f(row.get("毛利率%")),
            "source_file": _rel(path, root),
        })
    return {"records": records, "raw_rows": len(df), "cleaned_rows": len(records),
            "duplicates": 0, "encoding": enc, "source_file": _rel(path, root)}


def clean_standards(cfg, root):
    path = os.path.join(root, cfg["data_sources"]["standards_csv"])
    df, enc = read_csv_smart(path)
    records = []
    for _, row in df.iterrows():
        sid = _s(row.get("标准号/文件")) or _s(row.get("序号"))
        records.append({
            "standard_id": sid,
            "standard_code": _s(row.get("标准号/文件")),
            "title": _s(row.get("名称")),
            "category": _s(row.get("类别")),
            "scope": _s(row.get("适用范围")),
            "relevance": _s(row.get("与本数据集的关联")),
            "source_file": _rel(path, root),
        })
    return {"records": records, "raw_rows": len(df), "cleaned_rows": len(records),
            "duplicates": 0, "encoding": enc, "source_file": _rel(path, root)}


def clean_literature(cfg, root):
    path = os.path.join(root, cfg["data_sources"]["literature_csv"])
    df, enc = read_csv_smart(path)
    import json as _json
    records = []
    for _, row in df.iterrows():
        tags_raw = _s(row.get("主题标签"))
        tags_list = [t.strip() for t in tags_raw.split("/") if t.strip()] if tags_raw else []
        records.append({
            "lit_id": _s(row.get("编号")),
            "lit_type": _s(row.get("类型")),
            "title": _s(row.get("标题")),
            "source": _s(row.get("来源(模拟)")),
            "year": _f(row.get("年份")),
            "tags": _json.dumps(tags_list, ensure_ascii=False),
            "abstract": _s(row.get("摘要(模拟)")),
            "relevance": _s(row.get("相关性")),
            "source_file": _rel(path, root),
        })
    return {"records": records, "raw_rows": len(df), "cleaned_rows": len(records),
            "duplicates": 0, "encoding": enc, "source_file": _rel(path, root)}


def clean_process_params(cfg, root):
    path = os.path.join(root, cfg["data_sources"]["process_params_csv"])
    df, enc = read_csv_smart(path)
    records = []
    for _, row in df.iterrows():
        records.append({
            "product_id": _s(row.get("产品编号")),
            "step": _s(row.get("工序步骤")),
            "param_name": _s(row.get("参数名称")),
            "std_value": _s(row.get("标准值")),
            "upper_limit": _s(row.get("上限")),
            "lower_limit": _s(row.get("下限")),
            "unit": _s(row.get("单位")),
            "ctrl_level": _s(row.get("控制级别")),
            "monitor": _s(row.get("监控方式")),
            "source_file": _rel(path, root),
        })
    return {"records": records, "raw_rows": len(df), "cleaned_rows": len(records),
            "duplicates": 0, "encoding": enc, "source_file": _rel(path, root)}


# ---------------------------------------------------------------
# ② 研发 MD 文档清洗（解析统计 + 实体抽取）
# ---------------------------------------------------------------
def clean_docs(cfg, root):
    docs_dir = os.path.join(root, cfg["data_sources"]["docs_dir"])
    records, parsed, failed = [], 0, 0
    entity_total = {"material_systems": 0, "target_properties": 0, "components": 0,
                    "process_params": 0, "test_results": 0}
    for path in sorted(glob.glob(os.path.join(docs_dir, "**", "*.md"), recursive=True)):
        fname = _rel(path, root)
        text = doc_parser.parse_doc(path)
        if text is None or not text.strip():
            failed += 1
            continue
        parsed += 1
        ents = entity_extract.extract_all(text)
        for k in entity_total:
            entity_total[k] += len(ents[k])
        records.append({
            "title": doc_parser.extract_title(text, os.path.basename(path)),
            "source_file": fname,
            "entities": ents,
            "key_paragraphs": doc_parser.extract_key_paragraphs(text),
        })
    return records, parsed, failed, entity_total


# ---------------------------------------------------------------
# 编排入口
# ---------------------------------------------------------------
def run(cfg):
    """执行全部清洗流程，返回结构化结果字典"""
    print("=" * 60)
    print("[清洗/知识化层] 开始清洗企业B模拟数据集 ...")
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    _set_ds_root(cfg, root)

    print("[清洗] ① 产品主数据 ...")
    products = clean_products(cfg, root)
    print(f"[清洗]    产品 {products['cleaned_rows']} 条")
    print("[清洗] ② 研发项目 ...")
    projects = clean_projects(cfg, root)
    print(f"[清洗]    项目 {projects['cleaned_rows']} 条")
    print("[清洗] ③ 客户需求 ...")
    reqs = clean_requirements(cfg, root)
    print(f"[清洗]    需求 {reqs['cleaned_rows']} 条")
    print("[清洗] ④ 实验记录（关联性能测试透视）...")
    exp = clean_experiments(cfg, root)
    print(f"[清洗]    实验 {exp['cleaned_rows']} 行 (去重 {exp['duplicates']}), "
          f"关联测试明细 {exp.get('tests_count', 0)} 条")
    print("[清洗] ⑤ 性能测试明细 ...")
    tests = clean_tests(cfg, root)
    print(f"[清洗]    测试记录 {tests['cleaned_rows']} 条")
    print("[清洗] ⑥ 问题案例（人机料法环测根因标签）...")
    cases = clean_cases(cfg, root)
    print(f"[清洗]    案例 {cases['cleaned_rows']} 条")
    print("[清洗] ⑦ 原材料价格 ...")
    prices = clean_prices(cfg, root)
    print(f"[清洗]    价格记录 {prices['cleaned_rows']} 条")
    print("[清洗] ⑧ 工艺参数基线 ...")
    proc = clean_process_params(cfg, root)
    print(f"[清洗]    工艺参数 {proc['cleaned_rows']} 条")
    print("[清洗] ⑨ 批次生产记录 ...")
    batches = clean_batches(cfg, root)
    print(f"[清洗]    批次 {batches['cleaned_rows']} 条")
    print("[清洗] ⑩ 产品成本 ...")
    costs = clean_product_costs(cfg, root)
    print(f"[清洗]    成本记录 {costs['cleaned_rows']} 条")
    print("[清洗] ⑪ 行业标准 ...")
    stds = clean_standards(cfg, root)
    print(f"[清洗]    标准 {stds['cleaned_rows']} 条")
    print("[清洗] ⑫ 公开技术资料 ...")
    lits = clean_literature(cfg, root)
    print(f"[清洗]    文献 {lits['cleaned_rows']} 条")
    print("[清洗] ⑬ 研发文档（MD 解析 + 实体抽取）...")
    docs, docs_parsed, docs_failed, entity_total = clean_docs(cfg, root)
    print(f"[清洗]    文档 {docs_parsed} 篇解析成功, {docs_failed} 篇失败")

    # 清洗后关键数值字段完整率（实验数据）
    key_fields = ["抗水解剂用量(%)", "亲水扩链剂DMPA用量(%)", "NCO/OH摩尔比R"]
    after_completeness = {}
    for kf in key_fields:
        vals = [c for r in exp["records"] for c in r["components"]
                if c.get("name") == kf.split("(")[0] and c.get("ratio") is not None]
        after_completeness[kf] = round(len(vals) / max(len(exp["records"]), 1) * 100, 1)

    result = {
        "dataset_dir": cfg["data_sources"]["dataset_dir"],
        "products": products,
        "projects": projects,
        "requirements": reqs,
        "experiments": exp,
        "tests": tests,
        "cases": cases,
        "prices": prices,
        "process_params": proc,
        "batches": batches,
        "product_costs": costs,
        "standards": stds,
        "literature": lits,
        "docs": docs,
        "docs_parsed": docs_parsed,
        "docs_failed": docs_failed,
        "entity_total": entity_total,
        "after_completeness": after_completeness,
    }
    print("=" * 60)
    return result
