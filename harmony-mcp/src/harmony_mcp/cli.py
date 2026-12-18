"""1:1 Typer CLI for harmony-mcp."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import typer

from .actions import perform_action
from .app_control import control_app
from .doctor import run_doctor
from .hdc import (
    collect_device_state,
    connect_wifi_hdc,
    disconnect_wifi_hdc,
    enable_wifi_hdc,
    list_devices,
    resolve_device_serial,
)
from .mcp_server import serve_stdio
from .media import transfer_device_media
from .observe import observe_screen
from .voice import hold_and_play_audio

app = typer.Typer(name="harmony-mcp", help="HarmonyOS NEXT (5+) MCP Server & CLI.", no_args_is_help=True)


def _emit(payload: Any) -> None:
    typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))


@app.command("serve")
def cmd_serve() -> None:
    serve_stdio()


@app.command("devices")
def cmd_devices(device: str | None = typer.Option(None, "--device", "-d")) -> None:
    try:
        devs = list_devices()
        if not devs:
            _emit({"ok": False, "devices": [], "error": "No hdc devices attached."})
            return
        serial = resolve_device_serial(device)
        state = collect_device_state(serial)
        _emit({"ok": True, "devices": [d.to_dict() for d in devs], "selected": state.to_dict()})
    except Exception as exc:
        _emit({"ok": False, "error": str(exc)})


@app.command("doctor")
def cmd_doctor(device: str | None = typer.Option(None, "--device", "-d")) -> None:
    _emit(asyncio.run(run_doctor(device_id=device)))


@app.command("observe")
def cmd_observe(
    device: str | None = typer.Option(None, "--device", "-d"),
    screenshot: bool = typer.Option(False, "--screenshot", "-s"),
    som: bool = typer.Option(False, "--som"),
    max_elements: int = typer.Option(80, "--max-elements"),
) -> None:
    _emit(asyncio.run(observe_screen(device_id=device, include_screenshot=screenshot, som=som, max_elements=max_elements)))


@app.command("act")
def cmd_act(
    action: str = typer.Argument(...),
    device: str | None = typer.Option(None, "--device", "-d"),
    ref: str | None = typer.Option(None, "--ref", "-r"),
    text: str | None = typer.Option(None, "--text", "-t"),
    resource_id: str | None = typer.Option(None, "--id"),
    x: float | None = typer.Option(None, "--x"),
    y: float | None = typer.Option(None, "--y"),
    direction: str | None = typer.Option(None, "--direction"),
    input_text: str | None = typer.Option(None, "--input"),
    submit: bool = typer.Option(False, "--submit"),
    key: str | None = typer.Option(None, "--key"),
    confirm_token: str | None = typer.Option(None, "--confirm-token"),
) -> None:
    _emit(
        asyncio.run(
            perform_action(
                device_id=device,
                action=action,
                ref=ref,
                text=text,
                resource_id=resource_id,
                x=x,
                y=y,
                direction=direction,
                input_text=input_text,
                submit=submit,
                key=key,
                confirm_token=confirm_token,
            )
        )
    )


@app.command("app")
def cmd_app(
    action: str = typer.Argument(...),
    target: str | None = typer.Argument(None),
    device: str | None = typer.Option(None, "--device", "-d"),
) -> None:
    _emit(asyncio.run(control_app(action=action, target=target, device_id=device)))


@app.command("media")
def cmd_media(
    mode: str = typer.Argument(...),
    local_path: str = typer.Argument(...),
    remote_path: str | None = typer.Option(None, "--remote", "-r"),
    device: str | None = typer.Option(None, "--device", "-d"),
) -> None:
    _emit(asyncio.run(transfer_device_media(mode=mode, local_path=local_path, remote_path=remote_path, device_id=device)))


@app.command("hold-audio")
def cmd_hold_audio(
    audio_path: str = typer.Argument(...),
    device: str | None = typer.Option(None, "--device", "-d"),
    ref: str | None = typer.Option(None, "--ref", "-r"),
    text: str | None = typer.Option(None, "--text", "-t"),
    x: float | None = typer.Option(None, "--x"),
    y: float | None = typer.Option(None, "--y"),
    confirm_token: str | None = typer.Option(None, "--confirm-token"),
) -> None:
    _emit(
        asyncio.run(
            hold_and_play_audio(
                audio_path=audio_path, device_id=device, ref=ref, text=text, x=x, y=y, confirm_token=confirm_token
            )
        )
    )


@app.command("wifi")
def cmd_wifi(
    action: str = typer.Argument(..., help="enable（USB 一键转无线）| connect | disconnect"),
    address: str | None = typer.Argument(None, help="无线地址 IP:端口（connect/disconnect 必填）"),
    port: int = typer.Option(5555, "--port", "-p", help="enable 时开启的无线 HDC 端口"),
    device: str | None = typer.Option(None, "--device", "-d", help="指定 USB 设备序列号"),
) -> None:
    """Enable, connect, or disconnect wireless HDC."""
    act = action.strip().lower()
    if act == "enable":
        _emit(enable_wifi_hdc(device_id=device, port=port))
    elif act == "connect":
        _emit(connect_wifi_hdc(address or ""))
    elif act == "disconnect":
        _emit(disconnect_wifi_hdc(address or ""))
    else:
        _emit({"ok": False, "error": f"不支持的 wifi 子命令: {action}（可选: enable, connect, disconnect）"})


def main() -> None:
    app()


if __name__ == "__main__":
    main()
