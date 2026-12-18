"""Unit tests for harmony-mcp (mocked hdc/uitest, guardrails, voice, MCP & CLI)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path

from fastmcp import Client
from PIL import Image
from typer.testing import CliRunner

from harmony_mcp import actions as act_mod
from harmony_mcp import hdc as hdc_mod
from harmony_mcp import voice as voice_mod
from harmony_mcp.apps import resolve_bundle_ability
from harmony_mcp.cli import app
from harmony_mcp.guardrails import clear_confirmations, evaluate_action
from harmony_mcp.mcp_server import mcp
from harmony_mcp.observe import draw_som_overlay, parse_uitest_layout


@dataclass
class _FakeProc:
    returncode: int
    stdout: str = ""
    stderr: str = ""


SAMPLE_LAYOUT = {
    "attributes": {"type": "root", "bounds": "[0,0][1260,2720]"},
    "children": [
        {
            "attributes": {
                "type": "TextInput",
                "text": "搜索",
                "id": "search_box",
                "bounds": "[60,180][1200,290]",
                "clickable": "true",
                "enabled": "true",
            },
            "children": [],
        },
        {
            "attributes": {
                "type": "Button",
                "text": "按住 说话",
                "id": "voice_btn",
                "bounds": "[200,2200][1060,2340]",
                "clickable": "true",
                "enabled": "true",
            },
            "children": [],
        },
    ],
}


def test_apps_and_layout_parsing() -> None:
    assert resolve_bundle_ability("微信") == ("com.tencent.wechat", "EntryAbility")
    assert resolve_bundle_ability("设置") == ("com.huawei.hmos.settings", "com.huawei.hmos.settings.MainAbility")

    elements = parse_uitest_layout(SAMPLE_LAYOUT, screen_width=1260, screen_height=2720)
    assert [e.ref for e in elements] == ["e1", "e2"]
    assert elements[0].editable is True
    assert elements[1].center == (630, 2270)

    img = draw_som_overlay(Image.new("RGB", (1260, 2720), (240, 240, 240)), elements)
    assert img.size == (1260, 2720)


def test_guardrails_and_voice_hold_release(monkeypatch, tmp_path: Path) -> None:
    clear_confirmations()
    dec = evaluate_action(action="tap", bundle="com.alipay.mobile.client", target_label="立即支付")
    assert dec.allowed is False and dec.status == "needs_confirmation"

    audio = tmp_path / "hi.wav"
    audio.write_bytes(b"RIFF0000WAVE")
    events: list[str] = []

    monkeypatch.setattr(voice_mod, "resolve_device_serial", lambda d=None: "H_SER")
    monkeypatch.setattr(
        voice_mod,
        "collect_device_state",
        lambda s: hdc_mod.HarmonyDeviceState(
            serial=s, brand="HUAWEI", model="Mate70", os_version="5.0", api_version="12",
            screen_on=True, is_locked=False, width=1260, height=2720,
            current_bundle="com.tencent.wechat", current_ability="EntryAbility",
        ),
    )
    monkeypatch.setattr(
        voice_mod,
        "_resolve_target",
        lambda *a, **kw: parse_uitest_layout(SAMPLE_LAYOUT)[1],
    )
    monkeypatch.setattr(
        voice_mod,
        "run_hdc",
        lambda args, **kw: (events.append(" ".join(args)), _FakeProc(0))[1],
    )
    monkeypatch.setattr(
        voice_mod,
        "play_local_audio_sync",
        lambda p: (events.append(f"play:{p.name}"), {"method": "mock", "duration_ms": 50.0})[1],
    )

    blocked = asyncio.run(voice_mod.hold_and_play_audio(audio_path=str(audio), text="按住 说话", pre_delay_ms=0, post_delay_ms=0))
    assert blocked["ok"] is False and blocked["status"] == "needs_confirmation"

    res = asyncio.run(
        voice_mod.hold_and_play_audio(
            audio_path=str(audio), text="按住 说话", pre_delay_ms=0, post_delay_ms=0, confirm_token=blocked["confirm_token"]
        )
    )
    assert res["ok"] is True
    assert events == ["shell uinput -T -d 630 2270", "play:hi.wav", "shell uinput -T -u 630 2270"]


def test_hdc_list_and_mcp_cli(monkeypatch) -> None:
    monkeypatch.setattr(hdc_mod, "run_hdc", lambda args, **kw: _FakeProc(0, "SER001\n192.168.1.9:5555\n"))
    devs = hdc_mod.list_devices()
    assert [(d.serial, d.transport) for d in devs] == [("SER001", "usb"), ("192.168.1.9:5555", "wifi")]

    async def _check_mcp() -> None:
        async with Client(mcp) as client:
            names = {t.name for t in await client.list_tools()}
            assert {
                "device_status", "doctor", "observe", "act", "batch_act",
                "app_control", "transfer_media", "hold_and_play_audio", "wait_for_human", "wifi_connect",
            }.issubset(names)

    asyncio.run(_check_mcp())

    res = CliRunner().invoke(app, ["--help"])
    assert res.exit_code == 0
    for cmd in ("serve", "devices", "doctor", "observe", "act", "app", "media", "hold-audio", "wifi"):
        assert cmd in res.stdout


def test_enable_and_connect_wifi_hdc(monkeypatch) -> None:
    def fake_run_hdc(args, **kwargs):
        cmd = " ".join(args)
        if cmd == "list targets":
            return _FakeProc(0, "HAR_USB_01\n")
        if cmd == "shell ifconfig wlan0":
            return _FakeProc(0, "wlan0 Link encap:Ethernet\n  inet addr:192.168.2.66 Bcast:192.168.2.255\n")
        if cmd == "tmode port 5555":
            return _FakeProc(0, "Set device run mode successful.\n")
        if cmd == "tconn 192.168.2.66:5555":
            return _FakeProc(0, "Connect OK\n")
        return _FakeProc(0, "")

    monkeypatch.setattr(hdc_mod, "run_hdc", fake_run_hdc)
    monkeypatch.setattr(hdc_mod.time, "sleep", lambda _s: None)

    res = hdc_mod.enable_wifi_hdc(port=5555)
    assert res["ok"] is True
    assert res["wifi_target"] == "192.168.2.66:5555"

    res2 = hdc_mod.connect_wifi_hdc("192.168.2.66:5555")
    assert res2["ok"] is True
