# 电子元器件参数自动提取与管理系统

DSC5003 数据存储与检索 — Track 1 小组项目。

## 仓库结构

```text
5003_Team_Project/
├── Code/
│   ├── backend/                  # Flask API、提取 Worker、审核、RAG
│   ├── frontend/                 # HTML / CSS / JavaScript 页面
│   ├── database/
│   │   └── db/                   # SQLite 建库脚本、验收、ER 图
│   │       ├── 00_reset.sql
│   │       ├── 01_schema.sql
│   │       ├── 02_seed.sql
│   │       ├── 03_queries.sql
│   │       ├── 04_fts5.sql
│   │       ├── init_db.py
│   │       ├── verify_core.py
│   │       ├── benchmark_demo.py
│   │       └── er_diagram/
│   ├── validation/
│   ├── main.py
│   ├── run.py
│   ├── requirements.txt
│   ├── requirements-lock.txt
│   ├── rag_config.json
│   ├── START_HERE_20261125.txt
│   └── .env.example
├── 电子元器件参数自动提取系统需求规格说明书/
│   ├── v1.0.docx
│   ├── v1.1.docx
│   ├── v1.2.docx
│   └── v1.3.docx
└── README.md
```

## 快速启动

```powershell
cd Code
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe database\db\init_db.py
.\.venv\Scripts\python.exe main.py
```

打开：

```text
http://127.0.0.1:5000/
```

演示账号：

```text
admin   / Passw0rd!
auditor / Passw0rd!
user01  / Passw0rd!
```

## 数据库

当前为 13 张表的 SQLite 模式：

```text
users, category, manufacturer, component, datasheet,
parameter_def, parameter_alias, extraction_task, extraction_param,
component_parameter, audit_log, operation_log, rag_index
```

数据库文件 `demo.db` 为本地生成物，不提交到仓库；通过 `init_db.py` 生成。

## RAG 配置

`Code/rag_config.json` 中 `api_key` 默认为空。需要 RAG 时填入自己的
API Key，或使用环境变量 `DASHSCOPE_API_KEY`；不要把真实 Key 提交到仓库。
