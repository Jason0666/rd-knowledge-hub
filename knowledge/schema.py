# -*- coding: utf-8 -*-
"""
知识库层 —— SQLite 表结构（企业B·聚氨酯合成革树脂版）
======================================================
三张事实表（清洗后核心资产）+ 产品/需求/测试/工艺维度表 + 研究计划表 + 管线元数据表。
每张表带来源追踪（source_file，指向模拟数据集内相对路径）。
"""
import os

DB_SCHEMA = """
-- 历史项目表（来自 projects.csv）
CREATE TABLE IF NOT EXISTS fact_projects (
    project_id       TEXT PRIMARY KEY,
    project_name     TEXT,
    project_type     TEXT,         -- 新产品/改进/降本/客户定制/基础研究
    owner            TEXT,         -- 负责人（虚构）
    material_system  TEXT,         -- 产品系列：湿法/干法/水性/无溶剂/TPU
    domain           TEXT,         -- 应用方向：汽车内饰革/鞋面革/服装革...
    target_properties TEXT,        -- 目标指标（文本）
    formula_idea     TEXT,         -- JSON: {components:[], idea_text:成果摘要}
    process_route    TEXT,         -- 同系列（湿法/水性...）
    related_product  TEXT,         -- 关联产品编号 HD-xxx
    budget           REAL,         -- 预算（万元）
    duration_days    INTEGER,      -- 立项->计划完成 天数
    result           TEXT,         -- success / failed / in_progress
    status           TEXT,         -- 已结题/进行中/终止...
    source_doc       TEXT,
    source_file      TEXT,
    created_at       TEXT
);

-- 配方-性能表（来自 experiments.csv + test_results.csv 关联）
CREATE TABLE IF NOT EXISTS fact_formulas (
    formula_id       TEXT PRIMARY KEY,   -- 实验编号 EXP-xxx
    material_system  TEXT,         -- 系列（经目标产品反查）
    domain           TEXT,         -- 应用方向
    main_component   TEXT,         -- 多元醇类型
    components       TEXT,         -- JSON: [{name, ratio}] 多元醇/异氰酸酯/扩链剂/催化剂/抗水解剂/DMPA
    process_route    TEXT,         -- 溶剂体系（DMF/水性/无溶剂...）
    process_params   TEXT,         -- JSON: {R值,预聚温度,预聚时间,扩链温度,转速,目标固含量}
    properties       TEXT,         -- JSON: {实测NCO%,实测固含量,实测粘度,100%模量,拉伸强度,...}
    result           TEXT,         -- PASS / FAIL（是否达标）
    product_id       TEXT,         -- 目标产品 HD-xxx
    project_id       TEXT,
    exp_type         TEXT,         -- 实验类型
    record_date      TEXT,         -- 实验日期
    created_by       TEXT,         -- 实验员（来自 experiments.csv「实验员」列）
    source_file      TEXT,
    source_batch     TEXT,
    created_at       TEXT
);

-- 失败/问题案例表（来自 cases.csv，根因已按 人机料法环测 打标）
CREATE TABLE IF NOT EXISTS fact_failures (
    failure_id       TEXT PRIMARY KEY,   -- 案例编号 CA-xxx
    project_name     TEXT,         -- 涉及产品名称
    material_system  TEXT,         -- 系列
    domain           TEXT,         -- 应用方向
    target_properties TEXT,
    failure_phenomenon TEXT,       -- 问题现象
    root_cause       TEXT,         -- 根因描述
    root_cause_tags  TEXT,         -- JSON: [根因类别(人/机/料/法/环/测), 类型]
    lesson           TEXT,         -- 根本/预防措施
    correction       TEXT,         -- 临时/纠正措施
    phase            TEXT,         -- 类型：客诉/过程异常/来料/研发失败
    severity         TEXT,
    loss_amount      REAL,         -- 损失金额（元）
    case_date        TEXT,         -- 发生日期
    close_status     TEXT,         -- 关闭状态
    related_product  TEXT,         -- 涉及产品编号
    related_batch    TEXT,         -- 涉及批次
    source_file      TEXT,
    created_at       TEXT
);

-- 研究计划表（研发知识飞轮中枢）
CREATE TABLE IF NOT EXISTS research_plan (
    plan_id          TEXT PRIMARY KEY,
    material_system  TEXT,
    domain           TEXT,
    components       TEXT,         -- JSON: [{"name":..., "ratio":...}]
    process_route    TEXT,
    process_params   TEXT,         -- JSON
    target_properties TEXT,        -- 目标性能描述
    predict_rate     REAL,         -- 预测成功率 0~1
    rank_reason      TEXT,         -- 排序依据说明（透明可解释）
    confidence       TEXT,         -- 高/中/低
    status           TEXT,         -- pending/running/success/failed/cancelled
    conflict_with    TEXT,         -- 与失败案例冲突来源，空=无冲突
    actual_result    TEXT,         -- JSON: 实际性能回填
    failure_tags     TEXT,         -- JSON: 失败根因标签
    created_at       TEXT,
    finished_at      TEXT
);

-- 产品主数据（来自 products.csv）
CREATE TABLE IF NOT EXISTS dim_products (
    product_id       TEXT PRIMARY KEY,   -- HD-xxx
    product_name     TEXT,
    series           TEXT,         -- 湿法/干法/水性/无溶剂/TPU
    application      TEXT,         -- 应用方向
    polyol_system    TEXT,         -- 多元醇体系
    iso_type         TEXT,         -- 异氰酸酯类型
    solid_content    REAL,         -- 典型固含量%
    viscosity        REAL,         -- 典型粘度 mPa·s
    modulus_100      REAL,         -- 典型100%模量 MPa
    hardness         TEXT,
    eco_class        TEXT,         -- 环保类别（溶剂型/水性/无溶剂...）
    prod_status      TEXT,         -- 量产/中试/小试
    launch_year      INTEGER,
    source_file      TEXT
);

-- 客户需求（来自 requirements.csv）
CREATE TABLE IF NOT EXISTS dim_requirements (
    req_id           TEXT PRIMARY KEY,   -- RQ-xxx
    customer         TEXT,         -- 客户名称（虚构）
    customer_type    TEXT,
    application      TEXT,         -- 应用领域
    key_requirements TEXT,         -- 关键性能要求（文本）
    peel_req         REAL,         -- 剥离要求 N/3cm
    hydrolysis_req   REAL,         -- 耐水解要求 周
    abrasion_req     REAL,         -- 耐磨要求 马丁代尔次
    eco_req          TEXT,         -- 环保/认证要求
    target_price     REAL,         -- 目标价格 元/kg
    monthly_volume   REAL,         -- 预计月用量 吨
    recv_date        TEXT,
    status           TEXT,         -- 已转化/送样中/评估中/搁置
    product_id       TEXT,         -- 转化产品编号
    project_id       TEXT,         -- 对接项目编号
    source_file      TEXT
);

-- 性能测试明细（来自 test_results.csv 长表，一行=一项测试）
CREATE TABLE IF NOT EXISTS fact_tests (
    test_id          TEXT PRIMARY KEY,   -- 记录编号 TS-xxxxx
    ref_id           TEXT,         -- 实验编号/批次号
    sample_type      TEXT,
    product_id       TEXT,
    test_item        TEXT,         -- 测试项目（100%模量/拉伸强度/剥离强度/耐水解...）
    unit             TEXT,
    test_method      TEXT,         -- 测试方法（GB/T ...）
    test_env         TEXT,
    value_num        REAL,         -- 实测值（数值型，非数值为空）
    value_text       TEXT,         -- 实测值（原文）
    judge_standard   TEXT,         -- 判定标准
    judge_result     TEXT,         -- 合格/不合格
    source_file      TEXT
);

-- 工艺参数基线（来自 process_params.csv）
CREATE TABLE IF NOT EXISTS dim_process_params (
    product_id       TEXT,
    step             TEXT,         -- 工序步骤
    param_name       TEXT,
    std_value        TEXT,         -- 标准值
    upper_limit      TEXT,
    lower_limit      TEXT,
    unit             TEXT,
    ctrl_level       TEXT,         -- 关键/重要/一般
    monitor          TEXT,         -- 监控方式
    source_file      TEXT,
    PRIMARY KEY (product_id, step, param_name)
);

-- 原材料价格（来自 material_prices.csv，支撑成本分析）
CREATE TABLE IF NOT EXISTS fact_materials (
    month            TEXT,         -- 月份
    material_name    TEXT,         -- 原材料名称
    category         TEXT,         -- 类别
    price            REAL,         -- 含税价 元/吨
    mom_pct          REAL,         -- 环比%
    source_file      TEXT,
    PRIMARY KEY (month, material_name)
);

-- 管线元数据表（清洗统计 / 生成信息）
CREATE TABLE IF NOT EXISTS pipeline_meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);

-- 批次生产记录（来自 batches.csv）
CREATE TABLE IF NOT EXISTS fact_batches (
    batch_id         TEXT PRIMARY KEY,   -- 批次号 HD-xxx-YYMM-NN
    produce_date     TEXT,         -- 生产日期
    product_id       TEXT,         -- 产品编号 HD-xxx
    production_line  TEXT,         -- 生产线(反应釜)
    feed_amount_kg   REAL,         -- 投料量 kg
    pre_temp_real    REAL,         -- 预聚温度实测 ℃
    pre_time_h       REAL,         -- 预聚时间 h
    max_temp         REAL,         -- 最高温度 ℃
    stir_rpm         REAL,         -- 搅拌转速 rpm
    vacuum_mpa       REAL,         -- 真空度 MPa
    nco_content      REAL,         -- 中控NCO%
    viscosity        REAL,         -- 成品粘度 mPa·s
    solid_content   REAL,         -- 成品固含量 %
    appearance       TEXT,         -- 外观
    yield_pct        REAL,         -- 收率 %
    operator         TEXT,         -- 操作员
    judge_result     TEXT,         -- 判定 合格/不合格
    remark           TEXT,         -- 备注
    source_file      TEXT
);

-- 产品成本（来自 product_costs.csv）
CREATE TABLE IF NOT EXISTS fact_product_costs (
    product_id       TEXT,         -- 产品编号 HD-xxx
    period           TEXT,         -- 核算期间 2024Q4
    raw_cost         REAL,         -- 原料成本 元/kg
    solvent_cost     REAL,         -- 溶剂成本 元/kg
    additive_cost    REAL,         -- 助剂成本 元/kg
    energy_cost      REAL,         -- 能源 元/kg
    labor_cost       REAL,         -- 人工 元/kg
    mfg_cost         REAL,         -- 制造费用 元/kg
    package_cost     REAL,         -- 包装 元/kg
    total_cost       REAL,         -- 合计成本 元/kg
    sale_price       REAL,         -- 当期售价 元/kg
    gross_margin     REAL,         -- 毛利率 %
    source_file      TEXT,
    PRIMARY KEY (product_id, period)
);

-- 行业标准（来自 standards.csv）
CREATE TABLE IF NOT EXISTS dim_standards (
    standard_id      TEXT PRIMARY KEY,   -- 序号或标准号
    standard_code    TEXT,         -- 标准号/文件 GB/T 8949-2008
    title            TEXT,         -- 名称
    category         TEXT,         -- 国家标准/行业标准/企业标准
    scope            TEXT,         -- 适用范围
    relevance        TEXT,         -- 与本数据集的关联
    source_file      TEXT
);

-- 公开技术资料（来自 literature.csv）
CREATE TABLE IF NOT EXISTS dim_literature (
    lit_id           TEXT PRIMARY KEY,   -- LIT-xxx
    lit_type         TEXT,         -- 类型：期刊综述/会议论文/专利
    title            TEXT,         -- 标题
    source           TEXT,         -- 来源(模拟)
    year             INTEGER,      -- 年份
    tags             TEXT,         -- JSON: 主题标签列表
    abstract         TEXT,         -- 摘要(模拟)
    relevance        TEXT,         -- 相关性 高/中/低
    source_file      TEXT
);
"""


def db_file(cfg):
    """返回数据库绝对路径"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(root, cfg["app"]["db_path"])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return path
