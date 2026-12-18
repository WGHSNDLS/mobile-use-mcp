"""Application lifecycle, DeepLink routing, and screen wake controls."""

from __future__ import annotations

from typing import Any

from anyio import to_thread

from .apps import get_app_alias, resolve_package_name
from .device import collect_device_state, run_adb, use_device, wake_screen
from .logger import write_audit_log


def _list_installed_third_party(serial: str) -> list[dict[str, Any]]:
    proc = run_adb(["shell", "pm", "list", "packages", "-3"], serial=serial, timeout=10.0, text=True)
    if proc.returncode != 0:
        return []
    items: list[dict[str, Any]] = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if line.startswith("package:"):
            pkg = line.split(":", 1)[1].strip()
            alias = get_app_alias(pkg)
            entry: dict[str, Any] = {"package": pkg}
            if alias:
                entry["alias"] = alias
            items.append(entry)
    return items


async def control_app(
    *,
    action: str,
    target: str | None = None,
    device_id: str | None = None,
) -> dict[str, Any]:
    """Launch/stop/inspect apps, open DeepLinks/URLs, or wake screen."""
    act = action.strip().lower()

    async with use_device(device_id) as (serial, dev):
        if act == "wake":
            ok = await to_thread.run_sync(wake_screen, serial, dev)
            state = await to_thread.run_sync(collect_device_state, serial, dev)
            res = {
                "ok": ok,
                "action": "wake",
                "screen_on": state.screen_on,
                "is_locked": state.is_locked,
            }
            if state.is_locked:
                res["status"] = "needs_human_takeover"
                res["reason"] = "屏幕已亮起，但设备仍处于锁屏状态，请人工解锁后继续。"
            write_audit_log("app_control", {"serial": serial, "action": "wake", "ok": ok})
            return res

        if act == "current":
            cur = await to_thread.run_sync(dev.app_current)
            pkg = cur.get("package")
            return {
                "ok": True,
                "action": "current",
                "package": pkg,
                "activity": cur.get("activity"),
                "alias": get_app_alias(pkg) if pkg else None,
            }

        if act == "list":
            apps = await to_thread.run_sync(_list_installed_third_party, serial)
            if target:
                kw = target.strip().lower()
                apps = [
                    a
                    for a in apps
                    if kw in a["package"].lower() or kw in (a.get("alias") or "").lower()
                ]
            return {"ok": True, "action": "list", "count": len(apps), "apps": apps}

        if act == "open_url":
            if not target:
                return {"ok": False, "action": "open_url", "error": "open_url 需要提供 URL 或 DeepLink。"}
            state = await to_thread.run_sync(collect_device_state, serial, dev)
            if state.is_locked:
                return {
                    "ok": False,
                    "action": "open_url",
                    "status": "needs_human_takeover",
                    "reason": "设备处于锁屏状态，请人工解锁后再打开链接。",
                }
            if not state.screen_on:
                await to_thread.run_sync(wake_screen, serial, dev)
            proc = await to_thread.run_sync(
                lambda: run_adb(
                    ["shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", target],
                    serial=serial,
                    timeout=10.0,
                    text=True,
                )
            )
            ok = proc.returncode == 0 and "Error:" not in proc.stdout
            write_audit_log("app_control", {"serial": serial, "action": "open_url", "ok": ok})
            return {
                "ok": ok,
                "action": "open_url",
                "url": target,
                "detail": (proc.stdout or proc.stderr).strip(),
            }

        if act in {"launch", "start", "stop"}:
            if not target:
                return {"ok": False, "action": act, "error": f"{act} 需要提供应用名称或包名。"}
            pkg = resolve_package_name(target)
            if pkg is None:
                # Search installed packages by substring
                installed = await to_thread.run_sync(_list_installed_third_party, serial)
                kw = target.strip().lower()
                matches = [a["package"] for a in installed if kw in a["package"].lower()]
                if len(matches) == 1:
                    pkg = matches[0]
                elif len(matches) > 1:
                    return {
                        "ok": False,
                        "action": act,
                        "error": f"匹配到多个包名，请明确指定: {matches[:8]}",
                    }
            if not pkg:
                return {
                    "ok": False,
                    "action": act,
                    "error": f"未识别的应用名称 {target!r}，请传入完整包名或先用 action='list' 查询。",
                }

            if act in {"launch", "start"}:
                state = await to_thread.run_sync(collect_device_state, serial, dev)
                if state.is_locked:
                    return {
                        "ok": False,
                        "action": "launch",
                        "package": pkg,
                        "status": "needs_human_takeover",
                        "reason": "设备处于锁屏状态，请人工解锁后再启动应用。",
                    }
                if not state.screen_on:
                    await to_thread.run_sync(wake_screen, serial, dev)
                await to_thread.run_sync(lambda: dev.app_start(pkg))
                write_audit_log("app_control", {"serial": serial, "action": "launch", "package": pkg})
                return {"ok": True, "action": "launch", "package": pkg, "alias": get_app_alias(pkg)}

            await to_thread.run_sync(lambda: dev.app_stop(pkg))
            write_audit_log("app_control", {"serial": serial, "action": "stop", "package": pkg})
            return {"ok": True, "action": "stop", "package": pkg}

        return {
            "ok": False,
            "error": f"不支持的 app_control action: {action}。支持: launch, stop, list, current, open_url, wake。",
        }
