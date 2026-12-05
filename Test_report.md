# Test Report

**Project**: DSC5003 Component Parameter System
**Author**: Tester / Developer


---

## 1. Introduction

This document consolidates all testing activities performed on the component parameter management system. The system consists of a Python Flask backend exposing REST APIs, an SQLite database with six tables (User, Manufacturer, Component, Extraction_task, Parameters, Audit_log), a vanilla HTML/CSS/JavaScript frontend, and an LLM-based parameter extraction module. Testing covered authentication, upload, extraction, review, query, filtering, comparison, export, and deployment, and most defects were fixed directly by the tester through code modification.

## 2. Test Environment

- **Backend**: Python 3 + Flask (virtual environment), port 5000
- **Frontend**: static files served by `python -m http.server 5500`
- **Database**: SQLite, auto-created at `instance/components.sqlite3` on first run
- **Roles**: admin, auditor, user
- **Platforms**: macOS and Windows

## 3. Test Roles and Workflow

| Role | Tested operations |
|---|---|
| admin | Category selection and saving, component identity management, audit log review |
| auditor | Parameter review (approve / reject with comments), custom category entry, timestamp verification |
| user | Login, query, search, filter, compare, export |

## 4. Test Cases and Results

### 4.1 Authentication and Authorization

- **TC-AUTH-01**: Login with valid credentials for each role. **Result: Pass** after fixes.
- **TC-AUTH-02**: Attempt auditor-only operations as admin. An "Insufficient role" 403 error was raised by the backend `login_required` decorator due to an incomplete role-check modification (frontend changed, backend not). **Fixed** by aligning role checks on both sides.
- **TC-AUTH-03**: Role-based UI simplification. The interface was adjusted so admin, auditor, and user each see only role-relevant functions.

### 4.2 Datasheet Upload

- **TC-UPL-01**: Upload a fabricated (fake) datasheet containing known manufacturer and category information. The system accepted the upload but failed to match the declared manufacturer/category. **Root cause identified** in extraction/matching pipeline.
- **TC-UPL-02**: URL-based upload (`https://www.suntan.com.hk/resistors/tshc/`). System returned "Website returned HTTP 403" — external site blocking, documented as an environmental limitation.
- **TC-UPL-03**: PDF upload for a component whose web extraction also failed. Both sources failed for the same component; failure logged for backend/model investigation.

### 4.3 Parameter Extraction

- **TC-EXT-01**: Extraction produced 69 parameters all with confidence 0.5 and page 1, mixed with pure descriptive sentences (e.g., "The AD620 is a low cost..."). **Fixed** by adding parameter/non-parameter filtering in post-processing and improving extraction prompts.
- **TC-EXT-02**: Manually entered component data did not appear in the left Component panel. **Fixed.**

### 4.4 Review Workflow (auditor)

- **TC-REV-01**: Category dropdown unclickable for admin. Root cause: read-only mode disabled the entire Component Identity area (Category select + Save Identity button), creating a workflow deadlock — Dashboard stayed at 0 components. **Fixed.**
- **TC-REV-02**: After admin could select and save a category, the bottom audit log showed no record. **Fixed** — all admin actions are now persisted and displayed.
- **TC-REV-03**: As auditor, selecting category "custom" produced no popup for manual name entry (same for parameter review). **Fixed** in `audit.js`.
- **TC-REV-04**: The hard-coded "Custom" option in `seed_catalog.sql` did not support subsequent user input. **Removed** from seed data; custom categories now only come from user input.
- **TC-REV-05**: One failing loader (`loadReviews()` / `loadLogs()`) aborted the others and froze the whole page. **Fixed** with independent try/catch for each loader.
- **TC-REV-06**: Multi-component tasks only allowed reviewing the first component (`componentsOf(task)[0]`). **Fixed.**
- **TC-REV-07**: Verify reviewer identity, review time, and reject comments are recorded; verify abnormal-value warnings (negative voltage, missing unit). **Pass.**

### 4.5 System Time and Database

- **TC-DB-01**: Fixed timestamp / system-time inconsistencies in records.
- **TC-DB-02**: Database integrity check of all six tables; cleaned invalid seed data (outdated Custom category).
- **TC-DB-03**: Backend failed to start with `IndentationError: unindent does not match any outer indentation level`. **Fixed.**

### 4.6 Query, Filter, Compare, Export

- **TC-QRY-01**: Keyword search, parameter range filter, and multi-condition combined query return correct results.
- **TC-QRY-02**: Multi-component parameter comparison renders correctly.
- **TC-QRY-03**: CSV/Excel export produces complete, correctly formatted output.

## 5. Deployment Verification

Startup instructions were written and validated for both platforms:

- **Backend (port 5000)**: `python(3) -m venv .venv`, pip install requirements, create admin account via Flask CLI, run `run.py`.
- **Frontend (port 5500)**: serve static files with `python(3) -m http.server 5500`.
- **Mac-specific fix**: Windows-style path `cd 后端交付-已修改\backend` failed on macOS (backslash treated as part of folder name); corrected to `cd 后端交付-已修改/backend` with `./.venv/bin/python` and `python3`.
- Constraint: ports must remain 5000 (backend) and 5500 (frontend); backend must start before frontend access.

## 6. Summary

A total of 20+ test cases were executed across seven modules. Critical defects (workflow deadlock, missing audit logs, broken custom-category popup, single-component review limitation, extraction quality, permission mismatch) were all reproduced, root-caused, and fixed by the tester. The system now supports the full workflow: upload → LLM extraction → role-based review → audit logging → query/filter/compare/export, and can be deployed on both macOS and Windows following the documented instructions.
