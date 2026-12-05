"""Comparison built from approved component_parameter rows.

The API keeps the same shape as before, but the parameter set and values now
come from the 12-table schema instead of a code-level key list.
"""


def key_parameters(component):
    found = []
    for parameter in component.get("parameters", []):
        value = parameter.get("value")
        if value is None:
            value = parameter.get("value_num")
        if value is None:
            value = parameter.get("value_text")
        if value is None:
            continue
        sources = parameter.get("sources") or []
        if not sources:
            source = parameter.get("source") or {}
            sources = [{
                "page": source.get("page"),
                "snippet": source.get("snippet"),
                "raw_value": value,
            }]
        found.append({
            "component_id": component["component_id"],
            "parameter_id": parameter["parameter_id"],
            "canonical_name": parameter.get("canonical_name"),
            "name": parameter.get("display_name") or parameter.get("name"),
            "unit": parameter.get("unit") or "",
            "value": value,
            "sources": sources,
            "scope": "Reviewed specification",
        })
    return found


def build_comparison(items):
    compact = [dict(component, parameters=key_parameters(component)) for component in items]
    rows_by_id = {}
    for component in compact:
        for parameter in component["parameters"]:
            rows_by_id.setdefault(parameter["parameter_id"], parameter)

    rows = []
    for parameter_id in sorted(rows_by_id):
        template = rows_by_id[parameter_id]
        values = [
            next(
                (p for p in component["parameters"] if p["parameter_id"] == parameter_id),
                None,
            )
            for component in compact
        ]
        present = [value for value in values if value is not None]
        missing = [
            component["component_id"]
            for component, value in zip(items, values)
            if value is None
        ]
        different = (
            len(present) >= 2
            and len({(str(value["value"]), value.get("unit") or "") for value in present}) > 1
        )
        if len(present) < len(items):
            status = "Not extracted"
        elif different:
            status = "Different"
        else:
            status = "Matching"
        rows.append({
            "parameter_id": parameter_id,
            "canonical_name": template.get("canonical_name"),
            "name": template.get("name"),
            "unit": template.get("unit") or "",
            "values": values,
            "missing_component_ids": missing,
            "different": different,
            "status": status,
        })
    return {
        "components": compact,
        "rows": rows,
        "mode": "approved_parameters",
    }
