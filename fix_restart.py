import os, shutil, subprocess, sys

base = r"D:\workspace\rd-knowledge-hub"

# 1. 删除所有 __pycache__
for root, dirs, files in os.walk(base):
    for d in dirs:
        if d == "__pycache__":
            p = os.path.join(root, d)
            shutil.rmtree(p, ignore_errors=True)
            print(f"Removed: {p}")

# 2. 删除 .streamlit 缓存
cache_dir = os.path.join(base, ".streamlit", "cache")
if os.path.isdir(cache_dir):
    shutil.rmtree(cache_dir, ignore_errors=True)
    print(f"Removed: {cache_dir}")

# 3. 验证关键文件
check_files = [
    r"app\ui.py",
    r"app\main.py",
    r"app\views\block3_knowledge.py",
    r"app\views\block4_plan.py",
    r"app\views\block5_qa.py",
]
print("\n=== File check ===")
for f in check_files:
    fp = os.path.join(base, f)
    if os.path.exists(fp):
        size = os.path.getsize(fp)
        print(f"  OK  {f} ({size} bytes)")
        # 检查关键标记
        with open(fp, encoding="utf-8") as fh:
            content = fh.read()
        if f.endswith("block3_knowledge.py"):
            if '"red"' in content or '"amber"' in content:
                print(f"      ⚠ STILL HAS OLD COLORS!")
            else:
                print(f"      ✓ Cold colors confirmed")
        if f.endswith("main.py"):
            if "block0_pipeline" in content:
                print(f"      ⚠ STILL IMPORTS block0_pipeline!")
            else:
                print(f"      ✓ Sub-tabs removed")
        if f.endswith("block4_plan.py"):
            count = content.count("btn_batch_exec")
            print(f"      btn_batch_exec appears {count} time(s)")
    else:
        print(f"  MISSING  {f}")

print("\nDone. Please restart run.bat now.")
