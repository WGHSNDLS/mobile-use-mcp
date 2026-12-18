"""Diagnostic checks tailored for ColorOS, OriginOS, and general Android ADB setups."""

from __future__ import annotations

import time
from typing import Any

from anyio import to_thread

from .device import (
    PhoneMcpDeviceError,
    collect_device_state,
    find_adb_path,
    list_devices,
    run_adb,
    use_device,
)


def _rom_guidance(rom_name: str) -> list[str]:
    if "ColorOS" in rom_name:
        return [
            "OPPO / 一加 / 真我 (ColorOS)：请进入「设置 -> 其他设置 -> 开发者选项」",
            "1. 开启「USB 调试」与「禁止权限监控」（非常关键，否则点击/滑动与输入法切换会被拦截）",
            "2. 如仅充电模式下无法识别，请在连接方式中选择「传输文件 / Android Auto」或开启「仅充电模式下允许 ADB 调试」",
            "3. 如输入中文异常，本工具会优先走 uiautomator2 的 set_text 直设接口，并自动恢复原输入法",
        ]
    if "OriginOS" in rom_name:
        return [
            "vivo / iQOO (OriginOS)：请进入「设置 -> 系统管理 -> 开发者选项」",
            "1. 开启「USB 调试」与「USB 模拟点击」（或「允许通过 ADB 模拟点击与修改权限」）",
            "2. 在后台高耗电设置中允许 ATX / uiautomator2 进程保持运行，避免长任务中途断连",
        ]
    if "HyperOS" in rom_name:
        return [
            "小米 / 红米 (HyperOS / MIUI)：请同时开启「USB 调试」与「USB 调试（安全设置）」",
        ]
    if "HarmonyOS" in rom_name:
        return [
            "华为 / 荣耀 (HarmonyOS / MagicOS)：请开启「仅充电模式下允许 ADB 调试」并关闭连接重置",
        ]
    return ["标准 Android：确认已开启「USB 调试」并完成电脑公钥授权。"]


async def run_doctor(device_id: str | None = None) -> dict[str, Any]:
    """Run non-destructive environment, ROM, permission, and latency checks."""
    report: dict[str, Any] = {
        "healthy": False,
        "adb_path": None,
        "attached_devices": [],
        "selected_device": None,
        "checks": {},
        "rom_guidance": [],
        "warnings": [],
        "blockers": [],
    }

    try:
        adb_path = await to_thread.run_sync(find_adb_path)
        report["adb_path"] = adb_path
        report["checks"]["adb"] = {"ok": True, "path": adb_path}
    except PhoneMcpDeviceError as exc:
        report["checks"]["adb"] = {"ok": False, "error": str(exc)}
        report["blockers"].append(str(exc))
        return report

    try:
        devices = await to_thread.run_sync(list_devices)
        report["attached_devices"] = [d.to_dict() for d in devices]
    except Exception as exc:
        report["blockers"].append(f"读取设备列表失败: {exc}")
        return report

    if not devices:
        msg = "未检测到任何已连接手机。请用 USB 连接手机并开启开发者模式 -> USB 调试。"
        report["checks"]["device_connection"] = {"ok": False, "error": msg}
        report["blockers"].append(msg)
        return report

    try:
        async with use_device(device_id) as (serial, dev):
            state = await to_thread.run_sync(lambda: collect_device_state(serial, dev, include_ime=True))
            report["selected_device"] = state.to_dict()
            report["rom_guidance"] = _rom_guidance(state.rom_name)
            report["checks"]["device_connection"] = {"ok": True, "serial": serial}

            # Screen & Lock check
            if not state.screen_on:
                report["warnings"].append("屏幕当前处于熄屏状态，执行前建议先唤醒亮屏。")
            if state.is_locked:
                report["warnings"].append("设备当前处于锁屏状态，涉及操作时需先由人工解锁。")
            report["checks"]["screen_lock"] = {
                "ok": not state.is_locked,
                "screen_on": state.screen_on,
                "is_locked": state.is_locked,
            }

            # Hierarchy dump latency & availability
            t0 = time.perf_counter()
            try:
                xml_str = await to_thread.run_sync(dev.dump_hierarchy)
                dump_ms = round((time.perf_counter() - t0) * 1000, 1)
                report["checks"]["hierarchy_dump"] = {
                    "ok": bool(xml_str and "<hierarchy" in xml_str),
                    "latency_ms": dump_ms,
                    "bytes": len(xml_str.encode("utf-8")) if xml_str else 0,
                }
            except Exception as exc:
                report["checks"]["hierarchy_dump"] = {"ok": False, "error": str(exc)}
                report["blockers"].append(f"控件树读取失败: {exc}")

            # Screenshot capability check
            t1 = time.perf_counter()
            sc_proc = await to_thread.run_sync(
                lambda: run_adb(["exec-out", "screencap", "-p"], serial=serial, timeout=8.0, text=False)
            )
            sc_ms = round((time.perf_counter() - t1) * 1000, 1)
            sc_ok = sc_proc.returncode == 0 and bool(sc_proc.stdout) and sc_proc.stdout.startswith(b"\x89PNG")
            report["checks"]["screencap"] = {
                "ok": sc_ok,
                "latency_ms": sc_ms,
                "bytes": len(sc_proc.stdout or b""),
            }
            if not sc_ok:
                report["warnings"].append(
                    "截屏返回异常或当前处于 FLAG_SECURE 受保护页面（支付/银行/密码框）。"
                )

            # Input method & non-destructive injection permission check
            ime_proc = await to_thread.run_sync(
                lambda: run_adb(["shell", "ime", "list", "-s"], serial=serial, timeout=5.0, text=True)
            )
            imes = [line.strip() for line in ime_proc.stdout.splitlines() if line.strip()] if ime_proc.returncode == 0 else []
            # Probe harmless keyevent (KEYCODE_UNKNOWN = 0) to detect INJECT_EVENTS permission blocks on ColorOS/OriginOS
            inject_proc = await to_thread.run_sync(
                lambda: run_adb(["shell", "input", "keyevent", "0"], serial=serial, timeout=5.0, text=True)
            )
            inject_stderr = (inject_proc.stderr or "") + (inject_proc.stdout or "")
            inject_ok = inject_proc.returncode == 0 and "SecurityException" not in inject_stderr
            report["checks"]["input_injection"] = {
                "ok": inject_ok,
                "current_ime": state.current_ime,
                "installed_imes": imes,
                "detail": inject_stderr.strip() or "ok",
            }
            if not inject_ok:
                msg = (
                    f"模拟输入权限被系统拦截 ({state.rom_name})。"
                    "请在开发者选项中开启「禁止权限监控」(ColorOS) 或「USB 模拟点击」(OriginOS)。"
                )
                report["blockers"].append(msg)

            # Notification access probe
            notif_proc = await to_thread.run_sync(
                lambda: run_adb(
                    ["shell", "dumpsys", "notification", "--noredact"],
                    serial=serial,
                    timeout=6.0,
                    text=True,
                )
            )
            notif_ok = notif_proc.returncode == 0 and "NotificationRecord" in notif_proc.stdout
            report["checks"]["notifications"] = {
                "ok": notif_proc.returncode == 0,
                "records_visible": notif_ok,
            }

            report["healthy"] = len(report["blockers"]) == 0
            return report
    except PhoneMcpDeviceError as exc:
        report["checks"]["device_connection"] = {"ok": False, "error": str(exc)}
        report["blockers"].append(str(exc))
        return report
