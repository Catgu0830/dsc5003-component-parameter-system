"""SQLite helpers for the 13-table schema."""
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from flask import current_app, g

SCHEMA_FILE = Path(__file__).resolve().parent.parent / "database" / "db" / "01_schema.sql"
CATALOG_FILE = Path(__file__).with_name("seed_catalog.sql")


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def connect(path):
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA busy_timeout=15000")
    return db


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def _tables(db):
    return {
        row[0]
        for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }


def _normalize_sql(sql):
    return re.sub(r"\s+", " ", (sql or "").strip().rstrip(";")).casefold()


def _canonical_triggers():
    """Read canonical trigger definitions from schema.sql."""
    source = SCHEMA_FILE.read_text(encoding="utf-8")
    definitions = {}
    pattern = re.compile(
        r"CREATE\s+TRIGGER\s+(?:IF\s+NOT\s+EXISTS\s+)?([A-Za-z_][A-Za-z0-9_]*)"
        r".*?\bEND\s*;",
        re.IGNORECASE | re.DOTALL,
    )
    for match in pattern.finditer(source):
        definitions[match.group(1)] = match.group(0)
    return definitions


def _ensure_schema_triggers(db):
    """Repair legacy databases that were started by an older, non-schema release."""
    for name, definition in _canonical_triggers().items():
        row = db.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?", (name,)
        ).fetchone()
        if row is not None and _normalize_sql(row[0]) == _normalize_sql(definition):
            continue
        db.execute(f'DROP TRIGGER IF EXISTS "{name}"')
        db.execute(definition)


def _ensure_schema_columns(db):
    """Additive migrations for columns introduced after the initial schema."""
    if "extraction_task" not in _tables(db):
        return
    columns = {
        row[1]
        for row in db.execute("PRAGMA table_info(extraction_task)").fetchall()
    }
    if "requested_parameter_ids" not in columns:
        db.execute(
            "ALTER TABLE extraction_task ADD COLUMN requested_parameter_ids TEXT"
        )
    for name, ddl in (
        ("progress_stage", "TEXT"),
        ("progress_current", "INTEGER NOT NULL DEFAULT 0"),
        ("progress_total", "INTEGER NOT NULL DEFAULT 0"),
        ("progress_message", "TEXT"),
    ):
        if name not in columns:
            db.execute(f"ALTER TABLE extraction_task ADD COLUMN {name} {ddl}")


def _ensure_known_parameter_types(db):
    """Upgrade dictionary entries whose storage type was too narrow."""
    db.execute(
        "UPDATE parameter_def SET data_type='numeric' "
        "WHERE canonical_name='Maximum CPU Frequency' AND data_type='text'"
    )


def ensure_datasheet(db, digest, file_name=None):
    """Return the datasheet id for a content hash, inserting it when new."""
    row = db.execute(
        "SELECT datasheet_id FROM datasheet WHERE source_hash=?", (digest,)
    ).fetchone()
    if row is not None:
        if file_name:
            db.execute(
                "UPDATE datasheet SET file_name=COALESCE(file_name, ?), updated_time=? "
                "WHERE datasheet_id=?",
                (file_name, utc_now(), row[0]),
            )
        return row[0]
    stamp = utc_now()
    cursor = db.execute(
        "INSERT INTO datasheet(source_hash, file_name, created_time, updated_time) "
        "VALUES(?,?,?,?)",
        (digest, file_name, stamp, stamp),
    )
    return cursor.lastrowid


def datasheet_for_file(db, path, file_name=None):
    """Register an uploaded file as a datasheet row and return its id."""
    digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    return ensure_datasheet(db, digest, file_name or Path(path).name)


def _ensure_datasheet_schema(db):
    """13-table migrations: datasheet entity, component ownership, rag cache.

    Target shape:
      datasheet(datasheet_id, source_hash[U], ...)
      component.datasheet_id   -> datasheet  (N components share 1 datasheet)
      rag_index.datasheet_id   -> datasheet  (index builds per document)
    The component is created right after parsing, so extraction_task only points
    at component_id; old databases still carry extraction_task.datasheet_id.
    """
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS datasheet (
            datasheet_id   INTEGER PRIMARY KEY,
            source_hash    TEXT NOT NULL UNIQUE,
            file_name      TEXT,
            page_count     INTEGER,
            created_time   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f', 'now')),
            updated_time   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f', 'now')),
            CONSTRAINT ck_datasheet_hash CHECK (length(source_hash) = 64),
            CONSTRAINT ck_datasheet_pages CHECK (page_count IS NULL OR page_count > 0),
            CONSTRAINT ck_datasheet_name CHECK (file_name IS NULL OR length(trim(file_name)) > 0)
        );
        """
    )
    tables = _tables(db)
    if "extraction_task" not in tables:
        return

    def cols(table):
        return {row[1] for row in db.execute("PRAGMA table_info(%s)" % table)}

    task_cols = cols("extraction_task")
    rag_cols = cols("rag_index") if "rag_index" in tables else set()
    comp_cols = cols("component") if "component" in tables else set()
    ds_cols = cols("datasheet")
    legacy_task = "source_hash" in task_cols
    legacy_rag = "source_hash" in rag_cols
    legacy_owner = "component_id" in ds_cols
    legacy_task_ds = "datasheet_id" in task_cols

    # 文件名回填（仅在旧列还存在时可用）
    if legacy_task_ds:
        for row in db.execute(
            "SELECT d.datasheet_id, ("
            "  SELECT t.source_location FROM extraction_task t"
            "  WHERE t.datasheet_id=d.datasheet_id AND t.source_location IS NOT NULL"
            "  ORDER BY t.task_id LIMIT 1) AS loc "
            "FROM datasheet d WHERE d.file_name IS NULL"
        ).fetchall():
            if row["loc"]:
                db.execute(
                    "UPDATE datasheet SET file_name=? WHERE datasheet_id=?",
                    (Path(row["loc"]).name, row["datasheet_id"]),
                )

    if (not legacy_task and not legacy_rag and not legacy_owner
            and not legacy_task_ds and "datasheet_id" in comp_cols):
        return

    db.execute("PRAGMA foreign_keys=OFF")
    try:
        def _digest(raw):
            """Normalise a stored hash; legacy demo rows may be shorter than 64."""
            value = (raw or "").strip().lower()
            return value.ljust(64, "0")[:64] if value else None

        # 1) rag_index 重建：去 source_hash/source_location，改成 datasheet_id
        if legacy_rag or "datasheet_id" not in rag_cols:
            rag_rows = (
                [dict(row) for row in db.execute("SELECT * FROM rag_index").fetchall()]
                if legacy_rag else []
            )
            db.executescript(
                """
                DROP TABLE IF EXISTS rag_index_v13;
                CREATE TABLE rag_index_v13 (
                    rag_index_id   INTEGER PRIMARY KEY,
                    datasheet_id   INTEGER NOT NULL REFERENCES datasheet(datasheet_id)
                                   ON UPDATE CASCADE ON DELETE CASCADE,
                    index_key      TEXT NOT NULL UNIQUE,
                    index_path     TEXT NOT NULL,
                    embedding_model TEXT NOT NULL,
                    max_pages      INTEGER NOT NULL,
                    parent_count   INTEGER NOT NULL DEFAULT 0,
                    status         TEXT NOT NULL DEFAULT 'ready'
                                   CHECK (status IN ('ready', 'failed')),
                    error_msg      TEXT,
                    created_time   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f', 'now')),
                    updated_time   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f', 'now')),
                    last_used_time TEXT
                );
                """
            )
            for row in rag_rows:
                digest = _digest(row["source_hash"])
                if not digest:
                    continue
                db.execute(
                    "INSERT INTO rag_index_v13(rag_index_id,datasheet_id,index_key,index_path,"
                    "embedding_model,max_pages,parent_count,status,error_msg,"
                    "created_time,updated_time,last_used_time) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        row["rag_index_id"], ensure_datasheet(db, digest), row["index_key"],
                        row["index_path"], row["embedding_model"], row["max_pages"],
                        row["parent_count"], row["status"], row["error_msg"],
                        row["created_time"], row["updated_time"], row["last_used_time"],
                    ),
                )
            db.executescript(
                "DROP TABLE IF EXISTS rag_index; "
                "ALTER TABLE rag_index_v13 RENAME TO rag_index;"
            )

        # 2) 归属：datasheet.component_id -> component.datasheet_id
        if "datasheet_id" not in comp_cols:
            db.execute(
                "ALTER TABLE component ADD COLUMN datasheet_id INTEGER "
                "REFERENCES datasheet(datasheet_id) ON UPDATE CASCADE ON DELETE SET NULL"
            )
        if legacy_owner:
            db.execute(
                "UPDATE component SET datasheet_id=("
                "SELECT d.datasheet_id FROM datasheet d "
                "WHERE d.component_id=component.component_id "
                "ORDER BY d.datasheet_id LIMIT 1) "
                "WHERE datasheet_id IS NULL"
            )
            db.execute("DROP INDEX IF EXISTS idx_datasheet_component")
            db.execute("ALTER TABLE datasheet DROP COLUMN component_id")

        # 3) 任务只挂器件：删掉 datasheet_id / source_hash
        db.execute("DROP INDEX IF EXISTS idx_task_datasheet")
        if legacy_task_ds:
            db.execute("ALTER TABLE extraction_task DROP COLUMN datasheet_id")
        if legacy_task:
            db.execute("ALTER TABLE extraction_task DROP COLUMN source_hash")

        db.executescript(
            """
            DROP INDEX IF EXISTS idx_rag_index_hash;
            DROP INDEX IF EXISTS idx_datasheet_component;
            DROP INDEX IF EXISTS idx_task_datasheet;
            CREATE INDEX IF NOT EXISTS idx_rag_index_status ON rag_index (status);
            CREATE INDEX IF NOT EXISTS idx_rag_datasheet ON rag_index (datasheet_id);
            CREATE INDEX IF NOT EXISTS idx_component_datasheet ON component (datasheet_id);
            """
        )
    finally:
        db.execute("PRAGMA foreign_keys=ON")


def init_db(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(path)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        tables = _tables(db)
        if "extraction_param" not in tables and "tasks" in tables:
            raise RuntimeError(
                "Existing database uses the old 10-table schema. "
                "Back it up and remove it before starting the 12-table backend."
            )
        if "category" not in tables:
            db.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))
        # INSERT OR IGNORE keeps existing rows and adds dictionary entries that
        # newer releases introduced (manufacturers, feature parameters, aliases).
        db.executescript(CATALOG_FILE.read_text(encoding="utf-8"))
        _ensure_schema_columns(db)
        _ensure_known_parameter_types(db)
        _ensure_datasheet_schema(db)
        _ensure_schema_triggers(db)
        # Keep the connection's WAL setting and make sure pending writes are visible.
        db.commit()


def dump(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def log(db, user_id, action, target_type=None, target_id=None, detail=None, ip=None):
    """Write to operation_log; target_type must match the schema CHECK list."""
    allowed = {None, "auth", "user", "component", "parameter", "task", "export"}
    if target_type not in allowed:
        raise ValueError(f"Invalid operation_log target_type: {target_type}")
    db.execute(
        "INSERT INTO operation_log(user_id,action,target_type,target_id,detail,ip_address) "
        "VALUES(?,?,?,?,?,?)",
        (
            user_id,
            action,
            target_type,
            target_id,
            dump(detail or {}),
            ip,
        ),
    )
