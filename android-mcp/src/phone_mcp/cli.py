"""1:1 Typer CLI exposing all Android phone control capabilities alongside the MCP server."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import typer

from .actions import perform_action
from .app_control import control_app
from .clipboard import sync_device_clipboard
from .device import (
    collect_device_state,
    connect_wifi_adb,
    disconnect_wifi_adb,
    enable_wifi_adb,
    list_devices,
    use_device,
)
from .doctor import run_doctor
from .mcp_server import serve_stdio
from .media import transfer_device_media
from .notifications import read_notifications
from .observe import observe_screen
from .voice import hold_and_play_audio
from .wifi_ui import serve_wifi_ui

app = typer.Typer(
    name="phone-mcp",
    help="Android Phone Use MCP Server & CLI (ColorOS / OriginOS / AOSP).",
    no_args_is_help=True,
)


def _emit(payload: Any) -> None:
    typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))


@app.command("serve")
def cmd_serve() -> None:
    """Start the FastMCP stdio server."""
    serve_stdio()


@app.command("devices")
def cmd_devices(device: str | None = typer.Option(None, "--device", "-d", help="ADB serial or ip:port")) -> None:
    """List attached ADB devices and inspect selected device state."""
    async def _run() -> dict[str, Any]:
        devs = list_devices()
        if not devs:
            return {"ok": False, "devices": [], "error": "No ADB devices attached."}
        async with use_device(device) as (serial, dev):
            state = collect_device_state(serial, dev, include_ime=True)
            return {"ok": True, "devices": [d.to_dict() for d in devs], "selected": state.to_dict()}

    _emit(asyncio.run(_run()))


@app.command("doctor")
def cmd_doctor(device: str | None = typer.Option(None, "--device", "-d")) -> None:
    """Run ADB, permissions, screencap, and input-injection diagnostics."""
    _emit(asyncio.run(run_doctor(device_id=device)))


@app.command("observe")
def cmd_observe(
    device: str | None = typer.Option(None, "--device", "-d"),
    screenshot: bool = typer.Option(False, "--screenshot", "-s", help="Capture compressed screenshot"),
    som: bool = typer.Option(False, "--som", help="Draw Set-of-Mark element boxes on screenshot"),
    max_elements: int = typer.Option(80, "--max-elements"),
    max_width: int = typer.Option(720, "--max-width"),
    base64_out: bool = typer.Option(False, "--base64", help="Embed base64 image in JSON output"),
) -> None:
    """Inspect current UI elements and optional screenshot."""
    res = asyncio.run(
        observe_screen(
            device_id=device,
            include_screenshot=screenshot,
            som=som,
            max_elements=max_elements,
            max_width=max_width,
            return_base64=base64_out,
        )
    )
    _emit(res)


@app.command("act")
def cmd_act(
    action: str = typer.Argument(..., help="tap | double_tap | long_press | type_text | swipe | scroll_find | key | wait"),
    device: str | None = typer.Option(None, "--device", "-d"),
    ref: str | None = typer.Option(None, "--ref", "-r"),
    text: str | None = typer.Option(None, "--text", "-t"),
    resource_id: str | None = typer.Option(None, "--id"),
    x: float | None = typer.Option(None, "--x"),
    y: float | None = typer.Option(None, "--y"),
    coord_mode: str = typer.Option("auto", "--coord-mode"),
    start_x: float | None = typer.Option(None, "--start-x"),
    start_y: float | None = typer.Option(None, "--start-y"),
    end_x: float | None = typer.Option(None, "--end-x"),
    end_y: float | None = typer.Option(None, "--end-y"),
    direction: str | None = typer.Option(None, "--direction"),
    input_text: str | None = typer.Option(None, "--input"),
    clear: bool = typer.Option(False, "--clear"),
    submit: bool = typer.Option(False, "--submit"),
    key: str | None = typer.Option(None, "--key"),
    duration_ms: int | None = typer.Option(None, "--duration-ms"),
    max_swipes: int = typer.Option(5, "--max-swipes"),
    seconds: float = typer.Option(1.0, "--seconds"),
    confirm_token: str | None = typer.Option(None, "--confirm-token"),
) -> None:
    """Execute a single UI interaction action."""
    res = asyncio.run(
        perform_action(
            device_id=device,
            action=action,
            ref=ref,
            text=text,
            resource_id=resource_id,
            x=x,
            y=y,
            coord_mode=coord_mode,
            start_x=start_x,
            start_y=start_y,
            end_x=end_x,
            end_y=end_y,
            direction=direction,
            input_text=input_text,
            clear=clear,
            submit=submit,
            key=key,
            duration_ms=duration_ms,
            max_swipes=max_swipes,
            seconds=seconds,
            confirm_token=confirm_token,
        )
    )
    _emit(res)


@app.command("app")
def cmd_app(
    action: str = typer.Argument(..., help="launch | stop | list | current | open_url | wake"),
    target: str | None = typer.Argument(None, help="App Chinese/English name, package, or URL"),
    device: str | None = typer.Option(None, "--device", "-d"),
) -> None:
    """Launch/stop apps, open DeepLinks, or wake the screen."""
    _emit(asyncio.run(control_app(action=action, target=target, device_id=device)))


@app.command("notifications")
def cmd_notifications(
    device: str | None = typer.Option(None, "--device", "-d"),
    package: str | None = typer.Option(None, "--package", "-p"),
    limit: int = typer.Option(20, "--limit", "-n"),
) -> None:
    """Read current notifications and extract verification codes."""
    _emit(asyncio.run(read_notifications(device_id=device, package_filter=package, limit=limit)))


@app.command("clipboard")
def cmd_clipboard(
    mode: str = typer.Argument("read", help="read | write | pc_to_phone | phone_to_pc"),
    text: str | None = typer.Option(None, "--text", "-t"),
    device: str | None = typer.Option(None, "--device", "-d"),
) -> None:
    """Read, write, or sync clipboard between PC and phone."""
    _emit(asyncio.run(sync_device_clipboard(mode=mode, text=text, device_id=device)))


@app.command("media")
def cmd_media(
    mode: str = typer.Argument(..., help="push | pull"),
    local_path: str = typer.Argument(..., help="Local file path"),
    remote_path: str | None = typer.Option(None, "--remote", "-r"),
    media_type: str = typer.Option("auto", "--type", help="auto | audio | image | video | file"),
    play: bool = typer.Option(False, "--play", help="Play audio immediately after push"),
    device: str | None = typer.Option(None, "--device", "-d"),
) -> None:
    """Transfer files/images/audio between PC and phone with MediaStore refresh."""
    _emit(
        asyncio.run(
            transfer_device_media(
                mode=mode,
                local_path=local_path,
                remote_path=remote_path,
                media_type=media_type,
                play=play,
                device_id=device,
            )
        )
    )


@app.command("hold-audio")
def cmd_hold_audio(
    audio_path: str = typer.Argument(..., help="Local PC audio file (.wav / .mp3 / .m4a ...)"),
    device: str | None = typer.Option(None, "--device", "-d"),
    ref: str | None = typer.Option(None, "--ref", "-r"),
    text: str | None = typer.Option(None, "--text", "-t"),
    resource_id: str | None = typer.Option(None, "--id"),
    x: float | None = typer.Option(None, "--x"),
    y: float | None = typer.Option(None, "--y"),
    coord_mode: str = typer.Option("auto", "--coord-mode"),
    pre_delay_ms: int = typer.Option(350, "--pre-delay-ms"),
    post_delay_ms: int = typer.Option(300, "--post-delay-ms"),
    confirm_token: str | None = typer.Option(None, "--confirm-token"),
    observe_after: bool = typer.Option(False, "--observe-after"),
) -> None:
    """Hold a record button on phone while playing a local PC audio file, then release."""
    _emit(
        asyncio.run(
            hold_and_play_audio(
                audio_path=audio_path,
                device_id=device,
                ref=ref,
                text=text,
                resource_id=resource_id,
                x=x,
                y=y,
                coord_mode=coord_mode,
                pre_delay_ms=pre_delay_ms,
                post_delay_ms=post_delay_ms,
                confirm_token=confirm_token,
                observe_after=observe_after,
            )
        )
    )


@app.command("wifi")
def cmd_wifi(
    action: str = typer.Argument(..., help="enable（USB 一键转无线）| connect | disconnect"),
    address: str | None = typer.Argument(None, help="无线地址 IP:端口（connect/disconnect 可选）"),
    port: int = typer.Option(5555, "--port", "-p", help="enable 时开启的无线 ADB 端口"),
    pair_addr: str | None = typer.Option(None, "--pair-addr", help="Android 11+ 无线配对 IP:端口"),
    pair_code: str | None = typer.Option(None, "--pair-code", help="Android 11+ 6 位配对码"),
    device: str | None = typer.Option(None, "--device", "-d", help="指定 USB 设备序列号"),
) -> None:
    """Enable, connect, or disconnect wireless ADB."""
    act = action.strip().lower()
    if act == "enable":
        _emit(enable_wifi_adb(device_id=device, port=port))
    elif act == "connect":
        _emit(connect_wifi_adb(address or "", pair_address=pair_addr, pair_code=pair_code))
    elif act == "disconnect":
        _emit(disconnect_wifi_adb(address))
    else:
        _emit({"ok": False, "error": f"不支持的 wifi 子命令: {action}（可选: enable, connect, disconnect）"})


@app.command("wifi-ui")
def cmd_wifi_ui(
    port: int = typer.Option(8765, "--port", "-p", help="本地 Web 向导监听端口（仅绑定 127.0.0.1）"),
    no_browser: bool = typer.Option(False, "--no-browser", help="启动时不自动打开浏览器"),
) -> None:
    """Launch the local Web UI for wireless pairing & connection (no manual CLI commands)."""
    serve_wifi_ui(port=port, open_browser=not no_browser)


def main() -> None:
    """Console script entry point."""
    app()


if __name__ == "__main__":
    main()
