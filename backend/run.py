"""Direct launcher for the component extraction system.

Run from the Code directory:
    .\.venv\Scripts\python.exe main.py

It starts:
  - the SQLite extraction worker
  - the Waitress HTTP server
  - the frontend at /frontend/
"""
from __future__ import annotations

import argparse
import os
import threading
import webbrowser
from pathlib import Path

from waitress import serve

from backend import create_app
from backend.worker import start_worker


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATABASE = ROOT / "Database" / "db" / "demo.db"


def parse_args():
    parser = argparse.ArgumentParser(description="Start the component extraction system")
    parser.add_argument(
        "--host",
        default=os.getenv("HOST", "127.0.0.1"),
        help="HTTP bind address (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("PORT", "5000")),
        help="HTTP port (default: 5000)",
    )
    parser.add_argument(
        "--database",
        default=os.getenv("DATABASE", str(DEFAULT_DATABASE)),
        help="SQLite database path (default: database/db/demo.db)",
    )
    parser.add_argument(
        "--threads",
        type=int,
        default=8,
        help="Waitress worker threads (default: 8)",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not open the browser automatically",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    database = Path(args.database)
    if not database.is_absolute():
        database = (ROOT / database).resolve()
    if not database.exists():
        print(f"Warning: database does not exist yet: {database}")
        print("The backend will create an empty database; create a user first.")

    os.environ["DATABASE"] = str(database)
    os.environ.setdefault(
        "CORS_ORIGINS",
        "http://127.0.0.1:5500,http://localhost:5500,http://127.0.0.1:5000",
    )

    app = create_app()
    stop, worker = start_worker(app)

    display_host = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    url = f"http://{display_host}:{args.port}/"
    print()
    print("电子元器件参数自动提取查询系统")
    print(f"  URL:      {url}")
    print(f"  Frontend: {url}frontend/login.html")
    print(f"  Database: {database}")
    print("  Demo accounts: admin / Passw0rd!  |  auditor / Passw0rd!  |  user01 / Passw0rd!")
    if not app.config.get("RAG_API_KEY"):
        print("  RAG: no API key configured; PDF extraction will fall back to local evidence parsing.")
        print("       Set api_key in rag_config.json to enable RAG.")
    print("  Press Ctrl+C to stop.")
    print()

    if not args.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()

    try:
        serve(app, host=args.host, port=args.port, threads=args.threads)
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        stop.set()
        worker.join(timeout=5)


if __name__ == "__main__":
    main()
