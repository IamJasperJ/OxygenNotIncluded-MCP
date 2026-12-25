"""Server-side single-line text normalization; protocol identifiers stay unchanged."""

import re
from typing import Any

_TAGS = re.compile(r"<[^>]*>")
_HUMAN_FIELDS = {"name", "colony_name", "text", "message", "description", "detail", "status"}


def strip_tags(value: str) -> str:
    """Remove tags/bullets, trim and collapse whitespace, and join nonempty lines with ；."""
    lines = []
    for line in _TAGS.sub("", value).splitlines():
        line = re.sub(r"^(?:[•*\-]\s*)+", "", line.strip())
        line = " ".join(line.split())
        if line:
            lines.append(line)
    return "；".join(lines)


def plain_text_message(value: Any, *, field: str = "") -> Any:
    if isinstance(value, str):
        return strip_tags(value) if field in _HUMAN_FIELDS or field == "legend" else value
    if isinstance(value, dict):
        return {
            key: plain_text_message(item, field="legend" if field == "legend" else key)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [plain_text_message(item, field=field) for item in value]
    return value
