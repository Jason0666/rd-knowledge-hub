# -*- coding: utf-8 -*-
"""知识库层 —— SQLite 连接与查询工具"""
import os
import sqlite3

import pandas as pd


def get_conn(db_path):
    """建立 SQLite 连接（确保父目录存在）"""
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(conn, schema_sql):
    """初始化表结构"""
    conn.executescript(schema_sql)
    conn.commit()


def query_df(conn, sql, params=None):
    """执行查询并返回 DataFrame"""
    return pd.read_sql_query(sql, conn, params=params or [])


def query_rows(conn, sql, params=None):
    """执行查询并返回 dict 列表"""
    cur = conn.execute(sql, params or [])
    cols = [d[0] for d in cur.description] if cur.description else []
    rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    return rows


def execute(conn, sql, params=None):
    cur = conn.execute(sql, params or [])
    conn.commit()
    return cur


def execute_many(conn, sql, rows):
    conn.executemany(sql, rows)
    conn.commit()


def table_exists(conn, name):
    cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,))
    return cur.fetchone() is not None
