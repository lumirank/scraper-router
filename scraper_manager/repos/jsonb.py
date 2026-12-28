"""Values made safe for Postgres JSONB and TEXT."""


def jsonb_safe(value):
    """Drop NUL characters, which Postgres TEXT and JSONB reject."""
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, dict):
        return {jsonb_safe(k): jsonb_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [jsonb_safe(item) for item in value]
    return value
