# ER 图 V3（与 `Database/db/01_schema.sql` 一致）

## 文件

| 文件 | 说明 |
|---|---|
| `er_v3.drawio` | 当前 V3 可编辑源文件，用 diagrams.net 打开 |
| `er_v3.png` | 当前 V3 导出图，可直接插入报告 |
| `er_v2.*` | 历史版本，仅用于对照 |

## 当前模型

V3 对应 13 张表：

```text
users, category, manufacturer, component, datasheet,
parameter_def, parameter_alias, extraction_task, extraction_param,
component_parameter, audit_log, operation_log, rag_index
```

与旧版相比，V3 增加了 `datasheet`，并在以下表增加数据手册外键：

```text
component.datasheet_id  -> datasheet.datasheet_id
rag_index.datasheet_id  -> datasheet.datasheet_id
```

`extraction_task` 保留本次上传的 `source_location`；`component` 通过
`datasheet_id` 关联描述它的数据手册。

## 打开 / 导出

1. 浏览器打开 <https://app.diagrams.net>。
2. `File -> Open From -> Device`，选择 `er_v3.drawio`。
3. `File -> Export as -> PNG`，取消透明背景。

字段、主键、外键和唯一约束均以 `Database/db/01_schema.sql` 为准。
