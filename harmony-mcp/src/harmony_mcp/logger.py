"""Redacted audit logging and rotating temporary artifacts for harmony-mcp."""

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
    if not value:
        return ""
    return f"<redacted len={len(value)}>" if keep_len else "<redacted>"


def sanitize_payload(data: Any, *, debug_trace: bool = False) -> Any:
    if debug_trace:
        return data
    if isinstance(data, dict):
        return {
            k: redact_text(v) if str(k).lower() in _SENSITIVE_KEYS and isinstance(v, str) else sanitize_payload(v)
            for k, v in data.items()
        }
    if isinstance(data, list):
        return [sanitize_payload(item) for item in data]
    if isinstance(data, str):
        return _DIGIT_RUN_RE.sub("<num>", data)
    return data


def get_artifacts_dir() -> Path:
    artifacts = get_settings().temp_dir / "artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)
    return artifacts


def rotate_temp_files(prefix: str = "", *, keep: int | None = None) -> int:
    settings = get_settings()
    if settings.debug_trace:
        return 0
    limit = settings.max_temp_files if keep is None else keep
    artifacts_dir = settings.temp_dir / "artifacts"
    if not artifacts_dir.exists():
        return 0
    files = [p for p in artifacts_dir.iterdir() if p.is_file() and (not prefix or p.name.startswith(prefix))]
    if len(files) <= limit:
        return 0
    files.sort(key=lambda p: p.stat().st_mtime)
    removed = 0
    for old_file in files[: len(files) - limit]:
        try:
            old_file.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def write_audit_log(event: str, payload: dict[str, Any] | None = None) -> Path:
    settings = get_settings()
    log_path = settings.temp_dir / "actions.jsonl"
    record = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "event": event,
        "data": sanitize_payload(payload or {}, debug_trace=settings.debug_trace),
    }
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    return log_path
