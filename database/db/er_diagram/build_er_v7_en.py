#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate the English-only ER diagram (v7)（drawio + png），表结构与连线以 db/01_schema.sql 为准。

布局按关系分层：
  左列   users 及其下游（operation_log / audit_log / rag_index）
  中列   提取流程（extraction_task → extraction_param）
  右列   目录与参数（component / component_parameter / parameter_def）
  最右   字典与别名（manufacturer / category / parameter_alias）

本机没有 draw.io 命令行，PNG 由本脚本按 drawio 几何信息自行渲染。
用法：python build_er_v3.py
"""

from __future__ import annotations

import html as _html
import math
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BASE = Path(__file__).resolve().parent
OUT_DRAWIO = BASE.parent.parent / "数据库小组项目_v7_en.drawio"
OUT_PNG = BASE.parent.parent / "数据库小组项目_v7_en.png"

HEADER = 30
ROW_H = 20
PAD = 8
S = 2

PK_COLOR = "#b85450"
FK_COLOR = "#6c8ebf"
NULL_COLOR = "#d79b00"
UNIQ_COLOR = "#2d7600"
ROW_COLOR = "#333333"
TYPE_COLOR = "#666666"
EDGE_COLOR = "#7f7f7f"
LABEL_COLOR = "#444444"
BORDER = "#82b366"
HEADER_FILL = "#d5e8d4"

TITLE = "Component Parameter Extraction System · Database ER Diagram (Crow's Foot)"
NOTE = [
    "Note: User ISA subclasses (Admin / Auditor / Regular_user) are merged into users.role; "
    "Parameters are split into extraction_param (pending) and component_parameter (published); "
    "review happens per extraction_param, task progress is aggregated by a view.",
    "A datasheet is registered once per content hash and may cover several components; "
    "components are created right after parsing, and tasks reference the component only. "
    "Index blocks and vectors live in .npz files; the database stores the address and metadata.",
]

# ---------------------------------------------------------------------------
# 表：(id, 标题, x, y, 宽, 行)
# 行 = (marker, 字段名, 类型, 可空, 唯一)
# ---------------------------------------------------------------------------
TABLES = [
    ("operation_log", "operation_log", 40, 40, 300, [
        ("PK", "log_id", "INTEGER", False, False),
        ("FK", "user_id", "INTEGER", True, False),
        ("", "action", "TEXT", False, False),
        ("", "target_type", "TEXT", True, False),
        ("", "target_id", "INTEGER", True, False),
        ("", "detail", "TEXT", True, False),
        ("", "ip_address", "TEXT", True, False),
        ("", "created_time", "TEXT", False, False),
    ]),
    ("users", "users", 40, 300, 300, [
        ("PK", "user_id", "INTEGER", False, False),
        ("", "username", "TEXT", False, True),
        ("", "password_hash", "TEXT", False, False),
        ("", "role", "TEXT", False, False),
        ("", "is_active", "INTEGER", False, False),
        ("", "last_login_time", "TEXT", True, False),
        ("", "created_time", "TEXT", False, False),
    ]),
    ("audit_log", "audit_log", 40, 640, 300, [
        ("PK", "audit_log_id", "INTEGER", False, False),
        ("FK", "extraction_param_id", "INTEGER", False, False),
        ("FK", "auditor_id", "INTEGER", False, False),
        ("", "action", "TEXT", False, False),
        ("", "comment", "TEXT", True, False),
        ("", "detail_json", "TEXT", True, False),
        ("", "audit_time", "TEXT", False, False),
    ]),
    ("datasheet", "datasheet", 460, 40, 300, [
        ("PK", "datasheet_id", "INTEGER", False, False),
        ("", "source_hash", "TEXT", False, True),
        ("", "file_name", "TEXT", True, False),
        ("", "page_count", "INTEGER", True, False),
        ("", "created_time", "TEXT", False, False),
        ("", "updated_time", "TEXT", False, False),
    ]),
    ("extraction_task", "extraction_task", 460, 260, 300, [
        ("PK", "task_id", "INTEGER", False, False),
        ("FK", "user_id", "INTEGER", False, False),
        ("FK", "component_id", "INTEGER", True, False),
        ("", "source_type", "TEXT", False, False),
        ("", "source_location", "TEXT", True, False),
        ("", "status", "TEXT", False, False),
        ("", "retry_count", "INTEGER", False, False),
        ("", "created_time", "TEXT", False, False),
        ("", "finished_time", "TEXT", True, False),
    ]),
    ("extraction_param", "extraction_param", 460, 560, 300, [
        ("PK", "extraction_param_id", "INTEGER", False, False),
        ("FK", "task_id", "INTEGER", False, False),
        ("FK", "parameter_id", "INTEGER", True, False),
        ("", "raw_name", "TEXT", False, False),
        ("", "raw_value", "TEXT", False, False),
        ("", "value_num", "REAL", True, False),
        ("", "unit", "TEXT", True, False),
        ("", "confidence", "REAL", True, False),
        ("", "review_status", "TEXT", False, False),
        ("FK", "reviewed_by", "INTEGER", True, False),
        ("", "review_comment", "TEXT", True, False),
        ("", "source_page", "INTEGER", True, False),
    ]),
    ("rag_index", "rag_index", 880, 40, 300, [
        ("PK", "rag_index_id", "INTEGER", False, False),
        ("FK", "datasheet_id", "INTEGER", False, False),
        ("", "index_key", "TEXT", False, True),
        ("", "index_path", "TEXT", False, False),
        ("", "embedding_model", "TEXT", False, False),
        ("", "max_pages", "INTEGER", False, False),
        ("", "parent_count", "INTEGER", False, False),
        ("", "status", "TEXT", False, False),
        ("", "error_msg", "TEXT", True, False),
        ("", "created_time", "TEXT", False, False),
        ("", "updated_time", "TEXT", False, False),
        ("", "last_used_time", "TEXT", True, False),
    ]),
    ("component", "component", 880, 380, 300, [
        ("PK", "component_id", "INTEGER", False, False),
        ("FK", "category_id", "INTEGER", False, False),
        ("FK", "manufacturer_id", "INTEGER", False, False),
        ("FK", "datasheet_id", "INTEGER", True, False),
        ("", "model", "TEXT", False, False),
        ("", "package", "TEXT", True, False),
        ("", "description", "TEXT", True, False),
        ("", "created_time", "TEXT", False, False),
        ("", "updated_time", "TEXT", False, False),
    ]),
    ("component_parameter", "component_parameter", 880, 640, 300, [
        ("PK/FK", "component_id", "INTEGER", False, False),
        ("PK/FK", "parameter_id", "INTEGER", False, False),
        ("", "value_num", "REAL", True, False),
        ("", "unit", "TEXT", True, False),
        ("", "value_text", "TEXT", True, False),
        ("FK", "source_extraction_param_id", "INTEGER", True, False),
        ("", "created_time", "TEXT", False, False),
        ("", "updated_time", "TEXT", False, False),
    ]),
    ("parameter_def", "parameter_def", 880, 880, 300, [
        ("PK", "parameter_id", "INTEGER", False, False),
        ("", "canonical_name", "TEXT", False, True),
        ("", "display_name", "TEXT", False, False),
        ("", "unit", "TEXT", True, False),
        ("", "data_type", "TEXT", False, False),
        ("FK", "category_id", "INTEGER", True, False),
    ]),
    ("manufacturer", "manufacturer", 1300, 320, 250, [
        ("PK", "manufacturer_id", "INTEGER", False, False),
        ("", "name", "TEXT", False, True),
        ("", "short_name", "TEXT", True, False),
        ("", "website", "TEXT", True, False),
    ]),
    ("category", "category", 1300, 620, 250, [
        ("PK", "category_id", "INTEGER", False, False),
        ("", "name", "TEXT", False, True),
        ("", "description", "TEXT", True, False),
    ]),
    ("parameter_alias", "parameter_alias", 1300, 880, 250, [
        ("PK", "alias_id", "INTEGER", False, False),
        ("FK", "parameter_id", "INTEGER", False, False),
        ("", "alias", "TEXT", False, True),
    ]),
]

# ---------------------------------------------------------------------------
# 连线：(id, 源表, 源点, 目标表, 目标点, 折点, 标签)
# 源点/目标点用绝对坐标，落在表框边上；折点为空时按正交路由自动补。
# ---------------------------------------------------------------------------
EDGES = [
    ("e_user_oplog", "users", (190, 300), "operation_log", (190, 238), [], "1 : N"),
    ("e_user_task", "users", (340, 389), "extraction_task", (460, 389), [], "1 : N"),
    ("e_user_audit", "users", (190, 478), "audit_log", (190, 640), [], "1 : N"),
    ("e_user_ep", "users", (280, 478), "extraction_param", (460, 700),
     [(280, 530), (410, 530), (410, 700)], "1 : N"),
    ("e_datasheet_component", "datasheet", (760, 160), "component", (880, 420),
     [(800, 160), (800, 420)], "1 : N"),
    ("e_datasheet_rag", "datasheet", (760, 120), "rag_index", (880, 120), [], "1 : N"),
    ("e_task_ep", "extraction_task", (610, 478), "extraction_param", (610, 560), [], "1 : N"),
    ("e_ep_audit", "extraction_param", (460, 760), "audit_log", (340, 760), [], "1 : N"),
    ("e_cp_ep", "component_parameter", (880, 739), "extraction_param", (760, 739), [], "N : 1"),
    ("e_cp_component", "component_parameter", (1030, 640), "component", (1030, 598), [], "N : 1"),
    ("e_cp_def", "component_parameter", (1030, 838), "parameter_def", (1030, 880), [], "N : 1"),
    ("e_ep_def", "extraction_param", (760, 800), "parameter_def", (880, 960),
     [(820, 800), (820, 960)], "N : 1"),
    ("e_def_category", "parameter_def", (1180, 910), "category", (1300, 678),
     [(1225, 910), (1225, 678)], "N : 1"),
    ("e_def_alias", "parameter_def", (1180, 960), "parameter_alias", (1300, 960), [], "1 : N"),
    ("e_component_category", "component", (1180, 470), "category", (1425, 620),
     [(1255, 470), (1255, 590), (1425, 590)], "N : 1"),
    ("e_component_mfr", "component", (1180, 420), "manufacturer", (1300, 420), [], "N : 1"),
    ("e_task_component", "extraction_task", (700, 478), "component", (880, 520),
     [(700, 520)], "N : 1"),
]

DASHED = set()
LABEL_OFFSET = {}

LEGEND = (1300, 40, 250, 160)
NOTE_POS = (40, 1070, 1400, 44)

EDGE_STYLE = (
    "edgeStyle=orthogonalEdgeStyle;rounded=0;orthogonalLoop=1;jettySize=auto;html=1;"
    "strokeColor=#7f7f7f;strokeWidth=1;startArrow={start};startFill=0;"
    "endArrow={end};endFill=0;fontSize=9;fontFamily=Consolas;"
    "labelBackgroundColor=#ffffff;exitX={sx:.4f};exitY={sy:.4f};"
    "entryX={tx:.4f};entryY={ty:.4f};"
)


def row_html(marker, name, typ, nullable, unique):
    if marker == "PK":
        m = '<font color="%s"><b>PK</b></font>' % PK_COLOR
    elif marker == "FK":
        m = '<font color="%s"><b>FK</b></font>' % FK_COLOR
    elif marker == "PK/FK":
        m = '<font color="%s"><b>PK/FK</b></font>' % PK_COLOR
    else:
        m = ""
    pad1 = "&nbsp;" * max(0, 7 - len(marker))
    pad2 = "&nbsp;" * max(0, 27 - len(name))
    out = f"{m}{pad1}{_html.escape(name)}{pad2}{_html.escape(typ)}"
    if nullable:
        out += '&nbsp;<font color="%s">?</font>' % NULL_COLOR
    if unique:
        out += '&nbsp;<font color="%s">U</font>' % UNIQ_COLOR
    return out


def table_height(rows):
    return HEADER + len(rows) * ROW_H + PAD


def _geom(cell, x, y, w, h):
    g = ET.SubElement(cell, "mxGeometry")
    g.set("x", str(x)); g.set("y", str(y))
    g.set("width", str(w)); g.set("height", str(h)); g.set("as", "geometry")
    return g


def _vertex(root, cid, value, style, parent="1"):
    c = ET.SubElement(root, "mxCell")
    c.set("id", cid)
    if value is not None:
        c.set("value", value)
    c.set("style", style)
    c.set("vertex", "1")
    c.set("parent", parent)
    return c


def make_drawio():
    mxfile = ET.Element("mxfile", {"host": "app.diagrams.net", "agent": "build_er_v3.py",
                                   "version": "24.0.0"})
    diagram = ET.SubElement(mxfile, "diagram", {"id": "er-v7-en", "name": "ER v3"})
    model = ET.SubElement(diagram, "mxGraphModel", {
        "dx": "1600", "dy": "900", "grid": "1", "gridSize": "10", "guides": "1",
        "tooltips": "1", "connect": "1", "arrows": "1", "fold": "1", "page": "1",
        "pageScale": "1", "pageWidth": "1600", "pageHeight": "1240",
        "math": "0", "shadow": "0"})
    root = ET.SubElement(model, "root")
    ET.SubElement(root, "mxCell", {"id": "0"})
    ET.SubElement(root, "mxCell", {"id": "1", "parent": "0"})

    t = _vertex(root, "title", TITLE,
                "text;html=1;align=left;verticalAlign=middle;fontSize=16;fontStyle=1;"
                "fontFamily=Microsoft YaHei;")
    _geom(t, 40, 4, 900, 28)

    for tid, title, x, y, w, rows in TABLES:
        h = table_height(rows)
        cont = _vertex(root, "t_" + tid, title,
                       "rounded=0;whiteSpace=wrap;html=1;container=1;collapsible=0;"
                       "recursiveResize=0;fillColor=%s;strokeColor=%s;verticalAlign=top;"
                       "fontStyle=1;fontSize=13;fontFamily=Microsoft YaHei;spacingTop=4;"
                       % (HEADER_FILL, BORDER))
        _geom(cont, x, y, w, h)

        body = _vertex(root, "t_%s_body" % tid, None,
                       "rounded=0;html=1;fillColor=#ffffff;strokeColor=none;",
                       parent="t_" + tid)
        _geom(body, 1, HEADER, w - 2, h - HEADER - 1)

        sep = _vertex(root, "t_%s_sep" % tid, None,
                      "line;strokeWidth=1;strokeColor=%s;html=1;" % BORDER,
                      parent="t_" + tid)
        _geom(sep, 0, HEADER, w, 1)

        for i, (marker, name, typ, nullable, unique) in enumerate(rows):
            rc = _vertex(root, "t_%s_r%d" % (tid, i),
                         row_html(marker, name, typ, nullable, unique),
                         "text;html=1;align=left;verticalAlign=middle;spacingLeft=6;"
                         "fontSize=10;fontFamily=Consolas;strokeColor=none;fillColor=none;",
                         parent="t_" + tid)
            _geom(rc, 0, HEADER + i * ROW_H, w, ROW_H)

    geom = {tid: (x, y, w, table_height(rows)) for tid, _, x, y, w, rows in TABLES}

    for eid, src, sp, dst, tp, points, label in EDGES:
        sx0, sy0, sw, sh = geom[src]
        tx0, ty0, tw, th = geom[dst]
        sx = (sp[0] - sx0) / sw
        sy = (sp[1] - sy0) / sh
        tx = (tp[0] - tx0) / tw
        ty = (tp[1] - ty0) / th
        style = EDGE_STYLE.format(start="ERone", end="ERmany",
                                  sx=sx, sy=sy, tx=tx, ty=ty)
        if eid in DASHED:
            style += "dashed=1;"
        e = ET.SubElement(root, "mxCell")
        e.set("id", eid)
        e.set("value", label)
        e.set("style", style)
        e.set("edge", "1")
        e.set("parent", "1")
        e.set("source", "t_" + src)
        e.set("target", "t_" + dst)
        g = ET.SubElement(e, "mxGeometry")
        g.set("relative", "1"); g.set("as", "geometry")
        if points:
            arr = ET.SubElement(g, "Array")
            arr.set("as", "points")
            for px, py in points:
                p = ET.SubElement(arr, "mxPoint")
                p.set("x", str(px)); p.set("y", str(py))

    legend_value = (
        "<b>Legend</b><br>"
        '<font color="#b85450"><b>PK</b></font> primary key　'
        '<font color="#6c8ebf"><b>FK</b></font> foreign key<br>'
        "<b>PK/FK</b> composite primary key + FK<br>"
        '<font color="#2d7600"><b>U</b></font> unique　'
        '<font color="#d79b00"><b>?</b></font> nullable<br>'
        "single line = 1　crow's foot = N<br>"
        "1 : N　cardinality")
    lg = _vertex(root, "legend", legend_value,
                 "rounded=0;whiteSpace=wrap;html=1;fillColor=#fff2cc;strokeColor=#d6b656;"
                 "dashed=1;align=left;verticalAlign=top;spacingLeft=8;spacingTop=6;"
                 "fontSize=10;fontFamily=Microsoft YaHei;")
    _geom(lg, *LEGEND)

    nt = _vertex(root, "note", "<br>".join(NOTE),
                 "text;html=1;align=left;verticalAlign=top;fontSize=10;fontColor=#666666;"
                 "fontFamily=Microsoft YaHei;whiteSpace=wrap;")
    _geom(nt, *NOTE_POS)

    ET.indent(mxfile, space="  ")
    OUT_DRAWIO.write_bytes(
        b'<?xml version="1.0" encoding="UTF-8"?>\n' +
        ET.tostring(mxfile, encoding="utf-8"))


# ---------------------------------------------------------------------------
# 渲染
# ---------------------------------------------------------------------------
def parse_row(value):
    txt = re.sub(r"<[^>]+>", "", value or "")
    txt = txt.replace("&nbsp;", " ").replace("\xa0", " ")
    toks = txt.split()
    marker = ""
    if toks and toks[0] in ("PK", "FK", "PK/FK"):
        marker = toks.pop(0)
    name = toks.pop(0) if toks else ""
    typ = toks.pop(0) if toks else ""
    return marker, name, typ, "?" in toks, "U" in toks


def parse_style(style):
    return dict(p.split("=", 1) for p in (style or "").split(";") if "=" in p)


def route(s, t, sx, sy, tx, ty, points, straight):
    if points:
        return [s] + list(points) + [t]
    if straight:
        return [s, t]
    s_h = sx in (0.0, 1.0)
    t_h = tx in (0.0, 1.0)
    if s_h and t_h:
        mx = (s[0] + t[0]) / 2
        return [s, (mx, s[1]), (mx, t[1]), t]
    if not s_h and not t_h:
        my = (s[1] + t[1]) / 2
        return [s, (s[0], my), (t[0], my), t]
    if s_h:
        return [s, (t[0], s[1]), t]
    return [s, (s[0], t[1]), t]


def polyline_mid(points):
    lengths, total = [], 0.0
    for a, b in zip(points, points[1:]):
        d = math.dist(a, b)
        lengths.append(d); total += d
    half = total / 2
    acc = 0.0
    for (a, b), d in zip(zip(points, points[1:]), lengths):
        if d and acc + d >= half:
            r = (half - acc) / d
            return (a[0] + (b[0] - a[0]) * r, a[1] + (b[1] - a[1]) * r)
        acc += d
    return points[-1]


def draw_arrow(draw, p, prev, kind):
    ang = math.atan2(p[1] - prev[1], p[0] - prev[0])
    if kind == "ERmany":
        for d in (-0.45, 0.0, 0.45):
            draw.line([p, (p[0] - 13 * math.cos(ang + d), p[1] - 13 * math.sin(ang + d))],
                      fill=EDGE_COLOR, width=2 * S)
    else:
        cx = p[0] - 7 * math.cos(ang)
        cy = p[1] - 7 * math.sin(ang)
        dx = 7 * math.sin(ang)
        dy = -7 * math.cos(ang)
        draw.line([(cx - dx, cy - dy), (cx + dx, cy + dy)], fill=EDGE_COLOR, width=2 * S)


def render():
    root = ET.parse(OUT_DRAWIO).getroot().find("diagram/mxGraphModel/root")
    cells = root.findall("mxCell")
    by_id = {c.get("id"): c for c in cells}

    tables = {}
    for c in cells:
        cid = c.get("id") or ""
        if c.get("parent") != "1":
            continue
        m = re.fullmatch(r"t_([a-z_]+)", cid)
        if not m:
            continue
        g = c.find("mxGeometry")
        geom = (float(g.get("x")), float(g.get("y")),
                float(g.get("width")), float(g.get("height")))
        rows = []
        for rc in cells:
            if (rc.get("parent") == cid and
                    re.fullmatch(r"t_%s_r\d+" % m.group(1), rc.get("id") or "")):
                rows.append((float(rc.find("mxGeometry").get("y")), rc.get("value") or ""))
        rows.sort()
        tables[cid] = {"geom": geom, "title": c.get("value") or "",
                       "rows": [parse_row(v) for _, v in rows]}

    edges = []
    for c in cells:
        if c.get("edge") != "1":
            continue
        st = parse_style(c.get("style"))
        src, dst = by_id.get(c.get("source") or ""), by_id.get(c.get("target") or "")
        if src is None or dst is None:
            continue
        g = c.find("mxGeometry")
        pts = []
        arr = g.find("Array") if g is not None else None
        if arr is not None:
            pts = [(float(p.get("x")), float(p.get("y"))) for p in arr.findall("mxPoint")]
        edges.append({
            "src": src.get("id"), "dst": dst.get("id"),
            "sx": float(st.get("exitX", .5)), "sy": float(st.get("exitY", .5)),
            "tx": float(st.get("entryX", .5)), "ty": float(st.get("entryY", .5)),
            "straight": "none" in st.get("edgeStyle", ""), "points": pts,
            "id": c.get("id"), "dashed": st.get("dashed") == "1",
            "label": c.get("value") or "", "start": st.get("startArrow", ""),
            "end": st.get("endArrow", ""),
        })

    xs, ys = [], []
    for t in tables.values():
        x, y, w, h = t["geom"]
        xs += [x, x + w]; ys += [y, y + h]
    for cid in ("title", "legend", "note"):
        c = by_id.get(cid)
        if c is None:
            continue
        g = c.find("mxGeometry")
        x, y = float(g.get("x", 0)), float(g.get("y", 0))
        xs += [x, x + float(g.get("width", 0))]
        ys += [y, y + float(g.get("height", 0))]
    margin = 24
    minx, miny = min(xs) - margin, min(ys) - margin
    W = int(max(xs) + margin - minx)
    H = int(max(ys) + margin + 10 - miny)

    img = Image.new("RGB", (W * S, H * S), "white")
    draw = ImageDraw.Draw(img)
    fd = r"C:\Windows\Fonts"
    f_title = ImageFont.truetype(os.path.join(fd, "msyhbd.ttc"), 16 * S)
    f_head = ImageFont.truetype(os.path.join(fd, "msyhbd.ttc"), 12 * S)
    f_row = ImageFont.truetype(os.path.join(fd, "consola.ttf"), 10 * S)
    f_edge = ImageFont.truetype(os.path.join(fd, "consola.ttf"), 9 * S)
    f_note = ImageFont.truetype(os.path.join(fd, "msyh.ttc"), 10 * S)

    def sc(p):
        return ((p[0] - minx) * S, (p[1] - miny) * S)

    routes = []
    for e in edges:
        s = sc((tables[e["src"]]["geom"][0] + tables[e["src"]]["geom"][2] * e["sx"],
                tables[e["src"]]["geom"][1] + tables[e["src"]]["geom"][3] * e["sy"]))
        t = sc((tables[e["dst"]]["geom"][0] + tables[e["dst"]]["geom"][2] * e["tx"],
                tables[e["dst"]]["geom"][1] + tables[e["dst"]]["geom"][3] * e["ty"]))
        pts = route((s[0] / S + minx, s[1] / S + miny), (t[0] / S + minx, t[1] / S + miny),
                    e["sx"], e["sy"], e["tx"], e["ty"], e["points"], e["straight"])
        routes.append([sc(p) for p in pts])
    def dashed(pts, on=7 * S, off=5 * S):
        for a, b in zip(pts, pts[1:]):
            length = math.dist(a, b)
            if not length:
                continue
            steps = max(1, int(length / (on + off)))
            for i in range(steps + 1):
                r0 = i * (on + off) / length
                r1 = min(1.0, r0 + on / length)
                if r0 >= 1.0:
                    break
                draw.line([(a[0] + (b[0] - a[0]) * r0, a[1] + (b[1] - a[1]) * r0),
                           (a[0] + (b[0] - a[0]) * r1, a[1] + (b[1] - a[1]) * r1)],
                          fill=EDGE_COLOR, width=S)

    for e, pts in zip(edges, routes):
        if e["dashed"]:
            dashed(pts)
        else:
            draw.line(pts, fill=EDGE_COLOR, width=S)
    for e, pts in zip(edges, routes):
        if e["start"]:
            draw_arrow(draw, pts[0], pts[1], e["start"])
        if e["end"]:
            draw_arrow(draw, pts[-1], pts[-2], e["end"])

    cw = draw.textlength("M", font=f_row)
    for tid, t in tables.items():
        x, y, w, h = t["geom"]
        x0, y0 = sc((x, y)); x1, y1 = sc((x + w, y + h))
        hy = sc((x, y + HEADER))[1]
        draw.rectangle([x0, y0, x1, y1], fill="white", outline=BORDER, width=2)
        draw.rectangle([x0, y0, x1, hy], fill=HEADER_FILL, outline=BORDER, width=2)
        draw.line([x0, hy, x1, hy], fill=BORDER, width=2)
        draw.text(((x0 + x1) / 2, (y0 + hy) / 2), t["title"], font=f_head,
                  fill="#222222", anchor="mm")
        for i, (marker, name, typ, nullable, unique) in enumerate(t["rows"]):
            cy = sc((x, y + HEADER + i * ROW_H + ROW_H / 2))[1]
            mx = (x + 8 - minx) * S
            nx = mx + cw * 7
            tx = nx + cw * 27
            mcolor = PK_COLOR if "PK" in marker else (FK_COLOR if marker == "FK" else ROW_COLOR)
            if marker:
                draw.text((mx, cy), marker, font=f_row, fill=mcolor, anchor="lm")
            draw.text((nx, cy), name, font=f_row, fill=ROW_COLOR, anchor="lm")
            draw.text((tx, cy), typ, font=f_row, fill=TYPE_COLOR, anchor="lm")
            cur = tx + cw * (len(typ) + 1)
            if nullable:
                draw.text((cur, cy), "?", font=f_row, fill=NULL_COLOR, anchor="lm")
                cur += cw * 2
            if unique:
                draw.text((cur, cy), "U", font=f_row, fill=UNIQ_COLOR, anchor="lm")

    for e, pts in zip(edges, routes):
        if not e["label"]:
            continue
        mx, my = polyline_mid(pts)
        ox, oy = LABEL_OFFSET.get(e.get("id"), (0, 0))
        mx, my = mx + ox * S, my + oy * S
        bb = draw.textbbox((0, 0), e["label"], font=f_edge)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        draw.rectangle([mx - tw / 2 - 5, my - th / 2 - 4,
                        mx + tw / 2 + 5, my + th / 2 + 4], fill="white")
        draw.text((mx, my), e["label"], font=f_edge, fill=LABEL_COLOR, anchor="mm")

    g = by_id["title"].find("mxGeometry")
    draw.text(sc((float(g.get("x")), float(g.get("y")) + float(g.get("height")) / 2)),
              TITLE, font=f_title, fill="#222222", anchor="lm")

    lx, ly, lw, lh = LEGEND
    draw.rectangle([sc((lx, ly)), sc((lx + lw, ly + lh))], fill="#fff2cc",
                   outline="#d6b656", width=2)
    lines = [re.sub(r"<[^>]+>", "", x).replace("&nbsp;", " ").strip()
             for x in re.split(r"<br\s*/?>", by_id["legend"].get("value"))]
    for i, line in enumerate([x for x in lines if x]):
        draw.text(sc((lx + 10, ly + 16 + i * 24)), line, font=f_note, fill="#333333",
                  anchor="lm")

    for i, line in enumerate(NOTE):
        draw.text(sc((NOTE_POS[0], NOTE_POS[1] + 12 + i * 18)), line, font=f_note,
                  fill="#666666", anchor="lm")

    img.save(OUT_PNG, "PNG")
    print("wrote", OUT_PNG, img.size, "canvas", (W, H))


if __name__ == "__main__":
    make_drawio()
    print("wrote", OUT_DRAWIO)
    render()
