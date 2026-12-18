"""FastMCP server exposing Android phone automation and PC cross-device sync tools."""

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
from .media import transfer_device_media
from .notifications import read_notifications
from .observe import observe_screen
from .voice import hold_and_play_audio as _hold_and_play_audio

mcp = FastMCP(
    name="phone-mcp",
    instructions=(
        "Android Phone Use & PC Cross-Device Sync MCP Server. "
        "先调用 observe 获取页面可交互元素（e1, e2...）和设备状态，再使用 act(ref=...) 精确操作；"
        "遇到锁屏、系统密码或高风险拦截（needs_human_takeover / needs_confirmation）时，"
        "务必停止猜测并提示用户人工确认或接管。"
    ),
)


@mcp.tool()
async def device_status(device_id: str | None = None) -> dict[str, Any]:
    """列出已连接的 ADB 设备，并检查当前选中设备的亮屏/锁屏/ROM/前台应用状态。"""
    devices = await to_thread.run_sync(list_devices)
    if not devices:
        return {
            "ok": False,
            "devices": [],
            "error": "未检测到任何 ADB 设备，请检查 USB 线连接与 USB 调试授权。",
        }

    try:
        async with use_device(device_id) as (serial, dev):
            state = await to_thread.run_sync(lambda: collect_device_state(serial, dev, include_ime=True))
            return {
                "ok": True,
                "devices": [d.to_dict() for d in devices],
                "selected": state.to_dict(),
            }
    except Exception as exc:
        return {
            "ok": False,
            "devices": [d.to_dict() for d in devices],
            "error": str(exc),
        }


@mcp.tool()
async def doctor(device_id: str | None = None) -> dict[str, Any]:
    """执行设备端环境自检：ADB、USB 调试、ColorOS/OriginOS 模拟点击权限、截图、输入探测与通知状态。"""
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
    """获取当前手机页面结构化元素列表（e1, e2...）与状态（纯文本、速度快）。

    默认必须保持 include_screenshot=False, som=False。日常导航与点击禁止每步都截图；
    仅当元素树为空、控件缺少可用文本/描述（如自定义画布、游戏、纯图按钮或无标签 WebView），
    或连续操作界面无变化时，才开启 include_screenshot=True。
    """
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
        summary_json = json.dumps(result, ensure_ascii=False, indent=2)
        return ToolResult(
            content=[
                TextContent(type="text", text=summary_json),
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
    clear: bool = False,
    submit: bool = False,
    key: str | None = None,
    duration_ms: int | None = None,
    max_swipes: int = 5,
    seconds: float = 1.0,
    confirm_token: str | None = None,
    observe_after: bool = True,
) -> dict[str, Any]:
    """执行原子手机交互动作：tap, double_tap, long_press, type_text(input), swipe, scroll_find, key, wait。

    优先使用 observe 或上一条 act 返回的 ref（如 'e3'）或 text/resource_id；仅在无可用节点时使用坐标。
    默认 observe_after=True 会在操作成功后自动附带最新页面元素树（post_observe，无截图），可直接据此继续下一步而无需再调一次 observe。
    多步连续低风险操作请优先使用 batch_act。若返回 status='needs_confirmation'，须征得用户明确同意后携带 confirm_token 重新调用。
    """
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
        clear=clear,
        submit=submit,
        key=key,
        duration_ms=duration_ms,
        max_swipes=max_swipes,
        seconds=seconds,
        confirm_token=confirm_token,
    )


@mcp.tool()
async def batch_act(
    steps: list[dict[str, Any]],
    device_id: str | None = None,
    interval_ms: int = 120,
    observe_after: bool = True,
) -> dict[str, Any]:
    """顺序执行多步低风险连续动作（如点击输入框 -> 输入文本 -> 按回车），默认结束后返回最新 post_observe 元素列表，遇到错误或拦截立即中止。"""
    return await perform_batch_actions(
        steps=steps,
        device_id=device_id,
        interval_ms=interval_ms,
        observe_after=observe_after,
    )


@mcp.tool()
async def app_control(
    action: str,
    target: str | None = None,
    device_id: str | None = None,
) -> dict[str, Any]:
    """应用与系统跳转控制：launch（支持中文应用名如'微信'/'支付宝'或包名）, stop, list, current, open_url（DeepLink/网页）, wake。"""
    return await control_app(action=action, target=target, device_id=device_id)


@mcp.tool()
async def get_notifications(
    device_id: str | None = None,
    extract_codes: bool = True,
    package_filter: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """读取手机通知栏消息并自动提取短信/App 验证码（无需切离当前应用）。"""
    return await read_notifications(
        device_id=device_id,
        extract_codes=extract_codes,
        package_filter=package_filter,
        limit=limit,
    )


@mcp.tool()
async def sync_clipboard(
    mode: str = "read",
    text: str | None = None,
    device_id: str | None = None,
) -> dict[str, Any]:
    """读写或同步电脑与手机剪贴板。mode 支持: read, write, pc_to_phone, phone_to_pc。"""
    return await sync_device_clipboard(mode=mode, text=text, device_id=device_id)


@mcp.tool()
async def transfer_media(
    mode: str,
    local_path: str,
    remote_path: str | None = None,
    media_type: str = "auto",
    play: bool = False,
    device_id: str | None = None,
) -> dict[str, Any]:
    """跨端文件/图片/音频传输：push 到手机后自动刷新 MediaStore 媒体库（支持 play=True 直接播放音频），或 pull 回电脑。"""
    return await transfer_device_media(
        mode=mode,
        local_path=local_path,
        remote_path=remote_path,
        media_type=media_type,
        play=play,
        device_id=device_id,
    )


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
    """按住手机录音按钮（如微信「按住 说话」）的同时在电脑端播放本地音频文件（外放收音或音频对录线直连 Mic），播完自动松手发送。

    支持 .wav / .mp3 / .m4a 等常见音频。在通讯应用中调用会触发外发确认护栏，须征得用户明确同意后携带 confirm_token 再次调用。
    """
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
    """标记当前任务需要用户人工介入（如解锁屏幕、人脸/指纹支付、验证码、2FA），返回当前设备状态并等待用户完成后继续。"""
    state_dict: dict[str, Any] = {}
    try:
        async with use_device(device_id) as (serial, dev):
            state = await to_thread.run_sync(lambda: collect_device_state(serial, dev, include_ime=True))
            state_dict = state.to_dict()
    except Exception as exc:
        state_dict = {"error": str(exc)}

    return {
        "ok": False,
        "status": "needs_human_takeover",
        "reason": reason,
        "next_step": next_step or "请用户在手机上完成操作后告知继续，Agent 再调用 observe 确认最新页面。",
        "device_state": state_dict,
    }


@mcp.tool()
async def wifi_connect(
    action: str = "connect",
    address: str | None = None,
    ip: str | None = None,
    port: int | None = None,
    pair_address: str | None = None,
    pair_port: int | None = None,
    pair_code: str | None = None,
    device_id: str | None = None,
    auto_doctor: bool = True,
) -> dict[str, Any]:
    """零命令行无线 ADB 连接工具（用户只需在对话框给出 IP、端口、配对码，由后端自动完成配对、连接与体检）：
    - action='connect'：免 USB 直连或 Android 11+ 配对直连（支持 address='IP:端口' 或分开传 ip + port，可选 pair_address/pair_port + pair_code）；
    - action='enable'：USB 已连接时自动读取手机 Wi-Fi IP，开启 tcpip 端口并连接，成功后可安全拔线；
    - action='disconnect'：断开指定或全部无线 ADB 连接。
    当返回 status='paired_need_refresh_port' 时，表示配对已成功但手机调试端口已刷新，只需在对话框请用户提供最新端口后重新调用 connect 即可。
    """
    act = action.strip().lower()
    if act == "enable":
        res = await to_thread.run_sync(lambda: enable_wifi_adb(device_id=device_id, port=port or 5555))
    elif act == "connect":
        res = await to_thread.run_sync(
            lambda: connect_wifi_adb(
                address or "",
                ip=ip,
                port=port,
                pair_address=pair_address,
                pair_port=pair_port,
                pair_code=pair_code,
            )
        )
    elif act == "disconnect":
        res = await to_thread.run_sync(lambda: disconnect_wifi_adb(address))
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
    """Run the MCP server over stdio."""
    mcp.run(transport="stdio")
