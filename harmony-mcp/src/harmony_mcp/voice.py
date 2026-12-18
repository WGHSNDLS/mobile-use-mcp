"""Hold-to-record (`uinput -T -d/-u`) + PC audio playback helper for HarmonyOS NEXT."""

from __future__ import annotations

import ctypes
import os
import secrets
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from anyio import to_thread

from .actions import _attach_post_observe, _resolve_target, resolve_coordinates
from .guardrails import evaluate_action
from .hdc import collect_device_state, resolve_device_serial, run_hdc, wake_screen
from .logger import write_audit_log
from .observe import UIElement


def _find_ffmpeg() -> str | None:
    env_path = os.environ.get("HARMONY_MCP_FFMPEG_PATH")
    if env_path and Path(env_path).is_file():
        return env_path
    found = shutil.which("ffmpeg")
    if found:
        return found
    if os.name == "nt":
        for cand in (r"C:\ffmpeg\bin\ffmpeg.exe", r"C:\Program Files\ffmpeg\bin\ffmpeg.exe"):
            if Path(cand).is_file():
                return cand
    return None


def _play_wav_winsound(wav_path: Path) -> None:
    import winsound

    winsound.PlaySound(str(wav_path), winsound.SND_FILENAME)


def _play_with_winmm_mci(audio_path: Path) -> None:
    winmm = ctypes.windll.winmm
    alias = f"hmcp_{secrets.token_hex(4)}"

    def _mci(cmd: str) -> int:
        buf = ctypes.create_unicode_buffer(256)
        return int(winmm.mciSendStringW(cmd, buf, len(buf), 0))

    if _mci(f'open "{audio_path}" alias {alias}') != 0:
        raise RuntimeError(f"Windows MCI 打开音频失败: {audio_path}")
    try:
        if _mci(f"play {alias} wait") != 0:
            raise RuntimeError(f"Windows MCI 播放音频失败: {audio_path}")
    finally:
        _mci(f"close {alias}")


def play_local_audio_sync(audio_path: Path) -> dict[str, Any]:
    if not audio_path.is_file():
        raise FileNotFoundError(f"本地音频文件不存在: {audio_path}")
    if os.name != "nt":
        raise RuntimeError("当前本机音频播放辅助仅支持 Windows 宿主。")
    t0 = time.perf_counter()
    if audio_path.suffix.lower() == ".wav":
        _play_wav_winsound(audio_path)
        return {"method": "winsound_wav", "duration_ms": round((time.perf_counter() - t0) * 1000, 1)}
    ffmpeg = _find_ffmpeg()
    if ffmpeg:
        tmp_wav = Path(tempfile.gettempdir()) / f"harmony_mcp_voice_{secrets.token_hex(4)}.wav"
        try:
            proc = subprocess.run(
                [ffmpeg, "-y", "-loglevel", "error", "-i", str(audio_path), "-ac", "1", "-ar", "44100", str(tmp_wav)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30.0,
            )
            if proc.returncode == 0 and tmp_wav.is_file():
                _play_wav_winsound(tmp_wav)
                return {"method": "ffmpeg_to_winsound", "duration_ms": round((time.perf_counter() - t0) * 1000, 1)}
        finally:
            try:
                tmp_wav.unlink(missing_ok=True)
            except OSError:
                pass
    _play_with_winmm_mci(audio_path)
    return {"method": "winmm_mci", "duration_ms": round((time.perf_counter() - t0) * 1000, 1)}


def _hold_and_play_sync(
    serial: str,
    *,
    audio_path: Path,
    ref: str | None,
    text: str | None,
    element_id: str | None,
    x: float | None,
    y: float | None,
    coord_mode: str,
    pre_delay_ms: int,
    post_delay_ms: int,
    confirm_token: str | None,
    observe_after: bool,
    max_elements: int,
) -> dict[str, Any]:
    if not audio_path.is_file():
        return {"ok": False, "action": "hold_and_play_audio", "error": f"本地音频文件不存在: {audio_path}"}

    state = collect_device_state(serial)
    target_el: UIElement | None = None
    if ref or text or element_id:
        target_el = _resolve_target(serial, ref=ref, text=text, element_id=element_id, width=state.width, height=state.height)
        if target_el is None and x is None and y is None:
            return {"ok": False, "action": "hold_and_play_audio", "error": "未找到录音按钮，请先调用 observe。"}

    target_label = target_el.label() if target_el else (text or element_id or "")
    guard = evaluate_action(
        action="hold_and_play_audio",
        bundle=state.current_bundle,
        target_label=target_label,
        input_text=audio_path.name,
        confirm_token=confirm_token,
        is_locked=state.is_locked,
    )
    if not guard.allowed:
        return {"ok": False, "action": "hold_and_play_audio", **guard.to_dict()}

    px, py = (
        target_el.center
        if target_el is not None
        else (
            resolve_coordinates(float(x), float(y), width=state.width, height=state.height, coord_mode=coord_mode)
            if x is not None and y is not None
            else (None, None)
        )
    )
    if px is None or py is None:
        return {"ok": False, "action": "hold_and_play_audio", "error": "需要 ref/text/id 或 x/y 坐标。"}

    if not state.screen_on:
        wake_screen(serial)

    pre_s = min(max(pre_delay_ms, 0), 5000) / 1000.0
    post_s = min(max(post_delay_ms, 0), 5000) / 1000.0

    run_hdc(["shell", "uinput", "-T", "-d", str(px), str(py)], serial=serial)
    try:
        if pre_s > 0:
            time.sleep(pre_s)
        playback = play_local_audio_sync(audio_path)
        if post_s > 0:
            time.sleep(post_s)
    finally:
        run_hdc(["shell", "uinput", "-T", "-u", str(px), str(py)], serial=serial)

    res: dict[str, Any] = {
        "ok": True,
        "action": "hold_and_play_audio",
        "point": [px, py],
        "label": target_label,
        "audio_file": str(audio_path),
        "playback": playback,
    }
    if observe_after:
        _attach_post_observe(serial, res, width=state.width, height=state.height, max_elements=max_elements, settle_s=0.3)
    return res


async def hold_and_play_audio(
    *,
    audio_path: str,
    device_id: str | None = None,
    ref: str | None = None,
    text: str | None = None,
    resource_id: str | None = None,
    x: float | None = None,
    y: float | None = None,
    coord_mode: str = "auto",
    pre_delay_ms: int = 350,
    post_delay_ms: int = 300,
    confirm_token: str | None = None,
    observe_after: bool = False,
    max_elements: int = 80,
) -> dict[str, Any]:
    src = Path(audio_path).expanduser()
    serial = await to_thread.run_sync(resolve_device_serial, device_id)
    res = await to_thread.run_sync(
        lambda: _hold_and_play_sync(
            serial,
            audio_path=src,
            ref=ref,
            text=text,
            element_id=resource_id,
            x=x,
            y=y,
            coord_mode=coord_mode,
            pre_delay_ms=pre_delay_ms,
            post_delay_ms=post_delay_ms,
            confirm_token=confirm_token,
            observe_after=observe_after,
            max_elements=max_elements,
        )
    )
    write_audit_log("hold_and_play_audio", {"serial": serial, "audio_name": src.name, "ok": res.get("ok")})
    return res
