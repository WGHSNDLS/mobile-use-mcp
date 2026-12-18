"""Hybrid screen perception: compact interactive UI tree, SoM overlay, and screenshot capture.

Screenshot validation and CRLF handling ideas adapted from AutoGLM-GUI (Apache-2.0).
"""

from __future__ import annotations

import base64
import re
import time
from dataclasses import asdict, dataclass
from io import BytesIO
from pathlib import Path
from typing import Any

from anyio import to_thread
from lxml import etree
from PIL import Image, ImageDraw, ImageFont

from .device import collect_device_state, run_adb, use_device
from .guardrails import is_sensitive_package
from .logger import get_artifacts_dir, rotate_temp_files, write_audit_log

_BOUNDS_RE = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


@dataclass(slots=True)
class UIElement:
    """Compact interactive or text-bearing UI element extracted from hierarchy XML."""

    ref: str
    class_name: str
    short_type: str
    text: str
    content_desc: str
    resource_id: str
    bounds: tuple[int, int, int, int]
    center: tuple[int, int]
    norm_center: tuple[int, int]
    clickable: bool
    editable: bool
    scrollable: bool
    checked: bool | None = None
    enabled: bool = True

    def label(self) -> str:
        return self.text or self.content_desc or self.resource_id.split("/")[-1] or self.short_type

    def to_compact_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "ref": self.ref,
            "type": self.short_type,
            "bounds": list(self.bounds),
            "center": list(self.center),
            "norm_center": list(self.norm_center),
        }
        if self.text:
            payload["text"] = self.text
        if self.content_desc and self.content_desc != self.text:
            payload["desc"] = self.content_desc
        if self.resource_id:
            payload["id"] = self.resource_id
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
    """Lookup an element reference (`e1`, `e2`, ...) from the latest observe snapshot."""
    return _ref_cache.get(serial, {}).get(ref)


def set_cached_elements(serial: str, elements: list[UIElement]) -> None:
    """Update the ref cache for a device serial."""
    _ref_cache[serial] = {el.ref: el for el in elements}


def parse_bounds(bounds_str: str) -> tuple[int, int, int, int] | None:
    m = _BOUNDS_RE.match((bounds_str or "").strip())
    if not m:
        return None
    x1, y1, x2, y2 = (int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)))
    if x2 <= x1 or y2 <= y1:
        return None
    return (x1, y1, x2, y2)


def _short_class_name(cls_name: str) -> str:
    if not cls_name:
        return "View"
    short = cls_name.rsplit(".", 1)[-1]
    return short


def _collect_descendant_text(node: etree._Element) -> str:
    parts: list[str] = []
    for sub in node.iter():
        t = (sub.get("text") or "").strip()
        d = (sub.get("content-desc") or "").strip()
        val = t or d
        if val and val not in parts:
            parts.append(val)
        if len(parts) >= 3:
            break
    return " / ".join(parts)[:120]


def parse_hierarchy_xml(
    xml_str: str,
    *,
    screen_width: int,
    screen_height: int,
    max_elements: int = 80,
) -> list[UIElement]:
    """Extract a compact, deduplicated list of actionable & informative UI elements."""
    if not xml_str or not xml_str.strip():
        return []

    parser = etree.XMLParser(recover=True)
    root = etree.fromstring(xml_str.encode("utf-8"), parser=parser)
    if root is None:
        return []

    w = max(screen_width, 1)
    h = max(screen_height, 1)
    elements: list[UIElement] = []
    seen_keys: set[tuple[tuple[int, int, int, int], str]] = set()

    for node in root.iter("node"):
        bounds = parse_bounds(node.get("bounds") or "")
        if bounds is None:
            continue
        x1, y1, x2, y2 = bounds
        # Skip elements completely outside screen or tiny 1px dividers
        if x2 <= 0 or y2 <= 0 or x1 >= w or y1 >= h:
            continue
        if (x2 - x1) < 4 or (y2 - y1) < 4:
            continue

        cls_name = node.get("class") or ""
        short_type = _short_class_name(cls_name)
        text = (node.get("text") or "").strip()
        desc = (node.get("content-desc") or "").strip()
        res_id = (node.get("resource-id") or "").strip()
        clickable = node.get("clickable") == "true"
        long_clickable = node.get("long-clickable") == "true"
        scrollable = node.get("scrollable") == "true"
        focusable = node.get("focusable") == "true"
        checkable = node.get("checkable") == "true"
        checked_raw = node.get("checked")
        checked = True if checked_raw == "true" else (False if checkable else None)
        enabled = node.get("enabled", "true") == "true"
        editable = "EditText" in short_type or (focusable and clickable and not text and not desc)

        has_child_nodes = len(node) > 0
        is_interactive = clickable or long_clickable or scrollable or editable or checkable
        is_meaningful_leaf = (not has_child_nodes) and bool(text or desc)

        if not (is_interactive or is_meaningful_leaf):
            continue

        # Ignore full-screen container views unless they are scrollable or hold direct text
        area_ratio = ((x2 - x1) * (y2 - y1)) / float(w * h)
        if area_ratio > 0.92 and not scrollable and not text and not desc:
            continue

        display_text = text
        if not display_text and not desc and clickable and has_child_nodes:
            display_text = _collect_descendant_text(node)

        dedup_key = (bounds, display_text or desc or res_id)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        cx = (x1 + x2) // 2
        cy = (y1 + y2) // 2
        nx = min(1000, max(0, round(cx * 1000 / w)))
        ny = min(1000, max(0, round(cy * 1000 / h)))

        ref = f"e{len(elements) + 1}"
        elements.append(
            UIElement(
                ref=ref,
                class_name=cls_name,
                short_type=short_type,
                text=display_text[:120],
                content_desc=desc[:120],
                resource_id=res_id,
                bounds=bounds,
                center=(cx, cy),
                norm_center=(nx, ny),
                clickable=clickable or long_clickable,
                editable=editable,
                scrollable=scrollable,
                checked=checked,
                enabled=enabled,
            )
        )
        if len(elements) >= max_elements:
            break

    return elements


def _capture_png_bytes(serial: str) -> bytes | None:
    for _ in range(2):
        proc = run_adb(["exec-out", "screencap", "-p"], serial=serial, timeout=10.0, text=False)
        if proc.returncode != 0 or not proc.stdout:
            continue
        data: bytes = proc.stdout
        if not data.startswith(_PNG_SIGNATURE):
            # Some Windows/ADB combinations emit CRLF conversions
            normalized = data.replace(b"\r\n", b"\n")
            if normalized.startswith(_PNG_SIGNATURE):
                data = normalized
        if len(data) > 24 and data.startswith(_PNG_SIGNATURE):
            return data
    return None


def _is_uniform_black(img: Image.Image) -> bool:
    sample = img.convert("RGB").resize((64, 64))
    extrema = sample.getextrema()
    # Every channel max <= 4 indicates an all-black frame (e.g. FLAG_SECURE or screen off)
    return all(hi <= 4 for (_, hi) in extrema)


def _draw_som_overlay(img: Image.Image, elements: list[UIElement]) -> Image.Image:
    annotated = img.convert("RGBA")
    draw = ImageDraw.Draw(annotated)
    font = ImageFont.load_default()
    palette = [
        (220, 38, 38, 230),
        (37, 99, 235, 230),
        (5, 150, 105, 230),
        (217, 119, 6, 230),
        (124, 58, 237, 230),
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


def _encode_resized_image(
    img: Image.Image,
    *,
    max_width: int = 720,
    fmt: str = "JPEG",
    quality: int = 78,
) -> tuple[bytes, int, int]:
    rgb = img.convert("RGB")
    if max_width > 0 and rgb.width > max_width:
        ratio = max_width / float(rgb.width)
        new_h = max(1, round(rgb.height * ratio))
        rgb = rgb.resize((max_width, new_h), Image.Resampling.LANCZOS)
    buf = BytesIO()
    if fmt.upper() == "PNG":
        rgb.save(buf, format="PNG", optimize=True)
    else:
        rgb.save(buf, format="JPEG", quality=quality, optimize=True)
    return buf.getvalue(), rgb.width, rgb.height


def capture_elements_sync(
    serial: str,
    dev: Any,
    *,
    screen_width: int = 1080,
    screen_height: int = 2400,
    max_elements: int = 80,
) -> list[UIElement]:
    """Dump the live UI hierarchy, parse compact elements, and update the ref cache."""
    xml_str = ""
    try:
        try:
            xml_str = dev.dump_hierarchy(compressed=True)
        except TypeError:
            xml_str = dev.dump_hierarchy()
    except Exception:
        xml_str = ""
    elements = parse_hierarchy_xml(
        xml_str,
        screen_width=screen_width,
        screen_height=screen_height,
        max_elements=max_elements,
    )
    set_cached_elements(serial, elements)
    return elements


async def observe_screen(
    *,
    device_id: str | None = None,
    include_screenshot: bool = False,
    som: bool = False,
    max_elements: int = 80,
    max_width: int = 720,
    return_base64: bool = False,
) -> dict[str, Any]:
    """Capture screen state, compact UI elements, and optional compressed/SoM screenshot."""
    async with use_device(device_id) as (serial, dev):
        state = await to_thread.run_sync(collect_device_state, serial, dev)
        elements = await to_thread.run_sync(
            lambda: capture_elements_sync(
                serial,
                dev,
                screen_width=state.width or 1080,
                screen_height=state.height or 2400,
                max_elements=max_elements,
            )
        )

        flag_secure = False
        screenshot_path: str | None = None
        screenshot_b64: str | None = None
        img_meta: dict[str, Any] | None = None

        need_capture = include_screenshot or som or is_sensitive_package(state.current_package)
        if need_capture and state.screen_on:
            raw_png = await to_thread.run_sync(_capture_png_bytes, serial)
            if raw_png is None:
                flag_secure = True
            else:
                img = await to_thread.run_sync(lambda: Image.open(BytesIO(raw_png)))
                if _is_uniform_black(img) and (elements or is_sensitive_package(state.current_package)):
                    flag_secure = True
                elif include_screenshot or som:
                    out_img = _draw_som_overlay(img, elements) if som else img
                    encoded, out_w, out_h = await to_thread.run_sync(
                        lambda: _encode_resized_image(out_img, max_width=max_width, fmt="JPEG")
                    )
                    ts_name = f"observe_{serial}_{int(time.time() * 1000)}{'_som' if som else ''}.jpg"
                    out_file = Path(get_artifacts_dir()) / ts_name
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
        elif flag_secure:
            status = "flag_secure"
            takeover_reason = "当前页面受 FLAG_SECURE 保护（如支付/密码/银行界面），截图呈黑屏或不可读取，建议请人工确认或接管。"

        result: dict[str, Any] = {
            "status": status,
            "device": {
                "serial": state.serial,
                "model": state.model,
                "rom": state.rom_name,
                "screen_on": state.screen_on,
                "is_locked": state.is_locked,
                "resolution": [state.width, state.height],
                "current_package": state.current_package,
                "current_activity": state.current_activity,
            },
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

        write_audit_log(
            "observe",
            {
                "serial": serial,
                "package": state.current_package,
                "element_count": len(elements),
                "som": som,
                "status": status,
            },
        )
        return result
