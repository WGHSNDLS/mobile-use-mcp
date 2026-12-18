"""Diagnostic checks for HarmonyOS NEXT (`hdc`, `uitest`, `snapshot_display`)."""

from __future__ import annotations

import time
from typing import Any

from anyio import to_thread

from .hdc import HarmonyDeviceError, collect_device_state, find_hdc_path, list_devices, resolve_device_serial, run_hdc
from .observe import dump_layout_json


async def run_doctor(device_id: str | None = None) -> dict[str, Any]:
    report: dict[str, Any] = {
        "healthy": False,
        "platform": "harmonyos_next",
        "hdc_path": None,
        "attached_devices": [],
        "selected_device": None,
        "checks": {},
        "guidance": [
            "HarmonyOS NEXT (5+)：进入「设置 -> 关于本机」连续点击软件版本开启开发者模式",
            "1. 进入「系统 -> 开发者选项」开启「USB 调试」并信任此电脑",
            "2. 安装 DevEco Studio 或 Command Line Tools，确保 hdc.exe 在 PATH 或 HARMONY_MCP_HDC_PATH 中",
            "3. 如为 HarmonyOS 2/3/4（兼容安卓版），请直接使用根目录的 Android 版 phone-mcp",
        ],
        "warnings": [],
        "blockers": [],
    }

    try:
        hdc_path = await to_thread.run_sync(find_hdc_path)
        report["hdc_path"] = hdc_path
        report["checks"]["hdc"] = {"ok": True, "path": hdc_path}
    except HarmonyDeviceError as exc:
        report["checks"]["hdc"] = {"ok": False, "error": str(exc)}
        report["blockers"].append(str(exc))
        return report

    try:
        devices = await to_thread.run_sync(list_devices)
        report["attached_devices"] = [d.to_dict() for d in devices]
        serial = await to_thread.run_sync(resolve_device_serial, device_id)
    except HarmonyDeviceError as exc:
        report["checks"]["device_connection"] = {"ok": False, "error": str(exc)}
        report["blockers"].append(str(exc))
        return report

    state = await to_thread.run_sync(collect_device_state, serial)
    report["selected_device"] = state.to_dict()
    report["checks"]["device_connection"] = {"ok": True, "serial": serial}
    report["checks"]["screen_lock"] = {"ok": not state.is_locked, "screen_on": state.screen_on, "is_locked": state.is_locked}
    if state.is_locked:
        report["warnings"].append("设备处于锁屏状态，操作前需人工解锁。")

    t0 = time.perf_counter()
    layout = await to_thread.run_sync(dump_layout_json, serial)
    dump_ms = round((time.perf_counter() - t0) * 1000, 1)
    layout_ok = bool(layout)
    report["checks"]["uitest_dumpLayout"] = {"ok": layout_ok, "latency_ms": dump_ms}
    if not layout_ok:
        report["blockers"].append("uitest dumpLayout 执行失败，请确认设备已解锁并允许 USB 调试。")

    t1 = time.perf_counter()
    snap = await to_thread.run_sync(
        lambda: run_hdc(["shell", "snapshot_display", "-f", "/data/local/tmp/harmony_mcp_doctor.jpeg"], serial=serial)
    )
    report["checks"]["snapshot_display"] = {
        "ok": snap.returncode == 0,
        "latency_ms": round((time.perf_counter() - t1) * 1000, 1),
    }

    report["healthy"] = len(report["blockers"]) == 0
    return report
