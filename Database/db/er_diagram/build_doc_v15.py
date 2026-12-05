#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""由 v1.4 生成 v1.5：datasheet 增加 component_id（手册归属元器件）。

用法：python build_doc_v15.py
"""

from __future__ import annotations

import copy
import re
import shutil
import zipfile
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

BASE = Path(__file__).resolve().parent
DOC_DIR = BASE.parents[3] / "电子元器件参数自动提取系统需求规格说明书"
SRC = DOC_DIR / "v1.4.docx"
DST = DOC_DIR / "v1.5.docx"
PNG = BASE.parent.parent / "数据库小组项目_v5.png"

CAPTION = (
    "说明：图 4-1 覆盖 4.3 节的全部 13 张表与 18 条外键关系。数据手册 datasheet 按内容哈希"
    "（source_hash）唯一登记一次，并归属到它描述的元器件（component_id，新料号审核通过后回填）；"
    "extraction_task 与 rag_index 则分别表示“这次处理的是哪份文件”和“这份文件建过哪些索引”。"
    "图中列出主键、外键、唯一约束与主要属性，完整字段定义见 4.3。"
)
CHANGE = (
    "datasheet 增加 component_id（N:1 元器件），记录手册描述哪个器件，审核确定元器件后回填；"
    "外键增至 18 条；同步更新 4.1 ER 图（v5）、4.2 关系模式与 4.3.13 表结构。"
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

    set_text(find_par(doc, "历史版本：v1.4"), "历史版本：v1.5")
    set_text(find_par(doc, "说明：图 4-1 覆盖 4.3 节"), CAPTION)

    # 4.1 关系清单：datasheet 同时指向元器件
    rel = find_par(doc, "（7）datasheet 1:N extraction_task")
    set_text(
        rel,
        "（7）datasheet N:1 component，datasheet 1:N extraction_task，"
        "datasheet 1:N rag_index；",
    )

    # 4.2 关系模式
    ds_schema = find_par(doc, "datasheet（datasheet_id [PK]")
    set_text(
        ds_schema,
        ds_schema.text.replace(
            "datasheet_id [PK], source_hash [U]",
            "datasheet_id [PK], component_id [FK], source_hash [U]",
        ),
    )

    # 4.3.13 表：在 datasheet_id 行后插入 component_id
    ds_table = None
    for table in doc.tables:
        if (table.rows[0].cells[0].text.strip() == "字段名"
                and len(table.rows) == 7
                and table.rows[1].cells[0].text.strip() == "datasheet_id"):
            ds_table = table
            break
    if ds_table is None:
        raise SystemExit("找不到 4.3.13 datasheet 字段表")
    anchor_row = ds_table.rows[1]
    anchor_row._tr.addnext(copy.deepcopy(anchor_row._tr))
    fill_row(ds_table.rows[2], ["component_id", "INTEGER", "FK → component, NULL",
                                "描述的元器件；审核通过后回填"])

    # 版本记录（克隆上一行格式）
    version_table = doc.tables[0]
    prev_row, row = version_table.rows[5], version_table.rows[6]
    values = ["v1.5", "2026-12-02", prev_row.cells[2].text.strip(), CHANGE]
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
