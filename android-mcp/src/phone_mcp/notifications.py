"""Notification bar parsing and OTP/verification code extraction."""

from __future__ import annotations

import re
from typing import Any

from anyio import to_thread

from .apps import get_app_alias
from .device import run_adb, use_device
from .logger import write_audit_log

_RECORD_SPLIT_RE = re.compile(r"(?m)^\s*NotificationRecord\(")
_PKG_RE = re.compile(r"pkg=([^\s\)]+)")
_POST_TIME_RE = re.compile(r"postTime=(\d+)")
_EXTRA_LINE_RE = re.compile(r"^\s*(android\.(?:title|text|bigText|subText))=String\s+\((.*)\)\s*$")
_EXTRA_GENERIC_RE = re.compile(r"^\s*(android\.(?:title|text|bigText|subText))=(.+?)\s*$")

_OTP_PATTERNS = [
    re.compile(
        r"(?:验证码|校验码|动态码|确认码|安全码|登录码|verification\s*code|otp|pin|code)"
        r"[^\d\n]{0,16}(\d{4,8})\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(\d{4,8})\b[^\n]{0,16}(?:为您的验证码|是您的验证码|用于登录|用于验证|within\s+\d+\s+min)",
        re.IGNORECASE,
    ),
]


def extract_verification_codes(text: str) -> list[str]:
    """Extract likely 4-8 digit OTP/verification codes from notification text."""
    if not text:
        return []
    found: list[str] = []
    for pattern in _OTP_PATTERNS:
        for match in pattern.finditer(text):
            code = match.group(1)
            if code not in found:
                found.append(code)
    return found


def parse_dumpsys_notifications(raw_output: str, *, limit: int = 20) -> list[dict[str, Any]]:
    """Parse `dumpsys notification` text into deduplicated notification records."""
    if not raw_output:
        return []

    blocks = _RECORD_SPLIT_RE.split(raw_output)
    records: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()

    for block in blocks[1:]:
        pkg_match = _PKG_RE.search(block)
        pkg = pkg_match.group(1) if pkg_match else "unknown"
        post_match = _POST_TIME_RE.search(block)
        post_time = int(post_match.group(1)) if post_match else None

        fields: dict[str, str] = {}
        for line in block.splitlines():
            m = _EXTRA_LINE_RE.match(line) or _EXTRA_GENERIC_RE.match(line)
            if not m:
                continue
            key, val = m.group(1), m.group(2).strip()
            if val in {"null", "None", ""}:
                continue
            # Strip trailing String(...) wrapper metadata if present
            if val.startswith("String (") and val.endswith(")"):
                val = val[8:-1]
            fields[key] = val

        title = fields.get("android.title", "")
        body = fields.get("android.bigText") or fields.get("android.text") or ""
        subtext = fields.get("android.subText", "")
        if not title and not body:
            continue

        dedup_key = (pkg, title, body)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        codes = extract_verification_codes(f"{title} {body}")
        entry: dict[str, Any] = {
            "package": pkg,
            "app": get_app_alias(pkg) or pkg,
            "title": title,
            "text": body,
        }
        if subtext:
            entry["subtext"] = subtext
        if post_time:
            entry["post_time"] = post_time
        if codes:
            entry["codes"] = codes
        records.append(entry)
        if len(records) >= limit:
            break

    return records


async def read_notifications(
    *,
    device_id: str | None = None,
    extract_codes: bool = True,
    package_filter: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """Read current status bar notifications and extract any OTP verification codes."""
    async with use_device(device_id) as (serial, _dev):
        proc = await to_thread.run_sync(
            lambda: run_adb(
                ["shell", "dumpsys", "notification", "--noredact"],
                serial=serial,
                timeout=8.0,
                text=True,
            )
        )
        if proc.returncode != 0 or "NotificationRecord" not in proc.stdout:
            proc = await to_thread.run_sync(
                lambda: run_adb(
                    ["shell", "dumpsys", "notification"],
                    serial=serial,
                    timeout=8.0,
                    text=True,
                )
            )

        items = parse_dumpsys_notifications(proc.stdout or "", limit=max(limit, 1))
        if package_filter:
            kw = package_filter.strip().lower()
            items = [
                item
                for item in items
                if kw in item["package"].lower() or kw in item["app"].lower()
            ]

        codes_summary: list[dict[str, Any]] = []
        if extract_codes:
            for item in items:
                for code in item.get("codes", []):
                    codes_summary.append(
                        {
                            "code": code,
                            "package": item["package"],
                            "app": item["app"],
                            "title": item["title"],
                            "text": item["text"],
                        }
                    )

        write_audit_log(
            "get_notifications",
            {
                "serial": serial,
                "count": len(items),
                "codes_found": len(codes_summary),
            },
        )
        return {
            "ok": proc.returncode == 0,
            "serial": serial,
            "count": len(items),
            "verification_codes": codes_summary,
            "notifications": items,
        }
