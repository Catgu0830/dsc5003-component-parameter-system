"""Persistent RAG parent/embedding index cache.

SQLite stores only metadata and a relative index address. The actual parent
blocks and embedding vectors live in an .npz file under RAG_INDEX_DIR, so a
second extraction from the same datasheet does not re-parse or re-embed it.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np

from .db import connect, ensure_datasheet, utc_now

INDEX_VERSION = "1"


def _value(task: Any, key: str, default=None):
    if hasattr(task, "keys") and key in task.keys():
        return task[key]
    if isinstance(task, dict):
        return task.get(key, default)
    return getattr(task, key, default)


def datasheet_digest(task: Any, config: Any) -> str:
    """SHA-256 of the datasheet the task was uploaded from.

    The hash lives on `datasheet`; a task only carries `datasheet_id`. The
    file-hashing branch is a fallback for tasks created before the datasheet
    entity existed.
    """
    ds_id = _value(task, "datasheet_id")
    path = _value(task, "source_location")
    conn = connect(config["DATABASE"])
    try:
        if ds_id:
            row = conn.execute(
                "SELECT source_hash FROM datasheet WHERE datasheet_id=?", (ds_id,)
            ).fetchone()
            if row is not None:
                return row["source_hash"]
        if not path or not Path(path).exists():
            raise RuntimeError("datasheet file is missing")
        digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        with conn:
            ensure_datasheet(conn, digest, Path(path).name)
        return digest
    finally:
        conn.close()


def index_key(source_digest: str, config: Any) -> str:
    payload = "|".join(
        [
            INDEX_VERSION,
            source_digest,
            str(config.get("RAG_EMBED_MODEL") or ""),
            str(int(config.get("RAG_MAX_PAGES") or 0)),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def index_dir(config: Any) -> Path:
    raw = config.get("RAG_INDEX_DIR")
    if raw:
        return Path(raw)
    return Path(config["DATABASE"]).resolve().parent / "rag_index"


def _meta_bytes(parents: list[dict], identity: dict) -> np.ndarray:
    payload = json.dumps(
        {"parents": parents, "identity": identity, "version": INDEX_VERSION},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return np.frombuffer(payload, dtype=np.uint8)


def _read_meta(raw: np.ndarray) -> dict:
    return json.loads(raw.tobytes().decode("utf-8"))


def load(task: Any, config: Any, digest: str) -> dict[str, Any] | None:
    """Return a cached parent/vector index, or None if it must be rebuilt."""
    key = index_key(digest, config)
    conn = connect(config["DATABASE"])
    try:
        row = conn.execute(
            "SELECT * FROM rag_index WHERE index_key=? AND status='ready'",
            (key,),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None

    file_path = index_dir(config) / row["index_path"]
    if not file_path.exists():
        return None
    try:
        with np.load(file_path, allow_pickle=False) as data:
            vectors = data["vectors"]
            meta = _read_meta(data["meta"])
    except Exception:
        return None

    parents = meta.get("parents")
    identity = meta.get("identity")
    if not isinstance(parents, list) or not isinstance(identity, dict):
        return None
    if not isinstance(vectors, np.ndarray) or vectors.ndim != 2:
        return None
    if len(parents) == 0 or vectors.shape[0] != len(parents):
        return None

    conn = connect(config["DATABASE"])
    try:
        with conn:
            conn.execute(
                "UPDATE rag_index SET last_used_time=?, updated_time=? WHERE rag_index_id=?",
                (utc_now(), utc_now(), row["rag_index_id"]),
            )
    finally:
        conn.close()
    return {
        "source_hash": digest,
        "index_key": key,
        "parents": parents,
        "vectors": vectors.astype(np.float32, copy=False),
        "identity": identity,
        "cached": True,
    }


def save(
    task: Any,
    config: Any,
    digest: str,
    parents: list[dict],
    vectors: np.ndarray,
    identity: dict,
) -> dict[str, Any]:
    """Write the .npz index and upsert its address/metadata into SQLite."""
    key = index_key(digest, config)
    directory = index_dir(config)
    directory.mkdir(parents=True, exist_ok=True)
    filename = f"{key}.npz"
    target = directory / filename
    temporary = directory / f".{key}.tmp.npz"
    np.savez_compressed(
        temporary,
        vectors=vectors.astype(np.float32, copy=False),
        meta=_meta_bytes(parents, identity),
    )
    temporary.replace(target)

    now = utc_now()
    conn = connect(config["DATABASE"])
    try:
        with conn:
            ds_id = _value(task, "datasheet_id")
            if not ds_id:
                name = Path(_value(task, "source_location") or "").name or None
                ds_id = ensure_datasheet(conn, digest, name)
            conn.execute(
                "INSERT INTO rag_index"
                "(datasheet_id,index_key,index_path,embedding_model,"
                "max_pages,parent_count,status,error_msg,created_time,updated_time,last_used_time) "
                "VALUES(?,?,?,?,?,?, 'ready', NULL,?,?,?) "
                "ON CONFLICT(index_key) DO UPDATE SET "
                "datasheet_id=excluded.datasheet_id,index_path=excluded.index_path,"
                "embedding_model=excluded.embedding_model,max_pages=excluded.max_pages,"
                "parent_count=excluded.parent_count,status='ready',error_msg=NULL,"
                "updated_time=excluded.updated_time,last_used_time=excluded.last_used_time",
                (
                    ds_id,
                    key,
                    filename,
                    str(config.get("RAG_EMBED_MODEL") or ""),
                    int(config.get("RAG_MAX_PAGES") or 0),
                    len(parents),
                    now,
                    now,
                    now,
                ),
            )
            pages = (identity or {}).get("coverage", {}).get("total_pages")
            if pages:
                conn.execute(
                    "UPDATE datasheet SET page_count=?, updated_time=? "
                    "WHERE datasheet_id=? AND page_count IS NULL",
                    (int(pages), now, ds_id),
                )
    finally:
        conn.close()
    return {
        "datasheet_id": ds_id,
        "source_hash": digest,
        "index_key": key,
        "index_path": filename,
        "parents": parents,
        "vectors": vectors,
        "identity": identity,
        "cached": False,
    }
