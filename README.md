# Electronic Component Parameter Extraction and Management System

DSC5003 Storing and Retrieving Data — Track 1 team project.

## Repository layout

```text
5003_Team_Project/
├── backend/                  # Flask API, extraction worker, review, RAG
├── frontend/                 # HTML / CSS / JavaScript pages
├── database/
│   └── db/                   # SQLite schema, seed data, verification, queries
│       ├── 00_reset.sql
│       ├── 01_schema.sql
│       ├── 02_seed.sql
│       ├── 03_queries.sql
│       ├── 04_fts5.sql
│       ├── init_db.py
│       ├── verify_core.py
│       └── benchmark_demo.py
├── .env.example
├── main.py
├── requirements.txt
├── requirements-lock.txt
├── rag_config.json
└── requirements-specification/
    ├── Component Parameter Extraction and Query System_v1.3.docx
    ├── v1.0.docx
    ├── v1.1.docx
    ├── v1.2.docx
    └── v1.3.docx
```

The requirements specification folder contains the Chinese versions v1.0–v1.3
and the English version of v1.3.

## Quick start

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe database\db\init_db.py
.\.venv\Scripts\python.exe main.py
```

Open:

```text
http://127.0.0.1:5000/
```

Demo accounts:

```text
admin   / Passw0rd!
auditor / Passw0rd!
user01  / Passw0rd!
```

## Database

The current database uses a 13-table SQLite schema:

```text
users, category, manufacturer, component, datasheet,
parameter_def, parameter_alias, extraction_task, extraction_param,
component_parameter, audit_log, operation_log, rag_index
```

`database/db/demo.db` is a local generated file and is not committed.
Run `database/db/init_db.py` to create it.

## RAG configuration

The `api_key` in `rag_config.json` is empty by default. To use RAG, provide
your own API key or set the `DASHSCOPE_API_KEY` environment variable. Never
commit a real API key.
