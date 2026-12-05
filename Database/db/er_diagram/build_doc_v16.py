#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""由 v1.5 生成 v1.6：手册归属方向改为 component.datasheet_id（datasheet 1:N component）。

用法：python build_doc_v16.py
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
SRC = DOC_DIR / "v1.5.docx"
DST = DOC_DIR / "v1.6.docx"
PNG = BASE.parent.parent / "数据库小组项目_v6.png"

CAPTION = (
    "说明：图 4-1 覆盖 4.3 节的全部 13 张表与 18 条外键关系。一份数据手册可以覆盖多个料号，"
    "因此 datasheet 与 component 是 1:N：元器件的 component.datasheet_id 指向描述它的手册；"
    "extraction_task.datasheet_id 与 rag_index.datasheet_id 则分别表示“这次处理的是哪份文件”"
    "和“这份文件建过哪些索引”。图中列出主键、外键、唯一约束与主要属性，完整字段定义见 4.3。"
)
CHANGE = (
    "手册与元器件的关系方向改为 datasheet 1:N component：归属字段移到 component.datasheet_id，"
    "datasheet 不再存 component_id；同步更新 4.1 ER 图（v6）、4.2 关系模式、4.3.4 与 4.3.13 表结构。"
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


def table_with_first(table_iter, name, rows=None):
    for table in table_iter:
        if table.rows[0].cells[0].text.strip() != "字段名":
            continue
        if table.rows[1].cells[0].text.strip() != name:
            continue
        if rows is not None and len(table.rows) != rows:
            continue
        return table
    return None


def main():
    doc = Document(SRC)

    set_text(find_par(doc, "历史版本：v1.5"), "历史版本：v1.6")
    set_text(find_par(doc, "说明：图 4-1 覆盖 4.3 节"), CAPTION)

    rel = find_par(doc, "（7）datasheet N:1 component")
    set_text(
        rel,
        "（7）datasheet 1:N component，datasheet 1:N extraction_task，"
        "datasheet 1:N rag_index；",
    )

    # 4.2 关系模式
    comp_schema = find_par(doc, "component（component_id [PK]")
    set_text(
        comp_schema,
        comp_schema.text.replace(
            "manufacturer_id [FK], ", "manufacturer_id [FK], datasheet_id [FK], "
        ),
    )
    ds_schema = find_par(doc, "datasheet（datasheet_id [PK]")
    set_text(
        ds_schema,
        ds_schema.text.replace("component_id [FK], ", ""),
    )

    # 4.3.4 component 字段表：manufacturer_id 后插入 datasheet_id
    comp_table = table_with_first(doc.tables, "component_id")
    if comp_table is None:
        raise SystemExit("找不到 4.3.4 component 字段表")
    anchor = None
    for row in comp_table.rows[1:]:
        if row.cells[0].text.strip() == "manufacturer_id":
            anchor = row
            break
    if anchor is None:
        raise SystemExit("component 表缺少 manufacturer_id 行")
    anchor._tr.addnext(copy.deepcopy(anchor._tr))
    pos = 0
    for i, row in enumerate(comp_table.rows):
        if row._tr is anchor._tr:
            pos = i
            break
    fill_row(comp_table.rows[pos + 1], ["datasheet_id", "INTEGER", "FK → datasheet, NULL",
                                        "描述该器件的数据手册"])

    # 4.3.13 datasheet 字段表：删除 component_id 行
    ds_table = table_with_first(doc.tables, "datasheet_id")
    if ds_table is None:
        raise SystemExit("找不到 4.3.13 datasheet 字段表")
    for row in list(ds_table.rows[1:]):
        if row.cells[0].text.strip() == "component_id":
            row._tr.getparent().remove(row._tr)
            break

    # 版本记录（克隆上一行格式）
    version_table = doc.tables[0]
    prev_row, row = version_table.rows[6], version_table.rows[7]
    values = ["v1.6", "2026-12-02", prev_row.cells[2].text.strip(), CHANGE]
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
