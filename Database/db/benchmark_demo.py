"""Read-only query benchmark on the delivered demonstration database.

Run from the project root:
    python Code/database/db/benchmark_demo.py

This script does not modify demo.db. It executes representative catalogue
queries 100 times each and prints mean/min/max/p95 latency together with the
SQLite query plan.
"""
from __future__ import annotations

import json
import sqlite3
import statistics
import time
from pathlib import Path

DB = Path(__file__).resolve().parents[1] / "db" / "demo.db"

QUERIES = {
    "model_keyword": (
        "SELECT component_id,model FROM component WHERE model LIKE ? ORDER BY model LIMIT 20",
        ("%STM32%",),
    ),
    "category_manufacturer": (
        "SELECT c.component_id,c.model,m.name,cat.name FROM component c "
        "JOIN manufacturer m ON m.manufacturer_id=c.manufacturer_id "
        "JOIN category cat ON cat.category_id=c.category_id "
        "WHERE cat.name=? AND m.name=? ORDER BY c.model LIMIT 20",
        ("集成电路", "STMicroelectronics"),
    ),
    "parameter_range": (
        "SELECT c.component_id,c.model,cp.value_num FROM component_parameter cp "
        "JOIN component c ON c.component_id=cp.component_id "
        "WHERE cp.parameter_id=? AND cp.value_num BETWEEN ? AND ? "
        "ORDER BY cp.value_num LIMIT 20",
        (19, 0, 100_000_000),
    ),
    "component_count": ("SELECT COUNT(*) FROM component", ()),
    "component_detail": (
        "SELECT c.component_id,c.model,m.name,cat.name FROM component c "
        "JOIN manufacturer m ON m.manufacturer_id=c.manufacturer_id "
        "JOIN category cat ON cat.category_id=c.category_id WHERE c.component_id=?",
        (22,),
    ),
}


def main():
    connection = sqlite3.connect("file:" + DB.as_posix() + "?mode=ro", uri=True)
    cursor = connection.cursor()
    output = {}
    for name, (sql, args) in QUERIES.items():
        timings = []
        rows = None
        for _ in range(100):
            started = time.perf_counter()
            rows = cursor.execute(sql, args).fetchall()
            timings.append((time.perf_counter() - started) * 1000)
        ordered = sorted(timings)
        output[name] = {
            "rows": len(rows),
            "mean_ms": round(statistics.mean(timings), 4),
            "min_ms": round(min(timings), 4),
            "max_ms": round(max(timings), 4),
            "p95_ms": round(ordered[94], 4),
            "plan": [row[3] for row in cursor.execute("EXPLAIN QUERY PLAN " + sql, args)],
        }
    print(json.dumps(output, ensure_ascii=False, indent=2))
    connection.close()


if __name__ == "__main__":
    main()
