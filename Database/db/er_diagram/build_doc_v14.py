#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""由 v1.3 生成 v1.4：新增 datasheet 实体（13 张表）并换 ER 图。

用法：python build_doc_v14.py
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
SRC = DOC_DIR / "v1.3.docx"
DST = DOC_DIR / "v1.4.docx"
PNG = BASE.parent.parent / "数据库小组项目_v4.png"

CAPTION = (
    "说明：图 4-1 覆盖 4.3 节的全部 13 张表与 17 条外键关系。"
    "数据手册 datasheet 按内容哈希（source_hash）唯一登记一次，extraction_task 与 rag_index 都通过 "
    "datasheet_id 指向它，因此同一份手册被多次提取、或换 embedding 模型另建索引时，手册只存一行。"
    "图中列出主键、外键、唯一约束与主要属性，完整字段定义见 4.3。"
)
RAG_NOTE = (
    "rag_index 挂在数据手册上（N:1）：index_key 由 source_hash、embedding 模型和 max_pages 组成，"
    "同一份手册换模型或页数上限会建出多行索引；索引的块内容与向量保存在 RAG_INDEX_DIR 下的 .npz 文件，"
    "数据库中只存地址和元数据，不重复存储父块。"
)
CHANGE = (
    "新增 datasheet（数据手册）表，数据库扩展为 13 张表；extraction_task 与 rag_index 改用 "
    "datasheet_id 外键挂到手册上，source_hash / source_location 不再在两处重复存储；"
    "同步更新 4.1 ER 图（v4）、4.2 关系模式、4.3 表结构与 4.4 索引设计。"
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


def row_by_first_cell(table, name):
    for row in table.rows[1:]:
        if row.cells[0].text.strip() == name:
            return row
    return None


def main():
    doc = Document(SRC)

    # 1) 版本号
    set_text(find_par(doc, "历史版本：v1.3"), "历史版本：v1.4")

    # 2) 4.1 图注
    set_text(find_par(doc, "说明：图 4-1 覆盖 4.3 节"), CAPTION)

    # 3) 表数量与分组
    set_text(find_par(doc, "系统共 12 张表"), "系统共 13 张表，按职责分为五组：")
    set_text(
        find_par(doc, "（5）RAG 索引缓存"),
        "（5）数据手册与 RAG 缓存：datasheet（数据手册，按内容哈希唯一）、"
        "rag_index（RAG 索引缓存，按手册和嵌入配置复用）。",
    )

    # 4) 主要关系：任务补 datasheet，末尾补一条 datasheet 关系
    task_rel = find_par(doc, "（2）extraction_task 1:N extraction_param")
    set_text(
        task_rel,
        "（2）extraction_task 1:N extraction_param，extraction_task N:1 component，"
        "extraction_task N:1 datasheet；",
    )
    anchor = find_par(doc, "rag_index 不引用业务表")
    new_rel = anchor.insert_paragraph_before(
        "（7）datasheet 1:N extraction_task，datasheet 1:N rag_index；", anchor.style
    )

    # 5) rag_index 段落
    set_text(anchor, RAG_NOTE)

    # 6) 4.2 关系模式：补 datasheet，改 task / rag_index
    task_schema = find_par(doc, "extraction_task（task_id [PK]")
    set_text(
        task_schema,
        task_schema.text.replace("source_type, source_location, source_hash, ",
                                 "datasheet_id [FK], source_type, source_location, "),
    )
    rag_schema = find_par(doc, "rag_index（rag_index_id [PK]")
    set_text(
        rag_schema,
        rag_schema.text.replace(
            "source_hash, source_location, ", "datasheet_id [FK], "
        ),
    )
    task_schema.insert_paragraph_before(
        "datasheet（datasheet_id [PK], source_hash [U], file_name, page_count, "
        "created_time, updated_time）",
        task_schema.style,
    )

    # 7) 4.3.7 extraction_task 字段表：source_hash -> datasheet_id
    task_table = None
    for table in doc.tables:
        row = row_by_first_cell(table, "source_hash")
        if row is not None and len(table.rows) == 22:
            task_table = table
            fill_row(row, ["datasheet_id", "INTEGER", "FK → datasheet, NULL",
                           "来源数据手册；非文件任务为空"])
            break
    if task_table is None:
        raise SystemExit("找不到 extraction_task 字段表")

    # 8) 4.3.12 rag_index 字段表：source_hash/source_location -> datasheet_id
    rag_table = None
    for table in doc.tables:
        row = row_by_first_cell(table, "source_hash")
        if row is not None and len(table.rows) == 14:
            rag_table = table
            fill_row(row, ["datasheet_id", "INTEGER", "NOT NULL, FK → datasheet",
                           "所属数据手册"])
            loc = row_by_first_cell(table, "source_location")
            if loc is not None:
                loc._tr.getparent().remove(loc._tr)
            break
    if rag_table is None:
        raise SystemExit("找不到 rag_index 字段表")

    # 9) 4.3.12 说明
    set_text(
        find_par(doc, "说明：rag_index 只保存索引地址和元数据"),
        "说明：rag_index 只保存索引地址和元数据；父块文本与 embedding 向量保存在 RAG_INDEX_DIR "
        "下的 .npz 文件，不在 SQLite 中存储。同一份数据手册（source_hash）、相同 embedding 模型和 "
        "max_pages 再次提取时复用索引；手册内容、模型或页数上限变化时重新建立索引。",
    )

    # 10) 4.4 索引表：rag_index 行改 datasheet_id，补 datasheet 行
    idx_table = None
    for table in doc.tables:
        if table.rows[0].cells[0].text.strip() == "表":
            idx_table = table
            break
    if idx_table is None:
        raise SystemExit("找不到 4.4 索引表")
    for row in idx_table.rows[1:]:
        if row.cells[0].text.strip() == "rag_index" and "source_hash" in row.cells[1].text:
            fill_row(row, ["rag_index", "datasheet_id", "按数据手册查 RAG 索引"])
            break
    # 表尾追加 datasheet 索引说明
    last = idx_table.rows[-1]
    last._tr.addnext(copy.deepcopy(last._tr))
    fill_row(idx_table.rows[-1], ["datasheet", "source_hash (UNIQUE)", "手册内容哈希唯一，天然索引"])

    # 11) 4.3.13 datasheet 表（插在 4.4 之前）
    heading4 = doc.add_paragraph("", style="Heading 4")
    heading4.add_run("4.3.13 datasheet 表（数据手册）")
    target = find_par(doc, "4.4 索引设计")
    target._p.addprevious(heading4._p)

    style_name = rag_table.style.name if rag_table.style is not None else None
    rows = [
        ["字段名", "类型", "约束", "说明"],
        ["datasheet_id", "INTEGER", "PRIMARY KEY", "数据手册唯一标识"],
        ["source_hash", "TEXT", "UNIQUE, NOT NULL", "文件 SHA-256，手册内容标识"],
        ["file_name", "TEXT", "", "原始文件名"],
        ["page_count", "INTEGER", "CHECK (page_count > 0)", "页数；首次解析后回填"],
        ["created_time", "TEXT", "NOT NULL DEFAULT now", "创建时间"],
        ["updated_time", "TEXT", "NOT NULL DEFAULT now", "更新时间"],
    ]
    # 直接复制 4.3.12 的表格结构，保证列宽/字号/边框与其它字段表一致
    from docx.table import Table

    new_tbl = copy.deepcopy(rag_table._tbl)
    table = Table(new_tbl, doc)
    while len(table.rows) > len(rows):
        table._tbl.remove(table.rows[-1]._tr)
    for row, values in zip(table.rows, rows):
        fill_row(row, values)
    target._p.addprevious(table._tbl)

    # 说明段落：复制 4.3.12 说明段的格式，避免继承到不同的行距
    note_src = find_par(doc, "说明：rag_index 只保存索引地址和元数据")
    new_p = copy.deepcopy(note_src._p)
    target._p.addprevious(new_p)
    set_text(
        Paragraph(new_p, note_src._parent),
        "说明：datasheet 一行对应一个文件内容（source_hash 唯一），同一份 PDF 无论上传几次、"
        "被哪个任务使用都只登记一行；extraction_task 与 rag_index 通过 datasheet_id 引用它。"
        "文件的本次上传路径仍留在 extraction_task.source_location。",
    )

    # 12) 版本记录（克隆上一行段落格式，避免默认字号撑高行距）
    version_table = doc.tables[0]
    prev_row, row = version_table.rows[4], version_table.rows[5]
    values = ["v1.4", "2026-12-02", prev_row.cells[2].text.strip(), CHANGE]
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

    # 13) 换图 + 尺寸
    from PIL import Image
    w, h = Image.open(PNG).size
    aspect = w / h
    cx = 5255895
    cy = int(round(cx / aspect))
    with zipfile.ZipFile(DST) as zin:
        xml = zin.read("word/document.xml").decode("utf-8")
    xml = re.sub(r'<wp:extent cx="\d+" cy="\d+"/>',
                 '<wp:extent cx="%d" cy="%d"/>' % (cx, cy), xml)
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
    print("image", w, "x", h, "aspect %.3f" % aspect)


if __name__ == "__main__":
    main()
