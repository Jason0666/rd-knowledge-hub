# -*- coding: utf-8 -*-
"""
本地静态文件服务
================
把企业B模拟数据集目录通过 http 暴露给看板页面，
让 Agent 回答中的「来源文件」可以点击直接打开/下载。

浏览器出于安全策略禁止 http 页面直接跳转 file:// 链接，
因此用这个随看板启动的本地端口服务实现真实可点的文件链接。

source_file 字段格式：数据集内相对路径（如 08_问题案例/cases.csv），
由 clean/cleaner.py 的 _rel() 生成，与本服务的根目录一致。
"""
import os
import threading
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

_state = {"server": None, "port": None, "root": None}


def start(cfg, root):
    """随看板启动文件服务（幂等：重复调用不会重复起端口）"""
    if _state["server"] is not None:
        return
    port = int(cfg.get("qa", {}).get("file_server_port", 8790))
    # 数据集根目录（source_file 记录相对它的路径）
    directory = os.path.join(root, cfg["data_sources"]["dataset_dir"])

    class _QuietHandler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=directory, **kwargs)

        def log_message(self, *args):  # 静音访问日志
            pass

    try:
        srv = ThreadingHTTPServer(("127.0.0.1", port), _QuietHandler)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        _state.update(server=srv, port=port, root=directory)
    except OSError:
        # 端口已被占用（多实例/残留进程），视为已可用
        _state.update(server="external", port=port, root=directory)


def url_for(source_file):
    """source_file（数据集内相对路径）-> 本地静态服务 URL；文件不存在返回 None"""
    if not source_file or _state["server"] is None:
        return None
    rel = str(source_file).strip().replace("\\", "/")
    if not rel:
        return None
    # 兼容：若传入绝对路径，转成相对数据集根的路径
    if os.path.isabs(rel):
        try:
            rel = os.path.relpath(rel, _state["root"]).replace("\\", "/")
        except ValueError:
            return None
    if os.path.isfile(os.path.join(_state["root"], rel)):
        return f"http://127.0.0.1:{_state['port']}/{urllib.parse.quote(rel)}"
    return None

