"""File transfer between PC and HarmonyOS NEXT device via `hdc file send/recv`."""

from __future__ import annotations

import posixpath
from pathlib import Path
from typing import Any

from anyio import to_thread

from .hdc import resolve_device_serial, run_hdc
from .logger import write_audit_log


def default_remote_path(filename: str) -> str:
    return posixpath.join("/data/local/tmp/harmony_mcp", filename)


async def transfer_device_media(
    *,
    mode: str,
    local_path: str,
    remote_path: str | None = None,
    device_id: str | None = None,
) -> dict[str, Any]:
    m = mode.strip().lower()
    src = Path(local_path).expanduser()
    serial = await to_thread.run_sync(resolve_device_serial, device_id)

    if m == "push":
        if not src.is_file():
            return {"ok": False, "mode": "push", "error": f"本地文件不存在: {src}"}
        target = remote_path or default_remote_path(src.name)
        remote_dir = posixpath.dirname(target)
        await to_thread.run_sync(lambda: run_hdc(["shell", "mkdir", "-p", remote_dir], serial=serial))
        proc = await to_thread.run_sync(lambda: run_hdc(["file", "send", str(src), target], serial=serial, timeout=60.0))
        ok = proc.returncode == 0
        write_audit_log("transfer_media", {"serial": serial, "mode": "push", "remote_path": target, "ok": ok})
        return {
            "ok": ok,
            "mode": "push",
            "serial": serial,
            "local_path": str(src),
            "remote_path": target,
            "note": "HarmonyOS NEXT 对相册/媒体库有严格沙箱隔离；默认推送到 /data/local/tmp/harmony_mcp，如需写入用户公共目录请指定对应路径。",
            "detail": (proc.stdout or proc.stderr).strip(),
        }

    if m == "pull":
        if not remote_path:
            return {"ok": False, "mode": "pull", "error": "mode='pull' 需要提供设备端 remote_path。"}
        src.parent.mkdir(parents=True, exist_ok=True)
        proc = await to_thread.run_sync(lambda: run_hdc(["file", "recv", remote_path, str(src)], serial=serial, timeout=60.0))
        ok = proc.returncode == 0
        write_audit_log("transfer_media", {"serial": serial, "mode": "pull", "remote_path": remote_path, "ok": ok})
        return {"ok": ok, "mode": "pull", "serial": serial, "remote_path": remote_path, "local_path": str(src)}

    return {"ok": False, "error": f"不支持的传输模式: {mode}。支持: push, pull。"}
