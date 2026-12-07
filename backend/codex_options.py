"""Codex runtime settings accepted from the frontend."""
import os
import re

DEFAULT_MODEL = "gpt-6.2-sol"
PERMISSIONS = {
    "approve_for_me": ["--approve-for-me"],
    "read_only": ["--sandbox", "read-only", "-c", 'approval_policy="never"'],
    "workspace_write": ["--sandbox", "workspace-write", "-c", 'approval_policy="never"'],
    "full_access": ["--sandbox", "danger-full-access", "-c", 'approval_policy="never"'],
}


def task_options(overrides, previous=None):
    previous = previous or {}
    model = overrides.get("model", previous.get("model") or os.getenv("BACKEND_MODEL") or DEFAULT_MODEL)
    permission = overrides.get(
        "permission", previous.get("permission") or os.getenv("BACKEND_PERMISSION") or "approve_for_me",
    )
    if not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}", model):
        raise ValueError("Use a valid Codex model ID")
    if not isinstance(permission, str) or permission not in PERMISSIONS:
        raise ValueError("Permission must be one of: " + ", ".join(PERMISSIONS))
    return model, permission
