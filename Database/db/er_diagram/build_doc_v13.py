#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""由 v1.2 生成 v1.3：换 4.1 的 ER 图、更新图注与版本记录。

用法：python build_doc_v13.py
"""

from __future__ import annotations

import copy
import os
import re
import shutil
import zipfile
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph

BASE = Path(__file__).resolve().parent
DOC_DIR = BASE.parents[3] / "电子元器件参数自动提取系统需求规格说明书"
SRC = DOC_DIR / "v1.2.docx"
DST = DOC_DIR / "v1.3.docx"
PNG = BASE.parent.parent / "数据库小组项目_v3.png"

REMARK = (
    "说明：图 4-1 覆盖 4.3 节的全部 12 张表与 15 条外键关系，包括 v1.2 新增的 rag_index；"
    "图中列出主键、外键、唯一约束与主要属性，完整字段定义见 4.3。"
    "rag_index 保存索引文件地址和元数据，与 extraction_task 按 source_hash 逻辑关联（图中虚线，非外键）。"
)
CHANGE = (
    "修正 4.1 的 ER 图：补入 rag_index 表、parameter_def → category 与 "
    "extraction_param.reviewed_by → users 两条外键关系，补齐全部连线基数标注，"
    "修复 audit_log、extraction_task → extraction_param 两处断线；"
    "并按关系重排各表位置与连线走向（左列用户与日志、中列提取流程、右列目录与参数、最右字典与别名），"
    "消除连线交叉，并补画 rag_index 与 extraction_task 的非外键逻辑关联（虚线）；同步更新图注。"
)


def set_text(par, text):
    runs = par.runs
    if not runs:
        par.add_run(text)
        return
    runs[0].text = text
    for r in runs[1:]:
        r.text = ""


def main():
    doc = Document(SRC)

    # --- 版本号标题 ---
    for par in doc.paragraphs:
        if par.text.strip().startswith("历史版本"):
            set_text(par, "历史版本：v1.3")
            break

    # --- 4.1 图注说明 ---
    old = "图 4-1 为 v1.1 的 11 张核心表关系图"
    hit = False
    for par in doc.paragraphs:
        if old in par.text:
            set_text(par, REMARK)
            hit = True
            break
    if not hit:
        raise SystemExit("找不到 4.1 的图注说明段落")

    # --- 4.1 主要关系清单：补上 reviewed_by 与 parameter_def.category_id ---
    rel3 = ("（3）extraction_param N:1 parameter_def，extraction_param 1:N audit_log，"
            "extraction_param N:1 users（审核人 reviewed_by）；")
    rel4 = ("（4）parameter_def 1:N parameter_alias，parameter_def 1:N component_parameter，"
            "parameter_def N:1 category；")
    rag_par = ("rag_index 不引用业务表，与 extraction_task 按 source_hash 逻辑关联"
               "（图 4-1 中的虚线，非外键）：一份数据手册的索引可被多个任务复用，"
               "任务删除后索引仍需保留，因此不设外键。index_key 由 source_hash、"
               "embedding 模型和 max_pages 组成；索引文件本身不放进 SQLite。")
    for par in doc.paragraphs:
        if par.text.strip().startswith("rag_index 不直接引用业务表"):
            set_text(par, rag_par)

    for par in doc.paragraphs:
        t = par.text.strip()
        if t.startswith("（3）extraction_param N:1 parameter_def"):
            set_text(par, rel3)
        elif t.startswith("（4）parameter_def 1:N parameter_alias"):
            set_text(par, rel4)

    # --- 版本修订记录：填入空行（克隆上一行的段落格式，避免默认字号撑高行距）---
    table = doc.tables[0]
    prev_row, row = table.rows[3], table.rows[4]
    prev_editor = prev_row.cells[2].text.strip()
    values = ["v1.3", "2026-12-02", prev_editor, CHANGE]
    for ci, (cell, value) in enumerate(zip(row.cells, values)):
        src_par = prev_row.cells[ci].paragraphs[0]
        tc = cell._tc
        for p in tc.findall(qn("w:p")):
            tc.remove(p)
        newp = copy.deepcopy(src_par._p)
        tc.append(newp)
        set_text(Paragraph(newp, cell), value)

    doc.save(DST)
    print("wrote", DST)

    # --- 换图 + 按新宽高比修正显示尺寸 ---
    from PIL import Image
    w, h = Image.open(PNG).size
    aspect = w / h
    cx_wp = 5255895
    cy_wp = int(round(cx_wp / aspect))
    cx_ext = 5256000
    cy_ext = int(round(cx_ext / aspect))

    # python-docx 不能原地改包内条目：读回已保存的 DST，按条目重建
    with zipfile.ZipFile(DST) as zin:
        xml = zin.read("word/document.xml").decode("utf-8")
    xml = re.sub(r'<wp:extent cx="\d+" cy="\d+"/>',
                 '<wp:extent cx="%d" cy="%d"/>' % (cx_wp, cy_wp), xml)
    xml = re.sub(r'<a:ext cx="\d+" cy="\d+"/>',
                 '<a:ext cx="%d" cy="%d"/>' % (cx_ext, cy_ext), xml)

    tmp = DST.with_suffix(".tmp.docx")
    with zipfile.ZipFile(DST) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            if item.filename == "word/media/image1.png":
                zout.writestr(item, PNG.read_bytes())
            elif item.filename == "word/document.xml":
                zout.writestr(item, xml)
            else:
                zout.writestr(item, zin.read(item.filename))
    shutil.move(str(tmp), str(DST))
    print("image", w, "x", h, "aspect %.3f -> wp cy %d" % (aspect, cy_wp))


if __name__ == "__main__":
    main()
