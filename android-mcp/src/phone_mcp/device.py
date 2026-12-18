"""ADB discovery, single-device auto-selection, and uiautomator2 connection pool.

Device pooling and auto-eviction on disconnect are adapted from
uiautomator2-mcp-server (Apache-2.0).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import uiautomator2 as u2
from adbutils import AdbError
from anyio import Lock, to_thread

from .config import get_settings


class PhoneMcpDeviceError(RuntimeError):
    """Raised when no usable Android device is available or ready."""


@dataclass(slots=True)
class DeviceSummary:
    """Summary of an attached ADB target."""

    serial: str
    state: str
    model: str | None = None
    product: str | None = None
    transport: str = "usb"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class DeviceRuntimeState:
    """Live device properties, screen/lock state, and ROM identification."""

    serial: str
    brand: str
    manufacturer: str
    model: str
    android_version: str
    sdk_int: int
    rom_name: str
    rom_version: str
    screen_on: bool
    is_locked: bool
    width: int
    height: int
    current_package: str | None
    current_activity: str | None
    current_ime: str | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class _DeviceEntry:
    lock: Lock
    device: u2.Device
    counter: int = 0


_devices: dict[str, _DeviceEntry] = {}
_devices_lock = Lock()
_static_info_cache: dict[str, dict[str, Any]] = {}
_resolved_serial_cache: dict[str | None, tuple[str, float]] = {}
_unlock_cache: dict[str, float] = {}

_SERIAL_CACHE_TTL_S = 5.0
_UNLOCK_CACHE_TTL_S = 3.0


def find_adb_path() -> str:
    """Locate the adb executable on the host machine."""
    settings = get_settings()
    candidates: list[str] = []
    if settings.adb_path:
        candidates.append(settings.adb_path)

    which_adb = shutil.which("adb")
    if which_adb:
        candidates.append(which_adb)

    for env_var in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        sdk_root = os.environ.get(env_var)
        if sdk_root:
            exe = "adb.exe" if os.name == "nt" else "adb"
            candidates.append(str(Path(sdk_root) / "platform-tools" / exe))

    if os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA", "")
        candidates.extend(
            [
                r"D:\Android\Sdk\platform-tools\adb.exe",
                r"C:\Android\Sdk\platform-tools\adb.exe",
                str(Path(local_app_data) / "Android" / "Sdk" / "platform-tools" / "adb.exe")
                if local_app_data
                else "",
            ]
        )

    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            os.environ.setdefault("ADBUTILS_ADB_PATH", candidate)
            return candidate

    raise PhoneMcpDeviceError(
        "未找到 adb 可执行文件。请安装 Android Platform-Tools，或通过环境变量 PHONE_MCP_ADB_PATH 指定 adb.exe 路径。"
    )


def run_adb(
    args: list[str],
    *,
    serial: str | None = None,
    timeout: float = 15.0,
    text: bool = True,
) -> subprocess.CompletedProcess[Any]:
    """Run an adb command with the discovered adb binary."""
    adb = find_adb_path()
    cmd = [adb]
    if serial:
        cmd.extend(["-s", serial])
    cmd.extend(args)
    return subprocess.run(
        cmd,
        capture_output=True,
        text=text,
        encoding="utf-8" if text else None,
        errors="replace" if text else None,
        timeout=timeout,
    )


def list_devices() -> list[DeviceSummary]:
    """Parse `adb devices -l` into structured summaries."""
    proc = run_adb(["devices", "-l"], timeout=10.0, text=True)
    if proc.returncode != 0:
        raise PhoneMcpDeviceError(f"执行 adb devices 失败: {proc.stderr.strip()}")

    results: list[DeviceSummary] = []
    for raw_line in proc.stdout.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("List of devices") or line.startswith("*"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        model = None
        product = None
        for token in parts[2:]:
            if token.startswith("model:"):
                model = token.split(":", 1)[1]
            elif token.startswith("product:"):
                product = token.split(":", 1)[1]
        transport = "wifi" if ":" in serial else "usb"
        results.append(
            DeviceSummary(
                serial=serial,
                state=state,
                model=model,
                product=product,
                transport=transport,
            )
        )
    return results


def resolve_device_serial(device_id: str | None = None) -> str:
    """Resolve target device serial, defaulting to the single attached online phone."""
    settings = get_settings()
    target = device_id or settings.default_device
    devices = list_devices()

    if target:
        matched = next((d for d in devices if d.serial == target), None)
        if matched is None and ":" in target:
            connect_proc = run_adb(["connect", target], timeout=10.0, text=True)
            if connect_proc.returncode == 0:
                devices = list_devices()
                matched = next((d for d in devices if d.serial == target), None)
        if matched is None:
            available = ", ".join(f"{d.serial}({d.state})" for d in devices) or "无"
            raise PhoneMcpDeviceError(f"未找到设备 {target!r}。当前已连接设备: {available}")
        if matched.state == "unauthorized":
            raise PhoneMcpDeviceError(
                f"设备 {target} 未授权 USB 调试，请在手机屏幕上勾选“一律允许”并点击允许。"
            )
        if matched.state != "device":
            raise PhoneMcpDeviceError(
                f"设备 {target} 状态异常 ({matched.state})，请重新插拔数据线或重启 adb。"
            )
        return matched.serial

    online = [d for d in devices if d.state == "device"]
    if len(online) == 1:
        return online[0].serial

    if not devices:
        raise PhoneMcpDeviceError(
            "未检测到任何已连接的安卓设备。请用 USB 连接手机并开启“开发者选项 -> USB 调试”。"
        )

    unauthorized = [d for d in devices if d.state == "unauthorized"]
    if unauthorized and not online:
        raise PhoneMcpDeviceError(
            f"检测到设备 {unauthorized[0].serial}，但尚未授权 USB 调试。请在手机弹窗中点击允许。"
        )

    if len(online) > 1:
        desc = ", ".join(f"{d.serial}({d.model or 'unknown'})" for d in online)
        raise PhoneMcpDeviceError(f"检测到多台在线设备，请通过 device_id 指定其中之一: {desc}")

    desc = ", ".join(f"{d.serial}({d.state})" for d in devices)
    raise PhoneMcpDeviceError(f"没有可用在线设备，当前列表: {desc}")


def _connect_u2(serial: str) -> u2.Device:
    find_adb_path()
    dev = u2.connect(serial)
    _ = dev.info
    return dev


@asynccontextmanager
async def use_device(device_id: str | None = None) -> AsyncGenerator[tuple[str, u2.Device]]:
    """Acquire an exclusive per-device lock and yield `(serial, u2.Device)`."""
    now = time.monotonic()
    cached_serial = _resolved_serial_cache.get(device_id)
    if (
        cached_serial is not None
        and (now - cached_serial[1]) < _SERIAL_CACHE_TTL_S
        and cached_serial[0] in _devices
    ):
        serial = cached_serial[0]
    else:
        serial = await to_thread.run_sync(resolve_device_serial, device_id)
        _resolved_serial_cache[device_id] = (serial, time.monotonic())
    connect_failed = False

    async with _devices_lock:
        entry = _devices.get(serial)
        if entry is None:
            try:
                dev = await to_thread.run_sync(_connect_u2, serial)
            except (u2.DeviceError, AdbError, Exception) as exc:
                _resolved_serial_cache.pop(device_id, None)
                raise PhoneMcpDeviceError(
                    f"连接设备 {serial} 失败: {exc}。请运行 `phone-mcp doctor` 排查 USB 调试或 ATX 服务状态。"
                ) from exc
            entry = _DeviceEntry(lock=Lock(), device=dev)
            _devices[serial] = entry
        entry.counter += 1

    try:
        async with entry.lock:
            entry.device.settings["wait_timeout"] = get_settings().action_timeout
            yield serial, entry.device
    except (u2.DeviceError, AdbError):
        connect_failed = True
        raise
    finally:
        async with _devices_lock:
            entry.counter -= 1
            if entry.counter == 0 and connect_failed and _devices.get(serial) is entry:
                _devices.pop(serial, None)
                _static_info_cache.pop(serial, None)
                _unlock_cache.pop(serial, None)
                _resolved_serial_cache.clear()


def clear_device_pool() -> None:
    """Drop cached uiautomator2 connections (used on reset/tests)."""
    _devices.clear()
    _static_info_cache.clear()
    _resolved_serial_cache.clear()
    _unlock_cache.clear()


_GETPROP_LINE_RE = re.compile(r"^\[([^\]]+)\]: \[(.*)\]$")


def _get_all_props(serial: str) -> dict[str, str]:
    """Fetch all Android system properties in a single adb shell call."""
    proc = run_adb(["shell", "getprop"], serial=serial, timeout=5.0, text=True)
    if proc.returncode != 0 or not proc.stdout:
        return {}
    props: dict[str, str] = {}
    for line in proc.stdout.splitlines():
        m = _GETPROP_LINE_RE.match(line.strip())
        if m:
            props[m.group(1)] = m.group(2)
    return props


def _getprop(serial: str, prop: str) -> str:
    proc = run_adb(["shell", "getprop", prop], serial=serial, timeout=5.0, text=True)
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _detect_rom_from_props(props: dict[str, str], brand: str, manufacturer: str) -> tuple[str, str]:
    """Identify ColorOS / OriginOS / HyperOS / HarmonyOS / AOSP from pre-fetched props."""
    brand_lower = f"{brand} {manufacturer}".lower()
    oplus_ver = props.get("ro.build.version.oplusrom") or props.get("ro.build.version.opporom") or ""
    if oplus_ver or any(k in brand_lower for k in ("oppo", "oneplus", "realme")):
        return ("ColorOS", oplus_ver or "unknown")

    vivo_ver = props.get("ro.vivo.os.version") or props.get("ro.vivo.os.build.display.id") or ""
    if vivo_ver or any(k in brand_lower for k in ("vivo", "iqoo")):
        return ("OriginOS / FuntouchOS", vivo_ver or "unknown")

    miui_ver = props.get("ro.mi.os.version.name") or props.get("ro.miui.ui.version.name") or ""
    if miui_ver or any(k in brand_lower for k in ("xiaomi", "redmi", "poco")):
        return ("HyperOS / MIUI", miui_ver or "unknown")

    harmony_ver = props.get("hw_sc.build.platform.version") or ""
    if harmony_ver or any(k in brand_lower for k in ("huawei", "honor")):
        return ("HarmonyOS / MagicOS", harmony_ver or "unknown")

    return ("Android", props.get("ro.build.version.release") or "unknown")


def detect_rom(serial: str, brand: str, manufacturer: str) -> tuple[str, str]:
    """Identify ColorOS / OriginOS / HyperOS / HarmonyOS / AOSP."""
    brand_lower = f"{brand} {manufacturer}".lower()
    oplus_ver = _getprop(serial, "ro.build.version.oplusrom") or _getprop(
        serial, "ro.build.version.opporom"
    )
    if oplus_ver or any(k in brand_lower for k in ("oppo", "oneplus", "realme")):
        return ("ColorOS", oplus_ver or "unknown")

    vivo_ver = _getprop(serial, "ro.vivo.os.version") or _getprop(
        serial, "ro.vivo.os.build.display.id"
    )
    if vivo_ver or any(k in brand_lower for k in ("vivo", "iqoo")):
        return ("OriginOS / FuntouchOS", vivo_ver or "unknown")

    miui_ver = _getprop(serial, "ro.mi.os.version.name") or _getprop(
        serial, "ro.miui.ui.version.name"
    )
    if miui_ver or any(k in brand_lower for k in ("xiaomi", "redmi", "poco")):
        return ("HyperOS / MIUI", miui_ver or "unknown")

    harmony_ver = _getprop(serial, "hw_sc.build.platform.version")
    if harmony_ver or any(k in brand_lower for k in ("huawei", "honor")):
        return ("HarmonyOS / MagicOS", harmony_ver or "unknown")

    return ("Android", _getprop(serial, "ro.build.version.release") or "unknown")


def _shell_fast(serial: str, device: u2.Device | None, cmd: str, *, timeout: float = 5.0) -> str:
    """Run a shell command over the persistent u2/adbutils connection when available."""
    if device is not None and hasattr(device, "shell"):
        try:
            res = device.shell(cmd, timeout=timeout)
            out = getattr(res, "output", res)
            if isinstance(out, str):
                return out
        except Exception:
            pass
    proc = run_adb(["shell", *cmd.split()], serial=serial, timeout=timeout, text=True)
    return proc.stdout if proc.returncode == 0 else ""


def detect_screen_and_lock(
    serial: str,
    device: u2.Device | None = None,
    *,
    info: dict[str, Any] | None = None,
    use_cache: bool = True,
) -> tuple[bool, bool]:
    """Determine `(screen_on, is_locked)` via uiautomator2 info + lightweight dumpsys policy."""
    screen_on = True
    cur_pkg: str | None = None
    if info is None and device is not None:
        try:
            info = device.info
        except Exception:
            info = None
    if isinstance(info, dict):
        screen_on = bool(info.get("screenOn", True))
        cur_pkg = info.get("currentPackageName")

    # Fast path: recently verified unlocked, screen is on, and foreground isn't systemui/keyguard
    if (
        use_cache
        and screen_on
        and cur_pkg
        and cur_pkg != "com.android.systemui"
        and (time.monotonic() - _unlock_cache.get(serial, 0.0)) < _UNLOCK_CACHE_TTL_S
    ):
        return True, False

    win_text = _shell_fast(serial, device, "dumpsys window policy", timeout=5.0)
    if not win_text:
        win_proc = run_adb(["shell", "dumpsys", "window"], serial=serial, timeout=6.0, text=True)
        win_text = win_proc.stdout if win_proc.returncode == 0 else ""

    if not win_text:
        power_text = _shell_fast(serial, device, "dumpsys power", timeout=5.0)
        if "mWakefulness=Asleep" in power_text or "mWakefulness=Dozing" in power_text:
            screen_on = False

    if "mAwake=false" in win_text or "mScreenOnFully=false" in win_text:
        if "Display Power: state=OFF" in win_text or (device is not None and not screen_on):
            screen_on = False

    is_locked = False
    lock_markers = (
        "mDreamingLockscreen=true",
        "isStatusBarKeyguard=true",
        "isKeyguardShowing=true",
        "showing=true\n",
        "KeyguardShowing=true",
        "mShowingLockscreen=true",
    )
    if any(marker in win_text for marker in lock_markers):
        is_locked = True
    elif "isKeyguardShowing=false" in win_text or re.search(
        r"KeyguardServiceDelegate[\s\S]{0,160}\bshowing=false\b", win_text
    ):
        is_locked = False
    else:
        trust_text = _shell_fast(serial, device, "dumpsys trust", timeout=5.0)
        if trust_text:
            current_lines = [
                line for line in trust_text.splitlines() if "(current)" in line
            ]
            trust_target = "\n".join(current_lines) if current_lines else trust_text
            if "deviceLocked=1" in trust_target or "deviceLocked=true" in trust_target:
                is_locked = True

    if not screen_on:
        if "mCurrentFocus=Window{" in win_text and "NotificationShade" in win_text:
            is_locked = True

    if screen_on and not is_locked:
        _unlock_cache[serial] = time.monotonic()
    else:
        _unlock_cache.pop(serial, None)

    return screen_on, is_locked


def get_current_ime(serial: str) -> str | None:
    """Return currently active default input method ID."""
    proc = run_adb(
        ["shell", "settings", "get", "secure", "default_input_method"],
        serial=serial,
        timeout=5.0,
        text=True,
    )
    if proc.returncode != 0:
        return None
    val = proc.stdout.strip()
    return val if val and val != "null" else None


def set_current_ime(serial: str, ime_id: str) -> bool:
    """Restore an input method by ID."""
    if not ime_id:
        return False
    proc = run_adb(["shell", "ime", "set", ime_id], serial=serial, timeout=5.0, text=True)
    return proc.returncode == 0


def wake_screen(serial: str, device: u2.Device | None = None) -> bool:
    """Turn on the screen without entering any lock PIN/password."""
    if device is not None:
        try:
            device.screen_on()
            time.sleep(0.25)
            return True
        except Exception:
            pass
    proc = run_adb(["shell", "input", "keyevent", "KEYCODE_WAKEUP"], serial=serial, timeout=5.0)
    return proc.returncode == 0


def _get_static_device_info(serial: str, info: dict[str, Any]) -> dict[str, Any]:
    """Return cached static device metadata (brand, model, ROM, OS version)."""
    cached = _static_info_cache.get(serial)
    if cached is not None:
        return cached

    props = _get_all_props(serial)
    brand = props.get("ro.product.brand") or _getprop(serial, "ro.product.brand") or "unknown"
    manufacturer = (
        props.get("ro.product.manufacturer") or _getprop(serial, "ro.product.manufacturer") or brand
    )
    model = (
        props.get("ro.product.model")
        or info.get("productName")
        or _getprop(serial, "ro.product.model")
        or "unknown"
    )
    android_ver = (
        props.get("ro.build.version.release") or _getprop(serial, "ro.build.version.release") or "unknown"
    )
    sdk_raw = props.get("ro.build.version.sdk") or _getprop(serial, "ro.build.version.sdk") or "0"
    sdk_int = int(sdk_raw) if sdk_raw.isdigit() else 0
    if props:
        rom_name, rom_version = _detect_rom_from_props(props, brand, manufacturer)
    else:
        rom_name, rom_version = detect_rom(serial, brand, manufacturer)

    static_info = {
        "brand": brand,
        "manufacturer": manufacturer,
        "model": model,
        "android_version": android_ver,
        "sdk_int": sdk_int,
        "rom_name": rom_name,
        "rom_version": rom_version,
    }
    _static_info_cache[serial] = static_info
    return static_info


def collect_device_state(
    serial: str,
    device: u2.Device,
    *,
    include_ime: bool = False,
    include_activity: bool = False,
) -> DeviceRuntimeState:
    """Gather live device metadata and state using cached static properties."""
    info = device.info
    static_info = _get_static_device_info(serial, info)
    screen_on, is_locked = detect_screen_and_lock(serial, device, info=info)

    current_pkg: str | None = info.get("currentPackageName") or None
    current_act: str | None = None
    if include_activity or not current_pkg:
        try:
            cur = device.app_current()
            current_pkg = cur.get("package") or current_pkg
            current_act = cur.get("activity")
        except Exception:
            pass

    width = int(info.get("displayWidth") or 0)
    height = int(info.get("displayHeight") or 0)
    if not width or not height:
        wm = run_adb(["shell", "wm", "size"], serial=serial, timeout=5.0, text=True)
        m = re.search(r"(\d+)x(\d+)", wm.stdout)
        if m:
            width, height = int(m.group(1)), int(m.group(2))

    return DeviceRuntimeState(
        serial=serial,
        brand=static_info["brand"],
        manufacturer=static_info["manufacturer"],
        model=static_info["model"],
        android_version=static_info["android_version"],
        sdk_int=static_info["sdk_int"],
        rom_name=static_info["rom_name"],
        rom_version=static_info["rom_version"],
        screen_on=screen_on,
        is_locked=is_locked,
        width=width,
        height=height,
        current_package=current_pkg,
        current_activity=current_act,
        current_ime=get_current_ime(serial) if include_ime else None,
    )


_IPV4_RE = re.compile(r"\b(?:inet\s+(?:addr:)?|src\s+)(\d{1,3}(?:\.\d{1,3}){3})\b")


def _extract_lan_ip(text: str) -> str | None:
    for m in _IPV4_RE.finditer(text or ""):
        ip = m.group(1)
        if not ip.startswith(("127.", "169.254.", "0.")):
            return ip
    return None


def get_device_wifi_ip(serial: str) -> str | None:
    """Read the attached Android device's current Wi-Fi LAN IPv4 address."""
    for cmd in (
        ["shell", "ip", "-f", "inet", "addr", "show", "wlan0"],
        ["shell", "ip", "route"],
        ["shell", "ifconfig", "wlan0"],
    ):
        proc = run_adb(cmd, serial=serial, timeout=5.0, text=True)
        if proc.returncode == 0 and proc.stdout:
            ip = _extract_lan_ip(proc.stdout)
            if ip:
                return ip
    return None


def enable_wifi_adb(device_id: str | None = None, *, port: int = 5555) -> dict[str, Any]:
    """Switch an attached USB Android phone to wireless ADB and connect automatically."""
    if port < 1024 or port > 65535:
        return {"ok": False, "action": "wifi_enable", "error": f"端口无效: {port}（请使用 1024–65535）"}

    devices = list_devices()
    usb_online = [d for d in devices if d.state == "device" and d.transport == "usb"]
    if device_id:
        serial = resolve_device_serial(device_id)
    elif len(usb_online) == 1:
        serial = usb_online[0].serial
    else:
        serial = resolve_device_serial(None)

    ip = get_device_wifi_ip(serial)
    if not ip:
        return {
            "ok": False,
            "action": "wifi_enable",
            "serial": serial,
            "error": "未检测到手机 Wi-Fi 局域网 IP。请先确认手机已连接与电脑相同的 Wi-Fi。",
        }

    tcpip_proc = run_adb(["tcpip", str(port)], serial=serial, timeout=10.0, text=True)
    if tcpip_proc.returncode != 0:
        return {
            "ok": False,
            "action": "wifi_enable",
            "serial": serial,
            "error": f"开启 adb tcpip {port} 失败: {(tcpip_proc.stderr or tcpip_proc.stdout).strip()}",
        }

    time.sleep(1.0)
    target = f"{ip}:{port}"
    conn_proc = run_adb(["connect", target], timeout=10.0, text=True)
    conn_out = (conn_proc.stdout or conn_proc.stderr or "").strip()
    ok = conn_proc.returncode == 0 and ("connected to" in conn_out.lower() or "already connected" in conn_out.lower())
    _resolved_serial_cache.clear()
    return {
        "ok": ok,
        "action": "wifi_enable",
        "usb_serial": serial,
        "ip": ip,
        "port": port,
        "wifi_target": target,
        "detail": conn_out,
        "next_step": f"无线 ADB 已就绪（{target}），现在可以安全拔掉 USB 线。" if ok else "请确认电脑与手机在同一 Wi-Fi 网段且路由器未开启 AP 隔离。",
    }


def _normalize_endpoint(
    address: str | None = None,
    *,
    ip: str | None = None,
    port: int | str | None = None,
    default_port: int | None = 5555,
) -> str:
    """Normalize user-entered IP:port strings (full-width colons, whitespace, or split fields)."""
    raw = (address or "").strip().replace("：", ":").replace(" ", "")
    if raw:
        if ":" not in raw:
            if port is not None and str(port).strip():
                return f"{raw}:{str(port).strip()}"
            if default_port is not None:
                return f"{raw}:{default_port}"
        return raw
    clean_ip = (ip or "").strip().replace("：", ":").replace(" ", "")
    if not clean_ip:
        return ""
    if ":" in clean_ip:
        return clean_ip
    if port is not None and str(port).strip():
        return f"{clean_ip}:{str(port).strip()}"
    if default_port is not None:
        return f"{clean_ip}:{default_port}"
    return clean_ip


def connect_wifi_adb(
    address: str = "",
    *,
    ip: str | None = None,
    port: int | str | None = None,
    pair_address: str | None = None,
    pair_port: int | str | None = None,
    pair_code: str | None = None,
) -> dict[str, Any]:
    """Connect (and optionally pair on Android 11+) to a wireless ADB endpoint."""
    addr = _normalize_endpoint(address, ip=ip, port=port, default_port=5555 if (address or ip) else None)
    pair_ip = ip or (addr.split(":", 1)[0] if ":" in addr else None)
    pair_target = _normalize_endpoint(pair_address, ip=pair_ip if pair_port else None, port=pair_port, default_port=None)
    clean_code = (pair_code or "").strip().replace(" ", "")

    if not addr and not (pair_target and clean_code):
        return {
            "ok": False,
            "action": "wifi_connect",
            "error": "请提供无线目标地址（如 192.168.1.10:5555），或提供配对地址与 6 位配对码。",
        }

    pair_detail: str | None = None
    paired_ok = False
    if pair_target or clean_code:
        if not (pair_target and clean_code):
            return {
                "ok": False,
                "action": "wifi_connect",
                "error": "配对模式需同时提供配对地址（IP:配对端口）和 6 位配对码。",
            }
        pair_proc = run_adb(["pair", pair_target, clean_code], timeout=15.0, text=True)
        pair_detail = (pair_proc.stdout or pair_proc.stderr or "").strip()
        if pair_proc.returncode != 0 or "failed" in pair_detail.lower():
            return {
                "ok": False,
                "action": "wifi_connect",
                "status": "pair_failed",
                "pair_target": pair_target,
                "pair_detail": pair_detail,
                "error": f"无线配对失败: {pair_detail}",
                "next_step": "请重新点击手机「使用配对码配对设备」获取最新的配对端口与 6 位配对码后重试。",
            }
        paired_ok = True
        if not addr:
            return {
                "ok": True,
                "action": "wifi_pair",
                "status": "paired_need_connect_port",
                "pair_target": pair_target,
                "pair_detail": pair_detail,
                "next_step": "配对已成功！请查看手机「无线调试」主页面顶部当前的 IP 地址和端口，再调用 wifi_connect(action='connect', address='IP:端口') 完成连接。",
            }

    conn_proc = run_adb(["connect", addr], timeout=10.0, text=True)
    conn_out = (conn_proc.stdout or conn_proc.stderr or "").strip()
    ok = conn_proc.returncode == 0 and ("connected to" in conn_out.lower() or "already connected" in conn_out.lower())
    _resolved_serial_cache.clear()
    out: dict[str, Any] = {
        "ok": ok,
        "action": "wifi_connect",
        "wifi_target": addr,
        "detail": conn_out,
    }
    if pair_detail:
        out["pair_detail"] = pair_detail
    if ok:
        out["status"] = "connected"
        out["next_step"] = f"已通过无线 ADB 连接到 {addr}，现在可以直接操控手机。"
    elif paired_ok:
        out["status"] = "paired_need_refresh_port"
        out["next_step"] = (
            "配对已成功，但手机「无线调试」主页面的调试端口可能已刷新（常见于 10061 积极拒绝）。"
            "请查看手机当前显示的最新 IP:端口，直接连接即可（无需再次输入配对码）。"
        )
    else:
        out["status"] = "connect_failed"
        out["next_step"] = (
            "连接失败：请确认调试端口未刷新、电脑与手机在同一 Wi-Fi 且未开启 AP 隔离（校园网可尝试手机/电脑开热点互连）。"
        )
    return out


def disconnect_wifi_adb(address: str | None = None) -> dict[str, Any]:
    """Disconnect a specific wireless ADB device or all wireless ADB devices."""
    clean = _normalize_endpoint(address, default_port=None) if address else ""
    args = ["disconnect", clean] if clean else ["disconnect"]
    proc = run_adb(args, timeout=10.0, text=True)
    _resolved_serial_cache.clear()
    return {
        "ok": proc.returncode == 0,
        "action": "wifi_disconnect",
        "target": clean or "all",
        "detail": (proc.stdout or proc.stderr or "").strip(),
    }
