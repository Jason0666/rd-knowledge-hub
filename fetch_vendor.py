# -*- coding: utf-8 -*-
"""
fetch_vendor.py —— 离线依赖打包脚本
====================================
在有网络的开发机上运行本脚本，把 requirements.txt 对应的所有 wheel 下载到 vendor/ 目录。
之后可将整个项目（含 vendor/）拷贝到完全断网的服务器 / 笔记本上，实现零外部下载离线部署：
    pip install --no-index --find-links=vendor -r requirements.txt

用法：
    python fetch_vendor.py              # 下载全部依赖 wheel 到 vendor/
    python fetch_vendor.py --python 39  # 指定目标 Python 版本（默认当前解释器版本）

说明：
- 与主程序运行完全解耦：本脚本只在"需要制作离线包"时使用，不需要可离线运行。
- 生成 vendor/README.txt 记录打包信息，便于现场核对。
"""
import os
import platform
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
VENDOR = os.path.join(ROOT, "vendor")
REQ = os.path.join(ROOT, "requirements.txt")


def main():
    py_tag = f"cp{sys.version_info.major}{sys.version_info.minor}"
    os.makedirs(VENDOR, exist_ok=True)

    print("=" * 60)
    print("[fetch_vendor] 离线依赖打包脚本")
    print(f"[fetch_vendor] 当前解释器: {platform.python_version()} ({py_tag})")
    print(f"[fetch_vendor] 目标目录  : {VENDOR}")
    print("[fetch_vendor] 若目标离线机 Python 版本不同，请用 --python 指定，例如 cp310")
    print("=" * 60)

    cmd = [sys.executable, "-m", "pip", "download",
           "--dest", VENDOR, "--requirement", REQ]
    print("[fetch_vendor] 执行: " + " ".join(cmd))
    r = subprocess.run(cmd)
    if r.returncode != 0:
        print("[fetch_vendor] 下载失败，请检查网络后重试")
        sys.exit(r.returncode)

    wheels = sorted(f for f in os.listdir(VENDOR) if f.endswith(".whl"))
    with open(os.path.join(VENDOR, "README.txt"), "w", encoding="utf-8") as f:
        f.write("研发知识中枢 R&D Knowledge Hub - 离线依赖包\n")
        f.write(f"打包时间: {platform.python_version()} / {platform.system()}\n")
        f.write(f"wheel 数量: {len(wheels)}\n")
        f.write("\n离线安装命令:\n")
        f.write("  pip install --no-index --find-links=vendor -r requirements.txt\n")
        f.write("\n文件清单:\n")
        for w in wheels:
            f.write(f"  - {w}\n")

    print(f"[fetch_vendor] 完成：共 {len(wheels)} 个 wheel 已下载到 vendor/")
    print(f"[fetch_vendor] 离线安装命令：pip install --no-index --find-links={VENDOR} -r requirements.txt")
    print(f"[fetch_vendor] 打包信息已写入 {os.path.join(VENDOR, 'README.txt')}")


if __name__ == "__main__":
    main()
