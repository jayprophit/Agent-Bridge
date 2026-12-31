"""No local executor currently provides process isolation."""
from typing import Any


def isolation_block(request: dict[str, Any]) -> str:
    for key, value in request.items():
        if isinstance(key, str) and key.strip().lower() in ("requires_isolation", "isolation_required"):
            if type(value) is not bool:
                return "INVALID_ISOLATION_POLICY"
            if value:
                return "ISOLATION_UNAVAILABLE"
    return ""
