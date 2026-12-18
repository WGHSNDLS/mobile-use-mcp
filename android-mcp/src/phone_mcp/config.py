"""Runtime configuration for phone-mcp."""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _default_temp_dir() -> Path:
    custom = os.environ.get("PHONE_MCP_TEMP_DIR")
    if custom:
        return Path(custom)
    return Path(tempfile.gettempdir()) / "phone_mcp"


@dataclass(slots=True)
class Settings:
    """Process-wide configuration loaded from environment variables."""

    adb_path: str | None = field(
        default_factory=lambda: os.environ.get("PHONE_MCP_ADB_PATH") or None
    )
    default_device: str | None = field(
        default_factory=lambda: os.environ.get("PHONE_MCP_DEFAULT_DEVICE") or None
    )
    temp_dir: Path = field(default_factory=_default_temp_dir)
    debug_trace: bool = field(
        default_factory=lambda: _env_bool("PHONE_MCP_DEBUG_TRACE", False)
    )
    guardrails_enabled: bool = field(
        default_factory=lambda: _env_bool("PHONE_MCP_GUARDRAILS", True)
    )
    max_temp_files: int = field(
        default_factory=lambda: int(os.environ.get("PHONE_MCP_MAX_TEMP_FILES", "40"))
    )
    action_timeout: float = field(
        default_factory=lambda: float(os.environ.get("PHONE_MCP_ACTION_TIMEOUT", "10.0"))
    )
    confirmation_ttl_seconds: int = field(
        default_factory=lambda: int(os.environ.get("PHONE_MCP_CONFIRM_TTL", "180"))
    )


_settings: Settings | None = None


def get_settings() -> Settings:
    """Return cached runtime settings, creating temp directories on demand."""
    global _settings
    if _settings is None:
        _settings = Settings()
    _settings.temp_dir.mkdir(parents=True, exist_ok=True)
    return _settings


def reset_settings() -> None:
    """Reset cached settings (primarily for tests)."""
    global _settings
    _settings = None
