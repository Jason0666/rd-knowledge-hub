# -*- coding: utf-8 -*-
"""
质量问题根因归因模块
====================
比赛命题方向三：质量问题归因 —— 人机料法环测自动打标。

两条归因路径：
1. 机器学习（主路径）：TF-IDF(char_wb, 1~3 gram) + MultinomialNB 多项式朴素贝叶斯，
   训练语料每行 = 「问题现象 + 根因描述」拼接，标签 = 根因类别（人/机/料/法/环/测）；
   ML 预测置信度 < 0.35 时自动回退到关键词规则法（method="rule"）。
2. 关键词规则（兜底）：各类别命中关键词计数，命中数最多者胜出，
   平票按「测>环>机>料>法>人」优先级判定；无任何命中时保守归入"法"。

评估（evaluate）：
- 5 折分层交叉验证（StratifiedKFold, shuffle=True, seed=42）输出 Accuracy / F1宏平均 / 各类 P-R；
- 注意：数据中「机」仅 4 条、「测」仅 2 条，少于 5 折要求（每类样本数须 >= n_splits），
  故主指标在剔除样本数<5 的类别后做标准 5 折分层 CV，另补充全量降折（k=最小类样本数）CV
  以覆盖稀有类别，并输出「规则法单独」在全量上的准确率作为对比基线。

运行：python agent/attribution.py
结果：stdout 打印 + 写入 storage/ml/attr_eval.json

仅依赖：pandas / numpy / scikit-learn。
"""
import json
import sys
from pathlib import Path

import pandas as pd
from sklearn.base import clone
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import (accuracy_score, f1_score,
                             precision_recall_fscore_support)
from sklearn.model_selection import StratifiedKFold
from sklearn.naive_bayes import MultinomialNB
from sklearn.pipeline import Pipeline

# ---------------------------------------------------------------- 路径与常量
ROOT = Path(__file__).resolve().parents[1]                     # 项目根目录 d:/workspace/rd-knowledge-hub
CASES_CSV = ROOT / "data" / "企业B_材料研发" / "模拟数据集_v1.0" / "08_问题案例" / "cases.csv"
EVAL_JSON = ROOT / "storage" / "ml" / "attr_eval.json"

LABELS = ["人", "机", "料", "法", "环", "测"]                   # 人机料法环测 六类标签
CONF_THRESHOLD = 0.35                                          # ML 置信度低于该值回退规则法
SEED = 42                                                      # 交叉验证随机种子
CV_N_SPLITS = 5                                                # 标准 5 折
MIN_CLASS_PER_FOLD = 5                                         # 每类至少需要样本数才可纳入 5 折

# Windows 控制台编码兜底：避免个别字符触发 UnicodeEncodeError
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")

# ---------------------------------------------------------------- 关键词规则兜底字典
# 顺序即平票判定优先级：测 > 环 > 机 > 料 > 法 > 人（越具体的类别越靠前）
RULES = {
    "测": ["用错", "配比", "计量", "称量", "标定", "校准", "器具", "检测", "测量"],
    "环": ["季节", "夏季", "冬季", "高温车间", "车间", "环境", "库温", "运输",
           "烘干线", "氮封", "催化剂", "可操作时间", "结晶", "增稠", "结皮", "DMF", "车速"],
    "机": ["设备", "釜", "底阀", "阀门", "阀", "内漏", "螺杆", "密封", "泵", "收率"],
    "料": ["含水", "水分", "脱水", "水解", "羟值", "供应商", "杂质", "原料", "多元醇",
           "生物基", "抗水解剂", "漏加", "模量", "玻璃化", "PPG", "PBA", "误用"],
    "法": ["工艺", "参数", "窗口", "投料", "转速", "温度", "固含", "乳化", "相反转",
           "滴加", "扩链剂", "贴合温度", "活化", "凝胶", "黄变", "芳族", "UV", "户外",
           "配方", "SOP"],
    "人": ["操作", "人为", "疏忽", "大意", "违规", "培训"],
}
_RULE_PRIORITY = ["测", "环", "机", "料", "法", "人"]           # 平票优先级（与 RULES 顺序一致）

# ---------------------------------------------------------------- 数据加载与语料构建


def _find_col(df, key):
    """按子串定位列名（兼容全角/半角括号等命名差异，如「根因类别(人机料法环测)」）。"""
    for c in df.columns:
        if key in str(c):
            return c
    raise KeyError(f"数据集中未找到包含关键字「{key}」的列，现有列：{list(df.columns)}")


def load_cases():
    """读取问题案例库（UTF-8-BOM 编码）。"""
    df = pd.read_csv(CASES_CSV, encoding="utf-8-sig")
    return df


def build_corpus(df):
    """构建训练语料：每行样本 = 问题现象 + 根因描述 拼接；标签 = 根因类别列。"""
    phen_col = _find_col(df, "问题现象")
    desc_col = _find_col(df, "根因描述")
    label_col = _find_col(df, "根因类别")
    texts = (df[phen_col].fillna("").astype(str) + "；" + df[desc_col].fillna("").astype(str)).tolist()
    labels = df[label_col].fillna("").astype(str).str.strip().tolist()
    bad = {l for l in labels if l and l not in LABELS}
    if bad:
        raise ValueError(f"根因类别出现非法取值：{bad}，仅允许 {'/'.join(LABELS)}")
    return texts, labels


# ---------------------------------------------------------------- 两条归因路径
def build_pipeline():
    """ML 管道：TF-IDF(char_wb, 1~3 gram) + MultinomialNB。
    alpha=0.3：小样本(80条)下默认 alpha=1.0 平滑过强，单文档稀有类(测)的
    独有字词特征会被大类先验淹没，故调低平滑强度增强稀有类判别。"""
    return Pipeline([
        ("tfidf", TfidfVectorizer(analyzer="char_wb", ngram_range=(1, 3))),
        ("nb", MultinomialNB(alpha=0.3)),
    ])


def _rule_scores(text):
    """规则打分：每个类别统计命中的关键词个数（同一关键词只计一次）。"""
    return {lab: sum(1 for kw in RULES.get(lab, []) if kw in text) for lab in _RULE_PRIORITY}


def rule_classify(text):
    """关键词规则兜底：命中数最多者胜出，平票按优先级，无命中保守归入"法"。"""
    scores = _rule_scores(text)
    best, best_score = None, 0
    for lab in _RULE_PRIORITY:
        if scores[lab] > best_score:
            best, best_score = lab, scores[lab]
    return best if best is not None else "法"


_MODEL = None  # 全量语料拟合的全局分类器（懒加载缓存，供 classify 单条调用）


def _get_model():
    """懒加载：在全量案例语料上拟合全局归因分类器。"""
    global _MODEL
    if _MODEL is None:
        texts, labels = build_corpus(load_cases())
        _MODEL = build_pipeline().fit(texts, labels)
    return _MODEL


def classify(text):
    """
    单条文本根因归因。
    返回 {"label": 主类, "proba": {类: 概率}, "method": "ml" 或 "rule"}；
    ML 置信度 < 0.35 时回退关键词规则法（method="rule"）。
    注：训练集中未出现的类别（如"人"）不会出现在 proba 字典中。
    """
    model = _get_model()
    proba = model.predict_proba([text])[0]
    proba_dict = {str(c): round(float(p), 4) for c, p in zip(model.classes_, proba)}
    label = max(proba_dict, key=proba_dict.get)
    if proba_dict[label] < CONF_THRESHOLD:
        return {"label": rule_classify(text), "proba": proba_dict, "method": "rule"}
    return {"label": label, "proba": proba_dict, "method": "ml"}


# ---------------------------------------------------------------- 评估
def _cv_predict(texts, labels, n_splits):
    """分层交叉验证逐折预测（克隆全新管道，折间无泄漏），返回 (y_true, y_pred)。"""
    skf = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=SEED)
    y_true, y_pred = [], []
    for tr_idx, te_idx in skf.split(texts, labels):
        pipe = clone(build_pipeline())
        pipe.fit([texts[i] for i in tr_idx], [labels[i] for i in tr_idx])
        pred = pipe.predict([texts[i] for i in te_idx])
        y_true.extend(labels[i] for i in te_idx)
        y_pred.extend(str(p) for p in pred)
    return y_true, y_pred


def _per_class(y_true, y_pred):
    """各类 P/R/F1/支持数。"""
    order = [l for l in LABELS if l in set(y_true) | set(y_pred)]
    p, r, f, s = precision_recall_fscore_support(y_true, y_pred, labels=order, zero_division=0)
    return {lab: {"precision": round(float(pi), 4), "recall": round(float(ri), 4),
                  "f1": round(float(fi), 4), "support": int(si)}
            for lab, pi, ri, fi, si in zip(order, p, r, f, s)}


def _cv_block(y_true, y_pred, scheme, note=""):
    """汇总一次 CV 的指标块。"""
    order = [l for l in LABELS if l in set(y_true) | set(y_pred)]
    return {
        "scheme": scheme,
        "note": note,
        "n": len(y_true),
        "accuracy": round(float(accuracy_score(y_true, y_pred)), 4),
        "f1_macro": round(float(f1_score(y_true, y_pred, labels=order, average="macro",
                                         zero_division=0)), 4),
        "per_class": _per_class(y_true, y_pred),
    }


def evaluate(df=None):
    """
    评估入口：
    1) ML 5 折分层交叉验证（shuffle, seed=42）→ Accuracy / F1宏平均 / 各类 P-R；
       若存在样本数<5 的类别（本数据：机=4、测=2），主指标改在剔除稀有类后的子集上
       做标准 5 折，并补充全量降折（k=最小类样本数）CV 覆盖稀有类；
    2) 「规则法单独」在全量上的准确率，作为对比基线。
    """
    if df is None:
        df = load_cases()
    texts, labels = build_corpus(df)
    counts = pd.Series(labels).value_counts()

    result = {
        "dataset": {
            "path": str(CASES_CSV),
            "n_cases": len(labels),
            "label_counts": {lab: int(counts.get(lab, 0)) for lab in LABELS},
        },
    }

    # ---- 规则法基线（无需训练，全量评估）----
    rule_pred = [rule_classify(t) for t in texts]
    result["rule_only"] = _cv_block(labels, rule_pred,
                                    scheme="关键词规则法（全量，无训练）",
                                    note="对比基线")

    # ---- ML 交叉验证 ----
    rare = [lab for lab in LABELS if 0 < counts.get(lab, 0) < MIN_CLASS_PER_FOLD]
    if not rare and len(counts) >= CV_N_SPLITS:
        y_true, y_pred = _cv_predict(texts, labels, CV_N_SPLITS)
        result["ml_cv"] = _cv_block(y_true, y_pred,
                                    scheme=f"StratifiedKFold({CV_N_SPLITS}, shuffle=True, "
                                           f"random_state={SEED}) 全量")
    else:
        absent = [lab for lab in LABELS if counts.get(lab, 0) == 0]
        sub_t = [t for t, l in zip(texts, labels) if l not in rare]
        sub_l = [l for l in labels if l not in rare]
        y_true, y_pred = _cv_predict(sub_t, sub_l, CV_N_SPLITS)
        result["ml_cv_5fold"] = _cv_block(
            y_true, y_pred,
            scheme=f"StratifiedKFold({CV_N_SPLITS}, shuffle=True, random_state={SEED}) "
                   f"剔除样本数<{MIN_CLASS_PER_FOLD}的类别",
            note=f"稀有类 {rare}（含未出现类 {absent}）样本不足，"
                 f"无法纳入标准 5 折分层 CV（每类需 ≥{MIN_CLASS_PER_FOLD} 条），故剔除后评估")
        k = int(counts.min())  # 全量降折：k = 最小类样本数，保证每类都会进入测试折
        y_true2, y_pred2 = _cv_predict(texts, labels, k)
        result["ml_cv_all_reduced"] = _cv_block(
            y_true2, y_pred2,
            scheme=f"StratifiedKFold({k}, shuffle=True, random_state={SEED}) 全量（含稀有类）",
            note=f"折数由 5 降为 {k}（受最小类样本数约束），用于覆盖稀有类 机/测 的效果参考")
    return result


# ---------------------------------------------------------------- 主流程
def main():
    result = evaluate()
    ds = result["dataset"]
    print("=" * 68)
    print(f"质量问题根因归因评估（人机料法环测）  数据：{ds['path']}")
    print(f"样本数 n={ds['n_cases']}  各类样本数："
          + "  ".join(f"{lab}={cnt}" for lab, cnt in ds["label_counts"].items()))

    for key in ("ml_cv", "ml_cv_5fold", "ml_cv_all_reduced"):
        if key not in result:
            continue
        blk = result[key]
        print("-" * 68)
        print(f"[ML] {blk['scheme']}  (n={blk['n']})")
        if blk.get("note"):
            print(f"     说明：{blk['note']}")
        print(f"     Accuracy = {blk['accuracy']:.4f}    F1(宏平均) = {blk['f1_macro']:.4f}")
        print("     各类 P / R：")
        for lab, m in blk["per_class"].items():
            print(f"       {lab}: P={m['precision']:.4f}  R={m['recall']:.4f}  "
                  f"F1={m['f1']:.4f}  (support={m['support']})")

    blk = result["rule_only"]
    print("-" * 68)
    print(f"[规则法单独-对比基线] {blk['scheme']}  (n={blk['n']})")
    print(f"     Accuracy = {blk['accuracy']:.4f}    F1(宏平均) = {blk['f1_macro']:.4f}")
    print("     各类 P / R：")
    for lab, m in blk["per_class"].items():
        print(f"       {lab}: P={m['precision']:.4f}  R={m['recall']:.4f}  "
              f"F1={m['f1']:.4f}  (support={m['support']})")
    print("=" * 68)

    EVAL_JSON.parent.mkdir(parents=True, exist_ok=True)
    EVAL_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[OK] 评估结果已写入：{EVAL_JSON}")
    return result


if __name__ == "__main__":
    main()
