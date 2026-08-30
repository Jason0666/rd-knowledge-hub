# -*- coding: utf-8 -*-
"""
根因归因效果抽检脚本
====================
从 cases.csv 抽取 8 条案例，逐条打印：真实标签 vs ML预测 vs 规则预测，并汇总准确率。

- 抽样规则（可复现）：每个出现过的根因类别先各取 1 条（保证 机/测 稀有类被覆盖），
  再用 numpy 随机种子 42 从剩余案例中补足 3 条，共 8 条。
- ML 预测采用「留一法」（LOO）：每次剔除本条后用其余 79 条训练再预测，
  避免"用训练集考自己"造成虚高；全量交叉验证指标见 agent/attribution.py 的 evaluate()。

运行：python tests/eval_attr.py
"""
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent import attribution as attr  # noqa: E402

# Windows 控制台编码兜底
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")


def pick_cases(labels, n_total=8, seed=42):
    """抽 8 条：每个出现过的类别先各取 1 条，再按固定种子补足。"""
    seen, head = set(), []
    for i, lab in enumerate(labels):
        if lab not in seen:
            seen.add(lab)
            head.append(i)
    rest = [i for i in range(len(labels)) if i not in set(head)]
    need = n_total - len(head)
    rng = np.random.RandomState(seed)
    extra = list(rng.choice(rest, size=need, replace=False)) if need > 0 else []
    return head + extra


def main():
    df = attr.load_cases()
    texts, labels = attr.build_corpus(df)
    sel = pick_cases(labels, n_total=8)

    print("=" * 88)
    print(f"根因归因抽检（cases.csv 共 {len(labels)} 条，抽样 8 条；类别覆盖优先 + seed=42 随机补充）")
    print("=" * 88)
    header = f"{'案例编号':<14}{'真实':<5}{'ML预测':<8}{'置信度':<8}{'规则预测':<8}{'ML':<4}{'规则':<4} 问题现象(截断)"
    print(header)
    print("-" * 88)

    ml_ok = rule_ok = 0
    for i in sel:
        text, true_lab = texts[i], labels[i]
        # 留一法(LOO)：剔除本条后训练，预测本条
        tr_t = [t for j, t in enumerate(texts) if j != i]
        tr_l = [l for j, l in enumerate(labels) if j != i]
        pipe = attr.build_pipeline().fit(tr_t, tr_l)
        proba = pipe.predict_proba([text])[0]
        ml_lab = str(pipe.classes_[int(proba.argmax())])
        conf = float(proba.max())
        rule_lab = attr.rule_classify(text)

        ml_hit = "√" if ml_lab == true_lab else "×"
        rule_hit = "√" if rule_lab == true_lab else "×"
        ml_ok += int(ml_lab == true_lab)
        rule_ok += int(rule_lab == true_lab)

        case_no = str(df.iloc[i]["案例编号"])
        brief = text.split("；")[0][:18]
        print(f"{case_no:<14}{true_lab:<5}{ml_lab:<8}{conf:<8.4f}{rule_lab:<8}{ml_hit:<4}{rule_hit:<4}{brief}")

    print("-" * 88)
    print(f"汇总（8 条）：ML(留一法) 准确率 = {ml_ok}/8 = {ml_ok / 8:.2%}；"
          f"规则法 准确率 = {rule_ok}/8 = {rule_ok / 8:.2%}")
    print("注：ML 为逐条留一法(LOO)结果；全量 5 折分层交叉验证指标请运行 python agent/attribution.py")
    print("=" * 88)
    return ml_ok, rule_ok


if __name__ == "__main__":
    main()
