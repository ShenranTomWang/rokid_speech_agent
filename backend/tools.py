"""Register backend tools here. Handlers receive decoded function arguments."""
from datetime import datetime, timezone


def utc_time():
    return datetime.now(timezone.utc).isoformat()


TOOLS = {
    "utc_time": (
        {
            "name": "utc_time",
            "description": "Read the current UTC date and time.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
        utc_time,
    ),
}
