# -*- coding: utf-8 -*-
"""
RAG 检索质量评测（离线）

- 用 12_AI训练语料/qa_pairs.jsonl 的 53 条 instruction 作为查询，检索 top3。
- 命中判定（对每条 (查询, chunk) 独立判定，任一满足即算命中）：
    A) 长公共子串：chunk 的 title+text 与该条 output 存在长度 >= 6 的公共子串
       （用 6-gram 集合判定，与"LCS>=6"完全等价）；
    B) 证据词重合 >= 2 个，证据词由三部分构成：
       - chunk.tags 中出现在 output 文本里的标签（单字标签如"料/环/法"证据太弱，不计）；
       - output 中的代码型关键词（含字母、长度 >= 4 的拉丁串，如 HD-W108、
         material_prices.csv、NCO%）出现在 chunk 的 title+text 里；
       - output 中的判别性中文 2-gram（该 2-gram 在全部索引文档中的出现文档数
         df <= DF_MAX，即仅少数文档含有的判别性词元）出现在 chunk 的 title+text 里。
      三部分计数之和 >= 2 判为命中（对应任务书"tags/关键词重合>=2"的判定）。
- 指标：hit@1、hit@3、MRR（以第一条命中 chunk 的排名计倒数，未命中记 0）。
- 结果写入 storage/ml/rag_eval.json（指标 + 判定说明 + 逐条明细），stdout 打印汇总。

运行：.venv\\Scripts\\python.exe tests\\eval_rag.py
"""

import json
import os
import re
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from agent.retriever import get_index, tokenize  # noqa: E402

QA_RELPATH = os.path.join("data", "企业B_材料研发", "模拟数据集_v1.0",
                          "12_AI训练语料", "qa_pairs.jsonl")
OUT_PATH = os.path.join(_PROJECT_ROOT, "storage", "ml", "rag_eval.json")
TOP_K = 3
N_SUBSTR = 6   # 公共子串长度阈值
DF_MAX = 10    # 判别性 2-gram 的最大文档频数（全索引 217 篇中的出现篇数上限）

CRITERION_DESC = (
    "命中判定（任一满足即算该条命中）："
    "A) chunk 的 title+text 与 output 存在长度>=6 的公共子串（6-gram 集合等价判定 LCS>=6）；"
    "B) 证据词重合>=2：①chunk.tags 中出现在 output 的标签（单字标签不计）"
    "②output 的代码型关键词（含字母、长度>=4 的拉丁串，如 HD-W108/material_prices.csv）"
    "出现在 chunk 的 title+text 中 "
    "③output 的判别性中文 2-gram（索引内文档频数 df<=%d）出现在 chunk 的 title+text 中。" % DF_MAX
)

_CODE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-_/%]{3,}")


def _is_cjk(ch):
    return 0x4E00 <= ord(ch) <= 0x9FFF


def _extract_codes(text):
    """提取代码型关键词：长度>=4 且至少含一个字母的拉丁串。"""
    return {m for m in _CODE_RE.findall(text) if any(c.isalpha() for c in m)}


def _has_common_substring(a, b, n=N_SUBSTR):
    """判断 a、b 是否存在长度 >= n 的公共子串（6-gram 哈希，等价于 LCS>=n）。"""
    if len(a) < n or len(b) < n:
        return False
    grams = {a[i:i + n] for i in range(len(a) - n + 1)}
    return any(b[i:i + n] in grams for i in range(len(b) - n + 1))


def _extract_bigrams(text):
    """提取文本中的中文 2-gram（与检索端切词一致的词元）。"""
    return {t for t in tokenize(text)
            if len(t) == 2 and _is_cjk(t[0]) and _is_cjk(t[1])}


def _evidence(chunk_title, chunk_text, tags, output, index):
    """返回命中证据说明；未命中返回 None。"""
    haystack = chunk_title + "\n" + chunk_text
    if _has_common_substring(output, haystack):
        return "LCS>=%d" % N_SUBSTR
    # 证据词重合：标签 + 代码型关键词 + 判别性 2-gram
    tag_hits = sum(1 for t in set(tags or []) if len(t) > 1 and t in output)
    kw_hits = sum(1 for k in _extract_codes(output) if k in haystack)
    bigram_hits = 0
    for g in _extract_bigrams(output):
        if index.doc_freq(g) <= DF_MAX and g in haystack:
            bigram_hits += 1
    if tag_hits + kw_hits + bigram_hits >= 2:
        return "tags/keywords>=2(标签%d+代码词%d+判别词%d)" % (
            tag_hits, kw_hits, bigram_hits)
    return None


def load_qa():
    """读取 qa_pairs.jsonl（相对项目根定位）。"""
    path = os.path.join(_PROJECT_ROOT, QA_RELPATH)
    items = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                items.append(json.loads(line))
    return items


def main():
    index = get_index()
    full_docs = {d["chunk_id"]: d for d in index.docs}
    qa_list = load_qa()
    if not qa_list or not index.docs:
        print("[评测] 语料或 QA 数据缺失，无法评测。")
        return 1

    details = []
    n_hit1 = 0
    n_hit3 = 0
    mrr_sum = 0.0
    miss_examples = []

    for qi, qa in enumerate(qa_list, 1):
        instruction = str(qa.get("instruction", "")).strip()
        output = str(qa.get("output", ""))
        results = index.search(instruction, top_k=TOP_K)

        top3 = []
        first_hit_rank = None
        for rank, r in enumerate(results, 1):
            doc = full_docs.get(r["chunk_id"], {})
            ev = _evidence(r["title"], doc.get("text", ""),
                           doc.get("tags") or [], output, index)
            top3.append({
                "rank": rank,
                "chunk_id": r["chunk_id"],
                "title": r["title"],
                "doc_type": r["doc_type"],
                "source": r["source"],
                "score": r["score"],
                "hit": bool(ev),
                "evidence": ev or "",
            })
            if ev and first_hit_rank is None:
                first_hit_rank = rank

        hit1 = bool(top3 and top3[0]["hit"])
        hit3 = first_hit_rank is not None
        n_hit1 += int(hit1)
        n_hit3 += int(hit3)
        mrr_sum += (1.0 / first_hit_rank) if hit3 else 0.0
        if not hit3 and len(miss_examples) < 53:
            miss_examples.append(instruction)

        details.append({
            "idx": qi,
            "instruction": instruction,
            "category": qa.get("category", ""),
            "hit@1": hit1,
            "hit@3": hit3,
            "first_hit_rank": first_hit_rank,
            "top3": top3,
        })

    total = len(qa_list)
    summary = {
        "num_queries": total,
        "top_k": TOP_K,
        "hit@1": round(n_hit1 / total, 4),
        "hit@3": round(n_hit3 / total, 4),
        "MRR": round(mrr_sum / total, 4),
        "index_stats": index.stats(),
        "hit_criterion": CRITERION_DESC,
    }

    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as fh:
        json.dump({"summary": summary, "details": details},
                  fh, ensure_ascii=False, indent=2)

    # ---------------- stdout 汇总 ----------------
    print("[评测] 查询数=%d  索引块数=%d" % (total, len(index.docs)))
    print("[指标] hit@1=%.4f (%d/%d)  hit@3=%.4f (%d/%d)  MRR=%.4f"
          % (summary["hit@1"], n_hit1, total,
             summary["hit@3"], n_hit3, total, summary["MRR"]))
    print("[判定] %s" % CRITERION_DESC)
    print("[输出] %s" % OUT_PATH)
    if miss_examples:
        print("[未命中 %d 条]：" % len(miss_examples))
        for q in miss_examples:
            print("  - %s" % q)
    return 0


if __name__ == "__main__":
    sys.exit(main())
