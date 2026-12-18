"""FastMCP server for HarmonyOS NEXT (5+) via hdc & uitest."""

from __future__ import annotations

import json
from typing import Any

from anyio import to_thread
from fastmcp import FastMCP
from fastmcp.tools import ToolResult
from fastmcp.utilities.types import Image
from mcp.types import TextContent

from .actions import perform_action, perform_batch_actions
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
from .media import transfer_device_media
from .observe import observe_screen
from .voice import hold_and_play_audio as _hold_and_play_audio

mcp = FastMCP(
    name="harmony-mcp",
    instructions=(
        "HarmonyOS NEXT (5+) Phone Use MCP Server (hdc + uitest). "
        "先调用 observe(include_screenshot=False) 获取 e1, e2... 元素列表，再用 act(ref=...) 操作；"
        "默认 act/batch_act 会自动返回 post_observe，禁止每步都截图。"
    ),
)


@mcp.tool()
async def device_status(device_id: str | None = None) -> dict[str, Any]:
    """列出已连接的 hdc 鸿蒙设备，并查看亮屏/锁屏/系统版本与前台应用状态。"""
    try:
        devices = await to_thread.run_sync(list_devices)
        if not devices:
            return {"ok": False, "devices": [], "error": "未检测到任何 hdc 设备。"}
        serial = await to_thread.run_sync(resolve_device_serial, device_id)
        state = await to_thread.run_sync(collect_device_state, serial)
        return {"ok": True, "devices": [d.to_dict() for d in devices], "selected": state.to_dict()}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@mcp.tool()
async def doctor(device_id: str | None = None) -> dict[str, Any]:
    """检查 hdc 路径、鸿蒙设备连接、uitest dumpLayout 与 snapshot_display 状态。"""
    return await run_doctor(device_id=device_id)


@mcp.tool()
async def observe(
    device_id: str | None = None,
    include_screenshot: bool = False,
    som: bool = False,
    max_elements: int = 80,
    max_width: int = 720,
    return_base64: bool = False,
) -> dict[str, Any] | ToolResult:
    """获取 HarmonyOS NEXT 页面精简交互元素列表（e1, e2...）。默认保持 include_screenshot=False, som=False；仅当元素树为空或无标签时才截图。"""
    result = await observe_screen(
        device_id=device_id,
        include_screenshot=include_screenshot,
        som=som,
        max_elements=max_elements,
        max_width=max_width,
        return_base64=return_base64,
    )
    image_path = result.get("screenshot_path")
    if image_path and (include_screenshot or som):
        return ToolResult(
            content=[
                TextContent(type="text", text=json.dumps(result, ensure_ascii=False, indent=2)),
                Image(path=image_path),
            ],
            structured_content=result,
        )
    return result


@mcp.tool()
async def act(
    action: str,
    device_id: str | None = None,
    ref: str | None = None,
    text: str | None = None,
    resource_id: str | None = None,
    x: float | None = None,
    y: float | None = None,
    coord_mode: str = "auto",
    start_x: float | None = None,
    start_y: float | None = None,
    end_x: float | None = None,
    end_y: float | None = None,
    direction: str | None = None,
    input_text: str | None = None,
    submit: bool = False,
    key: str | None = None,
    speed: int = 1200,
    max_swipes: int = 5,
    seconds: float = 1.0,
    confirm_token: str | None = None,
    observe_after: bool = True,
) -> dict[str, Any]:
    """执行原子鸿蒙交互动作：tap, double_tap, long_press, type_text, swipe, scroll_find, key, wait。默认 observe_after=True 返回最新元素树。"""
    return await perform_action(
        device_id=device_id,
        observe_after=observe_after,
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
        submit=submit,
        key=key,
        speed=speed,
        max_swipes=max_swipes,
        seconds=seconds,
        confirm_token=confirm_token,
    )


@mcp.tool()
async def batch_act(
    steps: list[dict[str, Any]],
    device_id: str | None = None,
    interval_ms: int = 250,
    observe_after: bool = True,
) -> dict[str, Any]:
    """顺序执行多步低风险连续动作，默认结束后返回 post_observe，遇到错误或安全拦截立即中止。"""
    return await perform_batch_actions(
        steps=steps, device_id=device_id, interval_ms=interval_ms, observe_after=observe_after
    )


@mcp.tool()
async def app_control(
    action: str,
    target: str | None = None,
    device_id: str | None = None,
) -> dict[str, Any]:
    """鸿蒙应用控制：launch（支持中文名如'微信'/'设置'或 bundle 名）, stop, list, current, open_url, wake。"""
    return await control_app(action=action, target=target, device_id=device_id)


@mcp.tool()
async def transfer_media(
    mode: str,
    local_path: str,
    remote_path: str | None = None,
    device_id: str | None = None,
) -> dict[str, Any]:
    """通过 hdc file send/recv 在电脑与鸿蒙设备间传输文件。"""
    return await transfer_device_media(mode=mode, local_path=local_path, remote_path=remote_path, device_id=device_id)


@mcp.tool()
async def hold_and_play_audio(
    audio_path: str,
    device_id: str | None = None,
    ref: str | None = None,
    text: str | None = None,
    resource_id: str | None = None,
    x: float | None = None,
    y: float | None = None,
    coord_mode: str = "auto",
    pre_delay_ms: int = 350,
    post_delay_ms: int = 300,
    confirm_token: str | None = None,
    observe_after: bool = True,
) -> dict[str, Any]:
    """按住鸿蒙手机录音键（uinput -T -d）的同时在电脑播放音频（外放或对录线收音），播完自动松手（uinput -T -u）。"""
    return await _hold_and_play_audio(
        audio_path=audio_path,
        device_id=device_id,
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


@mcp.tool()
async def wait_for_human(
    reason: str,
    next_step: str | None = None,
    device_id: str | None = None,
) -> dict[str, Any]:
    """暂停并请用户人工处理解锁、支付、验证码或人机校验。"""
    state_dict: dict[str, Any] = {}
    try:
        serial = await to_thread.run_sync(resolve_device_serial, device_id)
        state = await to_thread.run_sync(collect_device_state, serial)
        state_dict = state.to_dict()
    except Exception as exc:
        state_dict = {"error": str(exc)}
    return {
        "ok": False,
        "status": "needs_human_takeover",
        "reason": reason,
        "next_step": next_step or "请用户在鸿蒙设备上完成操作后告知继续，再调用 observe 确认最新页面。",
        "device_state": state_dict,
    }


@mcp.tool()
async def wifi_connect(
    action: str = "connect",
    address: str | None = None,
    ip: str | None = None,
    port: int | None = None,
    device_id: str | None = None,
    auto_doctor: bool = True,
) -> dict[str, Any]:
    """零命令行鸿蒙无线 HDC 连接工具（用户只需在对话框提供 IP 和端口，后端自动执行 tconn / tmode 与体检）：
    - action='connect'：免 USB 直连（支持 address='IP:端口' 或分开传 ip + port）；
    - action='enable'：USB 已连接时自动读取鸿蒙手机 Wi-Fi IP，开启 tmode 端口并连接；
    - action='disconnect'：断开指定无线 HDC 连接。
    """
    act = action.strip().lower()
    if act == "enable":
        res = await to_thread.run_sync(lambda: enable_wifi_hdc(device_id=device_id, port=port or 5555))
    elif act == "connect":
        res = await to_thread.run_sync(lambda: connect_wifi_hdc(address or "", ip=ip, port=port))
    elif act == "disconnect":
        res = await to_thread.run_sync(lambda: disconnect_wifi_hdc(address or "", ip=ip, port=port))
    else:
        return {"ok": False, "error": f"不支持的 action: {action}（可选: enable, connect, disconnect）"}

    if auto_doctor and res.get("ok") and res.get("wifi_target"):
        try:
            doc = await run_doctor(device_id=res["wifi_target"])
            res["doctor"] = {
                "healthy": doc.get("healthy"),
                "warnings": doc.get("warnings", []),
                "blockers": doc.get("blockers", []),
            }
        except Exception as exc:
            res["doctor_error"] = str(exc)
    return res


def serve_stdio() -> None:
    mcp.run(transport="stdio")
