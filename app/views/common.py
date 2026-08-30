# -*- coding: utf-8 -*-
"""看板公共工具：读库 / 读 manifest / 解析 JSON / 清洗统计"""
import json
import os

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def table_df(conn, table):
    return pd.read_sql_query(f"SELECT * FROM {table}", conn)


def load_manifest():
    p = os.path.join(ROOT, "data", "sources", "manifest.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {}


def pipeline_meta(conn):
    df = table_df(conn, "pipeline_meta")
    out = {}
    for _, r in df.iterrows():
        try:
            out[r["key"]] = json.loads(r["value"])
        except Exception:
            out[r["key"]] = r["value"]
    return out


def jparse(s, default=None):
    try:
        return json.loads(s) if s else (default if default is not None else {})
    except Exception:
        return default if default is not None else {}


def fmt_components(comps):
    if not comps:
        return "-"
    parts = []
    for c in comps:
        name = c.get("name", "")
        ratio = c.get("ratio")
        parts.append(f"{name}:{ratio}phr" if ratio is not None else name)
    return " + ".join(parts)


def fmt_props(props):
    if not props:
        return "-"
    return "；".join(
        f"{k}:{v.get('value')}{v.get('unit', '')}" if isinstance(v, dict) else f"{k}:{v}"
        for k, v in props.items()
    )
