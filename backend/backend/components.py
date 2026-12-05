"""Component queries, approved parameters, compare and admin CRUD."""
import json

from flask import Blueprint, g, request

from .auth import login_required
from .catalog import load_catalog
from .common import APIError, body, confirmed, integer, ok, pagination, text
from .db import get_db, log
from .normalization import numeric
from .tasks import create_task, serialize_task

bp = Blueprint("components", __name__, url_prefix="/api/components")


def component_access(component_id):
    row = get_db().execute(
        "SELECT c.*, cat.name AS category, m.name AS manufacturer, m.website "
        "FROM component c JOIN category cat ON cat.category_id=c.category_id "
        "JOIN manufacturer m ON m.manufacturer_id=c.manufacturer_id "
        "WHERE c.component_id=?",
        (component_id,),
    ).fetchone()
    if row is None:
        raise APIError("Component not found", 404)
    return row


def serialize_component(row):
    params = []
    for item in get_db().execute(
        "SELECT cp.*, pd.canonical_name, pd.display_name, pd.unit AS canonical_unit, "
        "ep.task_id AS source_task_id, ep.source_page, ep.source_snippet "
        "FROM component_parameter cp JOIN parameter_def pd ON pd.parameter_id=cp.parameter_id "
        "LEFT JOIN extraction_param ep ON ep.extraction_param_id=cp.source_extraction_param_id "
        "WHERE cp.component_id=? ORDER BY pd.parameter_id",
        (row["component_id"],),
    ):
        params.append(
            {
                "component_id": item["component_id"],
                "parameter_id": item["parameter_id"],
                "name": item["display_name"] or item["canonical_name"],
                "canonical_name": item["canonical_name"],
                "display_name": item["display_name"],
                "value": item["value_num"] if item["value_num"] is not None else item["value_text"],
                "value_num": item["value_num"],
                "value_text": item["value_text"],
                "unit": item["unit"] or item["canonical_unit"],
                "source": {
                    "task_id": item["source_task_id"],
                    "page": item["source_page"],
                    "snippet": item["source_snippet"],
                },
                "updated_time": item["updated_time"],
            }
        )
        params[-1]['sources'] = [dict(s) for s in get_db().execute(
            "SELECT task_id,source_page AS page,source_snippet AS snippet,raw_name,raw_value "
            "FROM extraction_param WHERE task_id=? AND parameter_id=? AND review_status='approved' ORDER BY extraction_param_id",
            (item['source_task_id'],item['parameter_id']))]
    return {
        "component_id": row["component_id"],
        "model": row["model"],
        "category_id": row["category_id"],
        "category": row["category"],
        "manufacturer_id": row["manufacturer_id"],
        "manufacturer": row["manufacturer"],
        "website": row["website"],
        "package": row["package"],
        "description": row["description"],
        "created_time": row["created_time"],
        "updated_time": row["updated_time"],
        "parameters": params,
    }


def _category_row(db, value, create=False):
    if value in (None, ""):
        raise APIError("Category is required")
    if isinstance(value, bool):
        raise APIError("Invalid category")
    if isinstance(value, int) or (isinstance(value, str) and value.isdigit()):
        row = db.execute("SELECT * FROM category WHERE category_id=?", (int(value),)).fetchone()
        if row is None:
            raise APIError("Category not found")
        return row
    name = str(value).strip()
    row = load_catalog(db).category(name)
    if row is None and create:
        category_id = db.execute(
            "INSERT INTO category(name,description) VALUES(?,?)",
            (name, name),
        ).lastrowid
        log(
            db,
            g.user["user_id"],
            "create_category",
            None,
            None,
            {"category_id": category_id, "name": name},
        )
        row = db.execute("SELECT * FROM category WHERE category_id=?", (category_id,)).fetchone()
    if row is None:
        raise APIError("Category not found")
    return row


def _manufacturer_row(db, value, create=False):
    if value in (None, ""):
        raise APIError("Manufacturer is required")
    if isinstance(value, bool):
        raise APIError("Invalid manufacturer")
    if isinstance(value, int) or (isinstance(value, str) and value.isdigit()):
        row = db.execute("SELECT * FROM manufacturer WHERE manufacturer_id=?", (int(value),)).fetchone()
        if row is None:
            raise APIError("Manufacturer not found")
        return row
    name = str(value).strip()
    matched = load_catalog(db).manufacturer(name)
    if matched:
        name = matched["name"]
    row = db.execute("SELECT * FROM manufacturer WHERE name=? COLLATE NOCASE", (name,)).fetchone()
    if row is None:
        if not create:
            raise APIError("Manufacturer not found")
        mid = db.execute("INSERT INTO manufacturer(name) VALUES(?)", (name,)).lastrowid
        row = db.execute("SELECT * FROM manufacturer WHERE manufacturer_id=?", (mid,)).fetchone()
    return row


def filters(query=None):
    query = request.args if query is None else query
    db = get_db()
    catalog = load_catalog(db)
    where = ["1=1"]
    args = []
    if query.get("component_id"):
        where.append("c.component_id=?")
        args.append(integer(query["component_id"], "component_id"))
    keyword = query.get("keyword", query.get("q", ""))
    if not isinstance(keyword, str):
        raise APIError("keyword must be a string")
    keyword = keyword.strip()
    if keyword:
        if len(keyword) > 200:
            raise APIError("keyword too long")
        pattern = "%" + keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append(
            "(c.model LIKE ? ESCAPE '\\' OR m.name LIKE ? ESCAPE '\\' OR m.short_name LIKE ? ESCAPE '\\' OR cat.name LIKE ? ESCAPE '\\' "
            "OR c.package LIKE ? ESCAPE '\\' OR c.description LIKE ? ESCAPE '\\' "
            "OR EXISTS(SELECT 1 FROM component_parameter cp JOIN parameter_def pd "
            "ON pd.parameter_id=cp.parameter_id WHERE cp.component_id=c.component_id "
            "AND (pd.display_name LIKE ? ESCAPE '\\' OR pd.canonical_name LIKE ? ESCAPE '\\' "
            "OR cp.value_text LIKE ? ESCAPE '\\')))"
        )
        args.extend([pattern] * 9)
    if query.get("category_id"):
        where.append("c.category_id=?")
        args.append(integer(query["category_id"], "category_id"))
    elif query.get("category"):
        category = _category_row(db, query["category"])
        where.append("c.category_id=?")
        args.append(category["category_id"])
    if query.get("manufacturer_id"):
        where.append("c.manufacturer_id=?")
        args.append(integer(query["manufacturer_id"], "manufacturer_id"))
    elif query.get("manufacturer"):
        manufacturer = _manufacturer_row(db, query["manufacturer"])
        where.append("c.manufacturer_id=?")
        args.append(manufacturer["manufacturer_id"])
    if query.get("package"):
        if not isinstance(query["package"], str):
            raise APIError("package must be a string")
        where.append("c.package=?")
        args.append(query["package"].strip().upper().replace(" ", ""))

    raw = query.get("filters", "[]")
    try:
        ranges = raw if isinstance(raw, list) else json.loads(raw)
    except (ValueError, TypeError):
        raise APIError("filters must be a JSON array")
    if not isinstance(ranges, list) or len(ranges) > 10:
        raise APIError("At most 10 range filters")
    for condition in ranges:
        if not isinstance(condition, dict):
            raise APIError("Each filter must be an object")
        definition = catalog.parameter(condition.get("name"))
        if definition is None:
            raise APIError("Unknown parameter in filter")
        if definition["data_type"] != "numeric":
            raise APIError("Only numeric parameters support range filters")
        checks = ["cp.component_id=c.component_id", "cp.parameter_id=?", "cp.value_num IS NOT NULL"]
        values = [definition["parameter_id"]]
        bounds = {}
        for key, operator in (("min", ">="), ("max", "<=")):
            if key in condition:
                value, _ = numeric(
                    condition[key], condition.get("unit"), definition["unit"],
                    definition["canonical_name"], True,
                )
                bounds[key] = value
                checks.append(f"cp.value_num{operator}?")
                values.append(value)
        if not bounds:
            raise APIError("Range filter needs min or max")
        if bounds.get("min", float("-inf")) > bounds.get("max", float("inf")):
            raise APIError("min cannot exceed max")
        where.append("EXISTS(SELECT 1 FROM component_parameter cp WHERE " + " AND ".join(checks) + ")")
        args.extend(values)

    required = query.get("required_parameters", [])
    if not isinstance(required, list) or len(required) > 20:
        raise APIError("required_parameters must be an array of at most 20 names")
    for name in required:
        definition = catalog.parameter(name)
        if definition is None:
            raise APIError("Unknown required parameter")
        where.append(
            "EXISTS(SELECT 1 FROM component_parameter cp WHERE cp.component_id=c.component_id "
            "AND cp.parameter_id=?)"
        )
        args.append(definition["parameter_id"])
    return " AND ".join(where), args


def query_components(export=False, query=None):
    query = request.args if query is None else query
    page, size = pagination(query)
    where, args = filters(query)
    sort = query.get("sort", "component_id")
    order = query.get("order", "desc")
    allowed = {
        "component_id": "c.component_id",
        "model": "c.model",
        "category": "cat.name",
        "manufacturer": "m.name",
        "package": "c.package",
        "created_time": "c.created_time",
        "updated_time": "c.updated_time",
    }
    if not isinstance(sort, str) or sort not in allowed:
        raise APIError("Unsupported sort")
    if not isinstance(order, str) or order.lower() not in ("asc", "desc"):
        raise APIError("Unsupported order")
    order = order.lower()
    db = get_db()
    base = (
        " FROM component c JOIN category cat ON cat.category_id=c.category_id "
        "JOIN manufacturer m ON m.manufacturer_id=c.manufacturer_id WHERE " + where
    )
    total = db.execute("SELECT COUNT(*)" + base, args).fetchone()[0]
    if export and total > 10000:
        raise APIError("Export limited to 10000 components; narrow filters")
    limit, offset = (10000, 0) if export else (size, (page - 1) * size)
    rows = db.execute(
        "SELECT c.*,cat.name AS category,m.name AS manufacturer,m.website" + base
        + f" ORDER BY {allowed[sort]} {order},c.component_id {order} LIMIT ? OFFSET ?",
        args + [limit, offset],
    ).fetchall()
    return {
        "items": [serialize_component(row) for row in rows],
        "total": total,
        "page": page,
        "page_size": size,
    }


@bp.get("")
@login_required()
def listing():
    return ok(query_components())


@bp.post("")
@login_required("admin")
def create():
    data = body()
    db = get_db()
    model = text(data.get("model"), "model", 100)
    category = _category_row(db, data.get("category", data.get("category_id")), create=True)
    manufacturer = _manufacturer_row(db, data.get("manufacturer", data.get("manufacturer_id")), create=True)
    package = text(data.get("package"), "package", 100, required=False)
    description = text(data.get("description"), "description", 1000, required=False)
    with db:
        cursor = db.execute(
            "INSERT INTO component(model,category_id,manufacturer_id,package,description) VALUES(?,?,?,?,?)",
            (model, category["category_id"], manufacturer["manufacturer_id"], package, description),
        )
        log(db, g.user["user_id"], "create", "component", cursor.lastrowid, {"model": model})
    return ok(serialize_component(component_access(cursor.lastrowid)), 201)


@bp.get("/<int:component_id>")
@login_required()
def detail(component_id):
    item = serialize_component(component_access(component_id))
    item["history"] = [
        dict(row)
        for row in get_db().execute(
            "SELECT t.task_id,t.source_type,t.status,t.created_time,t.finished_time,"
            "r.param_count,r.pending_count,r.approved_count,r.rejected_count,r.review_state "
            "FROM extraction_task t LEFT JOIN v_task_review r ON r.task_id=t.task_id "
            "WHERE t.component_id=? ORDER BY t.task_id DESC",
            (component_id,),
        )
    ]
    return ok(item)


def save_published_parameters(db, component_id, parameters):
    """Auditor-only direct edit of published component_parameter values.

    The original extraction_param and audit_log rows remain immutable; each
    adjustment is recorded in operation_log.
    """
    if not isinstance(parameters, list):
        raise APIError("parameters must be a list")
    catalog = load_catalog(db)
    seen = set()
    for item in parameters:
        if not isinstance(item, dict):
            raise APIError("Each parameter must be an object")
        parameter_id = integer(item.get("parameter_id"), "parameter_id")
        if parameter_id in seen:
            raise APIError("Duplicate parameter in component parameters")
        seen.add(parameter_id)
        definition = next(
            (p for p in catalog.parameters if p["parameter_id"] == parameter_id),
            None,
        )
        if definition is None:
            raise APIError(f"Unknown parameter id: {parameter_id}")
        value = item.get("value", item.get("value_num", item.get("value_text")))
        if value is None or str(value).strip() == "":
            continue
        unit = item.get("unit")
        unit = text(unit, "unit", 30, required=False)
        if definition["data_type"] == "numeric":
            if not unit and definition["unit"]:
                unit = definition["unit"]
            value_num, unit = numeric(
                value,
                unit,
                definition["unit"],
                definition["canonical_name"],
                True,
            )
            value_text = None
        else:
            value_num = None
            value_text = text(value, "value", 4000)
            unit = unit or definition["unit"]
        db.execute(
            "INSERT INTO component_parameter"
            "(component_id,parameter_id,value_num,unit,value_text,source_extraction_param_id) "
            "VALUES(?,?,?,?,?,NULL) "
            "ON CONFLICT(component_id,parameter_id) DO UPDATE SET "
            "value_num=excluded.value_num,unit=excluded.unit,value_text=excluded.value_text",
            (component_id, parameter_id, value_num, unit, value_text),
        )


@bp.put("/<int:component_id>")
@login_required("admin")
def update(component_id):
    data = body()
    db = get_db()
    row = component_access(component_id)
    if "parameters" in data:
        raise APIError(
            "Published parameters are edited by auditors through "
            "/api/audit/components/{id}/parameters",
            403,
        )
    model = text(data.get("model", row["model"]), "model", 100)
    category = _category_row(db, data.get("category", data.get("category_id", row["category_id"])), create=True)
    manufacturer = _manufacturer_row(
        db, data.get("manufacturer", data.get("manufacturer_id", row["manufacturer_id"])), create=True
    )
    package = text(data.get("package", row["package"]), "package", 100, required=False)
    description = text(data.get("description", row["description"]), "description", 1000, required=False)
    with db:
        db.execute(
            "UPDATE component SET model=?,category_id=?,manufacturer_id=?,package=?,description=? "
            "WHERE component_id=?",
            (model, category["category_id"], manufacturer["manufacturer_id"], package, description, component_id),
        )
        log(db, g.user["user_id"], "update", "component", component_id, {"model": model})
    return ok(serialize_component(component_access(component_id)))


@bp.delete("/<int:component_id>")
@login_required("admin")
def delete(component_id):
    confirmed(body())
    db = get_db()
    with db:
        db.execute("BEGIN IMMEDIATE")
        component_access(component_id)
        db.execute("DELETE FROM component WHERE component_id=?", (component_id,))
        log(db, g.user["user_id"], "delete", "component", component_id)
    return ok()


@bp.get("/<int:component_id>/parameters")
@login_required()
def parameters(component_id):
    return ok(serialize_component(component_access(component_id))["parameters"])


def _version_parameters(db, task_id):
    rows = db.execute(
        "SELECT ep.*,pd.canonical_name,pd.display_name "
        "FROM extraction_param ep LEFT JOIN parameter_def pd ON pd.parameter_id=ep.parameter_id "
        "WHERE ep.task_id=? ORDER BY ep.extraction_param_id",
        (task_id,),
    )
    result = {}
    for row in rows:
        key = (
            f"p{row['parameter_id']}"
            if row["parameter_id"] is not None
            else f"r{row['raw_name'].casefold()}"
        )
        result[key] = {
            "parameter_id": row["parameter_id"],
            "canonical_name": row["canonical_name"],
            "display_name": row["display_name"] or row["raw_name"],
            "raw_name": row["raw_name"],
            "raw_value": row["raw_value"],
            "value_num": row["value_num"],
            "value_text": row["raw_value"] if row["value_num"] is None else None,
            "unit": row["unit"],
            "confidence": row["confidence"],
            "review_status": row["review_status"],
        }
    return result


@bp.get("/<int:component_id>/versions")
@login_required()
def versions(component_id):
    """FR-25: compare two extraction tasks (default: latest two)."""
    component_access(component_id)
    db = get_db()
    tasks = db.execute(
        "SELECT t.* FROM extraction_task t WHERE t.component_id=? AND t.status='success' "
        "AND EXISTS(SELECT 1 FROM extraction_param ep WHERE ep.task_id=t.task_id) "
        "ORDER BY t.task_id DESC LIMIT 2",
        (component_id,),
    ).fetchall()
    from_id = request.args.get("from_task")
    to_id = request.args.get("to_task")
    if from_id:
        from_id = integer(from_id, "from_task")
    if to_id:
        to_id = integer(to_id, "to_task")
    if not from_id or not to_id:
        if len(tasks) < 2:
            raise APIError("At least two successful extractions are needed for a version comparison", 400)
        to_id, from_id = tasks[0]["task_id"], tasks[1]["task_id"]
    if from_id == to_id:
        raise APIError("from_task and to_task must differ", 400)
    task_rows = {}
    for task_id in (from_id, to_id):
        row = db.execute(
            "SELECT * FROM extraction_task WHERE task_id=? AND component_id=?",
            (task_id, component_id),
        ).fetchone()
        if row is None:
            raise APIError("Task does not belong to this component", 404)
        task_rows[task_id] = row
    left = _version_parameters(db, from_id)
    right = _version_parameters(db, to_id)
    rows = []
    for key in sorted(set(left) | set(right)):
        a, b = left.get(key), right.get(key)
        sample = a or b
        changed = (
            (a is None) != (b is None)
            or (
                a is not None
                and b is not None
                and (a["parameter_id"], a["value_num"], a["value_text"], a["unit"])
                != (b["parameter_id"], b["value_num"], b["value_text"], b["unit"])
            )
        )
        rows.append(
            {
                "parameter_id": sample["parameter_id"],
                "name": sample["display_name"],
                "canonical_name": sample["canonical_name"],
                "from": a,
                "to": b,
                "changed": changed,
            }
        )
    return ok(
        {
            "component_id": component_id,
            "from_task": {
                "task_id": from_id,
                "source_type": task_rows[from_id]["source_type"],
                "created_time": task_rows[from_id]["created_time"],
            },
            "to_task": {
                "task_id": to_id,
                "source_type": task_rows[to_id]["source_type"],
                "created_time": task_rows[to_id]["created_time"],
            },
            "changed_count": sum(1 for row in rows if row["changed"]),
            "rows": rows,
        }
    )


@bp.get("/<int:component_id>/similar")
@login_required()
def similar(component_id):
    """FR-43: recommend same-category components sharing key parameters."""
    target = serialize_component(component_access(component_id))
    limit = integer(request.args.get("limit", "5"), "limit", 1, 20)
    db = get_db()
    candidates = db.execute(
        "SELECT component_id FROM component WHERE category_id=? AND component_id<>? "
        "ORDER BY component_id LIMIT 100",
        (target["category_id"], component_id),
    ).fetchall()
    target_params = {p["parameter_id"]: p for p in target["parameters"]}
    items = []
    for row in candidates:
        candidate = serialize_component(component_access(row["component_id"]))
        candidate_params = {p["parameter_id"]: p for p in candidate["parameters"]}
        shared = sorted(set(target_params) & set(candidate_params))
        if not shared:
            continue
        closeness = 0.0
        for parameter_id in shared:
            a, b = target_params[parameter_id], candidate_params[parameter_id]
            if a["value_num"] is not None and b["value_num"] is not None:
                scale = max(abs(a["value_num"]), abs(b["value_num"]), 1e-12)
                closeness += 1.0 / (1.0 + abs(a["value_num"] - b["value_num"]) / scale)
        items.append(
            {
                "component_id": candidate["component_id"],
                "model": candidate["model"],
                "manufacturer": candidate["manufacturer"],
                "category": candidate["category"],
                "package": candidate["package"],
                "score": round(len(shared) + closeness, 3),
                "shared_parameter_ids": shared,
                "shared_parameters": [target_params[p]["name"] for p in shared],
            }
        )
    items.sort(key=lambda item: (-item["score"], item["component_id"]))
    return ok({"component_id": component_id, "items": items[:limit]})


@bp.post("/<int:component_id>/parameters")
@login_required("admin")
def add_parameters(component_id):
    row = component_access(component_id)
    current = serialize_component(row)
    data = body()
    if "parameters" in data:
        current["parameters"] = data["parameters"]
    task = create_task({"component": current}, component_id)
    return ok({"task": serialize_task(task), "publication": "pending_review"}, 202)


def comparison():
    raw = request.args.get("ids", "").split(",")
    if not 2 <= len(raw) <= 10:
        raise APIError("Compare requires 2-10 component ids")
    ids = [integer(value, "id") for value in raw]
    if len(set(ids)) != len(ids):
        raise APIError("Comparison ids must be unique")
    items = [serialize_component(component_access(component_id)) for component_id in ids]
    from .key_comparison import build_comparison
    return build_comparison(items)


@bp.get("/compare")
@login_required()
def compare():
    return ok(comparison())
