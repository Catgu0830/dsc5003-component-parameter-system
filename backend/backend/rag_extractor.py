"""RAG extraction adapter for the five-step method in 核心方法/strong_rag.py.

The method is unchanged: paragraph + whole-table parents, embedding + BM25,
LLM query expansion, RRF fusion, LLM rerank, then Prompt v7 generation.
The adapter only converts a PDF into the parent units the method needs and
converts its JSON answer back into extraction_param-shaped parameters.
"""
from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path
from typing import Any

import numpy as np

from .common import APIError
from .normalization import numeric
from .pdf_specs import extract_pdf
from .progress import report as report_progress
from .rag_index import load as load_index, save as save_index, datasheet_digest
from .rag_method import (
    BM25,
    LLM,
    ModelAuthError,
    build_context,
    parse_json,
    retrieve,
)
from .rag_prompts import V7_SYSTEM, render_user_prompt
from .rag_method import EMB_CHARS


class RAGUnavailable(Exception):
    """The RAG path cannot run; caller may fall back to the evidence parser."""


def _title(text: str, fallback: str) -> str:
    for line in (text or "").splitlines():
        line = line.strip()
        if line:
            return line[:160]
    return fallback


def build_pdf_parents(path: str, max_pages: int = 100) -> list[dict[str, Any]]:
    """Convert PDF pages into paragraph parents and whole-table parents."""
    import pymupdf

    parents: list[dict[str, Any]] = []
    with pymupdf.open(path) as doc:
        if doc.needs_pass:
            raise RAGUnavailable("password-protected PDF")
        limit = min(len(doc), max_pages) if max_pages > 0 else len(doc)
        for page_no in range(1, limit + 1):
            page = doc[page_no - 1]
            for block_no, block in enumerate(page.get_text("blocks") or []):
                text = (block[4] or "").strip()
                if len(text) < 30:
                    continue
                parents.append({
                    "type": "text",
                    "text": text,
                    "title": _title(text, f"Page {page_no}"),
                    "caption": "",
                    "node_id": f"p{page_no}-b{block_no}",
                    "page": (page_no, page_no),
                })

            try:
                finder = page.find_tables()
                tables = list(getattr(finder, "tables", []) or [])
            except Exception:
                tables = []
            for table_no, table in enumerate(tables, 1):
                try:
                    rows = table.extract() or []
                except Exception:
                    rows = []
                lines = []
                for row in rows:
                    cells = []
                    for cell in row:
                        value = "" if cell is None else str(cell).replace("\n", " ").strip()
                        cells.append(value)
                    line = " | ".join(cells).strip()
                    if line:
                        lines.append(line)
                text = "\n".join(lines).strip()
                if len(text) < 10:
                    continue
                parents.append({
                    "type": "table",
                    "text": text,
                    "title": f"Table {page_no}-{table_no}",
                    "caption": f"Table {page_no}-{table_no}",
                    "node_id": f"p{page_no}-t{table_no}",
                    "page": (page_no, page_no),
                })
    if not parents:
        raise RAGUnavailable("PDF has no usable text or tables")
    return parents


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        value = value.strip()
        if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", value):
            return None
    if not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _requested_ids(task):
    raw = task["requested_parameter_ids"] if "requested_parameter_ids" in task.keys() else None
    if not raw:
        return None
    try:
        values = json.loads(raw)
    except (TypeError, ValueError):
        return None
    ids = {int(value) for value in values if str(value).isdigit()}
    return ids or None


def _raw_value(result: dict[str, Any]) -> str:
    raw = result.get("raw")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()[:4000]
    if "min" in result and "max" in result:
        return f"{result.get('min')} to {result.get('max')}"
    if "mag_min" in result and "mag_max" in result:
        return f"+/- {result.get('mag_min')} to {result.get('mag_max')}"
    value = result.get("value")
    return str(value)[:4000] if value is not None else ""


def _make_parameter(parameter: dict[str, Any], result: dict[str, Any],
                    selected: list[dict[str, Any]]) -> dict[str, Any] | None:
    raw = _raw_value(result)
    if not raw:
        return None

    value = result.get("value")
    value_num = None
    unit = result.get("unit") or parameter.get("unit") or None
    if parameter.get("data_type") != "numeric":
        unit = parameter.get("unit") or result.get("unit") or None
    if parameter.get("data_type") == "numeric" and not any(
        key in result for key in ("min", "max", "mag_min", "mag_max")
    ):
        number = _number(value)
        if number is not None:
            try:
                value_num, normalized_unit = numeric(
                    number,
                    result.get("unit") or "",
                    parameter.get("unit"),
                    parameter["canonical_name"],
                    True,
                )
                if normalized_unit:
                    unit = normalized_unit
                elif parameter.get("unit") is None:
                    unit = None
                else:
                    unit = parameter.get("unit")
            except APIError:
                # Keep the raw evidence; the reviewer can fix the unit/value.
                value_num = None

    pages = [
        p.get("page", (None, None))[0]
        for p in selected
        if isinstance(p.get("page"), (tuple, list)) and p.get("page")
        and isinstance(p["page"][0], int)
    ]
    source_page = pages[0] if pages else None
    basis = result.get("basis") or result.get("condition") or ""
    snippet = raw if not basis else f"{raw}\nBasis: {basis}"
    return {
        "parameter_id": parameter["parameter_id"],
        "raw_name": parameter.get("display_name") or parameter["canonical_name"],
        "raw_value": raw,
        "value_num": value_num,
        "unit": unit,
        "confidence": 0.8,
        "source": {
            "page": source_page,
            "snippet": snippet[:4000],
        },
    }


def extract_with_rag(task: dict[str, Any], config: dict[str, Any], catalog) -> dict[str, Any]:
    """Run the five-step RAG method for one PDF task."""
    path = task["source_location"]
    if not path or not Path(path).exists():
        raise RAGUnavailable("PDF file is missing")

    try:
        llm = LLM(
            model=config.get("RAG_MODEL") or "qwen-plus",
            base_url=config.get("RAG_BASE_URL") or None,
            api_key=config.get("RAG_API_KEY") or None,
            embed_model=config.get("RAG_EMBED_MODEL") or None,
            temperature=float(config.get("RAG_TEMPERATURE", 0) or 0),
        )
    except Exception as exc:
        raise RAGUnavailable(f"LLM client unavailable: {exc}") from exc

    max_pages = int(config.get("RAG_MAX_PAGES") or 100)

    warnings = []
    digest = datasheet_digest(task, config)
    report_progress(task, config, "checking_index", message="Checking RAG index cache")
    try:
        cached = load_index(task, config, digest)
    except Exception as exc:
        cached = None
        warnings.append(f"RAG index lookup failed ({type(exc).__name__}: {exc}); rebuilding")
    if cached is not None:
        parents = cached["parents"]
        vectors = cached["vectors"]
        identity = cached["identity"]
        report_progress(task, config, "index_ready", message="Using cached RAG index")
    else:
        report_progress(task, config, "parsing_pdf", message="Parsing PDF into parent blocks")
        identity = extract_pdf(
            path,
            Path(path).name,
            catalog,
            identity_only=True,
        )
        report_progress(task, config, "building_index", message="Building paragraph/table parent blocks")
        parents = build_pdf_parents(path, max_pages=max_pages)
        texts = [parent["text"][:EMB_CHARS] for parent in parents]
        report_progress(
            task, config, "embedding_pdf",
            total=len(texts),
            message=f"Embedding {len(texts)} parent blocks (PDF index, not parameter count)",
        )
        vectors = llm.embed(
            texts,
            progress=lambda done, total: report_progress(
                task, config, "embedding_pdf",
                current=done, total=total,
                message=f"Embedding parent blocks {done}/{total} (PDF index)",
            ),
        )
        if not isinstance(vectors, np.ndarray) or vectors.ndim != 2 or not np.any(vectors):
            raise RAGUnavailable("embedding service returned no vectors")
        report_progress(task, config, "saving_index", message="Saving RAG index")
        try:
            save_index(task, config, digest, parents, vectors, identity)
        except Exception as exc:
            warnings.append(f"RAG index was not saved ({type(exc).__name__}: {exc})")
        report_progress(task, config, "index_ready", message="RAG index ready")

    texts = [parent["text"][:EMB_CHARS] for parent in parents]
    bm25 = BM25(texts)

    category = catalog.category(identity.get("category"))
    category_id = category["category_id"] if category else None
    requested = _requested_ids(task)
    if requested:
        # An explicit target overrides category filtering: the user may have
        # selected a parameter whose category differs from the PDF's detected
        # category (or the PDF may not expose a category at all).
        parameters = [
            parameter for parameter in catalog.parameters
            if parameter["parameter_id"] in requested
        ]
    elif category_id is None:
        # Category is a search optimization, not an extraction prerequisite.
        # If identity detection has no category, consider every dictionary
        # parameter instead of silently dropping category-specific ones.
        parameters = list(catalog.parameters)
    else:
        specific = []
        general = []
        for parameter in catalog.parameters:
            if parameter.get("category_id") == category_id:
                specific.append(parameter)
            elif parameter.get("category_id") is None:
                general.append(parameter)
        parameters = specific + general
    if limit := int(config.get("RAG_PARAMETER_LIMIT") or 0):
        parameters = parameters[:limit]
    if not parameters:
        raise RAGUnavailable("no selected parameter definitions available")

    output = []
    part = identity.get("model") or Path(path).stem
    for index, parameter in enumerate(parameters, 1):
        report_progress(
            task, config, "extracting",
            current=index, total=len(parameters),
            message=f"Extracting {parameter['canonical_name']} ({index}/{len(parameters)})",
        )
        query = f"{part}: {parameter['canonical_name']}"
        try:
            selected = retrieve(query, parents, vectors, bm25, llm)
            body, tables, title, pages = build_context(selected)
            shape = "text" if parameter.get("data_type") == "text" else "scalar"
            user = render_user_prompt(
                part=part,
                name=parameter["canonical_name"],
                shape=shape,
                unit=parameter.get("unit") or "",
                convention=parameter.get("description") or "取与目标型号/条件匹配的值；按原文复制",
                title=title,
                page_range=pages,
                body=body,
                tables=tables,
            )
            response = llm.chat([
                {"role": "system", "content": V7_SYSTEM},
                {"role": "user", "content": user},
            ])
            result = parse_json(response.get("text", ""))
            if not isinstance(result, dict):
                raise ValueError("LLM returned a non-object JSON value")
            if not result.get("found"):
                continue
            item = _make_parameter(parameter, result, selected)
            if item:
                output.append(item)
        except ModelAuthError as exc:
            raise RAGUnavailable(f"模型 API Key 被拒绝（401/403）：{exc}") from exc
        except Exception as exc:
            message = f"RAG failed for {parameter['canonical_name']}: {type(exc).__name__}: {exc}"
            if config.get("RAG_STRICT"):
                raise APIError(message) from exc
            warnings.append(message)

    if not output:
        raise RAGUnavailable("RAG found no parameters in this PDF")

    report_progress(
        task, config, "finalizing",
        current=len(parameters), total=len(parameters),
        message="Writing extraction results",
    )
    return {
        "component": {
            "model": identity.get("model"),
            "manufacturer": identity.get("manufacturer"),
            "category": identity.get("category"),
            "package": identity.get("package"),
            "parameters": output,
            "warnings": warnings,
        },
        "method": "rag",
        "warnings": warnings,
        "coverage": {
            "total_pages": identity.get("coverage", {}).get("total_pages"),
            "text_pages_scanned": identity.get("coverage", {}).get("text_pages_scanned"),
            "pages_without_usable_text": identity.get("coverage", {}).get("pages_without_usable_text", []),
            "all_pages_scanned": identity.get("coverage", {}).get("all_pages_scanned", False),
        },
        "document_identity": identity.get("document_identity"),
    }
