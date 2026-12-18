"""Tests for device lock detection and ColorOS multi-user trust parsing."""

from __future__ import annotations

from dataclasses import dataclass

from phone_mcp import device as dev_mod


@dataclass
class _FakeProc:
    returncode: int
    stdout: str
    stderr: str = ""


def test_coloros_system_clone_trust_not_marked_locked(monkeypatch) -> None:
    win_output = """
      KeyguardServiceDelegate
        showing=false
        dreaming=false
        screenState=SCREEN_STATE_ON
        interactiveState=INTERACTIVE_STATE_AWAKE
    """
    trust_output = """
     User "机主" (id=0, flags=0x4c13) (current): trustState=UNTRUSTED, trustManaged=0, deviceLocked=0
     User "system_clone" (id=10, flags=0x20000410): trustState=UNTRUSTED, trustManaged=0, deviceLocked=1
    """

    def fake_run_adb(args, **kwargs):
        cmd = " ".join(args)
        if "dumpsys window" in cmd:
            return _FakeProc(0, win_output)
        if "dumpsys trust" in cmd:
            return _FakeProc(0, trust_output)
        return _FakeProc(0, "")

    monkeypatch.setattr(dev_mod, "run_adb", fake_run_adb)
    screen_on, is_locked = dev_mod.detect_screen_and_lock("MOCK_ANDROID_SERIAL_01", device=None)
    assert screen_on is True
    assert is_locked is False


def test_current_user_locked_in_trust_is_detected(monkeypatch) -> None:
    trust_output = """
     User "机主" (id=0, flags=0x4c13) (current): trustState=UNTRUSTED, trustManaged=0, deviceLocked=1
     User "system_clone" (id=10, flags=0x20000410): trustState=UNTRUSTED, trustManaged=0, deviceLocked=1
    """

    def fake_run_adb(args, **kwargs):
        cmd = " ".join(args)
        if "dumpsys window" in cmd:
            return _FakeProc(0, "Display Power: state=ON")
        if "dumpsys trust" in cmd:
            return _FakeProc(0, trust_output)
        return _FakeProc(0, "")

    monkeypatch.setattr(dev_mod, "run_adb", fake_run_adb)
    screen_on, is_locked = dev_mod.detect_screen_and_lock("MOCK_ANDROID_SERIAL_01", device=None)
    assert screen_on is True
    assert is_locked is True


def test_collect_device_state_caches_static_props(monkeypatch) -> None:
    dev_mod.clear_device_pool()
    getprop_calls = 0

    class _FakeDev:
        info = {"displayWidth": 1272, "displayHeight": 2772, "screenOn": True}

        @staticmethod
        def app_current():
            return {"package": "com.android.settings", "activity": ".Settings"}

    def fake_run_adb(args, **kwargs):
        nonlocal getprop_calls
        cmd = " ".join(args)
        if cmd == "shell getprop":
            getprop_calls += 1
            return _FakeProc(
                0,
                "\n".join(
                    [
                        "[ro.product.brand]: [OnePlus]",
                        "[ro.product.manufacturer]: [OnePlus]",
                        "[ro.product.model]: [MOCK-PHONE]",
                        "[ro.build.version.release]: [17]",
                        "[ro.build.version.sdk]: [37]",
                        "[ro.build.version.oplusrom]: [V17.0.0]",
                    ]
                ),
            )
        if "dumpsys window" in cmd:
            return _FakeProc(0, "KeyguardServiceDelegate\n  showing=false\n")
        return _FakeProc(0, "")

    monkeypatch.setattr(dev_mod, "run_adb", fake_run_adb)

    s1 = dev_mod.collect_device_state("SER123", _FakeDev())
    s2 = dev_mod.collect_device_state("SER123", _FakeDev())
    assert getprop_calls == 1
    assert s1.rom_name == "ColorOS"
    assert s1.rom_version == "V17.0.0"
    assert s2.model == "MOCK-PHONE"
    assert s2.current_ime is None

    dev_mod.clear_device_pool()


def test_enable_and_connect_wifi_adb(monkeypatch) -> None:
    dev_mod.clear_device_pool()
    calls: list[list[str]] = []

    def fake_run_adb(args, **kwargs):
        calls.append(list(args))
        cmd = " ".join(args)
        if cmd == "devices -l":
            return _FakeProc(0, "List of devices attached\nUSB_SER1 device model:MOCK\n")
        if "addr show wlan0" in cmd:
            return _FakeProc(0, "24: wlan0: <UP>\n    inet 192.168.1.88/24 brd 192.168.1.255 scope global wlan0\n")
        if cmd == "tcpip 5555":
            return _FakeProc(0, "restarting in TCP mode port: 5555\n")
        if cmd == "connect 192.168.1.88:5555":
            return _FakeProc(0, "connected to 192.168.1.88:5555\n")
        if cmd == "pair 192.168.1.88:37000 123456":
            return _FakeProc(0, "Successfully paired to 192.168.1.88:37000\n")
        return _FakeProc(0, "")

    monkeypatch.setattr(dev_mod, "run_adb", fake_run_adb)
    monkeypatch.setattr(dev_mod.time, "sleep", lambda _s: None)

    res = dev_mod.enable_wifi_adb(port=5555)
    assert res["ok"] is True
    assert res["wifi_target"] == "192.168.1.88:5555"

    res2 = dev_mod.connect_wifi_adb("192.168.1.88:5555", pair_address="192.168.1.88:37000", pair_code="123456")
    assert res2["ok"] is True
    assert "Successfully paired" in res2["pair_detail"]
    dev_mod.clear_device_pool()


def test_wifi_connect_paired_need_refresh_port_and_web_api(monkeypatch) -> None:
    from phone_mcp import wifi_ui

    def fake_run_adb(args, **kwargs):
        cmd = " ".join(args)
        if cmd == "pair 192.168.1.88:46351 123456":
            return _FakeProc(0, "Successfully paired to 192.168.1.88:46351\n")
        if cmd == "connect 192.168.1.88:40201":
            return _FakeProc(0, "cannot connect to 192.168.1.88:40201: refused (10061)\n")
        if cmd == "connect 192.168.1.88:36307":
            return _FakeProc(0, "connected to 192.168.1.88:36307\n")
        return _FakeProc(0, "")

    monkeypatch.setattr(dev_mod, "run_adb", fake_run_adb)

    # Full-width colon + split ip/port + paired ok but connect refused -> paired_need_refresh_port
    res = wifi_ui._dispatch_wifi_request(
        "/api/wifi/connect",
        {
            "platform": "android",
            "ip": "192.168.1.88",
            "port": "40201",
            "pair_port": "46351",
            "pair_code": "123 456",
        },
    )
    assert res["ok"] is False
    assert res["status"] == "paired_need_refresh_port"
    assert "刷新" in res["next_step"]

    # Reconnect with refreshed port succeeds without re-pairing
    res_ok = wifi_ui._dispatch_wifi_request(
        "/api/wifi/connect",
        {"platform": "android", "address": "192.168.1.88：36307"},
    )
    assert res_ok["ok"] is True
    assert res_ok["status"] == "connected"
    assert "mobile-use-mcp 无线连接向导" in wifi_ui._HTML_PAGE
