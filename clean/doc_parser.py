# -*- coding: utf-8 -*-
"""
清洗/知识化层 —— 研发文档解析抽取
=================================
从 PDF / Word / Markdown 混合文档库中解析文本，
再配合实体识别抽取"项目标题 / 材料体系 / 目标性能 / 配方思路 / 工艺路线"等结构化信息。
全部使用纯 Python 离线库：pdfplumber / python-docx / 自带 markdown 轻量解析。
"""
import os
import re

# ---------------------------------------------------------------
# 各格式解析：输入文件路径 -> 全文文本
# ---------------------------------------------------------------
def parse_pdf(path):
    """pdfplumber 解析 PDF"""
    import pdfplumber
    text_parts = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            t = page.extract_text() or ""
            text_parts.append(t)
    return "\n".join(text_parts)


def parse_docx(path):
    """python-docx 解析 Word"""
    from docx import Document
    doc = Document(path)
    lines = []
    for p in doc.paragraphs:
        lines.append(p.text)
    return "\n".join(lines)


def parse_md(path):
    """轻量 Markdown 解析（纯正则，无需外部库）"""
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        raw = f.read()
    text = re.sub(r"```[\s\S]*?```", "", raw)          # 去代码块
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)   # 去图片
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)  # 链接变文字
    text = re.sub(r"^[#>*\-\s]+", "", text, flags=re.M)    # 去标题/列表符号
    return text


def parse_doc(path):
    """根据扩展名分发解析，返回全文文本；失败返回 None"""
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".pdf":
            return parse_pdf(path)
        if ext in (".docx", ".doc"):
            return parse_docx(path)
        if ext in (".md", ".markdown", ".txt"):
            return parse_md(path)
        return None
    except Exception as e:
        print(f"[文档解析] 解析失败 {os.path.basename(path)}: {e}")
        return None


# ---------------------------------------------------------------
# 文档文本 -> 结构化记录（配合 entity_extract 输出）
# ---------------------------------------------------------------
def extract_project_id(text, filename):
    """抽取项目编号：P-2024-123 / PRJ_xxx"""
    m = re.search(r"(P-\d{4}-\d{3,4}|PRJ[_\-]?\w+)", text + " " + filename)
    if m:
        return m.group(1)
    return None


def extract_title(text, filename):
    """抽取标题：第一行非空文本"""
    for line in text.splitlines():
        line = line.strip().strip("#")
        if len(line) >= 6:
            return line[:60]
    return os.path.splitext(os.path.basename(filename))[0]


def extract_key_paragraphs(text, n=4):
    """抽取关键段落（包含"目标性能/配方/工艺/结果/经验"等关键词的行）"""
    keywords = ["目标性能", "配方思路", "工艺路线", "结果", "经验", "结论", "技术路线", "主要性能"]
    picked = []
    for line in text.splitlines():
        line = line.strip()
        if not line or len(line) < 8:
            continue
        if any(k in line for k in keywords):
            picked.append(line)
        if len(picked) >= n:
            break
    return picked
