"""Tests for FastMCP tool registration, Client round-trip, CLI commands, and media type routing."""

from contextlib import asynccontextmanager
import asyncio
from pathlib import Path

from fastmcp import Client
from typer.testing import CliRunner

from phone_mcp import actions as actions_mod
from phone_mcp.cli import app
from phone_mcp.device import DeviceRuntimeState
from phone_mcp.mcp_server import mcp
from phone_mcp.media import default_remote_path, infer_media_type


def test_mcp_tools_registered_and_callable() -> None:
    async def _run() -> None:
        async with Client(mcp) as client:
            tools = await client.list_tools()
            names = {t.name for t in tools}
            expected = {
                "device_status",
                "doctor",
                "observe",
                "act",
                "batch_act",
                "app_control",
                "get_notifications",
                "sync_clipboard",
                "transfer_media",
                "hold_and_play_audio",
                "wait_for_human",
            }
            assert expected.issubset(names)

            takeover = await client.call_tool("wait_for_human", {"reason": "需要人工解锁"})
            assert "needs_human_takeover" in str(takeover)

    asyncio.run(_run())


def test_cli_help_and_media_paths() -> None:
    runner = CliRunner()
    res = runner.invoke(app, ["--help"])
    assert res.exit_code == 0
    for cmd in ("devices", "doctor", "observe", "act", "app", "notifications", "clipboard", "media", "hold-audio", "serve"):
        assert cmd in res.stdout

    assert infer_media_type(Path("voice_note.mp3")) == "audio"
    assert infer_media_type(Path("cover.png")) == "image"
    assert default_remote_path("voice_note.mp3", "audio") == "/sdcard/Music/phone_mcp/voice_note.mp3"
    assert default_remote_path("report.pdf", "file") == "/sdcard/Download/phone_mcp/report.pdf"


def test_perform_action_observe_after_returns_post_observe(monkeypatch) -> None:
    xml_after = """<?xml version="1.0" encoding="UTF-8"?>
<hierarchy rotation="0">
  <node index="0" text="下一步" resource-id="com.demo:id/next" class="android.widget.Button" package="com.demo" clickable="true" enabled="true" bounds="[100,200][500,320]" />
</hierarchy>"""

    class _FakeDev:
        info = {"displayWidth": 1080, "displayHeight": 2400, "screenOn": True}

        def __init__(self) -> None:
            self.clicked: list[tuple[int, int]] = []

        def click(self, x: int, y: int) -> None:
            self.clicked.append((x, y))

        def app_current(self) -> dict[str, str]:
            return {"package": "com.demo", "activity": ".NextActivity"}

        def dump_hierarchy(self) -> str:
            return xml_after

    fake_dev = _FakeDev()

    @asynccontextmanager
    async def fake_use_device(device_id=None):
        yield "FAKE_SERIAL", fake_dev

    def fake_state(serial, dev, **kwargs):
        return DeviceRuntimeState(
            serial=serial,
            brand="OnePlus",
            manufacturer="OnePlus",
            model="MOCK-PHONE",
            android_version="17",
            sdk_int=37,
            rom_name="ColorOS",
            rom_version="V17.0.0",
            screen_on=True,
            is_locked=False,
            width=1080,
            height=2400,
            current_package="com.demo",
            current_activity=".MainActivity",
            current_ime=None,
        )

    monkeypatch.setattr(actions_mod, "use_device", fake_use_device)
    monkeypatch.setattr(actions_mod, "collect_device_state", fake_state)

    async def _run():
        return await actions_mod.perform_action(
            observe_after=True,
            action="tap",
            x=300,
            y=260,
        )

    res = asyncio.run(_run())
    assert res["ok"] is True
    assert fake_dev.clicked == [(300, 260)]
    assert res["post_observe"]["current_package"] == "com.demo"
    assert res["post_observe"]["element_count"] == 1
    assert res["post_observe"]["elements"][0]["text"] == "下一步"
