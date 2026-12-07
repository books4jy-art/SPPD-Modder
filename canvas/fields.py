"""Field descriptions used for plugin settings and action parameters.

A field is a small dictionary, for example:

    {"key": "amount", "type": "int", "label": "Amount", "default": 100, "min": 0, "max": 999999}

Types: "bool", "int", "float", "string", "choice" (needs "choices": [...]).
The web interface builds its forms from these descriptions, so plugins never write HTML.
"""

FIELD_TYPES = ("bool", "int", "float", "string", "choice")


def check_fields(fields, where: str) -> list:
    """Return a list of problems with a list of field descriptions (empty if all is well)."""
    problems = []
    if not isinstance(fields, list):
        return [f"{where} must be a list"]
    seen = set()
    for i, field in enumerate(fields):
        if not isinstance(field, dict):
            problems.append(f"{where}[{i}] must be an object")
            continue
        key = field.get("key")
        if not isinstance(key, str) or not key:
            problems.append(f"{where}[{i}] needs a 'key'")
            continue
        if key in seen:
            problems.append(f"{where}: key '{key}' is used twice")
        seen.add(key)
        kind = field.get("type")
        if kind not in FIELD_TYPES:
            problems.append(f"{where}: '{key}' has type {kind!r}; use one of {', '.join(FIELD_TYPES)}")
            continue
        if kind == "choice" and (not isinstance(field.get("choices"), list) or not field["choices"]):
            problems.append(f"{where}: '{key}' is a choice field without 'choices'")
        if "default" in field:
            try:
                coerce(field, field["default"])
            except ValueError as exc:
                problems.append(f"{where}: default for '{key}' is invalid ({exc})")
    return problems


def coerce(field: dict, value):
    """Convert a value from the web form to the field's type, or raise ValueError."""
    kind = field["type"]
    label = field.get("label", field["key"])
    if kind == "bool":
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.lower() in ("true", "false", "1", "0", "on", "off"):
            return value.lower() in ("true", "1", "on")
        raise ValueError(f"{label} must be on or off")
    if kind in ("int", "float"):
        if isinstance(value, bool):
            raise ValueError(f"{label} must be a number")
        try:
            number = int(value) if kind == "int" else float(value)
            if kind == "int" and isinstance(value, float) and value != int(value):
                raise ValueError
            if kind == "int" and isinstance(value, str) and not value.strip().lstrip("-").isdigit():
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError(f"{label} must be a {'whole ' if kind == 'int' else ''}number")
        if "min" in field and number < field["min"]:
            raise ValueError(f"{label} must be at least {field['min']}")
        if "max" in field and number > field["max"]:
            raise ValueError(f"{label} must be at most {field['max']}")
        return number
    if kind == "string":
        if not isinstance(value, str):
            raise ValueError(f"{label} must be text")
        if "max_length" in field and len(value) > field["max_length"]:
            raise ValueError(f"{label} must be at most {field['max_length']} characters")
        return value
    if kind == "choice":
        if value not in field["choices"]:
            raise ValueError(f"{label} must be one of: {', '.join(map(str, field['choices']))}")
        return value
    raise ValueError(f"unknown field type {kind!r}")


def defaults(fields: list) -> dict:
    out = {}
    for field in fields:
        if "default" in field:
            out[field["key"]] = field["default"]
        else:
            out[field["key"]] = {"bool": False, "int": 0, "float": 0.0, "string": ""}.get(
                field["type"], (field.get("choices") or [None])[0]
            )
    return out


def apply(fields: list, values: dict, base: dict = None) -> dict:
    """Validate `values` against `fields`, starting from `base` (or the defaults).

    Unknown keys are rejected. Raises ValueError listing every problem found.
    """
    result = dict(defaults(fields))
    if base:
        result.update({k: v for k, v in base.items() if any(f["key"] == k for f in fields)})
    by_key = {f["key"]: f for f in fields}
    errors = []
    for key, value in (values or {}).items():
        if key not in by_key:
            errors.append(f"unknown setting '{key}'")
            continue
        try:
            result[key] = coerce(by_key[key], value)
        except ValueError as exc:
            errors.append(str(exc))
    if errors:
        raise ValueError("; ".join(errors))
    return result
