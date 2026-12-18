"""HarmonyOS NEXT UI tree perception via `uitest dumpLayout` + optional `snapshot_display` SoM."""

from __future__ import annotations

import base64
import json
import re
import time
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any

from anyio import to_thread
from PIL import Image, ImageDraw, ImageFont

from .hdc import collect_device_state, resolve_device_serial, run_hdc
from .logger import get_artifacts_dir, rotate_temp_files, write_audit_log

_BOUNDS_RE = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")


@dataclass(slots=True)
class UIElement:
    ref: str
    widget_type: str
    text: str
    description: str
    element_id: str
    bounds: tuple[int, int, int, int]
    center: tuple[int, int]
    norm_center: tuple[int, int]
    clickable: bool
    editable: bool
    scrollable: bool
    checked: bool | None = None
    enabled: bool = True

    def label(self) -> str:
        return self.text or self.description or self.element_id or self.widget_type

    def to_compact_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "ref": self.ref,
            "type": self.widget_type,
            "bounds": list(self.bounds),
            "center": list(self.center),
            "norm_center": list(self.norm_center),
        }
        if self.text:
            payload["text"] = self.text
        if self.description and self.description != self.text:
            payload["desc"] = self.description
        if self.element_id:
            payload["id"] = self.element_id
        flags: list[str] = []
        if self.clickable:
            flags.append("clickable")
        if self.editable:
            flags.append("editable")
        if self.scrollable:
            flags.append("scrollable")
        if self.checked is True:
            flags.append("checked")
        if not self.enabled:
            flags.append("disabled")
        if flags:
            payload["flags"] = flags
        return payload


_ref_cache: dict[str, dict[str, UIElement]] = {}


def get_cached_element(serial: str, ref: str) -> UIElement | None:
    return _ref_cache.get(serial, {}).get(ref)


def set_cached_elements(serial: str, elements: list[UIElement]) -> None:
    _ref_cache[serial] = {el.ref: el for el in elements}


def parse_bounds(raw: str) -> tuple[int, int, int, int] | None:
    m = _BOUNDS_RE.match((raw or "").strip())
    if not m:
        return None
    x1, y1, x2, y2 = (int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)))
    if x2 <= x1 or y2 <= y1:
        return None
    return (x1, y1, x2, y2)


def _as_bool(val: Any, default: bool = False) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        return val.strip().lower() == "true"
    return default


def _collect_descendant_text(node: dict[str, Any]) -> str:
    parts: list[str] = []

    def _walk(cur: dict[str, Any]) -> None:
        if len(parts) >= 3:
            return
        attrs = cur.get("attributes") or {}
        val = (attrs.get("text") or attrs.get("description") or "").strip()
        if val and val not in parts:
            parts.append(val)
        for child in cur.get("children") or []:
            if isinstance(child, dict):
                _walk(child)

    _walk(node)
    return " / ".join(parts)[:120]


def parse_uitest_layout(
    layout_data: dict[str, Any],
    *,
    screen_width: int = 1260,
    screen_height: int = 2720,
    max_elements: int = 80,
) -> list[UIElement]:
    """Flatten HarmonyOS `uitest dumpLayout` JSON tree into compact interactive elements."""
    if not isinstance(layout_data, dict):
        return []

    w = max(screen_width, 1)
    h = max(screen_height, 1)
    elements: list[UIElement] = []
    seen: set[tuple[tuple[int, int, int, int], str]] = set()

    def _walk(node: dict[str, Any]) -> None:
        if len(elements) >= max_elements:
            return
        attrs = node.get("attributes") or {}
        children = [c for c in (node.get("children") or []) if isinstance(c, dict)]
        bounds = parse_bounds(str(attrs.get("bounds") or ""))

        if bounds is not None:
            x1, y1, x2, y2 = bounds
            if x2 > 0 and y2 > 0 and x1 < w and y1 < h and (x2 - x1) >= 4 and (y2 - y1) >= 4:
                widget_type = str(attrs.get("type") or "Component")
                text = str(attrs.get("text") or "").strip()
                desc = str(attrs.get("description") or "").strip()
                el_id = str(attrs.get("id") or "").strip()
                clickable = _as_bool(attrs.get("clickable")) or _as_bool(attrs.get("longClickable"))
                scrollable = _as_bool(attrs.get("scrollable"))
                checkable = _as_bool(attrs.get("checkable"))
                checked = True if _as_bool(attrs.get("checked")) else (False if checkable else None)
                enabled = _as_bool(attrs.get("enabled"), default=True)
                editable = any(k in widget_type for k in ("TextInput", "TextArea", "Search"))

                is_interactive = clickable or scrollable or editable or checkable
                is_leaf_text = (not children) and bool(text or desc)
                area_ratio = ((x2 - x1) * (y2 - y1)) / float(w * h)

                if (is_interactive or is_leaf_text) and not (
                    area_ratio > 0.92 and not scrollable and not text and not desc
                ):
                    display_text = text
                    if not display_text and not desc and clickable and children:
                        display_text = _collect_descendant_text(node)
                    dedup_key = (bounds, display_text or desc or el_id)
                    if dedup_key not in seen:
                        seen.add(dedup_key)
                        cx = (x1 + x2) // 2
                        cy = (y1 + y2) // 2
                        nx = min(1000, max(0, round(cx * 1000 / w)))
                        ny = min(1000, max(0, round(cy * 1000 / h)))
                        elements.append(
                            UIElement(
                                ref=f"e{len(elements) + 1}",
                                widget_type=widget_type,
                                text=display_text[:120],
                                description=desc[:120],
                                element_id=el_id,
                                bounds=bounds,
                                center=(cx, cy),
                                norm_center=(nx, ny),
                                clickable=clickable,
                                editable=editable,
                                scrollable=scrollable,
                                checked=checked,
                                enabled=enabled,
                            )
                        )

        for child in children:
            _walk(child)

    _walk(layout_data)
    return elements


def dump_layout_json(serial: str) -> dict[str, Any]:
    remote_path = "/data/local/tmp/harmony_mcp_layout.json"
    local_path = get_artifacts_dir() / f"layout_{serial}_{int(time.time() * 1000)}.json"
    dump_proc = run_hdc(["shell", "uitest", "dumpLayout", "-p", remote_path], serial=serial, timeout=10.0)
    if dump_proc.returncode != 0:
        return {}
    recv_proc = run_hdc(["file", "recv", remote_path, str(local_path)], serial=serial, timeout=10.0)
    if recv_proc.returncode != 0 or not local_path.is_file():
        return {}
    try:
        return json.loads(local_path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return {}
    finally:
        try:
            local_path.unlink(missing_ok=True)
        except OSError:
            pass


def capture_elements_sync(
    serial: str,
    *,
    screen_width: int = 1260,
    screen_height: int = 2720,
    max_elements: int = 80,
) -> list[UIElement]:
    layout = dump_layout_json(serial)
    elements = parse_uitest_layout(
        layout,
        screen_width=screen_width,
        screen_height=screen_height,
        max_elements=max_elements,
    )
    set_cached_elements(serial, elements)
    return elements


def _capture_screenshot_image(serial: str) -> Image.Image | None:
    remote_path = "/data/local/tmp/harmony_mcp_screen.jpeg"
    local_raw = get_artifacts_dir() / f"raw_{serial}_{int(time.time() * 1000)}.jpeg"
    proc = run_hdc(["shell", "snapshot_display", "-f", remote_path], serial=serial, timeout=10.0)
    if proc.returncode != 0:
        return None
    recv = run_hdc(["file", "recv", remote_path, str(local_raw)], serial=serial, timeout=10.0)
    if recv.returncode != 0 or not local_raw.is_file():
        return None
    try:
        data = local_raw.read_bytes()
        return Image.open(BytesIO(data)).convert("RGB")
    except Exception:
        return None
    finally:
        try:
            local_raw.unlink(missing_ok=True)
        except OSError:
            pass


def draw_som_overlay(img: Image.Image, elements: list[UIElement]) -> Image.Image:
    annotated = img.convert("RGBA")
    draw = ImageDraw.Draw(annotated)
    font = ImageFont.load_default()
    palette = [
        (220, 38, 38, 230),
        (37, 99, 235, 230),
        (5, 150, 105, 230),
        (217, 119, 6, 230),
    ]
    for idx, el in enumerate(elements):
        if not (el.clickable or el.editable or el.scrollable):
            continue
        x1, y1, x2, y2 = el.bounds
        color = palette[idx % len(palette)]
        draw.rectangle([x1, y1, x2, y2], outline=color, width=3)
        tag = el.ref
        tag_w = max(24, len(tag) * 8 + 8)
        tag_h = 16
        ty1 = max(0, y1 - tag_h) if y1 >= tag_h else y1
        tx1 = max(0, min(annotated.width - tag_w, x1))
        draw.rectangle([tx1, ty1, tx1 + tag_w, ty1 + tag_h], fill=color)
        draw.text((tx1 + 4, ty1 + 2), tag, fill=(255, 255, 255, 255), font=font)
    return annotated.convert("RGB")


def _encode_resized_jpeg(img: Image.Image, *, max_width: int = 720, quality: int = 78) -> tuple[bytes, int, int]:
    rgb = img.convert("RGB")
    if max_width > 0 and rgb.width > max_width:
        ratio = max_width / float(rgb.width)
        rgb = rgb.resize((max_width, max(1, round(rgb.height * ratio))), Image.Resampling.LANCZOS)
    buf = BytesIO()
    rgb.save(buf, format="JPEG", quality=quality, optimize=True)
    return buf.getvalue(), rgb.width, rgb.height


async def observe_screen(
    *,
    device_id: str | None = None,
    include_screenshot: bool = False,
    som: bool = False,
    max_elements: int = 80,
    max_width: int = 720,
    return_base64: bool = False,
) -> dict[str, Any]:
    serial = await to_thread.run_sync(resolve_device_serial, device_id)
    state = await to_thread.run_sync(collect_device_state, serial)
    elements = await to_thread.run_sync(
        lambda: capture_elements_sync(
            serial,
            screen_width=state.width,
            screen_height=state.height,
            max_elements=max_elements,
        )
    )

    screenshot_path: str | None = None
    screenshot_b64: str | None = None
    img_meta: dict[str, Any] | None = None

    if (include_screenshot or som) and state.screen_on:
        img = await to_thread.run_sync(_capture_screenshot_image, serial)
        if img is not None:
            out_img = draw_som_overlay(img, elements) if som else img
            encoded, out_w, out_h = await to_thread.run_sync(
                lambda: _encode_resized_jpeg(out_img, max_width=max_width)
            )
            out_file = get_artifacts_dir() / f"observe_{serial}_{int(time.time() * 1000)}{'_som' if som else ''}.jpg"
            await to_thread.run_sync(out_file.write_bytes, encoded)
            rotate_temp_files("observe_")
            screenshot_path = str(out_file)
            img_meta = {"width": out_w, "height": out_h, "format": "jpeg", "som": som}
            if return_base64:
                screenshot_b64 = base64.b64encode(encoded).decode("ascii")

    status = "ok"
    takeover_reason = None
    if not state.screen_on:
        status = "screen_off"
        takeover_reason = "设备处于息屏状态，可先调用 app_control(action='wake') 亮屏。"
    elif state.is_locked:
        status = "needs_human_takeover"
        takeover_reason = "设备当前处于锁屏状态，请人工解锁后继续。"

    result: dict[str, Any] = {
        "status": status,
        "device": state.to_dict(),
        "element_count": len(elements),
        "elements": [el.to_compact_dict() for el in elements],
    }
    if takeover_reason:
        result["takeover_reason"] = takeover_reason
    if screenshot_path:
        result["screenshot_path"] = screenshot_path
        result["screenshot_meta"] = img_meta
    if screenshot_b64:
        result["screenshot_base64"] = screenshot_b64

    write_audit_log("observe", {"serial": serial, "bundle": state.current_bundle, "element_count": len(elements), "som": som})
    return result
