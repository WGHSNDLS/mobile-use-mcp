"""Single and batched UI actions with ColorOS/OriginOS text input & IME restoration."""

from __future__ import annotations

import time
from typing import Any

from anyio import to_thread

from .device import (
    collect_device_state,
    get_current_ime,
    set_current_ime,
    use_device,
    wake_screen,
)
from .guardrails import evaluate_action
from .logger import write_audit_log
from .observe import (
    UIElement,
    capture_elements_sync,
    get_cached_element,
    parse_hierarchy_xml,
    set_cached_elements,
)

_KEY_ALIASES: dict[str, str] = {
    "home": "home",
    "back": "back",
    "enter": "enter",
    "recent": "recent",
    "app_switch": "recent",
    "menu": "menu",
    "volume_up": "volume_up",
    "volume_down": "volume_down",
    "power": "power",
    "del": "delete",
    "delete": "delete",
    "backspace": "delete",
}


def resolve_coordinates(
    x: float,
    y: float,
    *,
    width: int,
    height: int,
    coord_mode: str = "auto",
) -> tuple[int, int]:
    """Convert normalized (0..1000 or 0..1) or pixel coordinates to screen pixels."""
    w = max(width, 1)
    h = max(height, 1)
    mode = coord_mode.lower()
    if mode == "pixel":
        return int(round(x)), int(round(y))
    if mode == "norm":
        if 0.0 <= x <= 1.0 and 0.0 <= y <= 1.0:
            return int(round(x * w)), int(round(y * h))
        return int(round(x * w / 1000.0)), int(round(y * h / 1000.0))

    # auto mode: floats in [0, 1] -> fractional; otherwise if <=1000 and width>1000?
    # Keep pixel explicit unless both <= 1.0 (fractional) or caller passes coord_mode='norm'.
    if 0.0 < x <= 1.0 and 0.0 < y <= 1.0:
        return int(round(x * w)), int(round(y * h))
    return int(round(x)), int(round(y))


def _resolve_target_element(
    serial: str,
    dev: Any,
    *,
    ref: str | None = None,
    text: str | None = None,
    resource_id: str | None = None,
    screen_width: int = 1080,
    screen_height: int = 2400,
) -> UIElement | None:
    if ref:
        cached = get_cached_element(serial, ref)
        if cached is not None:
            return cached

    if text or resource_id or ref:
        try:
            xml_str = dev.dump_hierarchy(compressed=True)
        except TypeError:
            xml_str = dev.dump_hierarchy()
        elements = parse_hierarchy_xml(
            xml_str, screen_width=screen_width, screen_height=screen_height
        )
        set_cached_elements(serial, elements)
        if ref:
            for el in elements:
                if el.ref == ref:
                    return el
        if resource_id:
            for el in elements:
                if el.resource_id == resource_id or el.resource_id.endswith(f"/{resource_id}"):
                    return el
        if text:
            # Prefer exact match first, then substring match
            for el in elements:
                if el.text == text or el.content_desc == text:
                    return el
            for el in elements:
                if text in el.text or text in el.content_desc:
                    return el
    return None


def _input_text_safely(serial: str, dev: Any, text_value: str, clear: bool = False) -> str:
    """Type text prioritizing ColorOS-compatible jsonrpc set_text, always restoring IME."""
    original_ime = get_current_ime(serial)
    method_used = "focused_set_text"
    try:
        focused = dev(focused=True)
        if focused.exists:
            if clear:
                try:
                    focused.clear_text()
                except Exception:
                    pass
            if focused.set_text(text_value):
                return method_used

        method_used = "u2_send_keys"
        dev.send_keys(text_value, clear=clear)
        return method_used
    finally:
        current_ime = get_current_ime(serial)
        if original_ime and current_ime and original_ime != current_ime:
            set_current_ime(serial, original_ime)


def _execute_single_sync(
    serial: str,
    dev: Any,
    params: dict[str, Any],
    *,
    pre_state: Any | None = None,
) -> dict[str, Any]:
    state = pre_state if pre_state is not None else collect_device_state(serial, dev)
    raw_action = str(params.get("action") or "").strip().lower()
    action_aliases = {
        "input": "type_text",
        "type": "type_text",
        "scroll_to": "scroll_find",
        "keyevent": "key",
        "press": "key",
    }
    action = action_aliases.get(raw_action, raw_action)
    if not action:
        return {"ok": False, "error": "缺少 action 参数。"}

    ref = params.get("ref")
    target_text = params.get("text")
    resource_id = params.get("resource_id")
    x = params.get("x")
    y = params.get("y")
    coord_mode = str(params.get("coord_mode") or "auto")
    input_value = params.get("input_text")
    confirm_token = params.get("confirm_token")

    if action == "wait":
        sec = min(max(float(params.get("seconds", 1.0)), 0.05), 30.0)
        time.sleep(sec)
        return {"ok": True, "action": "wait", "seconds": sec}

    if action == "key" and str(params.get("key") or "").lower() == "wakeup":
        wake_screen(serial, dev)
        return {"ok": True, "action": "key", "key": "wakeup"}

    target_el: UIElement | None = None
    if ref or target_text or resource_id:
        target_el = _resolve_target_element(
            serial,
            dev,
            ref=ref,
            text=target_text,
            resource_id=resource_id,
            screen_width=state.width or 1080,
            screen_height=state.height or 2400,
        )
        if target_el is None and x is None and y is None and action in {"tap", "long_press", "double_tap"}:
            return {
                "ok": False,
                "action": action,
                "error": f"未找到目标元素 (ref={ref}, text={target_text}, resource_id={resource_id})。请先调用 observe 刷新视图。",
            }

    target_label = target_el.label() if target_el else (target_text or resource_id or "")
    guard = evaluate_action(
        action=action,
        package=state.current_package,
        target_label=target_label,
        input_text=input_value if action == "type_text" else params.get("key"),
        confirm_token=confirm_token,
        is_locked=state.is_locked,
    )
    if not guard.allowed:
        return {"ok": False, "action": action, **guard.to_dict()}

    if not state.screen_on:
        wake_screen(serial, dev)

    px: int | None = None
    py: int | None = None
    if target_el is not None:
        px, py = target_el.center
    elif x is not None and y is not None:
        px, py = resolve_coordinates(
            float(x),
            float(y),
            width=state.width or 1080,
            height=state.height or 2400,
            coord_mode=coord_mode,
        )

    if action == "tap":
        if px is None or py is None:
            return {"ok": False, "action": action, "error": "tap 需要提供 ref/text/resource_id 或 x/y 坐标。"}
        dev.click(px, py)
        return {"ok": True, "action": "tap", "point": [px, py], "label": target_label}

    if action == "double_tap":
        if px is None or py is None:
            return {"ok": False, "action": action, "error": "double_tap 需要目标位置。"}
        dev.double_click(px, py)
        return {"ok": True, "action": "double_tap", "point": [px, py], "label": target_label}

    if action == "long_press":
        if px is None or py is None:
            return {"ok": False, "action": action, "error": "long_press 需要目标位置。"}
        duration = float(params.get("duration_ms", 800)) / 1000.0
        dev.long_click(px, py, duration=duration)
        return {"ok": True, "action": "long_press", "point": [px, py], "duration_s": duration}

    if action == "swipe":
        w = state.width or 1080
        h = state.height or 2400
        duration = float(params.get("duration_ms", 350)) / 1000.0
        direction = str(params.get("direction") or "").lower()
        sx = params.get("start_x")
        sy = params.get("start_y")
        ex = params.get("end_x")
        ey = params.get("end_y")
        if None not in (sx, sy, ex, ey):
            p1 = resolve_coordinates(float(sx), float(sy), width=w, height=h, coord_mode=coord_mode)
            p2 = resolve_coordinates(float(ex), float(ey), width=w, height=h, coord_mode=coord_mode)
            dev.swipe(p1[0], p1[1], p2[0], p2[1], duration=duration)
            return {"ok": True, "action": "swipe", "from": list(p1), "to": list(p2)}

        direction_map = {
            "up": (w // 2, int(h * 0.75), w // 2, int(h * 0.28)),
            "down": (w // 2, int(h * 0.28), w // 2, int(h * 0.75)),
            "left": (int(w * 0.82), h // 2, int(w * 0.18), h // 2),
            "right": (int(w * 0.18), h // 2, int(w * 0.82), h // 2),
        }
        if direction not in direction_map:
            return {
                "ok": False,
                "action": "swipe",
                "error": "swipe 需要 direction (up/down/left/right) 或起止坐标 start_x/start_y/end_x/end_y。",
            }
        x1, y1, x2, y2 = direction_map[direction]
        dev.swipe(x1, y1, x2, y2, duration=duration)
        return {"ok": True, "action": "swipe", "direction": direction}

    if action == "scroll_find":
        if not target_text and not resource_id:
            return {"ok": False, "action": "scroll_find", "error": "scroll_find 需要 text 或 resource_id。"}
        max_swipes = min(max(int(params.get("max_swipes", 5)), 1), 15)
        direction = str(params.get("direction") or "up").lower()
        w = state.width or 1080
        h = state.height or 2400
        for step in range(max_swipes + 1):
            found = _resolve_target_element(
                serial,
                dev,
                text=target_text,
                resource_id=resource_id,
                screen_width=w,
                screen_height=h,
            )
            if found is not None:
                return {
                    "ok": True,
                    "action": "scroll_find",
                    "swipes": step,
                    "element": found.to_compact_dict(),
                }
            if step < max_swipes:
                if direction == "down":
                    dev.swipe(w // 2, int(h * 0.3), w // 2, int(h * 0.75), duration=0.35)
                else:
                    dev.swipe(w // 2, int(h * 0.75), w // 2, int(h * 0.3), duration=0.35)
                time.sleep(0.35)
        return {
            "ok": False,
            "action": "scroll_find",
            "error": f"滚动 {max_swipes} 次后仍未找到目标 (text={target_text}, resource_id={resource_id})。",
        }

    if action == "type_text":
        if input_value is None:
            return {"ok": False, "action": "type_text", "error": "type_text 需要提供 input_text。"}
        if px is not None and py is not None:
            dev.click(px, py)
            time.sleep(0.25)
        clear = bool(params.get("clear", False))
        method = _input_text_safely(serial, dev, str(input_value), clear=clear)
        if params.get("submit"):
            dev.press("enter")
        return {
            "ok": True,
            "action": "type_text",
            "method": method,
            "length": len(str(input_value)),
            "submitted": bool(params.get("submit")),
        }

    if action == "key":
        raw_key = str(params.get("key") or "").strip()
        if not raw_key:
            return {"ok": False, "action": "key", "error": "key 动作需要提供 key 名称。"}
        mapped = _KEY_ALIASES.get(raw_key.lower(), raw_key)
        dev.press(mapped)
        return {"ok": True, "action": "key", "key": mapped}

    return {"ok": False, "action": action, "error": f"不支持的动作类型: {action}"}


def _build_post_observe_sync(
    serial: str,
    dev: Any,
    *,
    width: int,
    height: int,
    max_elements: int = 80,
    settle_s: float = 0.15,
) -> dict[str, Any]:
    """Capture lightweight post-action UI elements without screenshots or extra adb shells."""
    if settle_s > 0:
        time.sleep(settle_s)
    current_pkg: str | None = None
    try:
        info = dev.info
        current_pkg = info.get("currentPackageName")
    except Exception:
        pass
    if not current_pkg:
        try:
            cur = dev.app_current()
            current_pkg = cur.get("package")
        except Exception:
            pass
    elements = capture_elements_sync(
        serial,
        dev,
        screen_width=width or 1080,
        screen_height=height or 2400,
        max_elements=max_elements,
    )
    return {
        "current_package": current_pkg,
        "element_count": len(elements),
        "elements": [el.to_compact_dict() for el in elements],
    }


def _attach_post_observe(
    serial: str,
    dev: Any,
    res: dict[str, Any],
    *,
    max_elements: int,
    settle_s: float,
    width: int | None = None,
    height: int | None = None,
) -> None:
    if not res.get("ok"):
        return
    if not width or not height:
        width = 1080
        height = 2400
        try:
            info = dev.info
            width = int(info.get("displayWidth") or 1080)
            height = int(info.get("displayHeight") or 2400)
        except Exception:
            pass
    res["post_observe"] = _build_post_observe_sync(
        serial,
        dev,
        width=width,
        height=height,
        max_elements=max_elements,
        settle_s=settle_s,
    )


async def perform_action(
    device_id: str | None = None,
    *,
    observe_after: bool = False,
    max_elements: int = 80,
    **params: Any,
) -> dict[str, Any]:
    """Execute a single guarded UI action on the target device."""
    async with use_device(device_id) as (serial, dev):
        def _run() -> dict[str, Any]:
            state = collect_device_state(serial, dev)
            res = _execute_single_sync(serial, dev, params, pre_state=state)
            if observe_after and res.get("ok"):
                settle = 0.0 if res.get("action") == "wait" else 0.15
                _attach_post_observe(
                    serial,
                    dev,
                    res,
                    max_elements=max_elements,
                    settle_s=settle,
                    width=state.width,
                    height=state.height,
                )
            return res

        res = await to_thread.run_sync(_run)
        write_audit_log("act", {"serial": serial, **params, "ok": res.get("ok")})
        return res


async def perform_batch_actions(
    steps: list[dict[str, Any]],
    *,
    device_id: str | None = None,
    interval_ms: int = 120,
    observe_after: bool = False,
    max_elements: int = 80,
) -> dict[str, Any]:
    """Execute a sequence of actions atomically under one device lock, stopping on error/guardrail."""
    if not steps:
        return {"ok": False, "error": "steps 不能为空。"}

    results: list[dict[str, Any]] = []
    async with use_device(device_id) as (serial, dev):
        shared_state = await to_thread.run_sync(collect_device_state, serial, dev)
        for idx, step in enumerate(steps):
            res = await to_thread.run_sync(
                lambda s=step, st=(shared_state if idx == 0 else None): _execute_single_sync(
                    serial, dev, s, pre_state=st
                )
            )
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

        out: dict[str, Any] = {
            "ok": True,
            "completed_steps": len(steps),
            "total_steps": len(steps),
            "results": results,
        }
        if observe_after:
            await to_thread.run_sync(
                lambda: _attach_post_observe(
                    serial,
                    dev,
                    out,
                    max_elements=max_elements,
                    settle_s=0.15,
                    width=shared_state.width,
                    height=shared_state.height,
                )
            )
        return out
