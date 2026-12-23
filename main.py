# -*- coding: utf-8 -*-
"""
研发知识中枢 R&D Knowledge Hub —— 一键入口
============================================
启动流程（端到端主流程，关键步骤打印日志）：
  ① 校验企业B模拟数据集（12 类表 + 研发文档，唯一真源）
  ② 清洗知识化（解析/去重/归一/实体抽取）
  ③ 建库（事实表 + 维表 + 清洗统计）
  ④ 生成研究计划表（候选生成 -> 预测成功率排序 -> 冲突置底）
  ⑤ 启动 Streamlit 看板（5 区块）
用法：
  python main.py              # 一键：已有知识库则跳过重复清洗，重建计划表并启动看板
  python main.py --reclean    # 强制重新清洗/落库（数据持久化在 storage/db/rd_knowledge.db）
  python main.py --no-dashboard  # 只跑管线，不启动看板（自测用）
"""
import argparse
import datetime
import logging
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

import yaml  # noqa: E402


def load_cfg():
    with open(os.path.join(ROOT, "config.yaml"), encoding="utf-8") as f:
        return yaml.safe_load(f)


def setup_logging(cfg):
    log_path = os.path.join(ROOT, cfg["app"]["log_path"])
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    logging.basicConfig(
        level=getattr(logging, cfg["app"].get("log_level", "INFO")),
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[logging.FileHandler(log_path, encoding="utf-8"),
                  logging.StreamHandler(sys.stdout)],
    )
    return logging.getLogger("rdhub")


def _db_has_data(db_path):
    """知识库是否已有数据（避免每次启动都重复解析/清洗）"""
    try:
        from knowledge.db import get_conn, query_rows
        conn = get_conn(db_path)
        n = query_rows(conn, "SELECT COUNT(*) AS n FROM fact_projects")[0]["n"]
        conn.close()
        return n > 0
    except Exception:
        return False


def run_pipeline(cfg, logger, reclean=False):
    from clean import cleaner
    from knowledge.loader import KnowledgeLoader
    from knowledge.db import get_conn, query_rows
    from plan.engine import build_plan

    src = cfg["data_sources"]
    db_path = os.path.join(ROOT, cfg["app"]["db_path"])
    conn = get_conn(db_path)

    # 已存在知识库且未强制重建 -> 跳过 清洗/落库（数据已持久化在 SQLite）
    if (not reclean) and _db_has_data(db_path):
        logger.info("知识库已存在（storage/db/rd_knowledge.db），跳过 清洗/落库，直接重建研究计划表。")
        logger.info("（如需强制重新清洗/落库：python main.py --reclean）")
        clean = None
    else:
        # 企业B模拟数据集为唯一数据源（不再生成 Mock 数据）
        required = (src["dataset_dir"], src["products_csv"], src["projects_csv"],
                    src["requirements_csv"], src["experiments_csv"], src["test_results_csv"],
                    src["cases_csv"], src["docs_dir"])
        missing = [p for p in required
                   if not (os.path.exists(os.path.join(ROOT, p)) or os.path.isdir(os.path.join(ROOT, p)))]
        if missing:
            raise FileNotFoundError("企业B模拟数据集缺失，无法建库：" + "；".join(missing))
        logger.info("【步骤①】检测到企业B模拟数据集，路径校验通过")

        logger.info("【步骤②】清洗/知识化 ...")
        clean = cleaner.run(cfg)

        logger.info("【步骤③】写入知识库（SQLite）...")
        loader = KnowledgeLoader(db_path)
        stats = loader.load(clean)

    logger.info("【步骤④】生成研究计划表（候选生成 + 三维加权排序 + 冲突置底）...")
    plan = build_plan(conn, cfg)
    conn.close()

    logger.info("======== 端到端管线完成 ========")
    if clean is None:
        # 跳过清洗时，从持久化知识库读取统计
        c = get_conn(db_path)
        def _cnt(t):
            return query_rows(c, f"SELECT COUNT(*) AS n FROM {t}")[0]["n"]
        logger.info(f"知识库（持久化）：项目 {_cnt('fact_projects')} / 配方 {_cnt('fact_formulas')} / "
                    f"产品 {_cnt('dim_products')} / 测试记录 {_cnt('fact_tests')} / "
                    f"失败案例 {_cnt('fact_failures')} / 研究计划候选 {len(plan)}")
        c.close()
    else:
        logger.info(f"知识库：项目 {stats['projects']} / 配方 {stats['formulas']} / "
                    f"产品 {stats.get('products', '-')} / 测试记录 {stats.get('tests', '-')} / "
                    f"失败案例 {stats['failures']} / 研究计划候选 {len(plan)}")
    return clean


def main():
    parser = argparse.ArgumentParser(description="研发知识中枢 R&D Knowledge Hub")
    parser.add_argument("--reclean", action="store_true", help="强制重新清洗/落库（使用企业B模拟数据集）")
    parser.add_argument("--no-dashboard", action="store_true", help="只跑管线，不启动看板")
    parser.add_argument("--port", type=int, default=8501, help="Streamlit 端口")
    args = parser.parse_args()

    cfg = load_cfg()
    logger = setup_logging(cfg)
    logger.info("==== 研发知识中枢 R&D Knowledge Hub 启动 ====")
    logger.info(f"配置加载完成: {cfg['app']['name']} v{cfg['app']['version']}")

    run_pipeline(cfg, logger, reclean=args.reclean)

    if args.no_dashboard:
        logger.info("--no-dashboard 模式：管线已跑完，跳过看板启动")
        return

    logger.info("【步骤⑤】启动 Streamlit 看板 ...")
    port = args.port
    script = os.path.join(ROOT, "app", "main.py")
    logger.info(f"看板地址: http://localhost:{port}（局域网其他设备: http://<本机IP>:{port}）")
    # 用 subprocess 列表形式启动（不走 cmd /c）：避免 Windows 下 os.system
    # 对含引号路径的命令解析出错（文件名、目录名或卷标语法不正确）
    try:
        subprocess.run([sys.executable, "-m", "streamlit", "run", script,
                        "--server.port", str(port),
                        "--server.address", "0.0.0.0",   # 监听所有网卡，允许同一 WiFi 下其他电脑访问
                        "--server.headless", "true"],
                       check=False)
    except FileNotFoundError as e:
        logger.error(f"启动看板失败：{e}")


if __name__ == "__main__":
    main()
