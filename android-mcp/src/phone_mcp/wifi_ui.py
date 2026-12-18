"""Zero-dependency local Web UI & JSON API for wireless Android / HarmonyOS pairing."""

from __future__ import annotations

import asyncio
import json
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .device import connect_wifi_adb, disconnect_wifi_adb, enable_wifi_adb, list_devices
from .doctor import run_doctor

_HTML_PAGE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>mobile-use-mcp 无线连接向导</title>
  <style>
    :root {
      --bg: #f4f7fb;
      --card: #ffffff;
      --navy: #1b365d;
      --accent: #2563eb;
      --accent-hover: #1d4ed8;
      --text: #1f2937;
      --muted: #6b7280;
      --border: #d1d5db;
      --ok-bg: #ecfdf5;
      --ok-fg: #065f46;
      --warn-bg: #fffbeb;
      --warn-fg: #92400e;
      --err-bg: #fef2f2;
      --err-fg: #991b1b;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      padding: 28px 16px 48px;
      font-family: "Microsoft YaHei", "Segoe UI", system-ui, sans-serif;
      background: var(--bg);
      color: var(--text);
    }
    .wrap { max-width: 720px; margin: 0 auto; }
    .header { margin-bottom: 18px; }
    h1 { margin: 0 0 6px; font-size: 22px; color: var(--navy); }
    .sub { margin: 0; color: var(--muted); font-size: 13.5px; }
    .card {
      background: var(--card);
      border: 1px solid #e5e7eb;
      border-radius: 12px;
      padding: 20px 22px;
      box-shadow: 0 4px 16px rgba(15, 23, 42, 0.05);
      margin-bottom: 16px;
    }
    .tabs { display: flex; gap: 8px; margin-bottom: 16px; flex-wrap: wrap; }
    .tab {
      border: 1px solid var(--border);
      background: #fff;
      color: var(--text);
      padding: 7px 14px;
      border-radius: 8px;
      cursor: pointer;
      font-size: 13.5px;
      font-weight: 600;
    }
    .tab.active { background: var(--navy); color: #fff; border-color: var(--navy); }
    .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
    @media (max-width: 560px) { .grid { grid-template-columns: 1fr; } }
    label { display: block; font-size: 12.5px; font-weight: 600; color: var(--navy); margin-bottom: 4px; }
    input {
      width: 100%;
      padding: 9px 11px;
      border: 1px solid var(--border);
      border-radius: 8px;
      font-size: 14px;
      outline: none;
    }
    input:focus { border-color: var(--accent); box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.14); }
    input.highlight { border-color: #d97706; background: #fffbeb; }
    .hint { font-size: 12px; color: var(--muted); margin-top: 8px; line-height: 1.5; }
    .actions { display: flex; gap: 10px; flex-wrap: wrap; margin-top: 16px; }
    button.primary {
      background: var(--accent);
      color: #fff;
      border: none;
      padding: 10px 18px;
      border-radius: 8px;
      font-size: 14px;
      font-weight: 600;
      cursor: pointer;
    }
    button.primary:hover { background: var(--accent-hover); }
    button.secondary {
      background: #fff;
      color: var(--navy);
      border: 1px solid var(--border);
      padding: 10px 14px;
      border-radius: 8px;
      font-size: 13.5px;
      font-weight: 600;
      cursor: pointer;
    }
    button:disabled { opacity: 0.55; cursor: not-allowed; }
    .banner {
      padding: 12px 14px;
      border-radius: 8px;
      font-size: 13.5px;
      line-height: 1.5;
      margin-bottom: 10px;
      display: none;
    }
    .banner.ok { background: var(--ok-bg); color: var(--ok-fg); border-left: 4px solid #10b981; display: block; }
    .banner.warn { background: var(--warn-bg); color: var(--warn-fg); border-left: 4px solid #d97706; display: block; }
    .banner.err { background: var(--err-bg); color: var(--err-fg); border-left: 4px solid #ef4444; display: block; }
    pre {
      background: #0f172a;
      color: #e2e8f0;
      padding: 12px 14px;
      border-radius: 8px;
      font-size: 12px;
      overflow-x: auto;
      max-height: 280px;
      margin: 0;
    }
    .hidden { display: none !important; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="header">
      <h1>mobile-use-mcp 无线连接向导</h1>
      <p class="sub">无需打开 PowerShell：填入手机 IP、端口和配对码，后端自动完成配对、连接与体检</p>
    </div>

    <div class="card">
      <div class="tabs" id="platformTabs">
        <button class="tab active" data-platform="android" onclick="setPlatform('android')">Android（含鸿蒙 2/3/4）</button>
        <button class="tab" data-platform="harmony" onclick="setPlatform('harmony')">HarmonyOS NEXT（5+）</button>
      </div>

      <div class="tabs" id="modeTabs">
        <button class="tab active" data-mode="pair_connect" onclick="setMode('pair_connect')">免 USB 配对直连</button>
        <button class="tab" data-mode="connect_only" onclick="setMode('connect_only')">已配对直接重连</button>
        <button class="tab" data-mode="usb_enable" onclick="setMode('usb_enable')">USB 一键转无线</button>
      </div>

      <div id="formConnect">
        <div class="grid">
          <div>
            <label for="ip">手机局域网 IP</label>
            <input id="ip" placeholder="例如 192.168.1.10" />
          </div>
          <div>
            <label for="port">无线调试端口（页面顶部显示）</label>
            <input id="port" placeholder="例如 36307（鸿蒙通常 5555）" />
          </div>
        </div>

        <div id="pairFields" class="grid" style="margin-top: 12px;">
          <div>
            <label for="pairPort">配对端口（点击「使用配对码配对设备」）</label>
            <input id="pairPort" placeholder="例如 46351" />
          </div>
          <div>
            <label for="pairCode">6 位配对码</label>
            <input id="pairCode" placeholder="例如 123456" />
          </div>
        </div>

        <p class="hint" id="modeHint">
          手机与电脑连同一 Wi-Fi → 手机「开发者选项 → 无线调试」→ 填上方 IP 与调试端口；首次配对点「使用配对码配对设备」填配对端口和 6 位配对码。
        </p>
      </div>

      <div id="formUsb" class="hidden">
        <div class="grid">
          <div>
            <label for="usbPort">要开启的无线端口</label>
            <input id="usbPort" value="5555" />
          </div>
        </div>
        <p class="hint">保持手机通过 USB 连接电脑且连在同一 Wi-Fi，点击下方按钮自动读取手机 IP、开启端口并连接，成功后即可拔掉 USB 线。</p>
      </div>

      <div class="actions">
        <button class="primary" id="btnSubmit" onclick="submitWifi()">配对并连接</button>
        <button class="secondary" onclick="runDoctor()">运行 doctor 体检</button>
        <button class="secondary" onclick="disconnectWifi()">断开无线连接</button>
      </div>
    </div>

    <div class="card">
      <div id="banner" class="banner"></div>
      <pre id="output">等待操作...</pre>
    </div>
  </div>

  <script>
    let platform = "android";
    let mode = "pair_connect";

    function setPlatform(p) {
      platform = p;
      document.querySelectorAll("#platformTabs .tab").forEach(b => b.classList.toggle("active", b.dataset.platform === p));
      if (p === "harmony" && mode === "pair_connect") {
        setMode("connect_only");
      } else {
        updateView();
      }
    }

    function setMode(m) {
      mode = m;
      document.querySelectorAll("#modeTabs .tab").forEach(b => b.classList.toggle("active", b.dataset.mode === m));
      updateView();
    }

    function updateView() {
      const pairTab = document.querySelector('#modeTabs .tab[data-mode="pair_connect"]');
      pairTab.classList.toggle("hidden", platform === "harmony");
      document.getElementById("formConnect").classList.toggle("hidden", mode === "usb_enable");
      document.getElementById("formUsb").classList.toggle("hidden", mode !== "usb_enable");
      document.getElementById("pairFields").classList.toggle("hidden", mode !== "pair_connect" || platform === "harmony");

      const btn = document.getElementById("btnSubmit");
      if (mode === "usb_enable") btn.textContent = "USB 一键转无线";
      else if (mode === "pair_connect") btn.textContent = "配对并连接";
      else btn.textContent = "立即无线连接";
    }

    function showBanner(type, text) {
      const el = document.getElementById("banner");
      el.className = "banner " + type;
      el.textContent = text;
    }

    async function callApi(url, payload) {
      const btn = document.getElementById("btnSubmit");
      btn.disabled = true;
      document.getElementById("port").classList.remove("highlight");
      try {
        const resp = await fetch(url, {
          method: payload ? "POST" : "GET",
          headers: { "Content-Type": "application/json" },
          body: payload ? JSON.stringify(payload) : undefined
        });
        const data = await resp.json();
        document.getElementById("output").textContent = JSON.stringify(data, null, 2);
        return data;
      } catch (err) {
        showBanner("err", "请求后端失败: " + err);
        return null;
      } finally {
        btn.disabled = false;
      }
    }

    async function submitWifi() {
      if (mode === "usb_enable") {
        const port = parseInt(document.getElementById("usbPort").value || "5555", 10);
        const data = await callApi("/api/wifi/enable", { platform, port });
        if (!data) return;
        if (data.ok) showBanner("ok", data.next_step || "无线连接已就绪，现在可以拔掉 USB 线。");
        else showBanner("err", data.error || data.detail || "切换失败");
        return;
      }

      const ip = document.getElementById("ip").value.trim();
      const port = document.getElementById("port").value.trim();
      const body = { platform, ip, port };
      if (mode === "pair_connect" && platform === "android") {
        body.pair_port = document.getElementById("pairPort").value.trim();
        body.pair_code = document.getElementById("pairCode").value.trim();
      }
      const data = await callApi("/api/wifi/connect", body);
      if (!data) return;
      if (data.ok) {
        showBanner("ok", data.next_step || "连接成功！");
      } else if (data.status === "paired_need_refresh_port" || data.status === "paired_need_connect_port") {
        showBanner("warn", data.next_step || "配对成功！请更新手机当前显示的最新调试端口再点连接。");
        setMode("connect_only");
        const portEl = document.getElementById("port");
        portEl.classList.add("highlight");
        portEl.focus();
        portEl.select();
      } else {
        showBanner("err", data.next_step || data.error || data.detail || "连接失败");
      }
    }

    async function runDoctor() {
      const data = await callApi("/api/doctor?platform=" + encodeURIComponent(platform));
      if (!data) return;
      if (data.healthy) showBanner("ok", "体检通过 (healthy: true)，可以直接开始操控手机！");
      else showBanner("warn", "体检发现待处理项，请查看下方 JSON 详情。");
    }

    async function disconnectWifi() {
      const ip = document.getElementById("ip").value.trim();
      const port = document.getElementById("port").value.trim();
      const address = ip && port ? (ip + ":" + port) : ip;
      const data = await callApi("/api/wifi/disconnect", { platform, address });
      if (!data) return;
      if (data.ok) showBanner("ok", "已断开无线连接。");
      else showBanner("err", data.error || data.detail || "断开失败");
    }

    updateView();
  </script>
</body>
</html>
"""


def _dispatch_wifi_request(path: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Pure Python backend handler for Web UI API requests (unit-testable without sockets)."""
    platform = str(payload.get("platform") or "android").strip().lower()

    if platform == "harmony":
        try:
            from harmony_mcp.doctor import run_doctor as harmony_doctor
            from harmony_mcp.hdc import connect_wifi_hdc, disconnect_wifi_hdc, enable_wifi_hdc
        except ImportError:
            return {
                "ok": False,
                "error": "当前虚拟环境未安装 harmony-mcp。请运行 `pip install -e ./harmony-mcp` 后重试。",
            }
        if path == "/api/wifi/enable":
            return enable_wifi_hdc(port=int(payload.get("port") or 5555))
        if path == "/api/wifi/connect":
            return connect_wifi_hdc(
                str(payload.get("address") or ""),
                ip=payload.get("ip"),
                port=payload.get("port"),
            )
        if path == "/api/wifi/disconnect":
            return disconnect_wifi_hdc(
                str(payload.get("address") or ""),
                ip=payload.get("ip"),
                port=payload.get("port"),
            )
        if path == "/api/doctor":
            return asyncio.run(harmony_doctor())
        return {"ok": False, "error": f"未知接口: {path}"}

    # Default: Android
    if path == "/api/wifi/enable":
        return enable_wifi_adb(port=int(payload.get("port") or 5555))
    if path == "/api/wifi/connect":
        return connect_wifi_adb(
            str(payload.get("address") or ""),
            ip=payload.get("ip"),
            port=payload.get("port"),
            pair_address=payload.get("pair_address"),
            pair_port=payload.get("pair_port"),
            pair_code=payload.get("pair_code"),
        )
    if path == "/api/wifi/disconnect":
        return disconnect_wifi_adb(payload.get("address") or None)
    if path == "/api/doctor":
        return asyncio.run(run_doctor())
    if path == "/api/devices":
        return {"ok": True, "devices": [d.to_dict() for d in list_devices()]}
    return {"ok": False, "error": f"未知接口: {path}"}


class _WifiUiHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send_json(self, data: dict[str, Any], status: int = HTTPStatus.OK) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        route, _, query = self.path.partition("?")
        if route in ("/", "/index.html"):
            body = _HTML_PAGE.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        platform = "android"
        for pair in query.split("&"):
            if pair.startswith("platform="):
                platform = pair.split("=", 1)[1]
        if route in ("/api/doctor", "/api/devices"):
            self._send_json(_dispatch_wifi_request(route, {"platform": platform}))
            return
        self._send_json({"ok": False, "error": "Not Found"}, status=HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or "0")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            self._send_json({"ok": False, "error": "请求体不是有效 JSON"}, status=HTTPStatus.BAD_REQUEST)
            return
        route = self.path.partition("?")[0]
        self._send_json(_dispatch_wifi_request(route, payload))


def serve_wifi_ui(*, host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True) -> None:
    """Start the local wireless pairing web UI bound strictly to loopback."""
    server = ThreadingHTTPServer((host, port), _WifiUiHandler)
    url = f"http://{host}:{port}"
    print(f"mobile-use-mcp 无线连接向导已启动: {url} （按 Ctrl+C 退出）", flush=True)
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    serve_wifi_ui()
