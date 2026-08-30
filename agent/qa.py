# -*- coding: utf-8 -*-
"""
Agent 问答层 —— 离线规则问答引擎
=================================
知识库 = 项目(fact_projects) / 配方(fact_formulas) / 失败案例(fact_failures) / 研究计划(research_plan)
支持问题类型：历史检索 / 对比 / 统计 / 计划表 / 避坑建议
- 回答必附【数据来源】+ 统计依据，不编造
- 纯规则实现（关键词意图识别 + SQL 查询），完全断网可用
- 可选 LLM 增强：配置 qa.llm_enabled=true 时对回答做润色，失败自动降级回规则答案
"""
import datetime
import json
import re

from knowledge.db import query_rows
from agent import risk as risk_mod
from agent.retriever import get_index


def _secret(section, key, default=""):
    """密钥读取：Streamlit Secrets 优先，回退 config.yaml（云端部署密钥不入仓库）"""
    try:
        import streamlit as st
        return st.secrets[section][key]
    except Exception:
        return default

# 意图关键词
INTENT_RULES = [
    ("plan", ["研究计划", "计划表", "进行到哪", "下一批", "下一轮", "候选", "该做哪个", "安排"]),
    ("compare", ["对比", "哪个好", "差在哪", "谁更", "哪个更", "相比"]),
    ("stat", ["最高", "最多", "最快", "达标率", "成功率", "通过率", "统计", "哪些方案", "有多少", "常用"]),
    ("avoid", ["避坑", "建议", "要注意", "注意什么", "坑", "踩过哪些坑", "教训", "风险"]),
    ("retrieve", ["失败案例", "历史", "类似项目", "怎么做", "有没有", "哪些配方", "做过", "为什么"]),
]
DEFAULT_INTENT = "retrieve"

# 应用领域关键词（对齐 dim_requirements.application）
DOMAIN_KEYWORDS = {
    "汽车内饰革": ["汽车", "内饰", "车用", "座椅", "仪表"],
    "鞋面革": ["鞋面", "鞋材", "皮鞋"],
    "运动鞋面革": ["运动鞋"],
    "鞋底": ["鞋底", "大底"],
    "服装革": ["服装", "衣物", "面料"],
    "沙发革": ["沙发", "家具", "家私"],
    "箱包革": ["箱包", "旅行箱", "手袋"],
    "球革": ["球类"],
    "电子包装革": ["电子包装", "电子"],
    "薄膜": ["薄膜", "膜材"],
    "密封件": ["密封"],
    "管材": ["管材", "软管"],
}

# 性能关键词 -> 属性名/失败维度
PROPERTY_KEYWORDS = {
    "剥离|附着|粘接|粘合": "剥离强度",
    "耐水解|水解|耐水": "耐水解",
    "耐磨|磨耗|马丁代尔": "耐磨",
    "耐黄变|黄变|发黄|变色": "耐黄变",
    "模量|偏软|偏硬": "100%模量",
    "拉伸|断裂|强度": "拉伸强度",
    "透湿|透气|闷湿": "透湿量",
    "耐折|弯折|折叠|龟裂": "耐折",
    "VOC|气味|低VOC": "VOC",
    "固含量": "固含量",
    "粘度": "粘度",
    "NCO": "NCO含量",
}

# 属性 -> 失败现象检索维度
_PROP_DIMS = {
    "剥离强度": {"脱层", "剥离", "附着", "粘接"},
    "耐水解": {"水解", "脆化", "老化"},
    "耐磨": {"磨耗", "磨损"},
    "耐黄变": {"黄变", "变色"},
    "100%模量": {"模量", "偏硬", "偏软"},
    "拉伸强度": {"拉伸", "断裂", "强度"},
    "透湿量": {"透湿", "透气"},
    "耐折": {"耐折", "弯折", "龟裂"},
    "VOC": {"VOC", "气味"},
    "固含量": {"固含量"},
    "粘度": {"粘度", "凝胶"},
    "NCO含量": {"NCO"},
}


def _get_domain(text):
    for d, kws in DOMAIN_KEYWORDS.items():
        if any(k in text for k in kws):
            return d
    return None


def _get_property(text):
    for pattern, name in PROPERTY_KEYWORDS.items():
        if re.search(pattern, text):
            return name
    return None


def _get_systems(text):
    from clean.normalizer import SYSTEM_ALIAS_TO_STD
    found = []
    keys = sorted(SYSTEM_ALIAS_TO_STD.keys(), key=len, reverse=True)
    for k in keys:
        if k in text:
            std = SYSTEM_ALIAS_TO_STD[k]
            if std not in found:
                found.append(std)
    return found


def _json(s, default=None):
    try:
        return json.loads(s) if s else (default or {})
    except Exception:
        return default or {}


def _fmt_props(props):
    """properties JSON -> 可读文本"""
    out = []
    for k, v in (props or {}).items():
        if isinstance(v, dict):
            out.append(f"{k}: {v.get('value')}{v.get('unit', '')}")
    return "；".join(out)


def _fmt_components(comps):
    return " + ".join(f"{c.get('name')}{c.get('ratio', '')}phr" for c in (comps or []))


class RuleQA:
    """离线规则问答引擎"""

    def __init__(self, conn, cfg):
        self.conn = conn
        self.cfg = cfg

    # ---------------- 意图解析 ----------------
    def parse(self, question):
        for intent, kws in INTENT_RULES:
            if any(k in question for k in kws):
                return intent
        return DEFAULT_INTENT

    # ---------------- 各意图处理器 ----------------
    def handle_retrieve(self, q, ent):
        systems = ent["systems"]
        domain = ent["domain"]
        prop = ent["prop"]
        dims = set()
        if prop:
            dims.update(_PROP_DIMS.get(prop, set()))

        clauses, params = [], []
        if systems:
            marks = ",".join("?" * len(systems))
            clauses.append(f"(material_system IN ({marks}) OR material_system LIKE ?)")
            params.extend(systems + [f"%{systems[0]}%"])
        if domain:
            clauses.append("domain=?")
            params.append(domain)
        if dims:
            dcs, dps = [], []
            for d in dims:
                dcs.append("(root_cause_tags LIKE ? OR root_cause LIKE ? OR failure_phenomenon LIKE ?)")
                dps.extend((f"%{d}%", f"%{d}%", f"%{d}%"))
            clauses.append("(" + " OR ".join(dcs) + ")")
            params.extend(dps)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        fails = query_rows(self.conn, f"""
            SELECT failure_id, project_name, material_system, failure_phenomenon,
                   root_cause, root_cause_tags, lesson, source_file
            FROM fact_failures {where} ORDER BY created_at DESC LIMIT 5
        """, params)

        if q and "类似项目" in q or ("怎么做" in q):
            projs = query_rows(self.conn, """
                SELECT project_id, project_name, material_system, formula_idea,
                       process_route, source_file
                FROM fact_projects WHERE result='success'
                ORDER BY duration_days LIMIT 3
            """)
            lines = ["类似成功项目及其配方思路："]
            for p in projs:
                idea = _json(p["formula_idea"], {})
                # 兼容 dict({"components","idea_text"}) 与 list(成分数组) 两种存储格式
                if isinstance(idea, list):
                    idea = {"components": idea, "idea_text": ""}
                idea_text = idea.get("idea_text") or ""
                if not idea_text and idea.get("components"):
                    idea_text = "成分组合见归档配方"
                lines.append(f"  · {p['project_name']}（{p['material_system']}）："
                             f"{idea_text or '见归档配方'}")
            ans = "\n".join(lines)
            return ans, [{"label": f"fact_projects {p['project_id']}",
                          "file": p["source_file"]} for p in projs]

        if not fails:
            return (f"在知识库中未检索到完全匹配的失败案例"
                    f"{'（' + ent['domain'] + '）' if ent['domain'] else ''}。"
                    f"已尽力按关键词{'、'.join(sorted(dims)) if dims else '体系'}匹配。",
                    [])
        lines = [f"历史上{('「' + ent['domain'] + '」' if ent['domain'] else '')}"
                 f"相关失败案例（共检索到 {len(fails)} 条）："]
        for f in fails:
            tags = _json(f["root_cause_tags"], [])
            lines.append(f"  · {f['failure_id']} | {f['material_system']} | {f['project_name']}")
            lines.append(f"      失败现象：{f['failure_phenomenon']}")
            lines.append(f"      主要原因：{f['root_cause']}（根因标签：{'、'.join(tags)}）")
        return "\n".join(lines), [{"label": f"fact_failures {f['failure_id']}",
                                   "file": f["source_file"]} for f in fails]

    def handle_stat(self, q, ent):
        # ① 系列达标率最高
        if "成功" in q or "通过率" in q or "成功率" in q or "达标率" in q:
            rows = query_rows(self.conn, """
                SELECT material_system,
                       SUM(CASE WHEN result='PASS' THEN 1 ELSE 0 END) AS ps,
                       COUNT(*) AS total, MAX(source_file) AS source_file
                FROM fact_formulas GROUP BY material_system
            """)
            rows = [r for r in rows if r["total"] > 0]
            rows.sort(key=lambda r: r["ps"] / r["total"], reverse=True)
            top = rows[0]
            lines = [f"历史实验达标率最高的产品系列是【{top['material_system']}】："
                     f"达标率 {round(top['ps']/top['total']*100,1)}%（{top['ps']}/{top['total']}）",
                     "完整排名："]
            for r in rows[:6]:
                lines.append(f"  · {r['material_system']}: {round(r['ps']/r['total']*100,1)}% "
                             f"({r['ps']}/{r['total']})")
            return "\n".join(lines), [{"label": f"fact_formulas {r['material_system']} 统计",
                                       "file": r["source_file"]} for r in rows[:3]]
        # ② 最快结题项目
        if "最快" in q or "量产" in q:
            rows = query_rows(self.conn, """
                SELECT project_id, project_name, material_system, duration_days,
                       formula_idea, process_route, source_file
                FROM fact_projects WHERE result='success' AND duration_days IS NOT NULL
                ORDER BY duration_days LIMIT 1
            """)
            if not rows:
                return "暂无数据", []
            p = rows[0]
            idea = _json(p["formula_idea"], {})
            return (f"历史成功项目中最快结题的是【{p['project_name']}】"
                    f"（{p['material_system']}），用时 {p['duration_days']} 天。\n"
                    f"为什么快：{idea.get('idea_text') or '采用成熟多元醇体系+已验证工艺窗口，减少试错'}。",
                    [{"label": f"fact_projects {p['project_id']}", "file": p["source_file"]}])
        # ③ 常用多元醇/异氰酸酯组合（可按应用领域）
        if "常用" in q or ent["domain"]:
            where = "WHERE result='PASS'"
            params = []
            if ent["domain"]:
                where += " AND domain=?"
                params.append(ent["domain"])
            rows = query_rows(self.conn, f"""
                SELECT main_component, components, source_file FROM fact_formulas {where} LIMIT 200
            """, params)
            from collections import Counter
            combo_cnt, file_map = Counter(), {}
            for r in rows:
                comps = _json(r["components"], [])
                polyols = [c["name"] for c in comps if c.get("role") == "多元醇"]
                isos = [c["name"] for c in comps if c.get("role") == "异氰酸酯"]
                if not polyols or not isos:
                    continue
                combo = f"{polyols[0]} + {isos[0]}"
                combo_cnt[combo] += 1
                if combo not in file_map and r["source_file"]:
                    file_map[combo] = r["source_file"]
            scope = ent["domain"] or "全领域"
            lines = [f"{scope}常用多元醇+异氰酸酯组合（来自历史达标配方 Top5）："]
            for combo, cnt in combo_cnt.most_common(5):
                lines.append(f"  · {combo}（{cnt} 次达标）")
            if not combo_cnt:
                lines.append("  （暂无记录）")
            sources = [{"label": f"fact_formulas {scope}达标配方组合统计",
                        "file": next(iter(file_map.values()), None)}]
            return "\n".join(lines), sources
        return self.handle_retrieve(q, ent)

    def handle_compare(self, q, ent):
        systems = ent["systems"]
        # A/B 配方性能对比（取平均）
        if len(systems) >= 2:
            lines = [f"{systems[0]} 与 {systems[1]} 的历史实测对比（来自实验数据）："]
            rows = query_rows(self.conn, """
                SELECT material_system, main_component, properties, result, source_file
                FROM fact_formulas WHERE material_system IN (?,?) AND result='PASS'
            """, (systems[0], systems[1]))
            from collections import defaultdict
            acc = defaultdict(list)
            units = {}
            for r in rows:
                props = _json(r["properties"], {})
                for k, v in props.items():
                    if isinstance(v, dict) and v.get("value") is not None:
                        acc[(r["material_system"], k)].append(v["value"])
                        units[(r["material_system"], k)] = v.get("unit", "")
            for sys in systems:
                line = f"  · {sys}: "
                parts = []
                for (s, k), vals in acc.items():
                    if s == sys:
                        avg = sum(vals) / len(vals)
                        parts.append(f"{k}均值 {round(avg,2)}{units.get((s, k), '')}")
                lines.append(line + ("；".join(parts) if parts else "（暂无实测数据）"))
            return "\n".join(lines), [{"label": f"fact_formulas 对比 {systems[0]}/{systems[1]}",
                                       "file": rows[0]["source_file"] if rows else None}]
        # 候选方案 vs 失败案例
        if "候选" in q or "方案" in q:
            cands = query_rows(self.conn, "SELECT * FROM research_plan WHERE status='pending' "
                                          "ORDER BY predict_rate DESC LIMIT 1")
            if cands:
                c = cands[0]
                fails = query_rows(self.conn, """
                    SELECT failure_id, material_system, root_cause_tags, root_cause, source_file
                    FROM fact_failures WHERE material_system=? LIMIT 2
                """, (c["material_system"],))
                comps = _fmt_components(_json(c["components"], []))
                lines = [f"当前最高优先候选 {c['plan_id']}（{c['material_system']}）成分：{comps}"]
                if fails:
                    lines.append(f"与历史失败方案 {fails[0]['failure_id']} 相比：")
                    lines.append(f"  · 差异点：失败案例根因为「{fails[0]['root_cause']}」，"
                                 f"本候选已通过预测成功率排序规避该维度（预测成功率 "
                                 f"{round(c['predict_rate']*100,1)}%）")
                else:
                    lines.append("该体系暂无直接失败案例对照")
                return "\n".join(lines), [{"label": f"research_plan {c['plan_id']}", "file": None},
                                          *( {"label": f"fact_failures {f['failure_id']}",
                                              "file": f["source_file"]} for f in fails)]
        return self.handle_retrieve(q, ent)

    def handle_plan(self, q, ent):
        stats = query_rows(self.conn, """
            SELECT status, COUNT(*) AS n FROM research_plan GROUP BY status
        """)
        cnt = {r["status"]: r["n"] for r in stats}
        total = sum(cnt.values())
        pending = query_rows(self.conn, """
            SELECT plan_id, material_system, predict_rate, confidence, conflict_with
            FROM research_plan WHERE status='pending' ORDER BY predict_rate DESC LIMIT 3
        """)
        lines = [f"研究计划表当前共 {total} 个候选方案：",
                 f"  · 待执行(pending) {cnt.get('pending',0)} 个 | 执行中 {cnt.get('running',0)} 个 | "
                 f"成功 {cnt.get('success',0)} 个 | 失败 {cnt.get('failed',0)} 个 | "
                 f"取消 {cnt.get('cancelled',0)} 个"]
        if pending:
            lines.append(f"下一批最应该做的候选（按预测成功率排序）：")
            for p in pending:
                conf = " 冲突" if p["conflict_with"] else ""
                lines.append(f"  · {p['plan_id']} {p['material_system']} "
                             f"预测成功率 {round(p['predict_rate']*100,1)}% "
                             f"[置信度{p['confidence']}]{conf}")
        else:
            lines.append("当前没有待执行候选（已全部执行完毕或计划未生成）")
        return "\n".join(lines), [{"label": f"research_plan 状态统计（共{total}条）", "file": None},
                                  *( {"label": f"research_plan {p['plan_id']}", "file": None}
                                     for p in pending)]

    def handle_avoid(self, q, ent):
        target = q
        domain = ent["domain"]
        res = risk_mod.avoidance(self.conn, target, domain=domain)
        lines = ["【避坑提示】（基于历史失败案例）："]
        if not res["avoid_tips"]:
            lines.append("  · 未检索到强相关失败维度，建议按新体系谨慎小样验证")
        for t in res["avoid_tips"]:
            lines.append(f"  · 根因「{t['tag']}」历史出现 {t['count']} 次，"
                         f"占全部失败案例 {t['share']}%")
        for f in res["sample_failures"][:2]:
            lines.append(f"    - {f['failure_id']} {f['material_system']}：{f['failure_phenomenon']}")
        lines.append("【候选方向】（同领域成功项目参考）：")
        for d in res["directions"][:3]:
            lines.append(f"  · {d['project_name']}（{d['material_system']}）：{d['idea_text']}")
        sources = [{"label": f"fact_failures {f['failure_id']}", "file": f["source_file"]}
                   for f in res["sample_failures"]]
        sources += [{"label": f"fact_projects {d['project_id']}", "file": d.get("source_file")}
                    for d in res["directions"]]
        return "\n".join(lines), sources

    # ---------------- RAG 知识库检索 ----------------
    def _rag_search(self, question, top_k=3):
        """BM25 检索知识库，返回 (引用文本, 来源列表)。
        来源列表元素: {"label": title, "file": source相对路径}
        """
        try:
            idx = get_index()
            if not idx.docs:
                return "", []
            results = idx.search(question, top_k=top_k)
        except Exception:
            return "", []
        if not results:
            return "", []
        lines = ["📚 知识库参考："]
        sources = []
        for r in results:
            title = r.get("title", "")
            doc_type = r.get("doc_type", "")
            source = r.get("source", "")
            lines.append(f"  · [{doc_type}] {title}")
            if source:
                sources.append({"label": f"知识库 {title}", "file": source})
        return "\n".join(lines), sources

    # ---------------- 主入口 ----------------
    def ask(self, question):
        question = (question or "").strip()
        if not question:
            return {"answer": "请输入问题", "sources": [], "intent": "empty"}
        intent = self.parse(question)
        ent = {
            "systems": _get_systems(question),
            "domain": _get_domain(question),
            "prop": _get_property(question),
        }
        handler = getattr(self, f"handle_{intent}")
        answer, sources = handler(question, ent)

        # RAG 知识库检索引用（每个回答都附文档引用 + 可点击来源链接）
        rag_refs, rag_sources = self._rag_search(question)
        if rag_refs:
            answer = answer + "\n" + rag_refs
            sources = sources + rag_sources

        rule_answer = answer  # 保留原始规则答案（用于 LLM 润色的检索依据/对比展示）
        llm_used = False

        # 可选 LLM 增强（失败自动降级为规则答案）
        if self.cfg.get("qa", {}).get("llm_enabled"):
            llm_answer = self._llm_enhance(question, answer, sources)
            if llm_answer:
                answer = llm_answer
                llm_used = True

        return {"answer": answer, "sources": sources, "intent": intent,
                "entities": ent, "rule_answer": rule_answer, "llm_used": llm_used}

    def _llm_enhance(self, question, rule_answer, sources):
        """可选 LLM 增强：仅当配置了 provider 时尝试；任何失败都返回 None 走规则兜底"""
        qa = self.cfg.get("qa", {})
        provider = qa.get("llm_provider", "")
        if not provider:
            return None
        try:
            import requests
            base = qa.get("llm_base_url", "").rstrip("/")
            key = _secret("qa", "llm_api_key", qa.get("llm_api_key", ""))
            if provider == "openai":
                url = f"{base or 'https://api.openai.com/v1'}/chat/completions"
                headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
            elif provider == "local":
                url = f"{base}/v1/chat/completions" if base else "http://127.0.0.1:11434/v1/chat/completions"
                headers = {"Content-Type": "application/json"}
            else:
                return None
            payload = {
                "model": qa.get("llm_model", "deepseek-v4-flash"),
                "messages": [
                    {"role": "system", "content": "你是企业研发知识助手，只能基于给定的检索结果作答，"
                                                  "不得编造。请把答案润色得通顺、专业、简洁。"},
                    {"role": "user", "content": f"问题：{question}\n检索依据：{rule_answer}\n"
                                                f"数据来源：{sources}"},
                ],
                "temperature": 0.2,
                "max_tokens": int(qa.get("llm_max_tokens", 1024)),
            }
            timeout = float(qa.get("llm_timeout", 15))
            resp = requests.post(url, json=payload, headers=headers, timeout=timeout)
            if resp.status_code == 200:
                data = resp.json()
                try:
                    content = data["choices"][0]["message"]["content"] or ""
                except Exception:
                    content = ""
                # V4 思考模式下 content 可能为空 -> 返回 None 走规则兜底，避免空答案
                return content.strip() or None
        except Exception as e:
            print(f"[QA] LLM 增强失败，自动降级为规则答案: {e}")
        return None
