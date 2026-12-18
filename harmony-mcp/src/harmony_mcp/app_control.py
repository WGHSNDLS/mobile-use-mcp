"""HarmonyOS NEXT application lifecycle, DeepLink routing, and screen wake."""

from __future__ import annotations

from typing import Any

from anyio import to_thread

from .apps import get_app_alias, resolve_bundle_ability
from .hdc import collect_device_state, get_foreground_ability, resolve_device_serial, run_hdc, wake_screen
from .logger import write_audit_log


def _list_bundles(serial: str) -> list[dict[str, Any]]:
    proc = run_hdc(["shell", "bm", "dump", "-a"], serial=serial, timeout=10.0, text=True)
    if proc.returncode != 0:
        return []
    apps: list[dict[str, Any]] = []
    for raw in proc.stdout.splitlines():
        line = raw.strip()
        if not line or line.startswith("ID:") or " " in line or "." not in line:
            continue
        item: dict[str, Any] = {"bundle": line}
        alias = get_app_alias(line)
        if alias:
            item["alias"] = alias
        apps.append(item)
    return apps


async def control_app(
    *,
    action: str,
    target: str | None = None,
    device_id: str | None = None,
) -> dict[str, Any]:
    act = action.strip().lower()
    serial = await to_thread.run_sync(resolve_device_serial, device_id)

    if act == "wake":
        ok = await to_thread.run_sync(wake_screen, serial)
        state = await to_thread.run_sync(collect_device_state, serial)
        res: dict[str, Any] = {"ok": ok, "action": "wake", "screen_on": state.screen_on, "is_locked": state.is_locked}
        if state.is_locked:
            res["status"] = "needs_human_takeover"
            res["reason"] = "屏幕已亮起，但设备仍处于锁屏状态，请人工解锁后继续。"
        return res

    if act == "current":
        bundle, ability = await to_thread.run_sync(get_foreground_ability, serial)
        return {"ok": True, "action": "current", "bundle": bundle, "ability": ability, "alias": get_app_alias(bundle) if bundle else None}

    if act == "list":
        apps = await to_thread.run_sync(_list_bundles, serial)
        if target:
            kw = target.strip().lower()
            apps = [a for a in apps if kw in a["bundle"].lower() or kw in (a.get("alias") or "").lower()]
        return {"ok": True, "action": "list", "count": len(apps), "apps": apps}

    if act == "open_url":
        if not target:
            return {"ok": False, "action": "open_url", "error": "open_url 需要提供 URL 或 DeepLink。"}
        state = await to_thread.run_sync(collect_device_state, serial)
        if state.is_locked:
            return {"ok": False, "action": "open_url", "status": "needs_human_takeover", "reason": "设备锁屏中，请人工解锁。"}
        proc = await to_thread.run_sync(
            lambda: run_hdc(["shell", "aa", "start", "-a", "ohos.want.action.viewData", "-U", target], serial=serial)
        )
        return {"ok": proc.returncode == 0, "action": "open_url", "url": target, "detail": (proc.stdout or proc.stderr).strip()}

    if act in {"launch", "start", "stop"}:
        if not target:
            return {"ok": False, "action": act, "error": f"{act} 需要应用名称或 bundle 名。"}
        resolved = resolve_bundle_ability(target)
        if resolved is None:
            return {"ok": False, "action": act, "error": f"未识别的应用 {target!r}，请传入完整 bundle 名或先用 action='list' 查询。"}
        bundle, ability = resolved
        if act in {"launch", "start"}:
            state = await to_thread.run_sync(collect_device_state, serial)
            if state.is_locked:
                return {"ok": False, "action": "launch", "bundle": bundle, "status": "needs_human_takeover", "reason": "设备锁屏中，请人工解锁。"}
            if not state.screen_on:
                await to_thread.run_sync(wake_screen, serial)
            proc = await to_thread.run_sync(
                lambda: run_hdc(["shell", "aa", "start", "-b", bundle, "-a", ability], serial=serial)
            )
            write_audit_log("app_control", {"serial": serial, "action": "launch", "bundle": bundle})
            return {"ok": proc.returncode == 0, "action": "launch", "bundle": bundle, "ability": ability, "detail": (proc.stdout or proc.stderr).strip()}

        proc = await to_thread.run_sync(lambda: run_hdc(["shell", "aa", "force-stop", bundle], serial=serial))
        write_audit_log("app_control", {"serial": serial, "action": "stop", "bundle": bundle})
        return {"ok": proc.returncode == 0, "action": "stop", "bundle": bundle}

    return {"ok": False, "error": f"不支持的 app_control action: {action}。"}
