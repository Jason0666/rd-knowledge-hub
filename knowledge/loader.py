# -*- coding: utf-8 -*-
"""
知识库层 —— 加载器（企业B·聚氨酯版）
====================================
把清洗层产出的结构化记录写入 SQLite（事实表 + 维度表，含来源追踪），
生成接入清单 manifest.json 与清洗统计 pipeline_meta，供看板/计划表/问答使用。
"""
import datetime
import json
import os

from knowledge.db import get_conn, init_db, execute, execute_many
from knowledge.schema import DB_SCHEMA

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class KnowledgeLoader:
    def __init__(self, db_path):
        self.db_path = db_path
        self.conn = get_conn(db_path)
        init_db(self.conn, DB_SCHEMA)
        self._migrate()

    def _migrate(self):
        """旧库结构迁移：fact_formulas 缺 created_by 列时补齐（CREATE IF NOT EXISTS 不会加列）"""
        cols = [r[1] for r in self.conn.execute("PRAGMA table_info(fact_formulas)").fetchall()]
        if "created_by" not in cols:
            self.conn.execute("ALTER TABLE fact_formulas ADD COLUMN created_by TEXT")
            self.conn.commit()

    # ---------------- 幂等清理 ----------------
    def reset_tables(self):
        for t in ("fact_projects", "fact_formulas", "fact_failures",
                  "fact_materials", "fact_tests", "fact_batches",
                  "fact_product_costs", "dim_products", "dim_requirements",
                  "dim_process_params", "dim_standards", "dim_literature",
                  "research_plan", "pipeline_meta"):
            execute(self.conn, f"DELETE FROM {t}")

    # ---------------- 加载 ----------------
    def load(self, clean):
        self.reset_tables()
        stats = {}

        # ① 产品主数据 -> dim_products（同时建立反查字典）
        prod_map = {}
        rows = []
        for p in clean["products"]["records"]:
            prod_map[p["product_id"]] = p
            rows.append((
                p["product_id"], p["product_name"], p["series"], p["application"],
                p["polyol_system"], p["iso_type"], p["solid_content"], p["viscosity"],
                p["modulus_100"], p["hardness"], p["eco_class"], p["prod_status"],
                int(p["launch_year"]) if p["launch_year"] else None, p["source_file"],
            ))
        execute_many(self.conn, """
            INSERT OR REPLACE INTO dim_products
            (product_id, product_name, series, application, polyol_system, iso_type,
             solid_content, viscosity, modulus_100, hardness, eco_class, prod_status,
             launch_year, source_file)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, rows)
        stats["products"] = len(rows)

        # ② 研发项目 -> fact_projects（系列/应用经关联产品反查）
        rows = []
        for d in clean["projects"]["records"]:
            prod = prod_map.get(d.get("related_product") or "", {})
            rows.append((
                d["project_id"], d["project_name"], d.get("project_type") or "",
                d.get("owner") or "",
                prod.get("series") or "", prod.get("application") or "",
                d.get("target_properties") or "",
                json.dumps({"components": d.get("formula_idea") or [],
                            "idea_text": d.get("formula_idea_text") or ""},
                           ensure_ascii=False),
                prod.get("series") or "",
                d.get("related_product") or "", d.get("budget"),
                d.get("duration_days"), d.get("result") or "success", d.get("status") or "",
                d["source_file"], d["source_file"], _now(),
            ))
        execute_many(self.conn, """
            INSERT OR REPLACE INTO fact_projects
            (project_id, project_name, project_type, owner, material_system, domain,
             target_properties, formula_idea, process_route, related_product, budget,
             duration_days, result, status, source_doc, source_file, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, rows)
        stats["projects"] = len(rows)

        # ③ 客户需求 -> dim_requirements
        rows = []
        for r in clean["requirements"]["records"]:
            rows.append((
                r["req_id"], r["customer"], r["customer_type"], r["application"],
                r["key_requirements"], r["peel_req"], r["hydrolysis_req"],
                r["abrasion_req"], r["eco_req"], r["target_price"], r["monthly_volume"],
                r["recv_date"], r["status"], r["product_id"], r["project_id"],
                r["source_file"],
            ))
        execute_many(self.conn, """
            INSERT OR REPLACE INTO dim_requirements
            (req_id, customer, customer_type, application, key_requirements,
             peel_req, hydrolysis_req, abrasion_req, eco_req, target_price,
             monthly_volume, recv_date, status, product_id, project_id, source_file)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, rows)
        stats["requirements"] = len(rows)

        # ④ 实验记录 -> fact_formulas（系列/应用经目标产品反查；含测试透视结果）
        rows = []
        for f in clean["experiments"]["records"]:
            prod = prod_map.get(f.get("product_id") or "", {})
            rows.append((
                f["formula_id"], prod.get("series") or "", prod.get("application") or "",
                f.get("main_component") or "",
                json.dumps(f.get("components") or [], ensure_ascii=False),
                f.get("process_route") or "",
                json.dumps(f.get("process_params") or {}, ensure_ascii=False),
                json.dumps(f.get("properties") or {}, ensure_ascii=False),
                f.get("result") or "FAIL",
                f.get("product_id") or "", f.get("project_id") or "",
                f.get("exp_type") or "", f.get("record_date") or "",
                f.get("created_by") or "",
                f["source_file"], "", _now(),
            ))
        execute_many(self.conn, """
            INSERT OR REPLACE INTO fact_formulas
            (formula_id, material_system, domain, main_component, components,
             process_route, process_params, properties, result, product_id,
             project_id, exp_type, record_date, created_by, source_file, source_batch, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, rows)
        stats["formulas"] = len(rows)

        # ⑤ 性能测试明细 -> fact_tests
        rows = []
        for t in clean["tests"]["records"]:
            rows.append((
                t["test_id"], t["ref_id"], t["sample_type"], t["product_id"],
                t["test_item"], t["unit"], t["test_method"], t["test_env"],
                t["value_num"], t["value_text"], t["judge_standard"], t["judge_result"],
                t["source_file"],
            ))
        execute_many(self.conn, """
            INSERT OR REPLACE INTO fact_tests
            (test_id, ref_id, sample_type, product_id, test_item, unit, test_method,
             test_env, value_num, value_text, judge_standard, judge_result, source_file)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, rows)
        stats["tests"] = len(rows)

        # ⑥ 问题案例 -> fact_failures（产品名/系列/应用经涉及产品反查）
        rows = []
        for c in clean["cases"]["records"]:
            prod = prod_map.get(c.get("related_product") or "", {})
            rows.append((
                c["failure_id"], prod.get("product_name") or c.get("related_product") or "",
                prod.get("series") or "", prod.get("application") or "",
                c.get("target_properties") or "",
                c.get("failure_phenomenon") or "", c.get("root_cause") or "",
                json.dumps(c.get("root_cause_tags") or [], ensure_ascii=False),
                c.get("lesson") or "", c.get("correction") or "",
                c.get("phase") or "", c.get("severity") or "", c.get("loss_amount"),
                c.get("case_date") or "", c.get("close_status") or "",
                c.get("related_product") or "", c.get("related_batch") or "",
                c["source_file"], _now(),
            ))
        execute_many(self.conn, """
            INSERT OR REPLACE INTO fact_failures
            (failure_id, project_name, material_system, domain, target_properties,
             failure_phenomenon, root_cause, root_cause_tags, lesson, correction,
             phase, severity, loss_amount, case_date, close_status,
             related_product, related_batch, source_file, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, rows)
        stats["failures"] = len(rows)

        # ⑦ 原材料价格 -> fact_materials
        rows = []
        for m in clean["prices"]["records"]:
            rows.append((m["month"], m["material_name"], m["category"],
                         m["price"], m["mom_pct"], m["source_file"]))
        execute_many(self.conn, """
            INSERT OR REPLACE INTO fact_materials
            (month, material_name, category, price, mom_pct, source_file)
            VALUES (?,?,?,?,?,?)
        """, rows)
        stats["materials"] = len(rows)

        # ⑧ 工艺参数基线 -> dim_process_params
        rows = []
        for p in clean["process_params"]["records"]:
            rows.append((p["product_id"], p["step"], p["param_name"], p["std_value"],
                         p["upper_limit"], p["lower_limit"], p["unit"],
                         p["ctrl_level"], p["monitor"], p["source_file"]))
        execute_many(self.conn, """
            INSERT OR REPLACE INTO dim_process_params
            (product_id, step, param_name, std_value, upper_limit, lower_limit,
             unit, ctrl_level, monitor, source_file)
            VALUES (?,?,?,?,?,?,?,?,?,?)
        """, rows)
        stats["process_params"] = len(rows)

        # ⑨ 批次生产记录 -> fact_batches
        rows = []
        for b in clean["batches"]["records"]:
            rows.append((b["batch_id"], b["produce_date"], b["product_id"],
                         b["production_line"], b["feed_amount_kg"], b["pre_temp_real"],
                         b["pre_time_h"], b["max_temp"], b["stir_rpm"], b["vacuum_mpa"],
                         b["nco_content"], b["viscosity"], b["solid_content"],
                         b["appearance"], b["yield_pct"], b["operator"],
                         b["judge_result"], b["remark"], b["source_file"]))
        execute_many(self.conn, """
            INSERT OR REPLACE INTO fact_batches
            (batch_id, produce_date, product_id, production_line, feed_amount_kg,
             pre_temp_real, pre_time_h, max_temp, stir_rpm, vacuum_mpa,
             nco_content, viscosity, solid_content, appearance, yield_pct,
             operator, judge_result, remark, source_file)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, rows)
        stats["batches"] = len(rows)

        # ⑩ 产品成本 -> fact_product_costs
        rows = []
        for c in clean["product_costs"]["records"]:
            rows.append((c["product_id"], c["period"], c["raw_cost"], c["solvent_cost"],
                         c["additive_cost"], c["energy_cost"], c["labor_cost"],
                         c["mfg_cost"], c["package_cost"], c["total_cost"],
                         c["sale_price"], c["gross_margin"], c["source_file"]))
        execute_many(self.conn, """
            INSERT OR REPLACE INTO fact_product_costs
            (product_id, period, raw_cost, solvent_cost, additive_cost, energy_cost,
             labor_cost, mfg_cost, package_cost, total_cost, sale_price, gross_margin, source_file)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, rows)
        stats["product_costs"] = len(rows)

        # ⑪ 行业标准 -> dim_standards
        rows = []
        for s in clean["standards"]["records"]:
            rows.append((s["standard_id"], s["standard_code"], s["title"],
                         s["category"], s["scope"], s["relevance"], s["source_file"]))
        execute_many(self.conn, """
            INSERT OR REPLACE INTO dim_standards
            (standard_id, standard_code, title, category, scope, relevance, source_file)
            VALUES (?,?,?,?,?,?,?)
        """, rows)
        stats["standards"] = len(rows)

        # ⑫ 公开技术资料 -> dim_literature
        rows = []
        for l in clean["literature"]["records"]:
            rows.append((l["lit_id"], l["lit_type"], l["title"], l["source"],
                         int(l["year"]) if l["year"] else None, l["tags"],
                         l["abstract"], l["relevance"], l["source_file"]))
        execute_many(self.conn, """
            INSERT OR REPLACE INTO dim_literature
            (lit_id, lit_type, title, source, year, tags, abstract, relevance, source_file)
            VALUES (?,?,?,?,?,?,?,?,?)
        """, rows)
        stats["literature"] = len(rows)

        # 清洗统计 -> pipeline_meta（供看板"清洗对比"区块）
        meta = {
            "docs_parsed": clean["docs_parsed"],
            "docs_failed": clean["docs_failed"],
            "parse_success_rate": round(clean["docs_parsed"] / max(
                clean["docs_parsed"] + clean["docs_failed"], 1) * 100, 1),
            "exp_raw_rows": clean["experiments"]["raw_rows"],
            "exp_cleaned_rows": clean["experiments"]["cleaned_rows"],
            "exp_duplicates": clean["experiments"]["duplicates"],
            "exp_before_completeness": clean["experiments"].get("before_completeness", {}),
            "exp_after_completeness": clean["after_completeness"],
            "failures_count": clean["cases"]["cleaned_rows"],
            "tests_count": clean["tests"]["cleaned_rows"],
            "products_count": clean["products"]["cleaned_rows"],
            "requirements_count": clean["requirements"]["cleaned_rows"],
            "prices_count": clean["prices"]["cleaned_rows"],
            "process_params_count": clean["process_params"]["cleaned_rows"],
            "batches_count": clean["batches"]["cleaned_rows"],
            "product_costs_count": clean["product_costs"]["cleaned_rows"],
            "standards_count": clean["standards"]["cleaned_rows"],
            "literature_count": clean["literature"]["cleaned_rows"],
            "entity_total": clean["entity_total"],
            "loaded_at": _now(),
        }
        for k, v in meta.items():
            execute(self.conn, "INSERT OR REPLACE INTO pipeline_meta(key, value) VALUES(?,?)",
                    (k, json.dumps(v, ensure_ascii=False)))

        # 接入清单 manifest.json（供区块①数据接入总览）
        manifest = {
            "generated_at": _now(),
            "dataset": clean.get("dataset_dir", ""),
            "sources": {
                "products": {"kind": "产品主数据", "formats": ["CSV"], "encoding": "UTF-8-BOM",
                             "count": clean["products"]["cleaned_rows"],
                             "source_file": clean["products"]["source_file"],
                             "异构特征": "产品编号 HD-xxx 主键，中文表头"},
                "projects": {"kind": "研发项目", "formats": ["CSV", "Markdown×5"],
                             "encoding": "UTF-8-BOM",
                             "count": clean["projects"]["cleaned_rows"],
                             "source_file": clean["projects"]["source_file"],
                             "异构特征": "经关联产品编号反查实验与系列"},
                "requirements": {"kind": "客户需求", "formats": ["CSV", "Markdown×2"],
                                 "encoding": "UTF-8-BOM",
                                 "count": clean["requirements"]["cleaned_rows"],
                                 "source_file": clean["requirements"]["source_file"],
                                 "异构特征": "文本+结构化要求混合，状态流转"},
                "experiments": {"kind": "实验记录", "formats": ["CSV"], "encoding": "UTF-8-BOM",
                                "count": clean["experiments"]["cleaned_rows"],
                                "source_file": clean["experiments"]["source_file"],
                                "异构特征": "29 列宽表，约2%缺失，'—'占位符"},
                "test_results": {"kind": "性能测试", "formats": ["CSV"], "encoding": "UTF-8-BOM",
                                 "count": clean["tests"]["cleaned_rows"],
                                 "source_file": clean["tests"]["source_file"],
                                 "异构特征": "长表(一行一项测试)，数值/文本混列"},
                "cases": {"kind": "问题案例", "formats": ["CSV", "8D Markdown×10"],
                          "encoding": "UTF-8-BOM",
                          "count": clean["cases"]["cleaned_rows"],
                          "source_file": clean["cases"]["source_file"],
                          "异构特征": "根因人工标注(人机料法环测)"},
                "prices": {"kind": "原材料价格", "formats": ["CSV"], "encoding": "UTF-8-BOM",
                           "count": clean["prices"]["cleaned_rows"],
                           "source_file": clean["prices"]["source_file"],
                           "异构特征": "26 种原料 × 24 月时序"},
                "process_params": {"kind": "工艺参数基线", "formats": ["CSV", "Markdown"],
                                   "encoding": "UTF-8-BOM",
                                   "count": clean["process_params"]["cleaned_rows"],
                                   "source_file": clean["process_params"]["source_file"],
                                   "异构特征": "产品×工序×参数三级主键"},
                "batches": {"kind": "批次生产记录", "formats": ["CSV"], "encoding": "UTF-8-BOM",
                            "count": clean["batches"]["cleaned_rows"],
                            "source_file": clean["batches"]["source_file"],
                            "异构特征": "300批次 × 18列工艺参数实测值"},
                "product_costs": {"kind": "产品成本", "formats": ["CSV"], "encoding": "UTF-8-BOM",
                                  "count": clean["product_costs"]["cleaned_rows"],
                                  "source_file": clean["product_costs"]["source_file"],
                                  "异构特征": "40产品 × 7季度成本分解"},
                "standards": {"kind": "行业标准", "formats": ["CSV", "Markdown"],
                              "encoding": "UTF-8-BOM",
                              "count": clean["standards"]["cleaned_rows"],
                              "source_file": clean["standards"]["source_file"],
                              "异构特征": "国标/行标/企标三级分类"},
                "literature": {"kind": "公开技术资料", "formats": ["CSV", "Markdown"],
                               "encoding": "UTF-8-BOM",
                               "count": clean["literature"]["cleaned_rows"],
                               "source_file": clean["literature"]["source_file"],
                               "异构特征": "42篇综述/论文，含主题标签与相关性等级"},
                "docs": {"kind": "研发文档", "formats": ["Markdown"],
                         "encoding": "UTF-8", "count": clean["docs_parsed"],
                         "source_file": "", "异构特征": "立项/总结/需求书/8D/综述散布多目录"},
                "rag": {"kind": "AI训练语料", "formats": ["JSONL"], "encoding": "UTF-8",
                        "count": 222, "source_file": "12_AI训练语料/rag_chunks.jsonl",
                        "异构特征": "RAG分块169 + QA对53"},
            },
        }
        manifest_path = os.path.join(ROOT, "data", "sources", "manifest.json")
        os.makedirs(os.path.dirname(manifest_path), exist_ok=True)
        with open(manifest_path, "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, ensure_ascii=False, indent=2)

        self.conn.commit()
        print(f"[知识库层] 落库完成: 产品 {stats['products']} / 项目 {stats['projects']} / "
              f"需求 {stats['requirements']} / 实验 {stats['formulas']} / "
              f"测试 {stats['tests']} / 案例 {stats['failures']} / "
              f"价格 {stats['materials']} / 工艺 {stats['process_params']} / "
              f"批次 {stats['batches']} / 成本 {stats['product_costs']} / "
              f"标准 {stats['standards']} / 文献 {stats['literature']}")
        return stats
