"""Extraction tasks and the parameter-level extraction draft."""
import hashlib
import json
import re
import sqlite3
import uuid
from pathlib import Path

from flask import Blueprint, current_app, g, request

from .auth import login_required
from .catalog import load_catalog
from .common import APIError, body, confirmed, integer, ok, pagination, text
from . import identity
from .db import ensure_datasheet, get_db, log, utc_now
from .normalization import normalize_component
from .sources import check_xlsx, table_records

bp = Blueprint("tasks", __name__, url_prefix="/api/tasks")


def task_access(task_id):
    row = get_db().execute("SELECT * FROM extraction_task WHERE task_id=?", (task_id,)).fetchone()
    if row is None:
        raise APIError("Task not found", 404)
    if g.user["role"] == "user" and row["user_id"] != g.user["user_id"]:
        raise APIError("Task belongs to another user", 403)
    return row


def _display_source(row):
    if row["source_type"] == "url":
        return row["source_location"]
    if row["source_location"]:
        return Path(row["source_location"]).name
    return row["source_type"]


def _review_counts(db, task_id):
    row = db.execute(
        "SELECT param_count,pending_count,approved_count,rejected_count,review_state "
        "FROM v_task_review WHERE task_id=?",
        (task_id,),
    ).fetchone()
    if row is None:
        return {
            "param_count": 0,
            "pending_count": 0,
            "approved_count": 0,
            "rejected_count": 0,
            "review_state": "empty",
        }
    return dict(row)


def _parameter_payload(row):
    parameter_id = row["parameter_id"]
    name = (row["display_name"] or row["canonical_name"] or row["raw_name"]).replace('[原文] ', '[Source] ')
    return {
        "extraction_param_id": row["extraction_param_id"],
        "task_id": row["task_id"],
        "parameter_id": parameter_id,
        "name": name,
        "canonical_name": row["canonical_name"] or row["raw_name"],
        "raw_name": row["raw_name"],
        "raw_value": row["raw_value"],
        "value": row["value_num"] if row["value_num"] is not None else row["raw_value"],
        "value_num": row["value_num"],
        "value_text": row["raw_value"] if row["value_num"] is None else None,
        "unit": row["unit"],
        "confidence": row["confidence"],
        "source": {"page": row["source_page"], "snippet": row["source_snippet"]},
        "review_status": row["review_status"],
        "review_comment": row["review_comment"],
        "reviewed_by": row["reviewed_by"],
        "reviewed_time": row["reviewed_time"],
        "is_specification": row["raw_name"].startswith(("[Source] ", "[原文] ")),
    }


def task_parameters(db, task_id):
    rows = db.execute(
        "SELECT ep.*, pd.canonical_name, pd.display_name, pd.data_type, pd.unit AS canonical_unit "
        "FROM extraction_param ep "
        "LEFT JOIN parameter_def pd ON pd.parameter_id=ep.parameter_id "
        "WHERE ep.task_id=? ORDER BY ep.extraction_param_id",
        (task_id,),
    )
    return [_parameter_payload(row) for row in rows]


def component_payload(db, task):
    if task["component_id"] is not None:
        row = db.execute(
            "SELECT c.*, cat.name AS category, m.name AS manufacturer "
            "FROM component c JOIN category cat ON cat.category_id=c.category_id "
            "JOIN manufacturer m ON m.manufacturer_id=c.manufacturer_id "
            "WHERE c.component_id=?",
            (task["component_id"],),
        ).fetchone()
        if row is not None:
            model = row["model"]
            manufacturer = row["manufacturer"]
            category = row["category"]
            package = row["package"]
            component_id = row["component_id"]
        else:
            model = task["extracted_model"]
            manufacturer = task["extracted_manufacturer"]
            category = task["extracted_category"]
            package = task["extracted_package"]
            component_id = None
    else:
        model = task["extracted_model"]
        manufacturer = task["extracted_manufacturer"]
        category = task["extracted_category"]
        package = task["extracted_package"]
        component_id = None
    return {
        "component_id": component_id,
        "model": model,
        "manufacturer": manufacturer,
        "category": category,
        "package": package,
        "parameters": task_parameters(db, task["task_id"]),
    }


def _warnings_for_task(db, task_id):
    row = db.execute(
        "SELECT detail FROM operation_log WHERE target_type='task' AND target_id=? "
        "AND action IN ('create','extracted') ORDER BY log_id DESC LIMIT 1",
        (task_id,),
    ).fetchone()
    if row is None or not row["detail"]:
        return []
    try:
        detail = json.loads(row["detail"])
    except (TypeError, ValueError):
        return []
    warnings = detail.get("warnings") if isinstance(detail, dict) else None
    return warnings if isinstance(warnings, list) else []


def review_revision(db, task):
    import hashlib
    fields = [task[k] for k in ('extracted_model','extracted_manufacturer','extracted_category','extracted_package','component_id','status')]
    rows = db.execute('SELECT extraction_param_id,parameter_id,raw_name,raw_value,value_num,unit,review_status FROM extraction_param WHERE task_id=? ORDER BY extraction_param_id',(task['task_id'],)).fetchall()
    return hashlib.sha256(json.dumps([fields,[list(r) for r in rows]],ensure_ascii=False).encode('utf-8')).hexdigest()


def _source_sha256(db, row):
    """Content hash of the datasheet behind this task's component."""
    if not row["component_id"]:
        return None
    found = db.execute(
        "SELECT d.source_hash FROM component c "
        "JOIN datasheet d ON d.datasheet_id = c.datasheet_id "
        "WHERE c.component_id=?",
        (row["component_id"],),
    ).fetchone()
    return found["source_hash"] if found else None


def serialize_task(row, detail=False):
    db = get_db()
    counts = _review_counts(db, row["task_id"])
    source = _display_source(row)
    result = {
        "task_id": row["task_id"],
        "review_revision": review_revision(db, row) if detail else None,
        "user_id": row["user_id"],
        "component_id": row["component_id"],
        "source_type": row["source_type"],
        "source_location": source,
        "original_filename": source if row["source_type"] in ("pdf", "csv", "excel") else None,
        "source_file": bool(row["source_location"] and row["source_type"] in ("pdf", "csv", "excel")),
        "source_sha256": _source_sha256(db, row),
        "requested_parameter_ids": (
            json.loads(row["requested_parameter_ids"])
            if "requested_parameter_ids" in row.keys() and row["requested_parameter_ids"]
            else []
        ),
        "extracted_model": row["extracted_model"],
        "extracted_manufacturer": row["extracted_manufacturer"],
        "extracted_category": row["extracted_category"],
        "extracted_package": row["extracted_package"],
        "status": row["status"],
        "error_msg": row["error_msg"],
        "progress_stage": row["progress_stage"] if "progress_stage" in row.keys() else None,
        "progress_current": row["progress_current"] if "progress_current" in row.keys() else 0,
        "progress_total": row["progress_total"] if "progress_total" in row.keys() else 0,
        "progress_message": row["progress_message"] if "progress_message" in row.keys() else None,
        "retry_count": row["retry_count"],
        "created_time": row["created_time"],
        "started_time": row["started_time"],
        "finished_time": row["finished_time"],
        **counts,
    }
    result["warnings"] = _warnings_for_task(db, row["task_id"])
    if detail:
        result["result"] = {"components": [component_payload(db, row)], "warnings": result["warnings"]}
        result["audit_history"] = [
            dict(item)
            for item in db.execute(
                "SELECT a.audit_log_id,a.extraction_param_id,ep.raw_name,u.username AS auditor,"
                "a.action,a.comment,a.audit_time "
                "FROM audit_log a JOIN extraction_param ep ON ep.extraction_param_id=a.extraction_param_id "
                "JOIN users u ON u.user_id=a.auditor_id "
                "WHERE ep.task_id=? ORDER BY a.audit_time,a.audit_log_id",
                (row["task_id"],),
            )
        ]
    return result


def _safe_original(filename, extension):
    name = Path(filename).name.strip()
    name = re.sub(r"[\x00-\x1f]", "_", name)
    if len(name) > 120:
        stem = Path(name).stem[:100]
        name = stem + extension
    return name or ("upload" + extension)


def _write_params(db, task_id, component):
    for parameter in component["parameters"]:
        source = parameter.get("source") or {}
        page = source.get("page")
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            page = None
        snippet = source.get("snippet")
        if not isinstance(snippet, str):
            snippet = None
        if snippet is not None:
            snippet = snippet[:4000]
        db.execute(
            "INSERT INTO extraction_param"
            "(task_id,parameter_id,raw_name,raw_value,value_num,unit,confidence,source_page,source_snippet) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (
                task_id,
                parameter.get("parameter_id"),
                parameter["raw_name"],
                parameter["raw_value"],
                parameter.get("value_num"),
                parameter.get("unit"),
                parameter.get("confidence"),
                page,
                snippet,
            ),
        )


def _resolve_requested_parameter_ids(db, raw, catalog=None):
    """Turn comma/newline names or a JSON list into a JSON id list."""
    if raw is None:
        return None
    if isinstance(raw, str):
        raw = raw.strip()
        if not raw:
            return None
        if raw.startswith("["):
            try:
                raw = json.loads(raw)
            except ValueError as exc:
                raise APIError("parameter_names must be a JSON array or a comma-separated list") from exc
        else:
            raw = re.split(r"[,;\n]+", raw)
    if not isinstance(raw, (list, tuple, set)):
        raise APIError("parameter_names must be a list or a comma-separated string")

    catalog = catalog or load_catalog(db)
    by_id = {item["parameter_id"]: item for item in catalog.parameters}
    resolved = []
    for item in raw:
        token = str(item).strip()
        if not token:
            continue
        if token.isdigit():
            parameter = by_id.get(int(token))
            if parameter is None:
                raise APIError(f"Unknown parameter id: {token}")
        else:
            parameter = catalog.parameter(token)
            if parameter is None:
                parameter = _create_custom_parameter(db, token)
        resolved.append(parameter["parameter_id"])
    return json.dumps(sorted(set(resolved))) if resolved else None


def _create_custom_parameter(db, name):
    """Allow a target that is not in the dictionary yet.

    The standard dictionary remains the source of truth; a new text parameter
    is added once, and the reviewer can later map it to a standard parameter.
    """
    name = name.strip()
    if not 1 <= len(name) <= 120:
        raise APIError("Custom parameter name must be 1-120 characters")
    existing = db.execute(
        "SELECT * FROM parameter_def WHERE canonical_name=? COLLATE NOCASE",
        (name,),
    ).fetchone()
    if existing is not None:
        return existing
    try:
        cursor = db.execute(
            "INSERT INTO parameter_def"
            "(canonical_name,display_name,unit,data_type,category_id,description) "
            "VALUES(?,?,?,?,?,?)",
            (name, name, None, "text", None, "Created from a target-parameter input"),
        )
    except sqlite3.IntegrityError:
        existing = db.execute(
            "SELECT * FROM parameter_def WHERE canonical_name=? COLLATE NOCASE",
            (name,),
        ).fetchone()
        if existing is not None:
            return existing
        raise
    return {
        "parameter_id": cursor.lastrowid,
        "canonical_name": name,
        "display_name": name,
    }


def _requested_ids(row):
    raw = row["requested_parameter_ids"] if "requested_parameter_ids" in row.keys() else None
    if not raw:
        return None
    try:
        values = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return {int(value) for value in values if str(value).isdigit()}


def _filter_selected_parameters(component, raw_ids):
    ids = None
    if isinstance(raw_ids, str):
        try:
            values = json.loads(raw_ids)
            ids = {int(value) for value in values if str(value).isdigit()}
        except (TypeError, ValueError):
            ids = None
    elif raw_ids:
        ids = {int(value) for value in raw_ids}
    if not ids:
        return component
    filtered = dict(component)
    filtered["parameters"] = [
        item for item in component.get("parameters", [])
        if item.get("parameter_id") in ids
    ]
    return filtered


def _insert_task(
    db,
    user_id,
    source_type,
    source_location,
    component,
    component_id=None,
    status="success",
    warnings=None,
    requested_parameter_ids=None,
):
    if status == "success":
        component = _filter_selected_parameters(component, requested_parameter_ids)
    cursor = db.execute(
        "INSERT INTO extraction_task"
        "(user_id,component_id,source_type,source_location,requested_parameter_ids,"
        "extracted_model,extracted_manufacturer,extracted_category,extracted_package,status,finished_time) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (
            user_id,
            component_id,
            source_type,
            source_location,
            requested_parameter_ids,
            component.get("model"),
            component.get("manufacturer"),
            component.get("category"),
            component.get("package"),
            status,
            utc_now() if status == "success" else None,
        ),
    )
    task_id = cursor.lastrowid
    if status == "success":
        _write_params(db, task_id, component)
    log(
        db,
        user_id,
        "create",
        "task",
        task_id,
        {"source_type": source_type, "warnings": warnings or [], "requested_parameter_ids": requested_parameter_ids},
    )
    return task_id


def create_task(data, component_id=None):
    source_type = data.get("source_type", "manual")
    if source_type == "url":
        raise APIError("URL extraction has been removed; upload the PDF instead")
    if source_type != "manual":
        raise APIError("For PDF/CSV/XLSX use /api/tasks/upload")
    db = get_db()
    catalog = load_catalog(db)
    requested = _resolve_requested_parameter_ids(
        db, data.get("parameter_names", data.get("parameter_ids")), catalog
    )

    records = data.get("components", [data.get("component", data)])
    if not isinstance(records, list) or len(records) != 1:
        raise APIError("One component per extraction task")
    component = normalize_component(records[0], catalog, {"type": "manual", "snippet": "User-supplied structured entry"}, False)
    if not component.get("model") or not component.get("manufacturer") or not component.get("category"):
        raise APIError("Manual entry requires model, manufacturer and category")
    with db:
        created = identity.ensure_component(
            db,
            component.get("model"),
            component.get("manufacturer"),
            component.get("category"),
            package=component.get("package"),
            who=g.user["user_id"],
        )
        task_id = _insert_task(
            db,
            g.user["user_id"],
            "manual",
            "manual",
            component,
            component_id or created["component_id"],
            status="success",
            warnings=component.get("warnings"),
            requested_parameter_ids=requested,
        )
    return db.execute("SELECT * FROM extraction_task WHERE task_id=?", (task_id,)).fetchone()


@bp.get("")
@login_required()
def list_tasks():
    page, size = pagination()
    clauses = ["1=1"]
    args = []
    if g.user["role"] == "user":
        clauses.append("t.user_id=?")
        args.append(g.user["user_id"])
    if request.args.get("status"):
        clauses.append("t.status=?")
        args.append(request.args["status"])
    if request.args.get("review_state"):
        clauses.append("r.review_state=?")
        args.append(request.args["review_state"])
    if request.args.get("component_id"):
        clauses.append("t.component_id=?")
        args.append(integer(request.args["component_id"], "component_id"))
    where = " AND ".join(clauses)
    db = get_db()
    base = (
        " FROM extraction_task t LEFT JOIN v_task_review r ON r.task_id=t.task_id WHERE " + where
    )
    total = db.execute("SELECT COUNT(*)" + base, args).fetchone()[0]
    rows = db.execute(
        "SELECT t.*" + base + " ORDER BY t.task_id DESC LIMIT ? OFFSET ?",
        args + [size, (page - 1) * size],
    ).fetchall()
    return ok(
        {
            "items": [serialize_task(row) for row in rows],
            "total": total,
            "page": page,
            "page_size": size,
        }
    )


@bp.post("")
@login_required("admin", "user")
def post_task():
    row = create_task(body())
    return ok(serialize_task(row), 202)


@bp.post("/batch")
@login_required("admin", "user")
def post_batch():
    """FR-19: create several manual extraction tasks in one request."""
    data = body()
    records = data.get("components")
    if not isinstance(records, list) or not 1 <= len(records) <= 1000:
        raise APIError("components must be a list of 1-1000 objects")
    db = get_db()
    catalog = load_catalog(db)
    components = []
    for index, record in enumerate(records, 1):
        try:
            component = normalize_component(
                record,
                catalog,
                {"type": "manual", "snippet": "User-supplied structured entry"},
                False,
            )
        except APIError as exc:
            raise APIError(f"Component {index}: {exc.message}")
        if not component.get("model") or not component.get("manufacturer") or not component.get("category"):
            raise APIError(f"Component {index}: model, manufacturer and category are required")
        components.append(component)
    with db:
        tasks = []
        for component in components:
            created = identity.ensure_component(
                db,
                component.get("model"),
                component.get("manufacturer"),
                component.get("category"),
                package=component.get("package"),
                who=g.user["user_id"],
            )
            task_id = _insert_task(
                db,
                g.user["user_id"],
                "manual",
                "manual",
                component,
                created["component_id"],
                warnings=component.get("warnings"),
            )
            tasks.append(
                serialize_task(
                    db.execute("SELECT * FROM extraction_task WHERE task_id=?", (task_id,)).fetchone()
                )
            )
        log(db, g.user["user_id"], "create_batch", "task", None, {"count": len(tasks)})
    return ok({"tasks": tasks, "count": len(tasks)}, 201)


@bp.post("/upload")
@login_required("admin", "user")
def upload():
    file = request.files.get("file")
    if not file or not file.filename:
        raise APIError("multipart file field is required")
    extension = Path(file.filename).suffix.lower()
    types = {".pdf": "pdf", ".csv": "csv", ".xlsx": "excel"}
    if extension not in types:
        raise APIError("Only .pdf, .csv and .xlsx are supported")
    original = _safe_original(file.filename, extension)
    destination = Path(current_app.config["UPLOAD_DIR"]) / uuid.uuid4().hex / original
    destination.parent.mkdir(parents=True, exist_ok=True)
    file.save(destination)
    try:
        raw = destination.read_bytes()
        if not raw:
            raise APIError("File is empty")
        if extension == ".pdf" and not raw.startswith(b"%PDF-"):
            raise APIError("Invalid PDF signature")
        if extension == ".xlsx":
            check_xlsx(destination)
        if extension == ".csv":
            try:
                raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                raise APIError("CSV must be UTF-8 encoded")
            if b"\x00" in raw:
                raise APIError("Invalid CSV content")
        db = get_db()
        catalog = load_catalog(db)
        source_type = types[extension]
        requested = _resolve_requested_parameter_ids(
            db,
            request.form.get("parameter_names", request.form.get("parameter_ids")),
            catalog,
        )
        if source_type == "pdf" and not requested:
            raise APIError("At least one target parameter is required for PDF extraction")
        source_hash = hashlib.sha256(raw).hexdigest()
        # 数据手册按内容哈希登记一次；同一份 PDF 再上传只会复用同一条手册记录
        if source_type == "pdf":
            ensure_datasheet(db, source_hash, original)

        if source_type in ("csv", "excel"):
            records = table_records(destination, source_type)
            if not 1 <= len(records) <= 1000:
                raise APIError("Import must contain 1-1000 component rows")
            context = {
                "type": source_type,
                "location": str(destination),
                "filename": original,
                "sha256": source_hash,
            }
            components = []
            for index, record in enumerate(records, 1):
                try:
                    component = normalize_component(record, catalog, context, False)
                except APIError as exc:
                    raise APIError(f"Row {index}: {exc.message}")
                if not component.get("model") or not component.get("manufacturer") or not component.get("category"):
                    raise APIError(f"Row {index}: model, manufacturer and category are required")
                components.append(component)
            with db:
                tasks = []
                for component in components:
                    created = identity.ensure_component(
                        db,
                        component.get("model"),
                        component.get("manufacturer"),
                        component.get("category"),
                        package=component.get("package"),
                        who=g.user["user_id"],
                    )
                    task_id = _insert_task(
                        db,
                        g.user["user_id"],
                        source_type,
                        str(destination),
                        component,
                        created["component_id"],
                        warnings=component.get("warnings"),
                        requested_parameter_ids=requested,
                    )
                    tasks.append(
                        serialize_task(
                            db.execute(
                                "SELECT * FROM extraction_task WHERE task_id=?", (task_id,)
                            ).fetchone()
                        )
                    )
                log(
                    db,
                    g.user["user_id"],
                    "upload_batch",
                    "task",
                    None,
                    {"filename": original, "count": len(tasks), "source_type": source_type},
                )
            return ok({"tasks": tasks, "count": len(tasks)}, 201)

        with db:
            cursor = db.execute(
                "INSERT INTO extraction_task"
                "(user_id,source_type,source_location,requested_parameter_ids,status) "
                "VALUES(?,?,?,?, 'pending')",
                (
                    g.user["user_id"],
                    source_type,
                    str(destination),
                    requested,
                ),
            )
            log(
                db,
                g.user["user_id"],
                "upload",
                "task",
                cursor.lastrowid,
                {"filename": original, "bytes": len(raw)},
            )
        return ok(
            serialize_task(
                db.execute("SELECT * FROM extraction_task WHERE task_id=?", (cursor.lastrowid,)).fetchone()
            ),
            202,
        )
    except Exception:
        import shutil

        shutil.rmtree(destination.parent, ignore_errors=True)
        raise


@bp.get("/<int:task_id>")
@login_required()
def detail(task_id):
    return ok(serialize_task(task_access(task_id), True))


@bp.get("/<int:task_id>/source")
@login_required()
def source(task_id):
    from flask import send_file

    row = task_access(task_id)
    if row["source_type"] not in ("pdf", "csv", "excel") or not row["source_location"]:
        raise APIError("No downloadable source file", 404)
    path = Path(row["source_location"]).resolve()
    upload = Path(current_app.config["UPLOAD_DIR"]).resolve()
    if upload not in path.parents:
        raise APIError("Source file is outside the upload directory", 404)
    return send_file(path, as_attachment=True, download_name=path.name)


@bp.post("/<int:task_id>/retry")
@login_required("admin", "user")
def retry(task_id):
    db = get_db()
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = task_access(task_id)
        if row["status"] != "failed":
            raise APIError("Only failed tasks may be retried", 409)
        if row["retry_count"] >= current_app.config["MAX_RETRIES"]:
            raise APIError("Retry limit reached; create a new task", 409)
        db.execute(
            "UPDATE extraction_task SET status='pending',retry_count=retry_count+1,"
            "error_msg=NULL,started_time=NULL,finished_time=NULL WHERE task_id=?",
            (task_id,),
        )
        log(db, g.user["user_id"], "retry", "task", task_id)
    return ok(serialize_task(task_access(task_id)), 202)


@bp.delete("/<int:task_id>")
@login_required()
def delete(task_id):
    confirmed(body())
    db = get_db()
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = task_access(task_id)
        if g.user["role"] not in ("admin", "user"):
            raise APIError("Only the task owner or an administrator may delete a task", 403)
        if row["status"] == "processing":
            raise APIError("A processing task cannot be deleted", 409)
        audit = db.execute(
            "SELECT 1 FROM audit_log a JOIN extraction_param ep "
            "ON ep.extraction_param_id=a.extraction_param_id WHERE ep.task_id=? LIMIT 1",
            (task_id,),
        ).fetchone()
        if audit:
            raise APIError("Task with audit history cannot be deleted", 409)
        db.execute("DELETE FROM extraction_task WHERE task_id=?", (task_id,))
        log(db, g.user["user_id"], "delete", "task", task_id)
    return ok()


@bp.get("/<int:task_id>/source/page/<int:page_no>")
@login_required()
def source_page(task_id, page_no):
    import io

    import pymupdf
    from flask import send_file

    db = get_db()
    row = db.execute('SELECT * FROM extraction_task WHERE task_id=?', (task_id,)).fetchone()
    if row is None:
        raise APIError('Task not found', 404)
    if g.user['role']=='user' and row['user_id']!=g.user['user_id']:
        # A published component is shared, but unrelated/private draft pages are not.
        published = db.execute('''SELECT 1 FROM component_parameter cp
          JOIN extraction_param origin ON origin.extraction_param_id=cp.source_extraction_param_id
          JOIN extraction_param evidence ON evidence.task_id=origin.task_id AND evidence.parameter_id=cp.parameter_id
          WHERE origin.task_id=? AND evidence.source_page=? AND evidence.review_status='approved'
          AND NOT EXISTS (SELECT 1 FROM extraction_param pending WHERE pending.task_id=origin.task_id AND pending.review_status='pending') LIMIT 1''', (task_id,page_no)).fetchone()
        if not published:
            raise APIError('This page is not referenced by a published parameter', 403)
    if row["source_type"] != "pdf" or not row["source_location"]:
        raise APIError("Source is not a PDF", 400)
    path = Path(row["source_location"]).resolve()
    upload = Path(current_app.config["UPLOAD_DIR"]).resolve()
    if upload not in path.parents:
        raise APIError("Source file is outside the upload directory", 404)
    with pymupdf.open(path) as doc:
        if doc.needs_pass:
            raise APIError("PDF requires a password", 400)
        if page_no < 1 or page_no > len(doc):
            raise APIError("PDF page not found", 404)
        page = doc[page_no - 1]
        scale = min(1.5, 1800 / max(page.rect.width, page.rect.height))
        raw = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False).tobytes("png")
    return send_file(io.BytesIO(raw), mimetype="image/png", download_name=f"page-{page_no}.png")
