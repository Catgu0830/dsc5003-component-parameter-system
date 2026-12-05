"""Resolve component identity without a request context.

Used by the extraction worker, the batch importer and manual entry, so that a
component exists as soon as its identity is known (audit then only reviews
parameter values).
"""
from __future__ import annotations

from .catalog import load_catalog
from .common import APIError, text
from .db import log


def category(db, name, create=False, who=None):
    if not name or not str(name).strip():
        raise APIError("Category is required before publishing")
    name = text(name, "category", 100)
    row = load_catalog(db).category(name)
    if row is None and create:
        name = name.strip()
        category_id = db.execute(
            "INSERT INTO category(name,description) VALUES(?,?)", (name, name)
        ).lastrowid
        log(db, who, "create_category", None, None,
            {"category_id": category_id, "name": name})
        row = db.execute(
            "SELECT * FROM category WHERE category_id=?", (category_id,)
        ).fetchone()
    if row is None:
        raise APIError(f"Category {name!r} is not in the category dictionary")
    return row


def manufacturer(db, name, who=None):
    if not name or not name.strip():
        raise APIError("Manufacturer is required before publishing")
    name = name.strip()
    matched = load_catalog(db).manufacturer(name)
    if matched:
        name = matched["name"]
    row = db.execute(
        "SELECT * FROM manufacturer WHERE name=? COLLATE NOCASE", (name,)
    ).fetchone()
    if row is not None:
        return row
    mid = db.execute("INSERT INTO manufacturer(name) VALUES(?)", (name,)).lastrowid
    return db.execute(
        "SELECT * FROM manufacturer WHERE manufacturer_id=?", (mid,)
    ).fetchone()


def ensure_component(db, model, manufacturer_name, category_name,
                     package=None, datasheet_id=None, who=None):
    """Find or create the component described by an extracted identity."""
    model = (model or "").strip()
    manufacturer_name = (manufacturer_name or "").strip()
    category_name = (category_name or "").strip()
    if not model or not manufacturer_name or not category_name:
        raise APIError("Set model, manufacturer and category before publishing")
    cat = category(db, category_name, create=True, who=who)
    mfr = manufacturer(db, manufacturer_name, who=who)
    row = db.execute(
        "SELECT * FROM component WHERE manufacturer_id=? AND model=?",
        (mfr["manufacturer_id"], model),
    ).fetchone()
    if row is None:
        component_id = db.execute(
            "INSERT INTO component(model,category_id,manufacturer_id,package,datasheet_id) "
            "VALUES(?,?,?,?,?)",
            (model, cat["category_id"], mfr["manufacturer_id"], package, datasheet_id),
        ).lastrowid
        log(db, who, "create", "component", component_id,
            {"model": model, "manufacturer": mfr["name"], "category": cat["name"]})
        row = db.execute(
            "SELECT * FROM component WHERE component_id=?", (component_id,)
        ).fetchone()
    if datasheet_id and not row["datasheet_id"]:
        db.execute(
            "UPDATE component SET datasheet_id=? WHERE component_id=?",
            (datasheet_id, row["component_id"]),
        )
        row = db.execute(
            "SELECT * FROM component WHERE component_id=?", (row["component_id"],)
        ).fetchone()
    return row
