# Database Scripts (SQLite)

Database implementation for the Electronic Component Parameter Extraction and
Query System. The schema corresponds to Chapter 4 of the requirements
specification and has been tested with SQLite 3.53, including constraints,
views and triggers.

## 1. Files

| File | Purpose |
|---|---|
| `00_reset.sql` | Drop all views and tables (**this deletes all data**; for development rebuilds only) |
| `01_schema.sql` | Create tables, constraints, indexes, views and triggers (core schema) |
| `02_seed.sql` | Demo data: components, extraction tasks, review records and accounts |
| `03_queries.sql` | 24 groups of example queries plus 5 transaction templates |
| `04_fts5.sql` | Optional FTS5 trigram index for model, package and description substring search |
| `init_db.py` | Create `demo.db` and run foreign-key, integrity and business-invariant checks |
| `verify_core.py` | Core acceptance checks covering schema, constraints, queries and review flow |
| `demo.db` | Generated database file; can be opened with DB Browser for SQLite |

## 2. Quick start

```bash
cd database/db

# Recommended: Python initializer with validation
python init_db.py --with-fts

# Alternative: sqlite3 command line
sqlite3 demo.db < 01_schema.sql
sqlite3 demo.db < 02_seed.sql
sqlite3 -header -column demo.db < 03_queries.sql
```

`init_db.py` removes an existing `demo.db` and rebuilds it by default.
Use `--no-overwrite` to keep an existing database. `--run-queries` executes
`03_queries.sql` after creation to validate the SQL syntax.

Run the core acceptance checks after initialization (the check does not modify
`demo.db`):

```bash
python verify_core.py
```

### Demo accounts

| Username | Role | Status | Password |
|---|---|---|---|
| `admin` | admin | active | `Passw0rd!` |
| `auditor` | auditor | active | `Passw0rd!` |
| `user01` | user | active | `Passw0rd!` |
| `user02` | user | disabled | `Passw0rd!` |

Passwords are stored as Werkzeug hashes in the form
`pbkdf2:sha256:600000$salt$hash` and can be checked with
`werkzeug.security.check_password_hash()`.

## 3. Schema overview (13 tables)

| Table | Purpose | Key constraints |
|---|---|---|
| `users` | Users and roles | Unique `username`; `role` CHECK; `is_active` |
| `category` | Component category dictionary | Unique `name` |
| `manufacturer` | Manufacturers | Unique `name`; `short_name` aliases |
| `component` | Components | `UNIQUE(manufacturer_id, model)`; `datasheet_id`; `package` |
| `datasheet` | Datasheet files (one row per file) | Unique `source_hash`; `page_count` CHECK |
| `parameter_def` | Parameter dictionary: canonical name, unit and type | Unique `canonical_name` |
| `parameter_alias` | Parameter aliases such as Voltage, V and operating voltage | `alias` globally unique |
| `extraction_task` | Extraction jobs and their status | Status CHECK; `retry_count`; nullable `component_id` |
| `extraction_param` | Extracted parameter rows; the review unit | One parameter per row; `review_status` |
| `component_parameter` | Published parameter values | PK `(component_id, parameter_id)`; `source_extraction_param_id` traces back to the extraction row |
| `audit_log` | Append-only review log | References `extraction_param`; only auditors may insert |
| `operation_log` | General operation log | Login, upload, review, delete and export events |
| `rag_index` | RAG index cache metadata | Unique `index_key`; `datasheet_id` foreign key |

The optional `saved_filter` feature (FR-39, low priority) was removed to keep
the core scope focused.

Views:

- `v_component_list`: components with manufacturer and category
- `v_approved_parameter`: published parameters with source and review metadata
- `v_task_review`: review progress aggregated from parameter states
- `v_pending_review`: parameters waiting for review
- `v_task_overview`: task overview, review progress and latest review action
- `v_extraction_detail`: review-page detail with source text, normalized value,
  source location, confidence and review result

## 4. Review workflow

The review unit is an extracted parameter, not an extraction task.

```text
Extraction:
  INSERT extraction_task
  INSERT extraction_param(review_status='pending')
        |
Reviewer validates and updates extraction_param
(only rows with review_status='pending' can be changed)
        |
For each parameter:
  Approve:
    INSERT audit_log(extraction_param_id, auditor_id, 'approve', comment)
      trigger trg_audit_apply:
        1) set extraction_param.review_status = 'approved'
        2) UPSERT the value into component_parameter
        3) point component_parameter.source_extraction_param_id back to
           the extraction row
  Reject:
    INSERT audit_log(..., 'reject', comment)
      set the parameter to rejected; it never enters component_parameter
```

A single task can therefore have some parameters approved and others rejected.
Task progress is derived by `v_task_review`:

| review_state | Meaning |
|---|---|
| `empty` | No parameters have been extracted for the task |
| `pending` | No parameter has been reviewed |
| `partial` | Some parameters are reviewed, some are still pending |
| `reviewed` | No parameter is pending (may contain approvals and rejections) |

The backend should insert only an `audit_log` row. It must not manually update
`review_status` or `component_parameter`; the trigger keeps the state and the
published table consistent.

Triggers:

| Trigger | Purpose |
|---|---|
| `trg_audit_auditor_only` | Only users with `role='auditor'` may write review logs |
| `trg_audit_requires_success` | Only parameters from successful tasks may be reviewed |
| `trg_audit_requires_pending` | Only pending parameters may be reviewed |
| `trg_audit_requires_component` | Approval requires the task to have a `component_id` |
| `trg_ep_approved_requires_mapping` | A parameter must be mapped to the dictionary before approval |
| `trg_audit_apply` | Updates review status and publishes approved parameters |
| `trg_audit_immutable` | Review log rows cannot be modified |
| `trg_ep_locked_after_review` | Reviewed extraction rows cannot be changed |
| `trg_component_touch` / `trg_component_parameter_touch` | Maintain `updated_time` |

## 5. Mapping to the requirements document

| Requirements model (4.2/4.3) | Implementation | Main changes |
|---|---|---|
| `User` | `users` | `password` becomes `password_hash`; adds `is_active` and `last_login_time` |
| `Manufacturer` | `manufacturer` | Adds `short_name`; unique `name` |
| `Component` | `component` | Adds `package`, `category_id`, `description` and `updated_time`; model unique per manufacturer |
| `Extraction_task` | `extraction_task` | Removes task-level action and review fields; adds `retry_count`, `datasheet_id` and extraction metadata |
| `Parameters` | `component_parameter` | Splits values into `value_num`, `unit` and `value_text`; `source_extraction_param_id` traces the source |
| `Audit_log` | `audit_log` | References `extraction_param` instead of `task_id`; adds `detail_json` |
| — | `category` | Added category dictionary (DS-03) |
| — | `parameter_def` / `parameter_alias` | Added parameter normalization dictionaries (DS-01/02, NFR-18) |
| — | `extraction_param` | Added extracted parameters and parameter-level review state |
| — | `operation_log` | Added general operation logging (FR-51/52) |

### Roles and permissions

`users.role` is the discriminator for the single-table ISA model. It does not
enforce permissions by itself; Flask route decorators enforce application
permissions:

```python
@app.delete("/api/components/<int:cid>")
@require_role("admin")
def delete_component(cid): ...
```

The database enforces the most important invariant: `audit_log.auditor_id`
must belong to a user with `role='auditor'` (`trg_audit_auditor_only`).
Normal users therefore cannot review at either the API layer or the database
layer.

### Design issues corrected by the schema

1. Direct parameter writes made review impossible. The schema separates
   `extraction_param` (pending) from `component_parameter` (published).
2. Review was task-level. It is now parameter-level, so a task can be partially
   approved and partially rejected.
3. A single `parameter_value VARCHAR` could not support range queries. Values
   are split into `value_num`, `unit` and `value_text`.
4. Parameter-level source and confidence were missing. `extraction_param` now
   stores `source_page`, `source_snippet` and `confidence`.
5. Package and category were free text. `component.package` and the `category`
   dictionary provide structured values.
6. Unique constraints were missing. `UNIQUE(manufacturer_id, model)` and
   `manufacturer.name UNIQUE` are enforced.
7. General operation logging was missing. `operation_log` covers login, upload,
   review, delete and export events.
8. Users could not be disabled and had no last-login time. `is_active` and
   `last_login_time` add both.
9. The review-log cardinality was wrong. A review log row now refers to one
   `extraction_param`, not one task.
10. Indexes did not match query patterns. `(parameter_id, value_num)` supports
    range queries, and FTS5 supports substring search.
11. Time semantics were undefined. All timestamps are stored as UTC text in
    `YYYY-MM-DD HH:MM:SS.SSS` format and converted for display.
12. Delete behavior was undefined. Parameters cascade with components;
    referenced dictionary rows use `RESTRICT`; task deletion nulls source links.
13. Published parameters had no direct trace to their extraction rows.
    `component_parameter.source_extraction_param_id` provides the chain
    `audit_log -> extraction_param -> component_parameter`.

## 6. Backend integration notes

1. Enable foreign keys on every connection:

   ```python
   def get_db():
       con = sqlite3.connect("database/db/demo.db")
       con.execute("PRAGMA foreign_keys = ON")
       con.execute("PRAGMA busy_timeout = 5000")
       con.row_factory = sqlite3.Row
       return con
   ```

2. Enable WAL for concurrent writes: `PRAGMA journal_mode = WAL;`.
3. Review operations insert only `audit_log` rows with
   `extraction_param_id`, not `task_id`; do not update review status manually.
4. To edit a parameter during review, update `extraction_param` while
   `review_status='pending'`; the trigger locks it after review.
5. Public queries use `component_parameter` or `v_approved_parameter`.
   Pending data is visible only through the review queries on
   `extraction_param`.
6. `source_type` values are `pdf`, `excel`, `csv` and `manual`. Task states are
   `pending`, `processing`, `success` and `failed`.
7. Store timestamps in UTC; convert to local time in the presentation layer.
   SQLite `datetime('now')` already returns UTC.
8. Back up `demo.db` before a demo, or rebuild it from `02_seed.sql`.

## 7. Version and portability

- SQLite **3.24+** is required for UPSERT. `04_fts5.sql` requires **3.34+**
  with FTS5 enabled.
- Python 3.8+ normally includes a suitable `sqlite3` module. Check with
  `python -c "import sqlite3; print(sqlite3.sqlite_version)"`.
- If the project later moves to PostgreSQL or MySQL, the main changes are:
  - `INTEGER PRIMARY KEY` becomes `SERIAL` / `IDENTITY`
  - `strftime(...)` defaults become `CURRENT_TIMESTAMP`
  - `COLLATE NOCASE` becomes `utf8mb4_0900_ai_ci` / `CITEXT`
  - `ON CONFLICT ... DO UPDATE` becomes the database-specific upsert form
  - FTS5 becomes MySQL `FULLTEXT` (ngram) or PostgreSQL `pg_trgm`
  - `SUM(action='approve')` becomes a portable `SUM(CASE WHEN ... END)`

For the course demo, SQLite remains the recommended choice: zero installation,
single-file storage and simple backups.

## 8. Example queries

`03_queries.sql` covers the query types required by the report:

- Keyword, category and manufacturer filters with sorting and pagination
- Single-parameter range queries and multi-parameter combinations
- Multi-component parameter comparison (row-to-column pivot)
- Missing parameters, low-confidence rows and pending review lists
- Review statistics, category/manufacturer statistics and task progress
- Data-quality checks for unit consistency and duplicate models
- Extraction history, version comparison and review traceability
- `EXPLAIN QUERY PLAN` checks for index usage

The range-query plan confirms the use of:

```text
idx_cp_parameter_value (parameter_id=? AND value_num>? AND value_num<?)
```

## 9. RAG index cache

`rag_index` references a `datasheet` row and stores the embedding/config
metadata plus the relative address of the cache file. The fingerprint itself
lives in `datasheet.source_hash`. Parent blocks and vectors are stored as
`.npz` files under `RAG_INDEX_DIR` (default: `instance/rag_index`), not inside
SQLite. Re-running the same PDF reuses the existing index instead of rebuilding
it.
