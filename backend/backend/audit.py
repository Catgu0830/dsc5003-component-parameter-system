"""Parameter-level review against extraction_param / audit_log."""
import json
import math
from pathlib import Path

from flask import Blueprint, g, request

from .auth import login_required
from .catalog import load_catalog
from .common import APIError, body, integer, ok, pagination, text
from . import identity as identity_module
from .db import dump, get_db, log
from .normalization import numeric
from .tasks import serialize_task, task_access, review_revision

bp = Blueprint("audit", __name__, url_prefix="/api/audit")


def _param_access(extraction_param_id):
    db = get_db()
    row = db.execute(
        "SELECT ep.*, t.user_id AS task_user_id, t.status AS task_status, "
        "t.component_id, t.source_type, t.source_location "
        "FROM extraction_param ep JOIN extraction_task t ON t.task_id=ep.task_id "
        "WHERE ep.extraction_param_id=?",
        (extraction_param_id,),
    ).fetchone()
    if row is None:
        raise APIError("Extraction parameter not found", 404)
    if g.user["role"] == "user" and row["task_user_id"] != g.user["user_id"]:
        raise APIError("Extraction parameter belongs to another user", 403)
    return row


def _category(db, name, create=False):
    return identity_module.category(db, name, create=create, who=g.user["user_id"])


def _manufacturer(db, name):
    return identity_module.manufacturer(db, name, who=g.user["user_id"])


def ensure_component(db, task):
    """Return the task's component.

    Components are normally created right after parsing (worker / import), so
    this only creates one for legacy tasks that still have no component.
    """
    if task["component_id"] is not None:
        row = db.execute(
            "SELECT * FROM component WHERE component_id=?", (task["component_id"],)
        ).fetchone()
        if row is None:
            raise APIError("Task component was deleted", 409)
        return row
    model = (task["extracted_model"] or "").strip()
    manufacturer_name = (task["extracted_manufacturer"] or "").strip()
    category_name = (task["extracted_category"] or "").strip()
    if not model or not manufacturer_name or not category_name:
        raise APIError("Set model, manufacturer and category before approving parameters")
    row = identity_module.ensure_component(
        db, model, manufacturer_name, category_name,
        package=task["extracted_package"], who=g.user["user_id"],
    )
    db.execute(
        "UPDATE extraction_task SET component_id=? WHERE task_id=?",
        (row["component_id"], task["task_id"]),
    )
    return row


def _mapped_definition(db, parameter_id):
    if parameter_id is None:
        return None
    row = db.execute("SELECT * FROM parameter_def WHERE parameter_id=?", (parameter_id,)).fetchone()
    if row is None:
        raise APIError("parameter_id does not exist")
    return row


@bp.get("/params")
@login_required("auditor")
def pending_params():
    """Parameter-level pending list: result, source and confidence per row."""
    page, size = pagination()
    db = get_db()
    where = "1=1"
    args = []
    if request.args.get("task_id"):
        where = "v.task_id=?"
        args = [integer(request.args["task_id"], "task_id")]
    total = db.execute(
        "SELECT COUNT(*) FROM v_pending_review v WHERE " + where, args
    ).fetchone()[0]
    rows = db.execute(
        "SELECT v.extraction_param_id,v.task_id,v.user_id,v.username,v.component_id,"
        "COALESCE(v.model,t.extracted_model) AS model,"
        "v.source_type,v.source_location,v.parameter_id,v.canonical_name,v.display_name,"
        "v.raw_name,v.raw_value,v.value_num,v.unit,v.confidence,v.source_page,v.source_snippet,v.created_time "
        "FROM v_pending_review v JOIN extraction_task t ON t.task_id=v.task_id "
        "WHERE " + where + " "
        "ORDER BY v.confidence IS NULL,v.confidence,v.extraction_param_id "
        "LIMIT ? OFFSET ?",
        args + [size, (page - 1) * size],
    ).fetchall()
    items = []
    for row in rows:
        item = dict(row)
        location = item.get("source_location") or ""
        if item.get("source_type") in ("pdf", "csv", "excel") and location:
            item["source_location"] = Path(location).name
            item["source_file"] = True
        else:
            item["source_file"] = False
        items.append(item)
    return ok({"items": items, "total": total, "page": page, "page_size": size})


@bp.get("/tasks")
@login_required("auditor")
def listing():
    page, size = pagination()
    db = get_db()
    clauses = ["t.status='success'", "r.pending_count>0"]
    args = []
    if request.args.get("task_id"):
        clauses.append("t.task_id=?")
        args.append(integer(request.args["task_id"], "task_id"))
    where = " AND ".join(clauses)
    total = db.execute(
        "SELECT COUNT(*) FROM extraction_task t JOIN v_task_review r ON r.task_id=t.task_id WHERE " + where,
        args,
    ).fetchone()[0]
    rows = db.execute(
        "SELECT t.* FROM extraction_task t JOIN v_task_review r ON r.task_id=t.task_id "
        "WHERE " + where + " ORDER BY t.task_id DESC LIMIT ? OFFSET ?",
        args + [size, (page - 1) * size],
    ).fetchall()
    return ok({"items": [serialize_task(row) for row in rows], "total": total, "page": page, "page_size": size})


@bp.get("/tasks/<int:task_id>")
@login_required("auditor")
def detail(task_id):
    row = task_access(task_id)
    if row["status"] != "success":
        raise APIError("Only successful extraction tasks can be reviewed", 409)
    return ok(serialize_task(row, True))


@bp.put("/tasks/<int:task_id>/identity")
@login_required("auditor")
def identity(task_id):
    data = body()
    db = get_db()
    with db:
        db.execute("BEGIN IMMEDIATE")
        task = task_access(task_id)
        if task["status"] != "success":
            raise APIError("Only successful extraction tasks can be edited", 409)
        if task['component_id'] is not None:
            raise APIError('Published component identity must be edited through component management', 409)
        model = text(data.get("model"), "model", 100)
        manufacturer_name = text(data.get("manufacturer"), "manufacturer", 100)
        category_name = text(data.get("category"), "category", 100)
        category = _category(db, category_name, create=True)
        manufacturer = _manufacturer(db, manufacturer_name)
        manufacturer_name = manufacturer["name"]
        package = text(data.get("package", task["extracted_package"]), "package", 100, required=False)
        db.execute(
            "UPDATE extraction_task SET extracted_model=?,extracted_manufacturer=?,"
            "extracted_category=?,extracted_package=? WHERE task_id=?",
            (model, manufacturer_name, category["name"], package, task_id),
        )
        if task["component_id"] is not None:
            existing = db.execute(
                "SELECT * FROM component WHERE manufacturer_id=? AND model=? AND component_id<>?",
                (manufacturer["manufacturer_id"], model, task["component_id"]),
            ).fetchone()
            if existing:
                raise APIError("Another component already uses this manufacturer/model", 409)
            db.execute(
                "UPDATE component SET model=?,category_id=?,manufacturer_id=?,package=? WHERE component_id=?",
                (model, category["category_id"], manufacturer["manufacturer_id"], package, task["component_id"]),
            )
        log(db, g.user["user_id"], "edit_identity", "task", task_id, {"model": model})
    return ok(serialize_task(task_access(task_id), True))


def _apply_mapping(db, parameter, data):
    """Update a pending extraction_param before the audit_log row is inserted."""
    fields = {"parameter_id": parameter["parameter_id"]}
    definition = None
    if "parameter_id" in data:
        parameter_id = data.get("parameter_id")
        if parameter_id is not None:
            parameter_id = integer(parameter_id, "parameter_id")
            definition = _mapped_definition(db, parameter_id)
        fields["parameter_id"] = parameter_id

    raw_name = data.get("raw_name", parameter["raw_name"])
    raw_name = text(raw_name, "raw_name", 250)
    raw_value = data.get("raw_value", parameter["raw_value"])
    raw_value = text(raw_value, "raw_value", 4000)

    if "parameter_id" in data and definition is None and data.get("parameter_id") is not None:
        raise APIError("parameter_id does not exist")

    if definition is None and fields["parameter_id"] is not None:
        definition = _mapped_definition(db, fields["parameter_id"])

    custom_name = data.get("parameter_name")
    custom_created = False
    if custom_name is not None:
        custom_name = text(custom_name, "parameter_name", 150, required=False)
        if custom_name:
            custom_name = custom_name.strip()
            existing = load_catalog(db).parameter(custom_name)
            if existing is not None:
                fields["parameter_id"] = existing["parameter_id"]
            else:
                unit_hint = data.get("unit", parameter["unit"])
                if unit_hint is not None and not isinstance(unit_hint, str):
                    unit_hint = None
                parameter_id = db.execute(
                    "INSERT INTO parameter_def"
                    "(canonical_name,display_name,unit,data_type,description) "
                    "VALUES(?,?,?,?,?)",
                    (
                        custom_name,
                        custom_name,
                        (unit_hint or "").strip() or None,
                        "text",
                        "Created during parameter review",
                    ),
                ).lastrowid
                log(
                    db,
                    g.user["user_id"],
                    "create_parameter_definition",
                    "parameter",
                    parameter_id,
                    {"canonical_name": custom_name},
                )
                fields["parameter_id"] = parameter_id
                custom_created = True
            definition = _mapped_definition(db, fields["parameter_id"])

    value_num = data.get("value_num", None if 'raw_value' in data or 'parameter_id' in data else parameter["value_num"])
    unit = data.get("unit", parameter["unit"])
    if value_num is not None:
        if isinstance(value_num, bool) or not isinstance(value_num, (int, float)) or not math.isfinite(value_num):
            raise APIError("value_num must be a finite number or null")
        value_num = float(value_num)
    if unit is not None and not isinstance(unit, str):
        raise APIError("unit must be a string or null")
    if unit:
        unit = unit.strip() or None

    if definition is not None and definition["data_type"] == "numeric":
        if value_num is None:
            value_num, parsed_unit = numeric(
                raw_value, unit, definition["unit"], definition["canonical_name"], True
            )
            unit = parsed_unit
        elif definition["unit"]:
            if unit:
                value_num, unit = numeric(
                    value_num, unit, definition["unit"], definition["canonical_name"], True
                )
            else:
                unit = definition["unit"]
    elif definition is not None:
        value_num = None
        if custom_created:
            unit = unit or definition["unit"]
        else:
            # Text/range parameters still follow the dictionary's canonical unit.
            unit = definition["unit"]

    fields.update(
        raw_name=raw_name,
        raw_value=raw_value,
        value_num=value_num,
        unit=unit,
    )
    clash = db.execute(
        "SELECT 1 FROM extraction_param WHERE task_id=? AND raw_name=? AND extraction_param_id<>?",
        (parameter["task_id"], raw_name, parameter["extraction_param_id"]),
    ).fetchone()
    if clash:
        raise APIError("raw_name already exists in this task", 409)
    db.execute(
        "UPDATE extraction_param SET parameter_id=?,raw_name=?,raw_value=?,value_num=?,unit=? "
        "WHERE extraction_param_id=? AND review_status='pending'",
        (
            fields["parameter_id"],
            fields["raw_name"],
            fields["raw_value"],
            fields["value_num"],
            fields["unit"],
            parameter["extraction_param_id"],
        ),
    )
    return definition


@bp.post("/params/<int:extraction_param_id>")
@login_required("auditor")
def review_param(extraction_param_id):
    data = body()
    action = data.get("action")
    if action not in ("approve", "reject"):
        raise APIError("action must be approve or reject")
    comment = text(data.get("comment", ""), "comment", 2000, required=False)
    if action == "reject" and not comment:
        raise APIError("Rejection requires a comment")

    db = get_db()
    with db:
        db.execute("BEGIN IMMEDIATE")
        parameter = _param_access(extraction_param_id)
        if parameter["task_status"] != "success":
            raise APIError("Only parameters of successful tasks can be reviewed", 409)
        if parameter["review_status"] != "pending":
            raise APIError("This parameter has already been reviewed", 409)

        before = {
            key: parameter[key]
            for key in ("parameter_id", "raw_name", "raw_value", "value_num", "unit", "review_status")
        }
        definition = _apply_mapping(db, parameter, data) if action == "approve" else None
        parameter = db.execute(
            "SELECT * FROM extraction_param WHERE extraction_param_id=?", (extraction_param_id,)
        ).fetchone()

        if action == "approve":
            if parameter["parameter_id"] is None:
                raise APIError("Map this parameter to parameter_def before approving")
            task = db.execute(
                "SELECT * FROM extraction_task WHERE task_id=?", (parameter["task_id"],)
            ).fetchone()
            # The canonical trigger requires component_id on approval.
            ensure_component(db, task)
            if parameter["value_num"] is None:
                check = db.execute(
                    "SELECT data_type FROM parameter_def WHERE parameter_id=?", (parameter["parameter_id"],)
                ).fetchone()
                if check and check["data_type"] == "numeric":
                    raise APIError("Numeric parameters need value_num before approval")

        after = {
            key: parameter[key]
            for key in ("parameter_id", "raw_name", "raw_value", "value_num", "unit")
        }
        detail = {"before": before, "after": after, "submitted": data}
        db.execute(
            "INSERT INTO audit_log(extraction_param_id,auditor_id,action,comment,detail_json) "
            "VALUES(?,?,?,?,?)",
            (extraction_param_id, g.user["user_id"], action, comment, dump(detail)),
        )
        log(
            db,
            g.user["user_id"],
            "audit_" + action,
            "parameter",
            extraction_param_id,
            {"task_id": parameter["task_id"], "comment": comment},
        )
    updated = db.execute(
        "SELECT ep.*, pd.canonical_name, pd.display_name "
        "FROM extraction_param ep LEFT JOIN parameter_def pd ON pd.parameter_id=ep.parameter_id "
        "WHERE ep.extraction_param_id=?",
        (extraction_param_id,),
    ).fetchone()
    task = db.execute("SELECT component_id FROM extraction_task WHERE task_id=?", (updated["task_id"],)).fetchone()
    return ok(
        {
            "extraction_param_id": extraction_param_id,
            "review_status": updated["review_status"],
            "parameter_id": updated["parameter_id"],
            "canonical_name": updated["canonical_name"],
            "raw_name": updated["raw_name"],
            "value_num": updated["value_num"],
            "unit": updated["unit"],
            "task_id": updated["task_id"],
            "component_id": task["component_id"] if task else None,
        }
    )


@bp.put('/params/<int:extraction_param_id>')
@login_required('auditor')
def save_param(extraction_param_id):
    data = body()
    db = get_db()
    with db:
        db.execute('BEGIN IMMEDIATE')
        row = _param_access(extraction_param_id)
        if row['task_status'] != 'success' or row['review_status'] != 'pending':
            raise APIError('Only pending parameters of successful tasks can be saved', 409)
        before = dict(row)
        _apply_mapping(db, row, data)
        if 'comment' in data:
            comment = text(data['comment'], 'comment', 2000, required=False)
            db.execute('UPDATE extraction_param SET review_comment=? WHERE extraction_param_id=?', (comment,extraction_param_id))
        after = dict(db.execute('SELECT * FROM extraction_param WHERE extraction_param_id=?', (extraction_param_id,)).fetchone())
        log(db, g.user['user_id'], 'save_parameter_draft', 'parameter', extraction_param_id,
            {'task_id': row['task_id'], 'before': before, 'after': after})
    return ok(after)


@bp.get("/logs")
@login_required("admin", "auditor")
def logs():
    page, size = pagination()
    db = get_db()
    args = []
    where = "1=1"
    if request.args.get("task_id"):
        where = "ep.task_id=?"
        args = [integer(request.args["task_id"], "task_id")]
    total = db.execute(
        "SELECT COUNT(*) FROM audit_log a JOIN extraction_param ep "
        "ON ep.extraction_param_id=a.extraction_param_id WHERE " + where,
        args,
    ).fetchone()[0]
    rows = db.execute(
        "SELECT a.audit_log_id,a.extraction_param_id,ep.task_id,ep.raw_name,"
        "a.auditor_id,u.username AS auditor,a.action,a.comment,a.detail_json,a.audit_time,"
        "t.component_id,t.source_type,t.source_location,t.extracted_model,"
        "t.extracted_manufacturer "
        "FROM audit_log a JOIN extraction_param ep ON ep.extraction_param_id=a.extraction_param_id "
        "JOIN users u ON u.user_id=a.auditor_id "
        "LEFT JOIN extraction_task t ON t.task_id=ep.task_id "
        "WHERE " + where + " "
        "ORDER BY a.audit_log_id DESC LIMIT ? OFFSET ?",
        args + [size, (page - 1) * size],
    ).fetchall()
    items = []
    for row in rows:
        item = dict(row)
        try:
            item["detail"] = json.loads(item.pop("detail_json") or "{}")
        except (TypeError, ValueError):
            item["detail"] = {}
        item["filename"] = Path(item.pop("source_location") or "").name or "Manual entry"
        if not item.get("component_id") and item.get("extracted_model") and item.get("extracted_manufacturer"):
            matched = db.execute(
                "SELECT c.component_id FROM component c "
                "JOIN manufacturer m ON m.manufacturer_id=c.manufacturer_id "
                "WHERE c.model=? COLLATE NOCASE AND m.name=? COLLATE NOCASE LIMIT 1",
                (item["extracted_model"], item["extracted_manufacturer"]),
            ).fetchone()
            if matched:
                item["component_id"] = matched["component_id"]
        items.append(item)
    return ok({"items": items, "total": total, "page": page, "page_size": size})


@bp.get('/activity')
@login_required('admin', 'auditor')
def activity():
    page, size = pagination()
    db = get_db()
    clause = "l.action IN ('save_parameter_draft','edit_identity','publish_reviewed_task','create_parameter_definition','approve_file','reject_file')"
    args = []
    if request.args.get('task_id'):
        clause += " AND (CASE WHEN l.target_type='task' THEN l.target_id ELSE json_extract(l.detail,'$.task_id') END)=?"
        args.append(integer(request.args['task_id'], 'task_id'))
    total = db.execute('SELECT COUNT(*) FROM operation_log l WHERE '+clause,args).fetchone()[0]
    rows = db.execute('SELECT l.*,u.username FROM operation_log l LEFT JOIN users u ON u.user_id=l.user_id WHERE '+clause+' ORDER BY l.log_id DESC LIMIT ? OFFSET ?',args+[size,(page-1)*size])
    items = []
    for row in rows:
        item = dict(row)
        item['detail'] = json.loads(item['detail'] or '{}')
        items.append(item)
    return ok({'items':items,'total':total,'page':page,'page_size':size})


@bp.post('/tasks/<int:task_id>/review')
@login_required('auditor')
def review_file(task_id):
    """One document decision, edits and publication in a single transaction."""
    import hashlib
    data = body()
    action = data.get('action')
    if action not in ('approve', 'reject'):
        raise APIError('action must be approve or reject')
    comment = text(data.get('comment', ''), 'comment', 2000, required=False)
    if action == 'reject' and not comment:
        raise APIError('Please give a reason for rejecting this file')
    edits = data.get('edits', [])
    excluded = data.get('exclude_ids', [])
    if not isinstance(edits, list) or not isinstance(excluded, list):
        raise APIError('edits and exclude_ids must be lists')
    excluded = {integer(i, 'exclude_ids') for i in excluded}
    db = get_db()
    with db:
        db.execute('BEGIN IMMEDIATE')
        task = task_access(task_id)
        if task['status'] != 'success':
            raise APIError('Only completed files can be reviewed', 409)
        if db.execute("SELECT 1 FROM operation_log WHERE target_type='task' AND target_id=? AND action IN ('approve_file','reject_file')", (task_id,)).fetchone():
            raise APIError('This file has already been reviewed', 409)
        if data.get('expected_revision') != review_revision(db, task):
            raise APIError('This file has changed. Reopen it before deciding.', 409)
        records = db.execute('SELECT * FROM extraction_param WHERE task_id=? ORDER BY extraction_param_id', (task_id,)).fetchall()
        pending = {r['extraction_param_id']:r for r in records if r['review_status']=='pending'}
        if not pending:
            raise APIError('This file has no pending review', 409)
        if not excluded.issubset(pending):
            raise APIError('Excluded records must be pending records of this file')
        if action == 'approve':
            identity_data = data.get('identity')
            if identity_data is not None:
                if not isinstance(identity_data, dict):raise APIError('identity must be an object')
                model = text(identity_data.get('model'), 'model', 100)
                manufacturer = text(identity_data.get('manufacturer'), 'manufacturer', 100)
                manufacturer = _manufacturer(db, manufacturer)['name']
                category = _category(db, text(identity_data.get('category'), 'category', 100), create=True)
                package = text(identity_data.get('package', task['extracted_package']), 'package', 100, required=False)
                db.execute('UPDATE extraction_task SET extracted_model=?,extracted_manufacturer=?,extracted_category=?,extracted_package=? WHERE task_id=?',
                           (model,manufacturer,category['name'],package,task_id))
            seen = set()
            for edit in edits:
                if not isinstance(edit, dict):raise APIError('Each edit must be an object')
                eid=integer(edit.get('extraction_param_id'), 'extraction_param_id')
                if eid not in pending or eid in seen:raise APIError('Edits must identify unique pending records of this file')
                seen.add(eid)
                _apply_mapping(db, pending[eid], edit)
            task = task_access(task_id)
            ensure_component(db, task)
            task = task_access(task_id)
            records = db.execute('SELECT * FROM extraction_param WHERE task_id=? ORDER BY extraction_param_id', (task_id,)).fetchall()
            if not any(r['review_status']=='approved' or (r['review_status']=='pending' and r['extraction_param_id'] not in excluded) for r in records):
                raise APIError('No included specifications remain; reject the file instead')
        included_count=0; excluded_count=0
        for r in records:
            if r['review_status']=='rejected':continue
            if action=='approve' and r['review_status']=='approved':continue
            decision='reject' if action=='reject' or r['extraction_param_id'] in excluded else 'approve'
            if decision=='approve':
                if r['parameter_id'] is None:
                    # Keep unclassified original text separately from standardized semantics.
                    # Scope to the document family (model/category/unit); no false cross-model alignment.
                    identity_key='|'.join([task['extracted_manufacturer'] or '',task['extracted_model'] or '',task['extracted_category'] or '',r['raw_name'],r['unit'] or ''])
                    key='source_'+hashlib.sha256(identity_key.encode('utf-8')).hexdigest()
                    label=r['raw_name'].removeprefix('[Source] ').removeprefix('[原文] ')
                    db.execute('INSERT OR IGNORE INTO parameter_def(canonical_name,display_name,unit,data_type,description) VALUES(?,?,?,?,?)',
                               (key,'Original: '+label,r['unit'],'text','Original source specification; not a standardized comparison field.'))
                    pid=db.execute('SELECT parameter_id FROM parameter_def WHERE canonical_name=?',(key,)).fetchone()[0]
                    db.execute('UPDATE extraction_param SET parameter_id=?,value_num=NULL WHERE extraction_param_id=?',(pid,r['extraction_param_id']))
                included_count+=1
            else:excluded_count+=1
            note=comment or ('Excluded from approved file' if decision=='reject' else 'File approved')
            db.execute('INSERT INTO audit_log(extraction_param_id,auditor_id,action,comment,detail_json) VALUES(?,?,?,?,?)',
                       (r['extraction_param_id'],g.user['user_id'],decision,note,dump({'scope':'file','task_id':task_id,'before':dict(r)})))
        log(db,g.user['user_id'],action+'_file','task',task_id,{'comment':comment,'included_count':included_count,'excluded_count':excluded_count,'source':task['source_location']})
    # The decision is already committed. Return a small payload instead of
    # serializing the whole task, so a post-commit serialization problem can
    # never make a successful approval look like a failed request.
    task = task_access(task_id)
    return ok({'task_id': task_id, 'component_id': task['component_id'], 'status': task['status']})


@bp.put('/components/<int:component_id>/parameters')
@login_required('auditor')
def edit_published_parameters(component_id):
    """Auditors may correct published parameter values repeatedly.

    The original extraction rows and audit history stay immutable; every
    correction is appended to operation_log.
    """
    from .components import (
        component_access,
        save_published_parameters,
        serialize_component,
    )

    data = body()
    parameters = data.get('parameters')
    if not isinstance(parameters, list):
        raise APIError('parameters must be a list')
    db = get_db()
    row = component_access(component_id)
    with db:
        save_published_parameters(db, component_id, parameters)
        log(
            db,
            g.user['user_id'],
            'adjust_parameters',
            'component',
            component_id,
            {'count': len(parameters), 'model': row['model']},
        )
    return ok(serialize_component(component_access(component_id)))


@bp.get('/files/history')
@login_required('admin','auditor')
def file_history():
    page,size=pagination();db=get_db()
    clause="l.target_type='task' AND l.action IN ('approve_file','reject_file')"
    total=db.execute('SELECT COUNT(*) FROM operation_log l WHERE '+clause).fetchone()[0]
    rows=db.execute('SELECT l.*,u.username,t.source_type,t.source_location,t.component_id,t.extracted_model,t.extracted_manufacturer FROM operation_log l LEFT JOIN users u ON u.user_id=l.user_id LEFT JOIN extraction_task t ON t.task_id=l.target_id WHERE '+clause+' ORDER BY l.log_id DESC LIMIT ? OFFSET ?', (size,(page-1)*size)).fetchall()
    items=[]
    for r in rows:
        item=dict(r);item['detail']=json.loads(item['detail'] or '{}')
        item['filename']=Path(item.pop('source_location') or '').name or 'Manual entry'
        item['detail'].pop('source',None)
        if not item.get('component_id') and item.get('extracted_model') and item.get('extracted_manufacturer'):
            matched = db.execute(
                "SELECT c.component_id FROM component c "
                "JOIN manufacturer m ON m.manufacturer_id=c.manufacturer_id "
                "WHERE c.model=? COLLATE NOCASE AND m.name=? COLLATE NOCASE LIMIT 1",
                (item['extracted_model'], item['extracted_manufacturer']),
            ).fetchone()
            if matched:
                item['component_id'] = matched['component_id']
        items.append(item)
    return ok({'items':items,'total':total,'page':page,'page_size':size})
