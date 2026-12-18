"""Single and batched HarmonyOS NEXT actions via `uitest uiInput`."""

from __future__ import annotations

import shlex
import time
from typing import Any

from anyio import to_thread

from .guardrails import evaluate_action
from .hdc import collect_device_state, get_foreground_ability, resolve_device_serial, run_hdc, wake_screen
from .logger import write_audit_log
from .observe import UIElement, capture_elements_sync, get_cached_element

_KEY_MAP: dict[str, str] = {
    "home": "Home",
    "back": "Back",
    "power": "Power",
    "enter": "2054",
    "volume_up": "16",
    "volume_down": "17",
    "del": "2055",
    "delete": "2055",
    "backspace": "2055",
}


def resolve_coordinates(
    x: float,
    y: float,
    *,
    width: int,
    height: int,
    coord_mode: str = "auto",
) -> tuple[int, int]:
    w, h = max(width, 1), max(height, 1)
    mode = coord_mode.lower()
    if mode == "pixel":
        return int(round(x)), int(round(y))
    if mode == "norm":
        if 0.0 <= x <= 1.0 and 0.0 <= y <= 1.0:
            return int(round(x * w)), int(round(y * h))
        return int(round(x * w / 1000.0)), int(round(y * h / 1000.0))
    if 0.0 < x <= 1.0 and 0.0 < y <= 1.0:
        return int(round(x * w)), int(round(y * h))
    return int(round(x)), int(round(y))


def _resolve_target(
    serial: str,
    *,
    ref: str | None = None,
    text: str | None = None,
    element_id: str | None = None,
    width: int = 1260,
    height: int = 2720,
) -> UIElement | None:
    if ref:
        cached = get_cached_element(serial, ref)
        if cached is not None:
            return cached

    if ref or text or element_id:
        elements = capture_elements_sync(serial, screen_width=width, screen_height=height)
        if ref:
            for el in elements:
                if el.ref == ref:
                    return el
        if element_id:
            for el in elements:
                if el.element_id == element_id:
                    return el
        if text:
            for el in elements:
                if el.text == text or el.description == text:
                    return el
            for el in elements:
                if text in el.text or text in el.description:
                    return el
    return None


def _attach_post_observe(serial: str, res: dict[str, Any], *, width: int, height: int, max_elements: int, settle_s: float) -> None:
    if not res.get("ok"):
        return
    if settle_s > 0:
        time.sleep(settle_s)
    bundle, ability = get_foreground_ability(serial)
    elements = capture_elements_sync(serial, screen_width=width, screen_height=height, max_elements=max_elements)
    res["post_observe"] = {
        "current_bundle": bundle,
        "current_ability": ability,
        "element_count": len(elements),
        "elements": [el.to_compact_dict() for el in elements],
    }


def _execute_single_sync(serial: str, params: dict[str, Any]) -> tuple[dict[str, Any], int, int]:
    state = collect_device_state(serial)
    raw_action = str(params.get("action") or "").strip().lower()
    aliases = {"input": "type_text", "type": "type_text", "scroll_to": "scroll_find", "keyevent": "key", "press": "key"}
    action = aliases.get(raw_action, raw_action)
    if not action:
        return {"ok": False, "error": "缺少 action 参数。"}, state.width, state.height

    if action == "wait":
        sec = min(max(float(params.get("seconds", 1.0)), 0.05), 30.0)
        time.sleep(sec)
        return {"ok": True, "action": "wait", "seconds": sec}, state.width, state.height

    if action == "key" and str(params.get("key") or "").lower() == "wakeup":
        wake_screen(serial)
        return {"ok": True, "action": "key", "key": "wakeup"}, state.width, state.height

    ref = params.get("ref")
    target_text = params.get("text")
    element_id = params.get("resource_id") or params.get("element_id")
    x = params.get("x")
    y = params.get("y")
    coord_mode = str(params.get("coord_mode") or "auto")
    input_value = params.get("input_text")
    confirm_token = params.get("confirm_token")

    target_el: UIElement | None = None
    if ref or target_text or element_id:
        target_el = _resolve_target(
            serial, ref=ref, text=target_text, element_id=element_id, width=state.width, height=state.height
        )
        if target_el is None and x is None and y is None and action in {"tap", "long_press", "double_tap"}:
            return (
                {"ok": False, "action": action, "error": f"未找到目标元素 (ref={ref}, text={target_text}, id={element_id})。"},
                state.width,
                state.height,
            )

    target_label = target_el.label() if target_el else (target_text or element_id or "")
    guard = evaluate_action(
        action=action,
        bundle=state.current_bundle,
        target_label=target_label,
        input_text=input_value if action == "type_text" else params.get("key"),
        confirm_token=confirm_token,
        is_locked=state.is_locked,
    )
    if not guard.allowed:
        return {"ok": False, "action": action, **guard.to_dict()}, state.width, state.height

    if not state.screen_on:
        wake_screen(serial)

    px: int | None = None
    py: int | None = None
    if target_el is not None:
        px, py = target_el.center
    elif x is not None and y is not None:
        px, py = resolve_coordinates(float(x), float(y), width=state.width, height=state.height, coord_mode=coord_mode)

    if action == "tap":
        if px is None or py is None:
            return {"ok": False, "action": action, "error": "tap 需要 ref/text/id 或 x/y 坐标。"}, state.width, state.height
        proc = run_hdc(["shell", "uitest", "uiInput", "click", str(px), str(py)], serial=serial)
        return {"ok": proc.returncode == 0, "action": "tap", "point": [px, py], "label": target_label}, state.width, state.height

    if action == "double_tap":
        if px is None or py is None:
            return {"ok": False, "action": action, "error": "double_tap 需要目标位置。"}, state.width, state.height
        proc = run_hdc(["shell", "uitest", "uiInput", "doubleClick", str(px), str(py)], serial=serial)
        return {"ok": proc.returncode == 0, "action": "double_tap", "point": [px, py], "label": target_label}, state.width, state.height

    if action == "long_press":
        if px is None or py is None:
            return {"ok": False, "action": action, "error": "long_press 需要目标位置。"}, state.width, state.height
        proc = run_hdc(["shell", "uitest", "uiInput", "longClick", str(px), str(py)], serial=serial)
        return {"ok": proc.returncode == 0, "action": "long_press", "point": [px, py]}, state.width, state.height

    if action == "swipe":
        w, h = state.width, state.height
        speed = int(params.get("speed", 1200))
        direction = str(params.get("direction") or "").lower()
        sx, sy, ex, ey = params.get("start_x"), params.get("start_y"), params.get("end_x"), params.get("end_y")
        if None not in (sx, sy, ex, ey):
            p1 = resolve_coordinates(float(sx), float(sy), width=w, height=h, coord_mode=coord_mode)
            p2 = resolve_coordinates(float(ex), float(ey), width=w, height=h, coord_mode=coord_mode)
            proc = run_hdc(["shell", "uitest", "uiInput", "swipe", str(p1[0]), str(p1[1]), str(p2[0]), str(p2[1]), str(speed)], serial=serial)
            return {"ok": proc.returncode == 0, "action": "swipe", "from": list(p1), "to": list(p2)}, w, h
        dmap = {
            "up": (w // 2, int(h * 0.75), w // 2, int(h * 0.28)),
            "down": (w // 2, int(h * 0.28), w // 2, int(h * 0.75)),
            "left": (int(w * 0.82), h // 2, int(w * 0.18), h // 2),
            "right": (int(w * 0.18), h // 2, int(w * 0.82), h // 2),
        }
        if direction not in dmap:
            return {"ok": False, "action": "swipe", "error": "swipe 需要 direction 或起止坐标。"}, w, h
        x1, y1, x2, y2 = dmap[direction]
        proc = run_hdc(["shell", "uitest", "uiInput", "swipe", str(x1), str(y1), str(x2), str(y2), str(speed)], serial=serial)
        return {"ok": proc.returncode == 0, "action": "swipe", "direction": direction}, w, h

    if action == "scroll_find":
        if not target_text and not element_id:
            return {"ok": False, "action": "scroll_find", "error": "scroll_find 需要 text 或 element_id。"}, state.width, state.height
        max_swipes = min(max(int(params.get("max_swipes", 5)), 1), 15)
        direction = str(params.get("direction") or "up").lower()
        w, h = state.width, state.height
        for step in range(max_swipes + 1):
            found = _resolve_target(serial, text=target_text, element_id=element_id, width=w, height=h)
            if found is not None:
                return {"ok": True, "action": "scroll_find", "swipes": step, "element": found.to_compact_dict()}, w, h
            if step < max_swipes:
                coords = (w // 2, int(h * 0.3), w // 2, int(h * 0.75)) if direction == "down" else (w // 2, int(h * 0.75), w // 2, int(h * 0.3))
                run_hdc(["shell", "uitest", "uiInput", "swipe", *[str(c) for c in coords], "1200"], serial=serial)
                time.sleep(0.35)
        return {"ok": False, "action": "scroll_find", "error": f"滚动 {max_swipes} 次后仍未找到目标。"}, w, h

    if action == "type_text":
        if input_value is None:
            return {"ok": False, "action": "type_text", "error": "type_text 需要提供 input_text。"}, state.width, state.height
        tx = px if px is not None else state.width // 2
        ty = py if py is not None else state.height // 2
        quoted = shlex.quote(str(input_value))
        proc = run_hdc(["shell", f"uitest uiInput inputText {tx} {ty} {quoted}"], serial=serial)
        if params.get("submit"):
            run_hdc(["shell", "uitest", "uiInput", "keyEvent", _KEY_MAP["enter"]], serial=serial)
        return {
            "ok": proc.returncode == 0,
            "action": "type_text",
            "point": [tx, ty],
            "length": len(str(input_value)),
            "submitted": bool(params.get("submit")),
        }, state.width, state.height

    if action == "key":
        raw_key = str(params.get("key") or "").strip()
        if not raw_key:
            return {"ok": False, "action": "key", "error": "key 动作需要提供 key 名称。"}, state.width, state.height
        mapped = _KEY_MAP.get(raw_key.lower(), raw_key)
        proc = run_hdc(["shell", "uitest", "uiInput", "keyEvent", mapped], serial=serial)
        return {"ok": proc.returncode == 0, "action": "key", "key": mapped}, state.width, state.height

    return {"ok": False, "action": action, "error": f"不支持的动作类型: {action}"}, state.width, state.height


async def perform_action(
    device_id: str | None = None,
    *,
    observe_after: bool = False,
    max_elements: int = 80,
    **params: Any,
) -> dict[str, Any]:
    serial = await to_thread.run_sync(resolve_device_serial, device_id)

    def _run() -> dict[str, Any]:
        res, w, h = _execute_single_sync(serial, params)
        if observe_after and res.get("ok"):
            settle = 0.0 if res.get("action") == "wait" else 0.25
            _attach_post_observe(serial, res, width=w, height=h, max_elements=max_elements, settle_s=settle)
        return res

    res = await to_thread.run_sync(_run)
    write_audit_log("act", {"serial": serial, **params, "ok": res.get("ok")})
    return res


async def perform_batch_actions(
    steps: list[dict[str, Any]],
    *,
    device_id: str | None = None,
    interval_ms: int = 250,
    observe_after: bool = False,
    max_elements: int = 80,
) -> dict[str, Any]:
    if not steps:
        return {"ok": False, "error": "steps 不能为空。"}
    serial = await to_thread.run_sync(resolve_device_serial, device_id)
    results: list[dict[str, Any]] = []
    last_w, last_h = 1260, 2720

    for idx, step in enumerate(steps):
        res, last_w, last_h = await to_thread.run_sync(_execute_single_sync, serial, step)
        results.append({"step": idx, **res})
        write_audit_log("batch_step", {"serial": serial, "step": idx, **step, "ok": res.get("ok")})
        if not res.get("ok"):
            return {
                "ok": False,
                "completed_steps": idx,
                "total_steps": len(steps),
                "stopped_at": idx,
                "stop_reason": res.get("reason") or res.get("error"),
                "status": res.get("status", "error"),
                "confirm_token": res.get("confirm_token"),
                "results": results,
            }
        if idx < len(steps) - 1 and interval_ms > 0:
            await to_thread.run_sync(time.sleep, interval_ms / 1000.0)

    out: dict[str, Any] = {"ok": True, "completed_steps": len(steps), "total_steps": len(steps), "results": results}
    if observe_after:
        await to_thread.run_sync(
            lambda: _attach_post_observe(serial, out, width=last_w, height=last_h, max_elements=max_elements, settle_s=0.25)
        )
    return out
