# -*- coding: utf-8 -*-
"""
离线 RAG 检索模块（比赛命题方向二：研发知识库 RAG）

功能：
  1. 构建离线 BM25 检索索引（经典 BM25Okapi，k1=1.5 / b=0.75）
     - 语料一：12_AI训练语料/rag_chunks.jsonl 全部 chunk；
       索引文本 = title 拼接 2 次（标题加权）+ text
     - 语料二：数据集目录下递归发现的所有 .md 文档，
       按 500 字滑窗（步长 250，50% 重叠）切块，来源标相对路径
  2. 中文切词：不依赖 jieba，连续中文字符串按"字符 2-gram"切分；
     连续英文/数字串（如 HD-W101、material_prices.csv）整体成一个词
  3. 检索：BM25 打分 + 简单 MMR 去重（同 title 只保留得分最高的一条）
  4. 模块级懒加载单例 get_index()；数据缺失时安全降级为空索引

仅使用 Python 标准库，离线可用，无新增依赖、无联网。
"""

import json
import math
import os
import re
import sys
from collections import Counter

# ---------------------------------------------------------------------------
# 路径与常量
# ---------------------------------------------------------------------------
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DATASET_DIR = os.path.join(
    _PROJECT_ROOT, "data", "企业B_材料研发", "模拟数据集_v1.0")
CHUNKS_RELPATH = os.path.join("12_AI训练语料", "rag_chunks.jsonl")

K1 = 1.5         # BM25 词频饱和参数
B = 0.75         # BM25 文档长度归一化参数
EPSILON = 0.25   # 负 idf 兜底系数（与 rank_bm25.BM25Okapi 同款处理）
MD_WINDOW = 500  # MD 滑窗切块：窗口长度（字符）
MD_STRIDE = 250  # MD 滑窗切块：步长（50% 重叠）
SNIPPET_LEN = 240  # search 返回 text 的截断长度

_CJK_LO, _CJK_HI = 0x4E00, 0x9FFF  # 基本区汉字范围


def tokenize(text):
    """中文按字符 2-gram 切词；英文/数字连续串（含 - _ / . %）整体成词并小写。"""
    tokens = []
    ascii_buf = []
    cjk_buf = []

    def flush_ascii():
        if ascii_buf:
            tokens.append("".join(ascii_buf).lower())
            del ascii_buf[:]

    def flush_cjk():
        if cjk_buf:
            s = "".join(cjk_buf)
            if len(s) == 1:
                tokens.append(s)
            else:
                tokens.extend(s[i:i + 2] for i in range(len(s) - 1))
            del cjk_buf[:]

    for ch in text:
        if _CJK_LO <= ord(ch) <= _CJK_HI:
            flush_ascii()
            cjk_buf.append(ch)
        elif ch.isascii() and (ch.isalnum() or ch in "-_/.%"):
            flush_cjk()
            ascii_buf.append(ch)
        else:  # 标点/符号/空白作为切分边界
            flush_ascii()
            flush_cjk()
    flush_ascii()
    flush_cjk()
    return tokens


class BM25Index:
    """经典 BM25Okapi 检索索引（k1=1.5, b=0.75）。"""

    def __init__(self, dataset_dir=None):
        self.dataset_dir = os.path.abspath(dataset_dir or DEFAULT_DATASET_DIR)
        self.docs = []       # 文档元数据：chunk_id/title/text/doc_type/tags/source
        self._tfs = []       # 每篇文档词频
        self._doclen = []    # 每篇文档词数
        self._avgdl = 0.0
        self._idf = {}
        self._eps = 0.0
        try:
            self._build()
        except Exception as exc:  # 数据缺失/损坏时安全降级为空索引
            sys.stderr.write("[retriever] 索引构建失败，已降级为空索引：%r\n" % (exc,))

    # ------------------------------------------------------------------
    # 语料装载
    # ------------------------------------------------------------------
    def _load_jsonl_chunks(self):
        """读取 rag_chunks.jsonl 全部 chunk。"""
        path = os.path.join(self.dataset_dir, CHUNKS_RELPATH)
        if not os.path.isfile(path):
            return []
        items = []
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                obj = json.loads(line)
                items.append({
                    "chunk_id": str(obj.get("chunk_id", "")),
                    "title": str(obj.get("title", "")),
                    "text": str(obj.get("text", "")),
                    "doc_type": str(obj.get("doc_type", "")),
                    "tags": list(obj.get("tags") or []),
                    "source": str(obj.get("source", "")),
                })
        return items

    @staticmethod
    def _parse_headings(raw):
        """解析 Markdown 标题：返回 (一级标题, [(偏移, 级别, 标题文本), ...])。"""
        h1 = ""
        headings = []
        offset = 0
        for line in raw.splitlines(keepends=True):
            stripped = line.strip()
            if stripped.startswith("#"):
                m = re.match(r"^#{1,6}\s*(.+?)\s*$", stripped)
                if m:
                    level = len(stripped) - len(stripped.lstrip("#"))
                    headings.append((offset, level, m.group(1)))
                    if not h1 and level == 1:
                        h1 = m.group(1)
            offset += len(line)
        return h1, headings

    @staticmethod
    def _heading_at(headings, pos):
        """取 pos 所在小节的标题（优先非一级标题，避免与文档题名重复）。"""
        sub = ""
        for off, level, title in headings:
            if off <= pos:
                if level >= 2:
                    sub = title
            else:
                break
        return sub

    def _load_md_chunks(self):
        """递归发现数据集内全部 .md 文档，按 500 字滑窗切块。"""
        md_files = []
        for root, _dirs, files in os.walk(self.dataset_dir):
            for name in files:
                if name.lower().endswith(".md"):
                    md_files.append(os.path.join(root, name))
        md_files.sort()

        items = []
        seq = 0
        for path in md_files:
            rel = os.path.relpath(path, self.dataset_dir).replace("\\", "/")
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as fh:
                    raw = fh.read()
            except OSError:
                continue
            if not raw.strip():
                continue
            h1, headings = self._parse_headings(raw)
            base_title = h1 or os.path.splitext(os.path.basename(path))[0]
            total = len(raw)
            start = 0
            while start < total:
                window = raw[start:start + MD_WINDOW].strip()
                if len(window) >= 20:  # 过滤过短的尾部碎片
                    sub = self._heading_at(headings, start)
                    title = "%s｜%s" % (base_title, sub) if sub else base_title
                    seq += 1
                    items.append({
                        "chunk_id": "MD-%04d" % seq,
                        "title": title,
                        "text": window,
                        "doc_type": "文档",
                        "tags": [],
                        "source": rel,
                    })
                if start + MD_WINDOW >= total:
                    break
                start += MD_STRIDE
        return items

    # ------------------------------------------------------------------
    # 索引构建与打分
    # ------------------------------------------------------------------
    def _build(self):
        raw_docs = self._load_jsonl_chunks() + self._load_md_chunks()
        df = Counter()
        tfs, doclens = [], []
        for item in raw_docs:
            # 索引文本：title 重复 2 次（标题加权）+ 正文
            tokens = tokenize(
                item["title"] + "\n" + item["title"] + "\n" + item["text"])
            tf = Counter(tokens)
            tfs.append(tf)
            doclens.append(len(tokens))
            for t in tf:
                df[t] += 1

        n = len(raw_docs)
        self.docs = raw_docs
        self._tfs = tfs
        self._doclen = doclens
        self._avgdl = (sum(doclens) / n) if n else 0.0
        if n and df:
            idf_map = {t: math.log(n - d + 0.5) - math.log(d + 0.5)
                       for t, d in df.items()}
            negatives = [v for v in idf_map.values() if v < 0]
            # 高频词 idf 为负时，用负值均值为下限（rank_bm25 的处理方式）
            self._eps = (EPSILON * sum(negatives) / len(negatives)) \
                if negatives else 0.0
            self._idf = {t: (v if v >= 0 else self._eps)
                         for t, v in idf_map.items()}

    def _scores(self, query_tokens):
        """对全部文档计算 BM25 得分。"""
        n = len(self.docs)
        scores = [0.0] * n
        if not n:
            return scores
        qtf = Counter(query_tokens)
        avgdl = self._avgdl or 1.0
        for i in range(n):
            tf = self._tfs[i]
            norm = K1 * (1.0 - B + B * self._doclen[i] / avgdl)
            s = 0.0
            for t, qc in qtf.items():
                f = tf.get(t)
                if f:
                    s += self._idf.get(t, 0.0) * qc * f * (K1 + 1.0) / (f + norm)
            scores[i] = s
        return scores

    # ------------------------------------------------------------------
    # 对外接口
    # ------------------------------------------------------------------
    def search(self, query, top_k=3):
        """检索：BM25 打分 + 同 title 去重（同 title 只留最高分，即简单 MMR）。

        返回列表元素：
          {"chunk_id","title","text"(截断240字),"doc_type","source","score"}
        """
        if not self.docs or not query or not query.strip():
            return []
        q_tokens = tokenize(query)
        if not q_tokens:
            return []
        scores = self._scores(q_tokens)
        order = sorted(range(len(scores)), key=lambda i: (-scores[i], i))
        results = []
        seen_titles = set()
        for i in order:
            if scores[i] <= 0.0:
                break
            doc = self.docs[i]
            if doc["title"] in seen_titles:  # MMR 简单去重
                continue
            seen_titles.add(doc["title"])
            results.append({
                "chunk_id": doc["chunk_id"],
                "title": doc["title"],
                "text": doc["text"][:SNIPPET_LEN],
                "doc_type": doc["doc_type"],
                "source": doc["source"],
                "score": round(scores[i], 4),
            })
            if len(results) >= top_k:
                break
        return results

    def get_doc(self, chunk_id):
        """按 chunk_id 取完整文档（含未截断 text），供评测等使用。"""
        for doc in self.docs:
            if doc["chunk_id"] == chunk_id:
                return doc
        return None

    def doc_freq(self, term):
        """返回包含某词元的文档数（供评测提取判别性关键词使用）。"""
        n = 0
        for tf in self._tfs:
            if tf.get(term):
                n += 1
        return n

    def stats(self):
        """索引规模统计。"""
        n_jsonl = sum(1 for d in self.docs if not d["chunk_id"].startswith("MD-"))
        n_md = len(self.docs) - n_jsonl
        return {"total": len(self.docs), "jsonl_chunks": n_jsonl, "md_chunks": n_md}


# ---------------------------------------------------------------------------
# 模块级懒加载单例
# ---------------------------------------------------------------------------
_INDEX = None


def get_index(dataset_dir=None):
    """懒加载单例：dataset_dir 与已建索引不一致时重建；无数据安全返回空索引。"""
    global _INDEX
    if _INDEX is None or (dataset_dir and
                          os.path.abspath(dataset_dir) != _INDEX.dataset_dir):
        _INDEX = BM25Index(dataset_dir)
    return _INDEX


# ---------------------------------------------------------------------------
# 自测入口：8 条典型问题验证检索质量
# ---------------------------------------------------------------------------
SAMPLE_QUERIES = [
    "湿法聚氨酯树脂粘度偏高怎么排查？",        # 粘度偏高排查
    "汽车革树脂的耐水解性能怎么设计？",        # 耐水解设计
    "水性树脂乳化后增稠、粒径变粗怎么处理？",  # 水性树脂增稠
    "鞋革剥离强度不足的原因与对策？",          # 剥离强度不足
    "浅色革耐黄变配方怎么设计？",              # 耐黄变方案
    "低DMF残留的湿法树脂工艺要点？",           # 低DMF工艺
    "低温环境下沙发革耐折开裂怎么解决？",      # 低温弯折
    "箱包革贴合后开胶是什么原因？",            # 开胶问题
]


def main():
    index = get_index()
    stat = index.stats()
    print("[索引] 语料块总数 %d（rag_chunks %d + MD切片 %d），数据集：%s"
          % (stat["total"], stat["jsonl_chunks"], stat["md_chunks"],
             index.dataset_dir))
    print("-" * 72)
    for qi, query in enumerate(SAMPLE_QUERIES, 1):
        results = index.search(query, top_k=3)
        if results:
            top1 = results[0]
            print("%d. %s" % (qi, query))
            print("   top1: [%s] %s  (score=%.3f, %s)"
                  % (top1["doc_type"], top1["title"], top1["score"],
                     top1["source"]))
        else:
            print("%d. %s" % (qi, query))
            print("   top1: (无结果)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
