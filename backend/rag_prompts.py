# -*- coding: utf-8 -*-
"""Prompt 集合：v7 提取契约 + 查询扩展 + 重排。"""

V7_SYSTEM = """你是芯片数据手册的参数提取专家。

你会收到一个目标型号和一个章节节点（标题、正文与表格）；其他章节和手册其余部分不会提供给你。
图只提供题注，你无法读取图中的数值。只依据本节内容作答，不要使用外部知识，不要凭参数记忆补全。

## 规则
1. 数值按原文逐字符复制，不做单位换算。
2. 多候选（多封装 / 多档位 / 多条件）时，按“取值约定”选一组，
   并在 basis 中写明选了哪一行或哪一列。
3. 每个结果必须带 qualifier、scope、raw，裸数字不合格：
   - qualifier: exact（精确）/ up_to（至多）/ at_least（至少）/ approx（约）；
   - scope: part（该型号的值）/ series（整个系列的值）。
4. 本节没有该参数 → {"found": false, "why": "..."}。
   系统会换下一节再试；这是正常输出，不是失败。
5. 本节只有系列级信息时，不要返回单个型号值：
   - 本节列出多个型号的取值 → 返回 min 与 max（覆盖这些值），scope="series"、"qualifier"="range"；
   - 本节只给出上界/下界（如 "up to N"）→ 返回 value=N、qualifier="up_to"（或 "at_least"）、scope="series"；
   - 取值约定要求型号值、而本节没有 → found:false。

## 输出
只输出 JSON，字段随答案形态而定：
- scalar:    {"found": true, "value": <数值>, "qualifier": "exact|up_to|at_least|approx",
              "scope": "part|series", "unit": "...", "raw": "<原文片段>",
              "condition": "...", "basis": "..."}
- range:     {"found": true, "min": <数值>, "max": <数值>, "qualifier": "exact",
              "scope": "part|series", "unit": "...", "raw": "...", "condition": "...", "basis": "..."}
- symmetric: {"found": true, "mag_min": <数值>, "mag_max": <数值>, "qualifier": "exact",
              "scope": "part|series", "unit": "...", "raw": "...", "condition": "...", "basis": "..."}
- text:      {"found": true, "value": "<字符串>", "qualifier": "exact",
              "scope": "part|series", "raw": "...", "condition": "...", "basis": "..."}
- 未找到:    {"found": false, "why": "..."}
"""

USER_TEMPLATE = """## 任务
从下面这一节中提取参数「{name}」的{shape_cn}。

## 目标
型号：{part}

## 参数
名称：{name}
答案形态：{shape}
单位：{unit}
取值约定：{convention}

## 章节
标题：{title}
页码：{page_range}

## 正文
{body}

## 表格
{tables}
"""

SHAPE_CN = {"scalar": "数值", "range": "范围（min–max）",
            "symmetric": "对称范围（±）", "text": "文本"}


def render_user_prompt(*, part, name, shape, unit, convention, title, page_range, body, tables):
    return USER_TEMPLATE.format(
        part=part, name=name, shape=shape, shape_cn=SHAPE_CN.get(shape, "数值"),
        unit=unit, convention=convention, title=title, page_range=page_range,
        body=(body or "(本节无正文)"), tables=(tables or "(本节无表格)"),
    )


EXPAND_PROMPT = """你是芯片数据手册检索专家。

用户查询：{query}

请生成 {n} 条语义相同但表述不同的检索查询，覆盖：
1. 参数的常见同义词（例如 IDD → supply current / operating current）；
2. 更贴手册章节标题的说法（例如 "Electrical Characteristics"）；
3. 更贴表格列名的说法（例如 "Typ"、"Max"）。

只输出 JSON：{{"queries": ["...", "...", "..."]}}"""

RERANK_PROMPT = """你是芯片数据手册检索专家。

用户查询: {query}

下面是从数据手册中检索到的 {n} 个候选片段（编号 0~{n_minus_1}）。
请从**用户真正需要的信息**出发，选出最相关的 {k} 个。

关键判断标准（按优先级）：
1. **数值完整性**：该片段是否包含用户查询参数的具体数值？
2. **条件匹配**：片段描述的工作条件是否与用户意图一致？
3. **表格优先**：如果是表格，优先选带完整表头的，而不是被切断的碎片。
4. **避免过度补充**：不要为了覆盖面广而选多个描述同一参数的相似片段，只选真正需要的 1–2 个。

候选片段:
{chunks}

输出 JSON（仅 JSON，不要解释）:
{{"selected": [索引1, 索引2, ...], "reasons": {{"索引1": "简短理由"}}}}"""
