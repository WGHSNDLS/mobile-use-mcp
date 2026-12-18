"""Tests for hold_and_play_audio touch lifecycle, guardrails, and failure safety."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from phone_mcp import voice as voice_mod
from phone_mcp.device import DeviceRuntimeState
from phone_mcp.guardrails import clear_confirmations


class _FakeTouch:
    def __init__(self, events: list[str]) -> None:
        self._events = events

    def down(self, x: int, y: int) -> None:
        self._events.append(f"down:{x},{y}")

    def up(self, x: int, y: int) -> None:
        self._events.append(f"up:{x},{y}")


class _FakeDev:
    info = {"displayWidth": 1080, "displayHeight": 2400, "screenOn": True}

    def __init__(self, events: list[str]) -> None:
        self.touch = _FakeTouch(events)

    def app_current(self) -> dict[str, str]:
        return {"package": "com.tencent.mm", "activity": ".ui.chatting.ChattingUI"}

    def dump_hierarchy(self) -> str:
        return (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<hierarchy rotation="0">'
            '<node index="0" text="按住 说话" resource-id="com.tencent.mm:id/voice_btn" '
            'class="android.widget.Button" package="com.tencent.mm" clickable="true" '
            'enabled="true" bounds="[200,2100][880,2240]" />'
            "</hierarchy>"
        )


def _fake_state(serial: str, dev, **kwargs) -> DeviceRuntimeState:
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
        current_package="com.tencent.mm",
        current_activity=".ui.chatting.ChattingUI",
        current_ime=None,
    )


def test_hold_and_play_audio_requires_confirmation_then_executes(monkeypatch, tmp_path: Path) -> None:
    clear_confirmations()
    audio = tmp_path / "sample.wav"
    audio.write_bytes(b"RIFF0000WAVE")

    events: list[str] = []
    fake_dev = _FakeDev(events)

    @asynccontextmanager
    async def fake_use_device(device_id=None):
        yield "FAKE_SERIAL", fake_dev

    def fake_play(path: Path) -> dict[str, object]:
        events.append(f"play:{path.name}")
        return {"method": "mock", "duration_ms": 120.0}

    monkeypatch.setattr(voice_mod, "use_device", fake_use_device)
    monkeypatch.setattr(voice_mod, "collect_device_state", _fake_state)
    monkeypatch.setattr(voice_mod, "play_local_audio_sync", fake_play)

    # First call in WeChat must be intercepted by outbound_message guardrail
    blocked = asyncio.run(
        voice_mod.hold_and_play_audio(
            audio_path=str(audio),
            text="按住 说话",
            pre_delay_ms=0,
            post_delay_ms=0,
        )
    )
    assert blocked["ok"] is False
    assert blocked["status"] == "needs_confirmation"
    assert blocked["risk_category"] == "outbound_message"
    token = blocked["confirm_token"]
    assert events == []

    # Second call with confirm_token holds, plays, releases, and attaches post_observe
    res = asyncio.run(
        voice_mod.hold_and_play_audio(
            audio_path=str(audio),
            text="按住 说话",
            pre_delay_ms=0,
            post_delay_ms=0,
            confirm_token=token,
            observe_after=True,
        )
    )
    assert res["ok"] is True
    assert events == ["down:540,2170", "play:sample.wav", "up:540,2170"]
    assert res["post_observe"]["current_package"] == "com.tencent.mm"


def test_hold_and_play_audio_always_releases_on_playback_error(monkeypatch, tmp_path: Path) -> None:
    clear_confirmations()
    audio = tmp_path / "broken.wav"
    audio.write_bytes(b"bad")

    events: list[str] = []
    fake_dev = _FakeDev(events)

    @asynccontextmanager
    async def fake_use_device(device_id=None):
        yield "FAKE_SERIAL", fake_dev

    def failing_play(path: Path) -> dict[str, object]:
        events.append("play_fail")
        raise RuntimeError("audio device busy")

    monkeypatch.setattr(voice_mod, "use_device", fake_use_device)
    monkeypatch.setattr(voice_mod, "collect_device_state", _fake_state)
    monkeypatch.setattr(voice_mod, "play_local_audio_sync", failing_play)

    blocked = asyncio.run(
        voice_mod.hold_and_play_audio(
            audio_path=str(audio),
            text="按住 说话",
            pre_delay_ms=0,
            post_delay_ms=0,
        )
    )
    token = blocked["confirm_token"]

    try:
        asyncio.run(
            voice_mod.hold_and_play_audio(
                audio_path=str(audio),
                text="按住 说话",
                pre_delay_ms=0,
                post_delay_ms=0,
                confirm_token=token,
            )
        )
        assert False, "Expected RuntimeError"
    except RuntimeError as exc:
        assert "audio device busy" in str(exc)

    # Touch UP must still have fired despite playback error
    assert events == ["down:540,2170", "play_fail", "up:540,2170"]
