"""Redacted audit logging and rotating temporary artifact cleanup."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import get_settings

_DIGIT_RUN_RE = re.compile(r"\b\d{4,8}\b")
_SENSITIVE_KEYS = {
    "text",
    "input_text",
    "clipboard",
    "content",
    "password",
    "pin",
    "otp",
    "code",
    "body",
    "message",
}


def redact_text(value: str, *, keep_len: bool = True) -> str:
    """Mask sensitive text while optionally keeping length metadata."""
    if not value:
        return ""
    if keep_len:
        return f"<redacted len={len(value)}>"
    return "<redacted>"


def sanitize_payload(data: Any, *, debug_trace: bool = False) -> Any:
    """Recursively redact sensitive fields unless debug_trace is enabled."""
    if debug_trace:
        return data
    if isinstance(data, dict):
        sanitized: dict[str, Any] = {}
        for k, v in data.items():
            key_lower = str(k).lower()
            if key_lower in _SENSITIVE_KEYS and isinstance(v, str):
                sanitized[k] = redact_text(v)
            else:
                sanitized[k] = sanitize_payload(v, debug_trace=False)
        return sanitized
    if isinstance(data, list):
        return [sanitize_payload(item, debug_trace=False) for item in data]
    if isinstance(data, str):
        return _DIGIT_RUN_RE.sub("<num>", data)
    return data


def rotate_temp_files(prefix: str = "", *, keep: int | None = None) -> int:
    """Remove oldest temporary image/trace files beyond the configured limit."""
    settings = get_settings()
    if settings.debug_trace:
        return 0
    limit = settings.max_temp_files if keep is None else keep
    artifacts_dir = settings.temp_dir / "artifacts"
    if not artifacts_dir.exists():
        return 0

    candidates = [
        p
        for p in artifacts_dir.iterdir()
        if p.is_file() and (not prefix or p.name.startswith(prefix))
    ]
    if len(candidates) <= limit:
        return 0

    candidates.sort(key=lambda p: p.stat().st_mtime)
    removed = 0
    for old_file in candidates[: len(candidates) - limit]:
        try:
            old_file.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def write_audit_log(event: str, payload: dict[str, Any] | None = None) -> Path:
    """Append a structured, privacy-safe log entry to the rotating temp log file."""
    settings = get_settings()
    log_path = settings.temp_dir / "actions.jsonl"
    record = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "event": event,
        "data": sanitize_payload(payload or {}, debug_trace=settings.debug_trace),
    }
    line = json.dumps(record, ensure_ascii=False)
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    return log_path


def get_artifacts_dir() -> Path:
    """Return directory for temporary screenshots / SoM overlays."""
    settings = get_settings()
    artifacts = settings.temp_dir / "artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)
    return artifacts
