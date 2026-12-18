"""Bidirectional clipboard synchronization between PC and Android device."""

from __future__ import annotations

import os
import subprocess
from typing import Any

from anyio import to_thread

from .device import use_device
from .logger import write_audit_log


def _read_pc_clipboard() -> str:
    if os.name == "nt":
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5.0,
        )
        if proc.returncode == 0:
            return proc.stdout.rstrip("\r\n")
    raise RuntimeError("当前平台暂不支持自动读取电脑剪贴板，请改用 mode='write' 直接传入 text。")


def _write_pc_clipboard(text: str) -> None:
    if os.name == "nt":
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "[Console]::InputEncoding=[System.Text.Encoding]::UTF8; Set-Clipboard -Value ([Console]::In.ReadToEnd())",
            ],
            input=text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=5.0,
        )
        if proc.returncode == 0:
            return
    raise RuntimeError("写入电脑剪贴板失败。")


async def sync_device_clipboard(
    *,
    mode: str = "read",
    text: str | None = None,
    device_id: str | None = None,
) -> dict[str, Any]:
    """Read, write, or synchronize clipboard content between PC and phone."""
    m = mode.strip().lower()
    async with use_device(device_id) as (serial, dev):
        if m == "read":
            phone_val = await to_thread.run_sync(lambda: dev.clipboard)
            write_audit_log("sync_clipboard", {"serial": serial, "mode": "read", "clipboard": phone_val or ""})
            return {"ok": True, "mode": "read", "serial": serial, "text": phone_val}

        if m == "write":
            if text is None:
                return {"ok": False, "mode": "write", "error": "mode='write' 需要提供 text 参数。"}
            await to_thread.run_sync(dev.set_clipboard, text)
            write_audit_log("sync_clipboard", {"serial": serial, "mode": "write", "clipboard": text})
            return {"ok": True, "mode": "write", "serial": serial, "length": len(text)}

        if m == "pc_to_phone":
            pc_text = text if text is not None else await to_thread.run_sync(_read_pc_clipboard)
            await to_thread.run_sync(dev.set_clipboard, pc_text)
            write_audit_log("sync_clipboard", {"serial": serial, "mode": "pc_to_phone", "clipboard": pc_text})
            return {
                "ok": True,
                "mode": "pc_to_phone",
                "serial": serial,
                "length": len(pc_text),
                "text": pc_text,
            }

        if m == "phone_to_pc":
            phone_val = await to_thread.run_sync(lambda: dev.clipboard)
            if phone_val is None:
                return {
                    "ok": False,
                    "mode": "phone_to_pc",
                    "error": "手机剪贴板为空，或被 Android 10+ 后台剪贴板权限拦截。",
                }
            await to_thread.run_sync(_write_pc_clipboard, phone_val)
            write_audit_log("sync_clipboard", {"serial": serial, "mode": "phone_to_pc", "clipboard": phone_val})
            return {
                "ok": True,
                "mode": "phone_to_pc",
                "serial": serial,
                "length": len(phone_val),
                "text": phone_val,
            }

        return {
            "ok": False,
            "error": f"不支持的剪贴板模式: {mode}。支持: read, write, pc_to_phone, phone_to_pc。",
        }
