# 免 USB 无线连接完整实战指南

本项目（`phone-mcp` / `harmony-mcp`）已将全部无线配对与连接逻辑封装在 Python 后端，提供 **3 种接入方式**——普通用户推荐直接用 **方式一（Agent 对话框）** 或 **方式二（本地 Web 表单）**，无需自己打开 PowerShell 敲命令。

> **通用前提**：手机与宿主电脑连接到**同一个 Wi-Fi 局域网**。如果所在校园网或公司 Wi-Fi 开启了 **AP 隔离**（禁止同网段设备互访），改用手机开热点给电脑连或电脑开热点给手机连即可立即打通。

---

## 方式一：Agent 对话框直连（推荐，零命令行）

适用客户端：**DeepSeek Harness (`dsh`) / OpenAI Codex / Claude Desktop / Cursor / Antigravity**。

只要已挂载 `phone-mcp` 或 `harmony-mcp`（并安装对应的 `SKILL.md`），你不需要打开任何终端：

### Android 11+ 免 USB 首次配对流程
1. 手机打开「设置 → 开发者选项 → **无线调试**」。
2. 点击 **「使用配对码配对设备」**，将屏幕上的信息直接发到 Agent 对话框，例如：
   > “帮我无线连一下安卓手机，IP 是 `192.168.1.10`，调试端口 `40201`，配对端口 `46351`，配对码 `123456`。”
3. Agent 会在后端自动调用 `wifi_connect(action="connect", ...)` 执行 `adb pair` → `adb connect` → `doctor` 体检：
   - **一步成功**：直接提示 `healthy: true`，立刻可以开始操控手机。
   - **遇到端口刷新（`paired_need_refresh_port`）**：Android 首次配对完成后，手机「无线调试」主页面顶部的调试端口往往会刷新，旧端口会报 `10061 积极拒绝`。此时**无需重新配对**，Agent 会直接在对话框提示你“配对已成功，请看一眼手机当前最新的调试端口发给我”，你把新端口发过去即可秒连。

### 以后再次重连（免配对）
同一台电脑已经信任过该手机，下次重启或切 Wi-Fi 后，直接把「无线调试」页面顶部的最新 `IP:端口` 发到对话框即可：
> “帮我重连无线手机 `192.168.1.10:36307`。”

### HarmonyOS NEXT（5.0+）对话框直连
1. 手机打开「设置 → 系统 → 开发者选项 → **无线调试**」，查看页面显示的 `IP:端口`。
2. 在对话框中直接发送：
   > “帮我用 harmony-mcp 无线连接 `192.168.1.20:5555`。”
3. 手机弹出授权提示时点击 **允许** 即可。

---

## 方式二：本地 Web 表单向导（可视化界面，零依赖）

如果你更习惯在网页表单里直接填 IP、端口和配对码，可以启动内置的本地 Web 向导（仅监听 `127.0.0.1`，不对外网暴露）：

```powershell
# 在仓库根目录启动（会自动打开浏览器 http://127.0.0.1:8765）
.\.venv\Scripts\phone-mcp.exe wifi-ui
```

页面支持同时管理 **Android** 与 **HarmonyOS NEXT**，提供三种模式：
1. **免 USB 配对直连**：填入 `IP`、`调试端口`、`配对端口`、`6 位配对码`，点击「配对并连接」。若遇配对成功但调试端口刷新，界面会自动高亮「调试端口」输入框并切换为免配对重连模式，只需改新端口再点一次即可。
2. **已配对直接重连**：仅填 `IP` + 最新 `调试端口`，一键连接。
3. **USB 一键转无线**：趁 USB 插着时点击按钮，后端自动读手机 IP → 开 `5555` 端口 → 自动连接，成功后可安全拔线。

页面底部同时内置 **「运行 doctor 体检」** 与 **「断开无线连接」** 按钮，全程无需敲命令。

---

## 方式三：CLI 命令行（适合脚本与终端用户）

> 请先 `cd` 到仓库根目录再运行以下相对路径命令。

### Android（`phone-mcp`）
```powershell
# 1. 免 USB 首次配对 + 连接（Android 11+）
.\.venv\Scripts\phone-mcp.exe wifi connect 192.168.1.10:40201 --pair-addr 192.168.1.10:46351 --pair-code 123456

# 2. 若提示配对成功但端口已刷新，直接用手机当前最新调试端口连接（无需配对码）
.\.venv\Scripts\phone-mcp.exe wifi connect 192.168.1.10:36307

# 3. USB 一键转无线（自动取 IP -> adb tcpip 5555 -> adb connect）
.\.venv\Scripts\phone-mcp.exe wifi enable

# 4. 验收体检（确认 transport="wifi" 且 healthy=true）
.\.venv\Scripts\phone-mcp.exe doctor

# 5. 断开无线
.\.venv\Scripts\phone-mcp.exe wifi disconnect
```

### HarmonyOS NEXT（`harmony-mcp`）
```powershell
# 1. 免 USB 直接连接
.\.venv\Scripts\harmony-mcp.exe wifi connect 192.168.1.20:5555

# 2. USB 一键转无线（自动取 IP -> hdc tmode port 5555 -> hdc tconn）
.\.venv\Scripts\harmony-mcp.exe wifi enable

# 3. 验收体检
.\.venv\Scripts\harmony-mcp.exe doctor

# 4. 断开无线
.\.venv\Scripts\harmony-mcp.exe wifi disconnect 192.168.1.20:5555
```

---

## 无线模式下的性能与排错建议

1. **坚持默认文本优先（不截图）**：实测无线下 UI 树感知仅约 **300 ms**，而整屏 PNG 截图传输约 **2.5–3 秒**。保持默认的 `observe(include_screenshot=False, som=False)` 与 `act(..., observe_after=True)` 可获得与 USB 几乎一致的流畅体验。
2. **配对成功但 `connect` 报 `10061 积极拒绝`**：并非网络不通，而是配对后手机自动刷新了调试端口；看一眼手机「无线调试」页面最新端口直接 `connect` 即可。
3. **连接超时（Timed out）**：大概率是路由器或校园网开启了 **AP 隔离**，切换为手机热点或电脑热点互连即可。
4. **释放 Type-C 口配合语音输入**：无线连接后手机 Type-C 口完全空出，可直接接充电器或 3.5mm/Type-C 衰减对录线用于 `hold_and_play_audio` 无损发语音。
