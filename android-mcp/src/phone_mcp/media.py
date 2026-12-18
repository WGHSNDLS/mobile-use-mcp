"""File, image, and PC-generated audio transfer with Android MediaStore refresh."""

from __future__ import annotations

import mimetypes
import posixpath
import re
from pathlib import Path
from typing import Any

from anyio import to_thread

from .device import run_adb, use_device
from .logger import write_audit_log

_AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".amr"}
_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".heic"}
_VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm"}


def infer_media_type(path: Path, explicit: str = "auto") -> str:
    """Classify local file as audio, image, video, or generic file."""
    exp = explicit.strip().lower()
    if exp in {"audio", "image", "video", "file"}:
        return exp
    ext = path.suffix.lower()
    if ext in _AUDIO_EXTS:
        return "audio"
    if ext in _IMAGE_EXTS:
        return "image"
    if ext in _VIDEO_EXTS:
        return "video"
    return "file"


def default_remote_path(filename: str, media_type: str) -> str:
    """Choose the standard Android shared-storage destination directory by media type."""
    folder_map = {
        "audio": "/sdcard/Music/phone_mcp",
        "image": "/sdcard/Pictures/phone_mcp",
        "video": "/sdcard/Movies/phone_mcp",
        "file": "/sdcard/Download/phone_mcp",
    }
    base = folder_map.get(media_type, "/sdcard/Download/phone_mcp")
    return posixpath.join(base, filename)


def _scan_media_store(serial: str, remote_path: str) -> dict[str, Any]:
    """Trigger MediaStore indexing across Android 9 through Android 15+."""
    # Android 10+ preferred content call
    call_proc = run_adb(
        [
            "shell",
            "content",
            "call",
            "--uri",
            "content://media/external/file",
            "--method",
            "scan_file",
            "--arg",
            remote_path,
        ],
        serial=serial,
        timeout=10.0,
        text=True,
    )
    # Legacy broadcast fallback (still recognized by some OEM media providers)
    bcast_proc = run_adb(
        [
            "shell",
            "am",
            "broadcast",
            "-a",
            "android.intent.action.MEDIA_SCANNER_SCAN_FILE",
            "-d",
            f"file://{remote_path}",
        ],
        serial=serial,
        timeout=8.0,
        text=True,
    )
    return {
        "content_call_ok": call_proc.returncode == 0,
        "broadcast_ok": bcast_proc.returncode == 0,
    }


def _lookup_audio_content_uri(serial: str, remote_path: str) -> str | None:
    """Query MediaStore for a `content://` audio URI so Android 7+ players open without FileUriExposed."""
    escaped = remote_path.replace("'", "''")
    proc = run_adb(
        [
            "shell",
            "content",
            "query",
            "--uri",
            "content://media/external/audio/media",
            "--projection",
            "_id:_data",
            "--where",
            f"_data='{escaped}'",
        ],
        serial=serial,
        timeout=8.0,
        text=True,
    )
    if proc.returncode != 0:
        return None
    m = re.search(r"_id=(\d+)", proc.stdout)
    if not m:
        return None
    return f"content://media/external/audio/media/{m.group(1)}"


def _play_audio_on_device(serial: str, remote_path: str, local_path: Path) -> dict[str, Any]:
    mime, _ = mimetypes.guess_type(local_path.name)
    mime = mime or "audio/*"
    uri = _lookup_audio_content_uri(serial, remote_path) or f"file://{remote_path}"
    proc = run_adb(
        [
            "shell",
            "am",
            "start",
            "-a",
            "android.intent.action.VIEW",
            "-d",
            uri,
            "-t",
            mime,
            "--grant-read-uri-permission",
        ],
        serial=serial,
        timeout=8.0,
        text=True,
    )
    return {
        "attempted": True,
        "uri": uri,
        "mime": mime,
        "ok": proc.returncode == 0 and "Error:" not in proc.stdout,
        "detail": (proc.stdout or proc.stderr).strip(),
    }


async def transfer_device_media(
    *,
    mode: str,
    local_path: str,
    remote_path: str | None = None,
    media_type: str = "auto",
    play: bool = False,
    device_id: str | None = None,
) -> dict[str, Any]:
    """Push files/images/audio to Android (refreshing MediaStore) or pull files to PC."""
    m = mode.strip().lower()
    src_local = Path(local_path).expanduser()

    async with use_device(device_id) as (serial, _dev):
        if m == "push":
            if not src_local.is_file():
                return {"ok": False, "mode": "push", "error": f"本地文件不存在: {src_local}"}

            inferred = infer_media_type(src_local, media_type)
            target_remote = remote_path or default_remote_path(src_local.name, inferred)
            remote_dir = posixpath.dirname(target_remote)

            await to_thread.run_sync(
                lambda: run_adb(["shell", "mkdir", "-p", remote_dir], serial=serial, timeout=8.0)
            )
            push_proc = await to_thread.run_sync(
                lambda: run_adb(["push", str(src_local), target_remote], serial=serial, timeout=60.0)
            )
            if push_proc.returncode != 0:
                return {
                    "ok": False,
                    "mode": "push",
                    "error": f"adb push 失败: {(push_proc.stderr or push_proc.stdout).strip()}",
                }

            scan_res = await to_thread.run_sync(_scan_media_store, serial, target_remote)
            playback_res: dict[str, Any] | None = None
            if play and inferred == "audio":
                playback_res = await to_thread.run_sync(
                    _play_audio_on_device, serial, target_remote, src_local
                )

            write_audit_log(
                "transfer_media",
                {
                    "serial": serial,
                    "mode": "push",
                    "media_type": inferred,
                    "remote_path": target_remote,
                    "play": play,
                },
            )
            res: dict[str, Any] = {
                "ok": True,
                "mode": "push",
                "serial": serial,
                "media_type": inferred,
                "local_path": str(src_local),
                "remote_path": target_remote,
                "size_bytes": src_local.stat().st_size,
                "media_scan": scan_res,
            }
            if playback_res is not None:
                res["playback"] = playback_res
            return res

        if m == "pull":
            if not remote_path:
                return {"ok": False, "mode": "pull", "error": "mode='pull' 需要提供手机端 remote_path。"}
            dest_local = src_local
            dest_local.parent.mkdir(parents=True, exist_ok=True)
            pull_proc = await to_thread.run_sync(
                lambda: run_adb(["pull", remote_path, str(dest_local)], serial=serial, timeout=60.0)
            )
            if pull_proc.returncode != 0:
                return {
                    "ok": False,
                    "mode": "pull",
                    "error": f"adb pull 失败: {(pull_proc.stderr or pull_proc.stdout).strip()}",
                }
            write_audit_log(
                "transfer_media",
                {"serial": serial, "mode": "pull", "remote_path": remote_path},
            )
            return {
                "ok": True,
                "mode": "pull",
                "serial": serial,
                "remote_path": remote_path,
                "local_path": str(dest_local),
                "size_bytes": dest_local.stat().st_size if dest_local.exists() else 0,
            }

        return {"ok": False, "error": f"不支持的传输模式: {mode}。支持: push, pull。"}
