# mobile-use-mcp

面向外部 AI Agent（**DeepSeek Harness / OpenAI Codex / Claude Desktop / Cursor / Antigravity** 等）的 **Android + HarmonyOS NEXT 移动端操控 MCP Server 与 1:1 CLI 工具集**。

本项目采用 **文本优先混合感知（Compact UI Tree + 按需 SoM 截图）**、**连接池与状态缓存**、**分级安全护栏** 与 **PC 音频直连语音输入**，不绑定任何内置大模型，让任意支持 STDIO MCP 的客户端都能以极低 Token 成本和亚秒级响应安全操控日常真机。

---

## 目录

- [核心特性](#核心特性)
- [系统架构](#系统架构)
- [平台选型与能力对照表](#平台选型与能力对照表)
- [仓库结构](#仓库结构)
- [环境准备与手机配置](#环境准备与手机配置)
  - [宿主电脑配置要求](docs/host-requirements.md)
  - [免 USB 无线连接完整实战指南（对话框 / Web 表单 / CLI）](docs/wireless-setup.md)
  - [1. Android（含 HarmonyOS 2 / 3 / 4）](#1-android含-harmonyos-2--3--4)
  - [2. HarmonyOS NEXT（5.0+ 纯血鸿蒙）](#2-harmonyos-next50-纯血鸿蒙)
- [安装与健康自检](#安装与健康自检)
- [AI 客户端接入指南](#ai-客户端接入指南)
  - [1. DeepSeek Harness (dsh)](#1-deepseek-harness-dsh)
  - [2. OpenAI Codex](#2-openai-codex)
  - [3. Claude Desktop / Cursor / Antigravity](#3-claude-desktop--cursor--antigravity)
  - [4. 安装 Companion Skill（强烈推荐）](#4-安装-companion-skill强烈推荐)
- [MCP 工具全量参考](#mcp-工具全量参考)
  - [Android (`phone-mcp` — 11 个工具)](#android-phone-mcp--11-个工具)
  - [HarmonyOS NEXT (`harmony-mcp` — 9 个工具)](#harmonyos-next-harmony-mcp--9-个工具)
  - [推荐的高效调用回路](#推荐的高效调用回路)
- [1:1 CLI 命令行速查](#11-cli-命令行速查)
- [语音输入专题（`hold_and_play_audio`）](#语音输入专题hold_and_play_audio)
- [分级安全护栏与隐私保护](#分级安全护栏与隐私保护)
- [环境变量速查表](#环境变量速查表)
- [常见问题与排错 FAQ](#常见问题与排错-faq)
- [本地测试、致谢与协议](#本地测试致谢与协议)

---

## 核心特性

- **文本优先、亚秒级感知**：默认仅返回精简去重后的可交互元素树（`e1, e2...` 引用、像素中心与 0–1000 归一化坐标），**默认不截图**，单次热态感知仅 ~200ms，大幅降低视觉 Token 消耗与模型延迟；仅在按钮无文本标签或自绘界面时按需开启 `include_screenshot=True, som=True`（带红框编号的压缩 JPEG 标注图）。
- **动作后置感知 + 批量合并**：`act` 和 `batch_act` 默认附带 `post_observe`（最新元素树，无截图），单次点击后直接继续下一步，无需额外往返一轮 `observe`；连续确定步骤可合并为一次 `batch_act`。
- **深度适配国产主流真机**：
  - Android 侧重点适配 **ColorOS / OriginOS / HyperOS**（自动处理分身/多用户 `dumpsys trust` 锁屏误判、中文安全输入并在输入后自动恢复原输入法）。
  - HarmonyOS NEXT 侧实测覆盖至 **HarmonyOS 7 / API 26**（适配 `DisplayPowerManagerService` 亮屏状态、`aa dump -l` 前台任务块解析、原生中文直输）。
- **分级安全护栏与隐私兜底**：支付/转账、删除/卸载、外发消息/语音、敏感凭证自动触发一次性 `confirm_token` 二次确认；锁屏与 `FLAG_SECURE` 界面自动请求人工接管，绝不存储或代输锁屏密码；本地审计日志自动脱敏，临时截图自动轮转清理。
- **跨端协同与语音输入**：支持通知与验证码提取（Android）、PC ↔ 手机双向剪贴板（Android）、媒体/文件互传，以及 `hold_and_play_audio`（按住手机录音按钮 + 播放本地 PC 音频 + `finally` 保证抬手，支持外放或对录线无损直连）。
- **1:1 CLI 对等接口**：每个 MCP 工具均提供同语义命令行子命令，便于终端调试、环境体检（`doctor`）与脚本化固定流程。

---

## 系统架构

```mermaid
flowchart LR
    Agent["外部 AI Agent 客户端\nDeepSeek Harness / Codex\nClaude / Cursor / Antigravity"]
    Skill["Companion SKILL.md\n快回路与护栏约定"]
    Agent -.加载指导.-> Skill

    Agent <-- "MCP (STDIO JSON-RPC)" --> AMCP["android-mcp\n(phone-mcp)"]
    Agent <-- "MCP (STDIO JSON-RPC)" --> HMCP["harmony-mcp\n(harmony-mcp)"]

    AMCP --> GuardA["分级安全护栏 + 脱敏日志"]
    GuardA --> U2["ADB + uiautomator2\n连接池 / 文本树 / SoM"]
    U2 <-- "USB / Wi-Fi ADB" --> Android["Android 真机\n(含 HarmonyOS 2/3/4)"]

    HMCP --> GuardH["分级安全护栏 + 脱敏日志"]
    GuardH --> HDC["HDC + uitest + uinput\nLayout JSON / snapshot"]
    HDC <-- "USB / Wi-Fi HDC" --> Harmony["HarmonyOS NEXT 真机\n(5.0+ / API 12+)"]
```

---

## 平台选型与能力对照表

| 维度 | Android 版（`android-mcp` / `phone-mcp`） | HarmonyOS NEXT 版（`harmony-mcp`） |
| :--- | :--- | :--- |
| **适用系统** | Android 8+、ColorOS、OriginOS、HyperOS、**HarmonyOS 2/3/4** | **HarmonyOS NEXT（5.0+ / 6 / 7，纯血鸿蒙）** |
| **底层通道** | `adb` + `uiautomator2` | `hdc` + `uitest` + `uinput` + `aa` / `bm` |
| **UI 树感知** | `dump_hierarchy(compressed=True)`（热态 ~200ms） | `uitest dumpLayout` JSON（~0.8–1.3s） |
| **SoM 截图** | `adb exec-out screencap -p` + PIL 标注 | `snapshot_display` + PIL 标注 |
| **中文输入** | `set_text` 优先 + `send_keys` 回退，自动恢复原输入法 | `uitest uiInput inputText` 原生直输，无需切换输入法 |
| **应用管理** | 启动 / 强停 / 别名映射 / 亮屏 | `aa start` / `aa force-stop` / `bm dump` / 亮屏 |
| **通知 / 验证码** | 支持（`get_notifications` + 中英文 OTP 提取） | 暂不支持（受系统权限限制） |
| **剪贴板同步** | 支持（`sync_clipboard` 读写） | 暂不支持 |
| **文件 / 媒体互传** | 支持（含 MediaStore 扫描与本地播放） | 支持（`hdc file send / recv`） |
| **PC 音频发语音** | 支持（`hold_and_play_audio`） | 支持（`hold_and_play_audio`，基于 `uinput -T -d/-u`） |
| **MCP 工具数** | 11 个 | 9 个 |

> **如何选择**：如果你使用的是 **HarmonyOS 2 / 3 / 4**（兼容安卓 APK），请直接使用 `android-mcp`；如果是 **HarmonyOS NEXT（5.0 及以上，纯血鸿蒙）**，请使用 `harmony-mcp`。两个包可以装在同一个虚拟环境中同时启用。

---

## 仓库结构

```text
mobile-use-mcp/
├── LICENSE                              # Apache-2.0 协议
├── NOTICE                               # 第三方致谢声明
├── .gitignore                           # 忽略虚拟环境、日志、截图、本地配置
├── README.md                            # 本总览手册
├── deepseek-harness.patch.example.yml   # DeepSeek Harness (dsh) 接入 YAML 模板
├── android-mcp/                         # Android (phone-mcp) 独立包
│   ├── pyproject.toml
│   ├── config.example.json
│   ├── README.md                        # Android 专项详细说明
│   ├── skills/android-phone-use/SKILL.md
│   ├── src/phone_mcp/
│   └── tests/
└── harmony-mcp/                         # HarmonyOS NEXT (harmony-mcp) 独立包
    ├── pyproject.toml
    ├── config.example.json
    ├── README.md                        # HarmonyOS NEXT 专项详细说明
    ├── skills/harmony-phone-use/SKILL.md
    ├── src/harmony_mcp/
    └── tests/
```

---

## 环境准备与手机配置

### 基础要求
- **Python 3.11+**
- **宿主机操作系统**：Windows 10/11（完整支持全部能力，含本机音频语音输入）；macOS / Linux 支持除 Windows `winsound`/`winmm` 语音播放外的核心操控能力。
- **可选 FFmpeg**：如果需要使用 `hold_and_play_audio` 播放 `.mp3` / `.m4a` 等非 `.wav` 音频，建议安装 `ffmpeg` 并加入 `PATH`（或通过 `PHONE_MCP_FFMPEG_PATH` / `HARMONY_MCP_FFMPEG_PATH` 指定）。

---

### 1. Android（含 HarmonyOS 2 / 3 / 4）

#### 电脑端安装 ADB
1. 下载 Google 官方 [Android SDK Platform-Tools](https://developer.android.com/tools/releases/platform-tools) 并解压。
2. 将 `platform-tools` 目录加入系统 `PATH`，或设置环境变量 `PHONE_MCP_ADB_PATH=/path/to/adb.exe`。

#### 手机端开启 USB 调试（国产 ROM 必看）
1. 进入「设置 → 关于手机」，连续点击 **版本号** 7 次开启开发者模式。
2. 进入「系统设置 → 开发者选项」，开启 **USB 调试**。
3. **ColorOS（OPPO / 一加 / 真我）额外步骤**：
   - 在开发者选项底部开启 **禁止权限监控**（不开启会导致模拟点击或输入法安装被拦截）。
4. **OriginOS（vivo / iQOO）额外步骤**：
   - 开启 **USB 调试（安全设置）**。
5. **HyperOS / MIUI（小米 / 红米）额外步骤**：
   - 同时开启 **USB 调试**、**USB 安装** 和 **USB 调试（安全设置）**。
6. 用支持数据传输的 USB 线连接电脑，连接模式选择 **传输文件（MTP）**，并在手机弹窗勾选“始终允许”后点击允许。

#### 无线 ADB（支持全程免 USB 直连）
无需手动开 PowerShell 敲命令，支持三种方式（完整步骤见 [`docs/wireless-setup.md`](docs/wireless-setup.md)）：
1. **Agent 对话框直连（推荐）**：开启手机「开发者选项 → 无线调试」，直接把 IP、调试端口、配对端口和 6 位配对码发给 Codex / Antigravity / DeepSeek Harness，由后端 `wifi_connect` 自动完成配对、连接与体检。
2. **本地 Web 表单向导**：运行 `.\.venv\Scripts\phone-mcp.exe wifi-ui` 打开浏览器表单填端口与配对码，点按钮即可。
3. **命令行**：
   ```powershell
   # USB 一键转无线
   .\.venv\Scripts\phone-mcp.exe wifi enable
   # 或 Android 11+ 免 USB 配对并连接
   .\.venv\Scripts\phone-mcp.exe wifi connect 192.168.1.10:40201 --pair-addr 192.168.1.10:46351 --pair-code 123456
   ```

---

### 2. HarmonyOS NEXT（5.0+ 纯血鸿蒙）

#### 电脑端获取 `hdc.exe`（二选一）
- **方式 A（官方 DevEco Studio / Command Line Tools）**：
  - 安装华为 DevEco Studio 或 Command Line Tools，在 `sdk/default/openharmony/toolchains/` 目录下找到 `hdc.exe`（以及同目录的 `libusb_shared.dll` 等依赖）。
- **方式 B（免登录，从华为云 OpenHarmony 官方镜像提取）**：
  - 访问华为云开源镜像 `https://repo.huaweicloud.com/openharmony/os/5.1.0-Release/`，下载 `ohos-sdk-windows_linux-public.tar.gz`，解压其中的 `ohos-sdk/windows/toolchains-windows-*.zip`，提取 `toolchains/` 目录下的全部文件。
- 将 `hdc.exe` 所在目录加入 `PATH`，或通过环境变量 `HARMONY_MCP_HDC_PATH` 指定完整路径（建议版本 `3.1.0e` 及以上以兼容 API 15+ / HarmonyOS 5–7）。

#### 手机端开启 USB 调试（两步授权）
1. 进入「设置 → 关于本机」，连续点击 **软件版本** 开启开发者模式。
2. 进入「系统 → 开发者选项」，开启 **USB 调试**。
3. 连接电脑后运行 `hdc list targets`，**解锁手机**并在弹出的 **「是否允许 USB 调试」** 对话框中勾选“始终允许”并点确定。
   - 若状态显示 `Unauthorized` 且未弹窗，可运行 `hdc kill -r` 或重新插拔 USB 线触发弹窗。

#### 无线 HDC（支持全程免 USB 直连）
手机与电脑在同一 Wi-Fi 下，开启开发者选项中的「无线调试」，直接在对话框告诉 Agent 手机 `IP:端口`（后端调用 `wifi_connect`），或打开 `phone-mcp wifi-ui` 切换到 HarmonyOS 标签填写，也可命令行执行：
```powershell
.\.venv\Scripts\harmony-mcp.exe wifi connect 192.168.1.20:5555
```
详尽流程见 [`docs/wireless-setup.md`](docs/wireless-setup.md)。

---

## 安装与健康自检

克隆仓库后，在仓库根目录创建统一虚拟环境，可**同时安装两个包**，也可**按需只装其中一个**：

```powershell
git clone https://github.com/WGHSNDLS/mobile-use-mcp.git
cd mobile-use-mcp

python -m venv .venv

# Windows PowerShell 同时安装 Android + HarmonyOS 双包：
.\.venv\Scripts\pip.exe install -e .\android-mcp -e .\harmony-mcp

# 或按需只安装其一：
# .\.venv\Scripts\pip.exe install -e .\android-mcp
# .\.venv\Scripts\pip.exe install -e .\harmony-mcp
```

> macOS / Linux 请将 `.\.venv\Scripts\` 替换为 `./.venv/bin/`。

### 运行 `doctor` 自检（强烈建议接入前先跑一次）

```powershell
# 检查 Android 真机链路（ADB、uiautomator2、锁屏检测、截图与 UI 树）
.\.venv\Scripts\phone-mcp.exe doctor

# 检查 HarmonyOS NEXT 真机链路（HDC、uitest dumpLayout、snapshot_display）
.\.venv\Scripts\harmony-mcp.exe doctor
```

看到 JSON 输出中 `"healthy": true` 且 `"blockers": []` 即表示环境完全就绪。

---

## AI 客户端接入指南

### 1. DeepSeek Harness (dsh)

DeepSeek Harness (`dsh`) 通过官方插件 **`@deepseek-ai/dsh-mcp-client`** 接入 STDIO MCP Server（默认不启用，需要在配置中显式声明）。

本仓库根目录已内置可直接使用的模板文件 [`deepseek-harness.patch.example.yml`](deepseek-harness.patch.example.yml)。将其中的 Python 与 `hdc.exe` 路径替换为本机绝对路径：

```yaml
- insert:
  - id: mcp-phone
    name: '@deepseek-ai/dsh-mcp-client'
    config:
      serverName: phone-mcp
      transport: stdio
      command: 'C:\path\to\mobile-use-mcp\.venv\Scripts\python.exe'
      args:
        - '-m'
        - 'phone_mcp'
        - 'serve'
      env:
        PHONE_MCP_GUARDRAILS: 'true'
        PHONE_MCP_DEBUG_TRACE: 'false'
        # 若 adb.exe 不在 PATH 中，可取消注释并指定路径
        # PHONE_MCP_ADB_PATH: 'C:\Android\Sdk\platform-tools\adb.exe'
      toolCallTimeoutMs: 60000

  - id: mcp-harmony
    name: '@deepseek-ai/dsh-mcp-client'
    config:
      serverName: harmony-mcp
      transport: stdio
      command: 'C:\path\to\mobile-use-mcp\.venv\Scripts\python.exe'
      args:
        - '-m'
        - 'harmony_mcp'
        - 'serve'
      env:
        HARMONY_MCP_HDC_PATH: 'C:\path\to\toolchains\hdc.exe'
        HARMONY_MCP_GUARDRAILS: 'true'
        HARMONY_MCP_DEBUG_TRACE: 'false'
      toolCallTimeoutMs: 60000
```

**加载方式（二选一）**：
1. 合并到你的 `cordis.patch.yml` / `cordis.yml` 中；
2. 启动时直接通过 `--patch` 参数挂载：
   ```bash
   dsh --patch /path/to/deepseek-harness.patch.yml
   ```

**DeepSeek Harness 接入要点**：
- **工具命名空间**：`dsh` 会自动将工具映射为 `mcp__<serverName>__<toolName>`，例如：
  - Android：`mcp__phone-mcp__doctor`、`mcp__phone-mcp__observe`、`mcp__phone-mcp__act`、`mcp__phone-mcp__batch_act`
  - HarmonyOS：`mcp__harmony-mcp__doctor`、`mcp__harmony-mcp__observe`、`mcp__harmony-mcp__act`
- **超时建议**：由于 `scroll_find`、`hold_and_play_audio` 或首次 `uiautomator2` 建连耗时可能超过 10 秒，建议保留 `toolCallTimeoutMs: 60000`。
- 若只使用单平台，删除不需要的那个 `- id:` 节点即可。

---

### 2. OpenAI Codex

编辑 `~/.codex/config.toml`（Windows 路径通常为 `C:\Users\<你的用户名>\.codex\config.toml`），追加以下配置：

```toml
[mcp_servers.phone-mcp]
command = 'C:\path\to\mobile-use-mcp\.venv\Scripts\python.exe'
args = ["-m", "phone_mcp", "serve"]
startup_timeout_sec = 15

[mcp_servers.phone-mcp.env]
PHONE_MCP_GUARDRAILS = "true"
PHONE_MCP_DEBUG_TRACE = "false"

[mcp_servers.harmony-mcp]
command = 'C:\path\to\mobile-use-mcp\.venv\Scripts\python.exe'
args = ["-m", "harmony_mcp", "serve"]
startup_timeout_sec = 15

[mcp_servers.harmony-mcp.env]
HARMONY_MCP_HDC_PATH = 'C:\path\to\toolchains\hdc.exe'
HARMONY_MCP_GUARDRAILS = "true"
HARMONY_MCP_DEBUG_TRACE = "false"
```

保存后重启 Codex 或新开对话即可自动加载工具。

---

### 3. Claude Desktop / Cursor / Antigravity

在支持标准 `mcpServers` JSON 配置的客户端中（参考 `android-mcp/config.example.json` 与 `harmony-mcp/config.example.json`），添加：

```json
{
  "mcpServers": {
    "phone-mcp": {
      "command": "/path/to/mobile-use-mcp/.venv/Scripts/python.exe",
      "args": ["-m", "phone_mcp", "serve"],
      "env": {
        "PHONE_MCP_GUARDRAILS": "true",
        "PHONE_MCP_DEBUG_TRACE": "false"
      }
    },
    "harmony-mcp": {
      "command": "/path/to/mobile-use-mcp/.venv/Scripts/python.exe",
      "args": ["-m", "harmony_mcp", "serve"],
      "env": {
        "HARMONY_MCP_HDC_PATH": "/path/to/toolchains/hdc.exe",
        "HARMONY_MCP_GUARDRAILS": "true",
        "HARMONY_MCP_DEBUG_TRACE": "false"
      }
    }
  }
}
```

---

### 4. 安装 Companion Skill（强烈推荐）

仓库内置了两份精简的操作规范 Skill，教给 Agent “默认不截图、善用 `post_observe` 与 `batch_act`、遇高风险先确认、遇锁屏请人工接管”：

- Android：`android-mcp/skills/android-phone-use/SKILL.md`
- HarmonyOS NEXT：`harmony-mcp/skills/harmony-phone-use/SKILL.md`

将对应目录复制到你的 Agent Skill 目录即可（例如 `~/.codex/skills/`、`~/.agents/skills/` 或 DeepSeek Harness 的 skills 目录）。

---

## MCP 工具全量参考

### Android (`phone-mcp` — 11 个工具)

| 工具名 | 作用说明 | 关键参数 |
| :--- | :--- | :--- |
| `device_status` | 列出所有已连接安卓设备及当前在线状态 | `device_id` |
| `doctor` | 一键体检 ADB、`uiautomator2`、锁屏、UI 树、截图与输入法 | `device_id` |
| `observe` | 获取当前屏幕状态与精简 UI 元素树（默认无截图） | `include_screenshot=False`, `som=False`, `max_elements=80` |
| `act` | 执行单步原子动作并默认返回 `post_observe` | `action` (`tap`/`double_tap`/`long_press`/`type_text`/`swipe`/`scroll_find`/`key`/`wait`), `ref`/`text`/`resource_id`/`x`/`y`, `input_text`, `clear`, `submit`, `confirm_token`, `observe_after=True` |
| `batch_act` | 单次锁内连续执行多步低风险动作，遇拦截立即中止 | `steps`, `interval_ms=120`, `observe_after=True` |
| `app_control` | 应用生命周期与亮屏控制 | `action` (`launch`/`stop`/`current`/`list`/`wake`), `app`（支持中文别名如“微信”“设置”）, `confirm_token` |
| `get_notifications` | 读取系统通知栏并自动正则提取验证码（OTP） | `limit=20`, `only_otp=False` |
| `sync_clipboard` | 读取或写入手机剪贴板 | `action` (`read`/`write`), `text` |
| `transfer_media` | PC ↔ 手机媒体/文件互传，支持触发相册扫描与直接播放 | `action` (`push`/`pull`/`play`), `local_path`, `remote_path`, `media_type` |
| `hold_and_play_audio` | 按住手机录音按钮 + 播放本机音频 + `finally` 保证抬手 | `audio_path`, `ref`/`text`/`resource_id`/`x`/`y`, `pre_delay_ms=350`, `post_delay_ms=300`, `confirm_token`, `observe_after=True` |
| `wait_for_human` | 遇到锁屏、支付、人脸验证等场景暂停等待人工接管 | `reason`, `instruction` |
| `wifi_connect` | 一键 USB 转无线 ADB（自动取 IP 并连接）、Android 11+ 配对连接或断开无线 | `action` (`enable`/`connect`/`disconnect`), `address`, `port=5555`, `pair_address`, `pair_code` |

---

### HarmonyOS NEXT (`harmony-mcp` — 9 个工具)

| 工具名 | 作用说明 | 关键参数 |
| :--- | :--- | :--- |
| `device_status` | 列出已连接鸿蒙设备及连接状态（自动识别 `Unauthorized`） | `device_id` |
| `doctor` | 体检 `hdc`、亮屏/锁屏状态、`uitest dumpLayout` 与 `snapshot_display` | `device_id` |
| `observe` | 解析鸿蒙 ArkUI 布局树（默认无截图，按需生成 SoM 图） | `include_screenshot=False`, `som=False`, `max_elements=80` |
| `act` | 执行单步动作并默认返回 `post_observe` | `action` (`tap`/`double_tap`/`long_press`/`type_text`/`swipe`/`scroll_find`/`key`/`wait`), `ref`/`text`/`element_id`/`x`/`y`, `input_text`, `submit`, `confirm_token`, `observe_after=True` |
| `batch_act` | 顺序执行多步低风险连续动作 | `steps`, `interval_ms=180`, `observe_after=True` |
| `app_control` | 启动/强停鸿蒙 Ability、列出已安装包名或亮屏 | `action` (`launch`/`stop`/`current`/`list`/`wake`), `app`, `confirm_token` |
| `transfer_media` | 基于 `hdc file send / recv` 的文件推送与拉取 | `action` (`push`/`pull`), `local_path`, `remote_path` |
| `hold_and_play_audio` | 使用 `uinput -T -d/-u` 长按录音按钮并播放 PC 本地音频 | `audio_path`, `ref`/`text`/`element_id`/`x`/`y`, `pre_delay_ms=350`, `post_delay_ms=300`, `confirm_token`, `observe_after=True` |
| `wait_for_human` | 暂停并提示用户人工处理锁屏、支付或生物认证 | `reason`, `instruction` |
| `wifi_connect` | 一键 USB 转无线 HDC（自动取 IP 并 `tmode`/`tconn`）、连接或断开无线 | `action` (`enable`/`connect`/`disconnect`), `address`, `port=5555` |

---

### 推荐的高效调用回路

1. 任务开始先调用一次 `observe(include_screenshot=False, som=False)` 了解当前页面；
2. 优先使用元素引用 `ref`（如 `e12`）或 `text` 调用 `act(..., observe_after=True)`，**直接读取返回的 `post_observe` 推进下一步**，避免每步多调一次 `observe`；
3. 连续可预期动作（如“点搜索框 → 输入关键词 → 按回车”）合并为一次 `batch_act`；
4. 仅当元素列表为空、控件无文本标签或需要核对图片内容时，才调用 `observe(include_screenshot=True, som=True)`。

---

## 1:1 CLI 命令行速查

所有核心能力都可以直接在命令行调用，方便测试和写自动化脚本：

```powershell
# ===== Android (phone-mcp) =====
phone-mcp devices
phone-mcp doctor
phone-mcp observe --max-elements 40
phone-mcp observe --som
phone-mcp app launch "微信"
phone-mcp act tap --text "搜索"
phone-mcp act type_text --input "蓝牙" --submit
phone-mcp act swipe --direction up
phone-mcp act key --key home
phone-mcp notifications --only-otp
phone-mcp clipboard write --text "hello 中文"
phone-mcp clipboard read
phone-mcp media push ./demo.jpg
phone-mcp hold-audio ./voice.wav --text "按住 说话"
phone-mcp wifi enable
phone-mcp wifi connect 192.168.1.10:5555 --pair-addr 192.168.1.10:37000 --pair-code 123456
phone-mcp wifi disconnect
phone-mcp wifi-ui                         # 启动本地可视化无线配对网页向导 (http://127.0.0.1:8765)

# ===== HarmonyOS NEXT (harmony-mcp) =====
harmony-mcp devices
harmony-mcp doctor
harmony-mcp observe --max-elements 40
harmony-mcp observe --som
harmony-mcp app launch "设置"
harmony-mcp act tap --text "星闪和蓝牙"
harmony-mcp act type_text --id homPageSearchInput --input "蓝牙"
harmony-mcp act key --key back
harmony-mcp act key --key home
harmony-mcp media push ./demo.jpg /data/local/tmp/demo.jpg
harmony-mcp hold-audio ./voice.wav --text "按住 说话"
harmony-mcp wifi enable
harmony-mcp wifi connect 192.168.1.20:5555
harmony-mcp wifi disconnect 192.168.1.20:5555
```

---

## 语音输入专题（`hold_and_play_audio`）

由于非 Root 手机无法通过软件直接向系统麦克风 HAL 注入音频流，本项目提供 `hold_and_play_audio` 工具，执行逻辑为：**按下录音键 → 等待 `pre_delay_ms` → 播放 PC 本地音频（支持 `.wav`，装有 FFmpeg 时自动支持 `.mp3`/`.m4a`/`.ogg` 等）→ 等待 `post_delay_ms` → `finally` 块强制抬手**（即使播放异常也不会卡死长按）。

支持两种物理收音模式：

| 方案 | 效果 | 成本与接线 |
| :--- | :--- | :--- |
| **方案 1：电脑音箱外放** | 零硬件开箱即用，偶有环境底噪 | 无需额外硬件，将手机置于电脑扬声器附近即可 |
| **方案 2：3.5mm 衰减对录线直连（推荐）** | **无损、无环境底噪**，手机识别为外接麦克风 | `电脑 USB 外置小声卡输出` → `3.5mm TRS(3节)转TRRS(4节CTIA)衰减对录线` → `带 DAC 且支持麦克风的 Type-C 转 3.5mm 转接头` → `手机` |

**无损直连避坑指南**：
1. 必须购买 **带电阻衰减的 TRS → TRRS（CTIA 美标）直播内录线**，普通 3 节 AUX 线手机无法识别为麦克风，无衰减直连会严重爆音。
2. 手机端转接头必须**内置 DAC 芯片且支持通话麦克风**（需要边充边用可选 Type-C 一分二 PD 充电 + 3.5mm DAC 转接头）。
3. 接好线后，先打开手机自带录音机试录，将电脑对应输出口音量调至 **25%–40%** 直至清晰不破音；若电脑插电时有电流滋滋声，中间串一个 3.5mm 共地噪音隔离器即可消除。
4. 由于 Type-C 口被音频转接头占用，按前文步骤将 ADB / HDC 切到 **无线调试** 即可。

---

## 分级安全护栏与隐私保护

安全护栏默认开启（`*_GUARDRAILS=true`）：

1. **高风险二次确认（`needs_confirmation`）**：
   - 涉及 **支付/转账**（付款、确认支付、红包、转账等）、**删除/卸载/清空**、**外发消息/语音**（微信/短信/邮件发送与 `hold_and_play_audio`）、**敏感凭证/验证码** 时，工具不会直接执行，而是返回 `status: "needs_confirmation"` 与一次性 `confirm_token`。
   - Agent 必须向用户确认后，携带该 `confirm_token` 重新调用才会放行。
2. **人工接管（`needs_human_takeover`）**：
   - 检测到设备处于锁屏状态，或截图检测到 `FLAG_SECURE`（银行/支付/密码页全黑保护）时，立即中止操作并提示人工处理；项目**绝不保存、不请求、不代输锁屏 PIN/密码**。
3. **隐私日志与临时文件轮转**：
   - 本地 JSONL 审计日志自动对 `input_text`、验证码、密码、Token 等字段进行正则脱敏。
   - 临时截图统一存放在系统临时目录，自动按上限轮转清理，避免敏感画面长期堆积。

---

## 环境变量速查表

| 环境变量 | 所属包 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `PHONE_MCP_ADB_PATH` | `phone-mcp` | 自动发现 | 显式指定 `adb.exe` / `adb` 路径 |
| `PHONE_MCP_DEVICE` | `phone-mcp` | 单机自动选 | 多台安卓设备时指定默认序列号或 `IP:5555` |
| `PHONE_MCP_GUARDRAILS` | `phone-mcp` | `true` | 是否开启分级安全护栏 |
| `PHONE_MCP_FFMPEG_PATH` | `phone-mcp` | 自动发现 | 显式指定 `ffmpeg` 路径（用于播放非 WAV 音频） |
| `PHONE_MCP_DEBUG_TRACE` | `phone-mcp` | `false` | 开启详细调试追踪 |
| `HARMONY_MCP_HDC_PATH` | `harmony-mcp` | 自动发现 | 显式指定 `hdc.exe` / `hdc` 路径 |
| `HARMONY_MCP_DEVICE` | `harmony-mcp` | 单机自动选 | 多台鸿蒙设备时指定默认序列号或 `IP:端口` |
| `HARMONY_MCP_GUARDRAILS` | `harmony-mcp` | `true` | 是否开启分级安全护栏 |
| `HARMONY_MCP_FFMPEG_PATH` | `harmony-mcp` | 自动发现 | 显式指定 `ffmpeg` 路径 |
| `HARMONY_MCP_DEBUG_TRACE` | `harmony-mcp` | `false` | 开启详细调试追踪 |

---

## 常见问题与排错 FAQ

1. **为什么感觉 AI 操作手机还是“一顿一顿”的？**
   - 本工具热态单次 `observe` 约 0.2 秒，单步动作约 0.4 秒；其余等待时间主要来自大模型每回合的推理耗时。建议：① 操控手机时给 Agent 选用响应更快的轻量模型；② 提示模型多用 `batch_act` 合并确定步骤；③ 固定高频流程直接调用 CLI 脚本。
2. **ColorOS / 一加手机未锁屏却被误判为锁屏？**
   - ColorOS 开启系统分身时会存在 `system_clone` 用户 `deviceLocked=1`。本项目已内置过滤逻辑，优先检查 `KeyguardServiceDelegate ... showing=false` 并仅匹配 `(current)` 主用户行。
3. **Android 中文输入完成后，原输入法（如搜狗/讯飞）被切成了 AdbKeyboard？**
   - `phone-mcp` 在每次 `type_text` 前都会记录当前默认输入法，并在 `finally` 中自动切回，正常使用不会丢失原输入法。
4. **HarmonyOS NEXT 运行 `doctor` 提示 `Unauthorized`？**
   - 打开「USB 调试」开关后还需要第二次**信任电脑公钥弹窗**。请解锁手机查看弹窗，若未弹出可执行 `hdc kill -r` 或重新插拔数据线。
5. **Android 无线配对成功，但紧接着连接报 `10061 积极拒绝`？**
   - 这是正常现象：配对完成后手机「无线调试」页面上的调试端口会自动刷新。**不需要重新配对**，看一眼手机页面最新端口直接重连即可（Web 向导和 Agent 对话框都会自动提示并高亮新端口输入）。
6. **需要更多平台与环境专项说明？**
   - 宿主电脑硬件与系统配置要求：[`docs/host-requirements.md`](docs/host-requirements.md)
   - 免 USB 无线连接完整实战指南：[`docs/wireless-setup.md`](docs/wireless-setup.md)
   - Android 专项文档：[`android-mcp/README.md`](android-mcp/README.md)
   - HarmonyOS NEXT 专项文档：[`harmony-mcp/README.md`](harmony-mcp/README.md)

---

## 本地测试、致谢与协议

### 运行单元测试
```powershell
# 运行全部 19 个离线 Mock 单元测试（无需连接真机）
.\.venv\Scripts\pytest.exe android-mcp\tests harmony-mcp\tests -v
```

### 致谢
本项目部分设备连接池管理与截图规范化思路参考了以下开源项目（均采用 Apache-2.0 协议）：
- [uiautomator2-mcp-server](https://github.com/openatx/uiautomator2) 生态与设备池自动驱逐设计
- [AutoGLM-GUI](https://github.com/suyiiyii/AutoGLM-GUI) 的 ADB 截图 CRLF 修复与黑屏检测思路

### 开源协议
本项目基于 [Apache License 2.0](LICENSE) 开源。
