"""HDC discovery, device target selection, static metadata caching, and lock detection."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .config import get_settings


class HarmonyDeviceError(RuntimeError):
    """Raised when hdc or a HarmonyOS NEXT device is unavailable."""


@dataclass(slots=True)
class HarmonyDeviceSummary:
    serial: str
    transport: str = "usb"
    state: str = "connected"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class HarmonyDeviceState:
    serial: str
    brand: str
    model: str
    os_version: str
    api_version: str
    screen_on: bool
    is_locked: bool
    width: int
    height: int
    current_bundle: str | None
    current_ability: str | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_static_cache: dict[str, dict[str, Any]] = {}


def clear_device_cache() -> None:
    _static_cache.clear()


def find_hdc_path() -> str:
    """Locate Huawei HarmonyOS `hdc` executable."""
    settings = get_settings()
    candidates: list[str] = []
    if settings.hdc_path:
        candidates.append(settings.hdc_path)
    which_hdc = shutil.which("hdc")
    if which_hdc:
        candidates.append(which_hdc)

    for env_var in ("DEVECO_SDK_HOME", "HARMONY_SDK_HOME", "OHOS_SDK_HOME"):
        root = os.environ.get(env_var)
        if root:
            exe = "hdc.exe" if os.name == "nt" else "hdc"
            candidates.append(str(Path(root) / "default" / "openharmony" / "toolchains" / exe))
            candidates.append(str(Path(root) / "toolchains" / exe))

    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA", "")
        candidates.extend(
            [
                r"D:\DevEco Studio\sdk\default\openharmony\toolchains\hdc.exe",
                r"C:\Program Files\Huawei\DevEco Studio\sdk\default\openharmony\toolchains\hdc.exe",
                str(Path(local) / "Huawei" / "Sdk" / "openharmony" / "toolchains" / "hdc.exe")
                if local
                else "",
            ]
        )

    for cand in candidates:
        if cand and Path(cand).is_file():
            return cand

    raise HarmonyDeviceError(
        "未找到 hdc 可执行文件。请安装华为 DevEco Studio / Command Line Tools，或通过环境变量 HARMONY_MCP_HDC_PATH 指定 hdc.exe 路径。"
    )


def run_hdc(
    args: list[str],
    *,
    serial: str | None = None,
    timeout: float = 15.0,
    text: bool = True,
) -> subprocess.CompletedProcess[Any]:
    hdc = find_hdc_path()
    cmd = [hdc]
    if serial:
        cmd.extend(["-t", serial])
    cmd.extend(args)
    return subprocess.run(
        cmd,
        capture_output=True,
        text=text,
        encoding="utf-8" if text else None,
        errors="replace" if text else None,
        timeout=timeout,
    )


def list_devices() -> list[HarmonyDeviceSummary]:
    proc = run_hdc(["list", "targets"], timeout=10.0, text=True)
    if proc.returncode != 0:
        raise HarmonyDeviceError(f"执行 hdc list targets 失败: {proc.stderr.strip()}")
    devices: list[HarmonyDeviceSummary] = []
    for raw in proc.stdout.splitlines():
        line = raw.strip()
        if not line or line == "[Empty]" or line.startswith("["):
            continue
        parts = line.split()
        serial = parts[0]
        state_raw = parts[1].lower() if len(parts) >= 2 else "connected"
        transport = "wifi" if ":" in serial else "usb"
        devices.append(HarmonyDeviceSummary(serial=serial, transport=transport, state=state_raw))
    return devices


def resolve_device_serial(device_id: str | None = None) -> str:
    settings = get_settings()
    target = device_id or settings.default_device
    devices = list_devices()

    if target:
        matched = next((d for d in devices if d.serial == target), None)
        if matched is None and ":" in target:
            conn = run_hdc(["tconn", target], timeout=10.0, text=True)
            if conn.returncode == 0:
                devices = list_devices()
                matched = next((d for d in devices if d.serial == target), None)
        if matched is None:
            avail = ", ".join(f"{d.serial}({d.state})" for d in devices) or "无"
            raise HarmonyDeviceError(f"未找到鸿蒙设备 {target!r}。当前已连接设备: {avail}")
        if matched.state == "unauthorized":
            raise HarmonyDeviceError(
                f"鸿蒙设备 {matched.serial} 尚未信任此电脑的 HDC 调试密钥（Unauthorized）。请解锁手机，在弹出的「是否允许 USB 调试」对话框中勾选“始终允许”并点击确定；若未弹窗，可重新插拔 USB 线或关闭再重开「USB 调试」。"
            )
        return matched.serial

    if len(devices) == 1:
        if devices[0].state == "unauthorized":
            raise HarmonyDeviceError(
                f"鸿蒙设备 {devices[0].serial} 尚未信任此电脑的 HDC 调试密钥（Unauthorized）。请解锁手机，在弹出的「是否允许 USB 调试」对话框中勾选“始终允许”并点击确定；若未弹窗，可重新插拔 USB 线或关闭再重开「USB 调试」。"
            )
        return devices[0].serial
    if not devices:
        raise HarmonyDeviceError(
            "未检测到任何 HarmonyOS NEXT 设备。请用 USB 连接手机并开启「开发者选项 -> USB 调试」，然后允许电脑调试。"
        )
    avail = ", ".join(f"{d.serial}({d.state})" for d in devices)
    raise HarmonyDeviceError(f"检测到多台鸿蒙设备，请通过 device_id 指定: {avail}")


def _param_get(serial: str, key: str) -> str:
    proc = run_hdc(["shell", "param", "get", key], serial=serial, timeout=5.0, text=True)
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _get_static_info(serial: str) -> dict[str, Any]:
    cached = _static_cache.get(serial)
    if cached is not None:
        return cached
    brand = _param_get(serial, "const.product.brand") or "HUAWEI"
    model = _param_get(serial, "const.product.model") or "HarmonyOS"
    os_ver = (
        _param_get(serial, "const.product.software.version")
        or _param_get(serial, "const.ohos.fullname")
        or "HarmonyOS NEXT"
    )
    api_ver = _param_get(serial, "const.ohos.apiversion") or "unknown"

    width, height = 1260, 2720
    render = run_hdc(
        ["shell", "hidumper", "-s", "RenderService", "-a", "screen"],
        serial=serial,
        timeout=6.0,
        text=True,
    )
    if render.returncode == 0 and render.stdout:
        m = re.search(r"(?:render size|physical screen resolution|activeMode)[^\d]*(\d{3,4})\s*[xX\*]\s*(\d{3,4})", render.stdout, re.IGNORECASE)
        if m:
            width, height = int(m.group(1)), int(m.group(2))

    info = {
        "brand": brand,
        "model": model,
        "os_version": os_ver,
        "api_version": api_ver,
        "width": width,
        "height": height,
    }
    _static_cache[serial] = info
    return info


def detect_screen_and_lock(serial: str) -> tuple[bool, bool]:
    """Detect `(screen_on, is_locked)` via DisplayPowerManagerService / PowerManagerService."""
    screen_on = True
    disp = run_hdc(
        ["shell", "hidumper", "-s", "DisplayPowerManagerService", "-a", "-a"],
        serial=serial,
        timeout=5.0,
        text=True,
    )
    parsed_display_state = False
    if disp.returncode == 0 and disp.stdout:
        m = re.search(r"Display\s+Id=\d+\s+State=(\d+)", disp.stdout)
        if m:
            # OpenHarmony DisplayState: 1=OFF, 2=ON, 3=DOZE, 4=DOZE_SUSPEND, 5=VR, 6=ON_SUSPEND
            screen_on = int(m.group(1)) in (2, 5)
            parsed_display_state = True

    if not parsed_display_state:
        pwr = run_hdc(
            ["shell", "hidumper", "-s", "PowerManagerService", "-a", "-s"],
            serial=serial,
            timeout=5.0,
            text=True,
        )
        if pwr.returncode == 0 and pwr.stdout:
            low = pwr.stdout.lower()
            if "state=sleep" in low or "state=inactive" in low or "screenoff" in low:
                screen_on = False

    is_locked = False
    lock_proc = run_hdc(
        ["shell", "hidumper", "-s", "ScreenlockService", "-a", "-a"],
        serial=serial,
        timeout=5.0,
        text=True,
    )
    if lock_proc.returncode == 0 and lock_proc.stdout:
        low = lock_proc.stdout.lower()
        if "islocked: true" in low or "islocked=true" in low or "screenlocked: 1" in low or "locked=true" in low:
            is_locked = True
    return screen_on, is_locked


def get_foreground_ability(serial: str) -> tuple[str | None, str | None]:
    """Read foreground `(bundle_name, ability_name)` via `aa dump -l`."""
    proc = run_hdc(["shell", "aa", "dump", "-l"], serial=serial, timeout=6.0, text=True)
    if proc.returncode != 0 or not proc.stdout:
        return None, None
    text = proc.stdout
    blocks = re.split(r"(?=AbilityRecord ID #)", text)
    for block in blocks:
        if "state #FOREGROUND" in block or "app state #FOREGROUND" in block:
            bundle_m = re.search(r"bundle name \[([^\]]+)\]", block)
            ability_m = re.search(r"(?:main name|ability name) \[([^\]]+)\]", block)
            if bundle_m:
                return (
                    bundle_m.group(1),
                    ability_m.group(1) if ability_m else None,
                )
    bundle_m = re.search(r"bundle name \[([^\]]+)\]", text)
    ability_m = re.search(r"(?:main name|ability name) \[([^\]]+)\]", text)
    return (
        bundle_m.group(1) if bundle_m else None,
        ability_m.group(1) if ability_m else None,
    )


def wake_screen(serial: str) -> bool:
    proc = run_hdc(["shell", "power-shell", "wakeup"], serial=serial, timeout=5.0, text=True)
    return proc.returncode == 0


def collect_device_state(serial: str) -> HarmonyDeviceState:
    static = _get_static_info(serial)
    screen_on, is_locked = detect_screen_and_lock(serial)
    bundle, ability = get_foreground_ability(serial)
    return HarmonyDeviceState(
        serial=serial,
        brand=static["brand"],
        model=static["model"],
        os_version=static["os_version"],
        api_version=static["api_version"],
        screen_on=screen_on,
        is_locked=is_locked,
        width=static["width"],
        height=static["height"],
        current_bundle=bundle,
        current_ability=ability,
    )


_IPV4_RE = re.compile(r"\b(?:inet\s+(?:addr:)?|src\s+)(\d{1,3}(?:\.\d{1,3}){3})\b")


def _extract_lan_ip(text: str) -> str | None:
    for m in _IPV4_RE.finditer(text or ""):
        ip = m.group(1)
        if not ip.startswith(("127.", "169.254.", "0.")):
            return ip
    return None


def get_device_wifi_ip(serial: str) -> str | None:
    """Read the attached HarmonyOS device's current Wi-Fi LAN IPv4 address."""
    for cmd in (
        ["shell", "ifconfig", "wlan0"],
        ["shell", "ip", "-f", "inet", "addr", "show", "wlan0"],
        ["shell", "ip", "route"],
    ):
        proc = run_hdc(cmd, serial=serial, timeout=5.0, text=True)
        if proc.returncode == 0 and proc.stdout:
            ip = _extract_lan_ip(proc.stdout)
            if ip:
                return ip
    return None


def enable_wifi_hdc(device_id: str | None = None, *, port: int = 5555) -> dict[str, Any]:
    """Switch an attached USB HarmonyOS NEXT device to wireless HDC and connect."""
    if port < 1024 or port > 65535:
        return {"ok": False, "action": "wifi_enable", "error": f"端口无效: {port}（请使用 1024–65535）"}

    devices = list_devices()
    usb_online = [d for d in devices if d.transport == "usb" and d.state != "unauthorized"]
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
            "error": "未检测到鸿蒙手机 Wi-Fi 局域网 IP。请确认手机已连接与电脑相同的 Wi-Fi。",
        }

    tmode_proc = run_hdc(["tmode", "port", str(port)], serial=serial, timeout=10.0, text=True)
    if tmode_proc.returncode != 0:
        return {
            "ok": False,
            "action": "wifi_enable",
            "serial": serial,
            "error": f"开启 hdc tmode port {port} 失败: {(tmode_proc.stderr or tmode_proc.stdout).strip()}",
        }

    time.sleep(1.0)
    target = f"{ip}:{port}"
    conn_proc = run_hdc(["tconn", target], timeout=10.0, text=True)
    conn_out = (conn_proc.stdout or conn_proc.stderr or "").strip()
    ok = conn_proc.returncode == 0 and "fail" not in conn_out.lower()
    return {
        "ok": ok,
        "action": "wifi_enable",
        "usb_serial": serial,
        "ip": ip,
        "port": port,
        "wifi_target": target,
        "detail": conn_out,
        "next_step": f"无线 HDC 已就绪（{target}），现在可以安全拔掉 USB 线。" if ok else "请确认电脑与手机在同一 Wi-Fi 网段，或直接从手机「无线调试」页面获取 IP:端口后使用 wifi connect。",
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


def connect_wifi_hdc(
    address: str = "",
    *,
    ip: str | None = None,
    port: int | str | None = None,
) -> dict[str, Any]:
    """Connect to a HarmonyOS NEXT wireless HDC endpoint (`IP:PORT`)."""
    addr = _normalize_endpoint(address, ip=ip, port=port, default_port=5555)
    if not addr:
        return {"ok": False, "action": "wifi_connect", "error": "请提供无线目标地址，例如 192.168.1.20:5555"}
    proc = run_hdc(["tconn", addr], timeout=10.0, text=True)
    out = (proc.stdout or proc.stderr or "").strip()
    ok = proc.returncode == 0 and "fail" not in out.lower()
    return {
        "ok": ok,
        "action": "wifi_connect",
        "status": "connected" if ok else "connect_failed",
        "wifi_target": addr,
        "detail": out,
        "next_step": (
            f"已无线连接到鸿蒙设备 {addr}；若手机弹出授权框请点击允许。"
            if ok
            else "连接失败：请确认手机已开启「无线调试」、端口号未刷新且与电脑在同一 Wi-Fi（无 AP 隔离）。"
        ),
    }


def disconnect_wifi_hdc(
    address: str = "",
    *,
    ip: str | None = None,
    port: int | str | None = None,
) -> dict[str, Any]:
    """Disconnect a wireless HDC target (`hdc tconn <IP:PORT> -remove`)."""
    addr = _normalize_endpoint(address, ip=ip, port=port, default_port=5555)
    if not addr:
        return {"ok": False, "action": "wifi_disconnect", "error": "请提供要断开的无线地址 IP:端口。"}
    proc = run_hdc(["tconn", addr, "-remove"], timeout=10.0, text=True)
    return {
        "ok": proc.returncode == 0,
        "action": "wifi_disconnect",
        "wifi_target": addr,
        "detail": (proc.stdout or proc.stderr or "").strip(),
    }
