#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""由 v1.6 生成 v1.7：元器件改为解析后即建立，任务只挂元器件（17 条外键）。

用法：python build_doc_v17.py
"""

from __future__ import annotations

import copy
import re
import shutil
import zipfile
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph

BASE = Path(__file__).resolve().parent
DOC_DIR = BASE.parents[3] / "电子元器件参数自动提取系统需求规格说明书"
SRC = DOC_DIR / "v1.6.docx"
DST = DOC_DIR / "v1.7.docx"
PNG = BASE.parent.parent / "数据库小组项目_v7.png"

CAPTION = (
    "说明：图 4-1 覆盖 4.3 节的全部 13 张表与 17 条外键关系。一份数据手册可以覆盖多个料号，"
    "因此 datasheet 与 component 是 1:N，元器件的 component.datasheet_id 指向描述它的手册。"
    "元器件在解析出型号后立即建立（不等审核），提取任务只挂元器件；审核的对象是参数值，"
    "而不是元器件。rag_index.datasheet_id 表示这份文件建过哪些索引。"
    "图中列出主键、外键、唯一约束与主要属性，完整字段定义见 4.3。"
)
CHANGE = (
    "元器件改为在解析完成后立即建立（worker / 导入 / 手工录入三条路径），审核只审参数值；"
    "extraction_task 不再直接引用数据手册，删除 datasheet_id，外键减为 17 条；"
    "同步更新 4.1 ER 图（v7）、4.2 关系模式与 4.3.7 表结构。"
)


def set_text(par, text):
    runs = par.runs
    if not runs:
        par.add_run(text)
        return
    runs[0].text = text
    for r in runs[1:]:
        r.text = ""


def find_par(doc, needle, start=0):
    for i, par in enumerate(doc.paragraphs):
        if i >= start and needle in par.text:
            return par
    raise SystemExit("未找到段落: " + needle)


def fill_row(row, values):
    for cell, value in zip(row.cells, values):
        set_text(cell.paragraphs[0], value)


def main():
    doc = Document(SRC)

    set_text(find_par(doc, "历史版本：v1.6"), "历史版本：v1.7")
    set_text(find_par(doc, "说明：图 4-1 覆盖 4.3 节"), CAPTION)

    # 4.1 关系清单
    rel2 = find_par(doc, "（2）extraction_task 1:N extraction_param")
    set_text(
        rel2,
        "（2）extraction_task 1:N extraction_param，extraction_task N:1 component；",
    )
    rel7 = find_par(doc, "（7）datasheet 1:N component")
    set_text(rel7, "（7）datasheet 1:N component，datasheet 1:N rag_index；")

    # 4.2 关系模式
    task_schema = find_par(doc, "extraction_task（task_id [PK]")
    set_text(task_schema, task_schema.text.replace("datasheet_id [FK], ", ""))

    # 4.3.7 任务字段表：删除 datasheet_id 行
    task_table = None
    for table in doc.tables:
        if (table.rows[0].cells[0].text.strip() == "字段名"
                and table.rows[1].cells[0].text.strip() == "task_id"):
            task_table = table
            break
    if task_table is None:
        raise SystemExit("找不到 4.3.7 extraction_task 字段表")
    for row in list(task_table.rows[1:]):
        if row.cells[0].text.strip() == "datasheet_id":
            row._tr.getparent().remove(row._tr)
            break
        if row.cells[0].text.strip() == "component_id":
            fill_row(row, ["component_id", "INTEGER", "FK → component, NULL",
                           "目标器件；解析失败时为空"])

    # 4.2 说明：component_id 的取值时机
    note = find_par(doc, "（2）extraction_task.component_id 允许为空")
    set_text(
        note,
        "（2）extraction_task.component_id 允许为空：解析失败的任务没有元器件；"
        "正常任务在解析出型号后即建立元器件并回填该字段，审核阶段只审参数值。",
    )

    # 版本记录
    version_table = doc.tables[0]
    prev_row, row = version_table.rows[7], version_table.rows[8]
    values = ["v1.7", "2026-12-02", prev_row.cells[2].text.strip(), CHANGE]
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

    from PIL import Image
    w, h = Image.open(PNG).size
    aspect = w / h
    with zipfile.ZipFile(DST) as zin:
        xml = zin.read("word/document.xml").decode("utf-8")
    xml = re.sub(r'<wp:extent cx="\d+" cy="\d+"/>',
                 '<wp:extent cx="%d" cy="%d"/>' % (5255895, int(round(5255895 / aspect))), xml)
    xml = re.sub(r'<a:ext cx="\d+" cy="\d+"/>',
                 '<a:ext cx="%d" cy="%d"/>' % (5256000, int(round(5256000 / aspect))), xml)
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
    print("image", w, "x", h)


if __name__ == "__main__":
    main()
