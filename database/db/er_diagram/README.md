# ER 图 v7（与 `db/01_schema.sql` 一致）

## 文件

| 文件 | 说明 |
|---|---|
| `../../数据库小组项目_v7.drawio` | **当前可编辑源文件**，用 diagrams.net 打开 |
| `../../数据库小组项目_v7.png` | **当前导出图（中文）**；需求规格说明书 v1.7 的图 4-1 即此图 |
| `../../数据库小组项目_v7_en.drawio` / `.png` | **纯英文版**（表名去中文、图例与注释英文），供英文报告使用；由 `build_er_v7_en.py` 生成 |
| `../../数据库小组项目_v6.*` … `_v2.*` | 历史版本，保留不再使用 |
| `er_v2.drawio` / `er_v2.png` | 早期程序化布局副本，仅供字段校对 |
| `build_er_v7.py` | v7 生成脚本（中文）：规格表（表位置 + 连线锚点）→ drawio + PNG |
| `build_er_v7_en.py` | v7 英文版生成脚本，布局与连线完全相同，只替换文案 |
| `build_doc_v1[3-7].py` | 需求书 v1.2→…→v1.7 |
| `gen_er.py` | 最早的生成脚本，已被 `build_er_v4.py` 取代 |

## 布局按关系分层

横轴四列，纵轴按"主体 → 明细"分层，连线一律走正交短路径：

| 列 | 表 | 理由 |
|---|---|---|
| 1（x=40） | `operation_log`、`users`、`audit_log` | 账户与日志，只被其他表引用 |
| 2（x=460） | `datasheet`、`extraction_task` → `extraction_param` | 任务 → 结果自上而下；`datasheet` 指向 `component` |
| 3（x=880） | `rag_index`、`component`、`component_parameter`、`parameter_def` | 索引挂手册；参数值表是目录与参数的交汇点 |
| 4（x=1300） | `manufacturer`、`category`、`parameter_alias` | 只有出边的字典表 |

校验：17 条连线（与 `PRAGMA foreign_key_list` 一一对应）做几何检查，**穿表 0 处、共线重叠 0 处、正交交叉 0 处**。

```bash
python build_er_v7.py
```

## 数据手册、元器件、任务三者的关系

v3 里 `rag_index` 没有任何外键可连，只能用虚线挂到 `extraction_task`。根因不是漏画，而是
**数据库里没有"数据手册"这个实体**：手册身份是 `extraction_task.source_hash` 和
`rag_index.source_hash` 两处各存一份的字符串，没有参照完整性。

把手册提成实体之后，关系是：

```
datasheet(datasheet_id, source_hash[U], file_name, page_count, ...)

datasheet 1:N component         （component.datasheet_id，一份家族手册覆盖多个料号）
component 1:N extraction_task   （task.component_id，一次提取针对一个器件）
datasheet 1:N rag_index         （rag_index.datasheet_id，换 embedding 模型/max_pages 会建多行）
```

**元器件在解析出型号后立即建立**（worker / 表格导入 / 手工录入三条路径都走
`identity.ensure_component()`），所以提取任务只挂元器件，文档通过
`component.datasheet_id` 反查。审核只审参数值，不再负责建元器件。

两个边界情况：

- 解析失败的任务（加密 PDF、读不出型号）没有元器件，`component_id` 为空；
- 手工录入没有数据手册，`component.datasheet_id` 为空。

## v6 → v7 变化

| 项 | v6 | v7 |
|---|---|---|
| 建元器件时机 | 审核通过时（`audit.ensure_component`） | 解析出型号后立即（worker / 导入 / 手工） |
| `extraction_task` | 含 `datasheet_id` | 只含 `component_id` |
| 外键 | 18 条 | 17 条 |

## 怎么打开 / 导出

1. 浏览器打开 <https://app.diagrams.net>（或桌面版 draw.io）。
2. `File → Open From → Device`，选 `数据库小组项目_v7.drawio`。
3. 导出：`File → Export as → PNG`，Zoom 200%，取消 Transparent Background。

图里每个表是"绿色表头 + 白色字段行"的组合，**拖动表头整张表会跟着走**；双击某一行就能改字段名。

## 为什么用 Crow's Foot

原来的 Chen 记号要画属性椭圆。现在有 13 张表、约 90 个字段，每个字段画一个椭圆，A4 上会密到看不清，
而且改一次 SQL 就要挪一次椭圆。

Crow's Foot（鸦爪）是 MySQL Workbench、Navicat、dbdiagram 等工具的默认表达；字段类型、主键、
外键、唯一约束都能直接读出来，和 SQL 一一对应。

## 旧图 → 新图

| 旧图 | 新图 | 变化 |
|---|---|---|
| `User` + ISA 子类 | `users` | ISA 合并为 `role`；新增 `is_active`、`last_login_time` |
| `Manufacturer` | `manufacturer` | 新增 `short_name`；`name` 唯一 |
| `Component` | `component` | 新增 `package`、`description`、`updated_time`；类别改为外键 |
| `Extraction_task` | `extraction_task` | 去掉任务级审核状态；新增 `retry_count`、`datasheet_id` |
| `Parameters`（弱实体） | `extraction_param` + `component_parameter` | 拆成"待审核提取结果"和"正式参数" |
| `Audit_log` | `audit_log` | 改为指向 `extraction_param`（参数级审核）；新增 `detail_json` |
| — | `category` / `parameter_def` / `parameter_alias` / `operation_log` / `rag_index` / `datasheet` | 新增 |

## 重新生成

```bash
cd db/er_diagram
python build_er_v6.py          # 生成 drawio + PNG
python build_doc_v16.py        # 重新生成需求书 v1.6（含换图）
```

改表/连线：编辑 `build_er_v6.py` 里的 `TABLES` 与 `EDGES`（连线用绝对坐标，锚点落在表框边上）。
