from datetime import datetime, timezone

from .registry import register


@register("utc_time", "Read the current UTC date and time.")
def utc_time():
    return datetime.now(timezone.utc).isoformat()
