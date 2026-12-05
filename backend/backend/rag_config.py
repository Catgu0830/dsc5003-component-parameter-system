"""Load the editable RAG model configuration from rag_config.json."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

DEFAULTS: dict[str, Any] = {
    "api_key": "",
    "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "model": "qwen-plus",
    "embedding_model": "text-embedding-v2",
    "temperature": 0.0,
    "pdf_extraction_mode": "rag",
    "parameter_limit": 0,
    "max_pages": 100,
    "strict": False,
}


def load_rag_config(path: str | Path) -> dict[str, Any]:
    """Read and validate rag_config.json; missing file means defaults."""
    config_path = Path(path)
    data = dict(DEFAULTS)
    if config_path.exists():
        try:
            loaded = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"Invalid RAG config {config_path}: {exc}") from exc
        if not isinstance(loaded, dict):
            raise RuntimeError(f"RAG config {config_path} must be a JSON object")
        data.update(loaded)

    for key in ("base_url", "model", "embedding_model", "pdf_extraction_mode"):
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            raise RuntimeError(f"RAG config field {key!r} must be a non-empty string")
        data[key] = value.strip()

    if data["pdf_extraction_mode"] not in ("rag", "verbatim", "legacy"):
        raise RuntimeError("RAG config pdf_extraction_mode must be rag, verbatim or legacy")

    api_key = data.get("api_key")
    if api_key is not None and not isinstance(api_key, str):
        raise RuntimeError("RAG config api_key must be a string")
    data["api_key"] = (api_key or "").strip()

    try:
        temperature = float(data.get("temperature", 0))
        parameter_limit = int(data.get("parameter_limit", 0))
        max_pages = int(data.get("max_pages", 100))
    except (TypeError, ValueError) as exc:
        raise RuntimeError("RAG config temperature/parameter_limit/max_pages must be numeric") from exc
    if not -1 <= temperature <= 2:
        raise RuntimeError("RAG config temperature must be between -1 and 2")
    if parameter_limit < 0 or max_pages < 1:
        raise RuntimeError("RAG config parameter_limit must be >= 0 and max_pages >= 1")
    data["temperature"] = temperature
    data["parameter_limit"] = parameter_limit
    data["max_pages"] = max_pages
    data["strict"] = bool(data.get("strict", False))
    return data
