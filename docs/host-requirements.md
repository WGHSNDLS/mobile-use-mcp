# 宿主电脑与运行环境配置要求说明

> **核心结论**：`mobile-use-mcp` 本身**不运行任何本地大模型推理**，仅负责轻量级 UI 元素树解析、ADB / HDC 设备通信与按需压缩截图。因此对宿主电脑硬件要求极低——**无需独立显卡（GPU）**，任意普通办公本、台式机或迷你主机均可流畅运行。

---

## 1. 宿主电脑硬件配置要求

MCP Server 进程常驻内存仅约 **50–100 MB**，热态单次文本感知（`observe`）耗时约 **200 ms**（USB）/ **330 ms**（Wi-Fi）。

| 硬件项 | 最低要求 | 推荐配置 | 说明 |
| :--- | :--- | :--- | :--- |
| **处理器（CPU）** | 任意双核 64 位 x64 / ARM | 四核及以上现代处理器 | 仅处理轻量 XML/JSON 解析与图片压缩 |
| **显卡（GPU）** | 无要求（集成显卡即可） | 无要求 | 大模型推理在外部 AI 客户端云端完成 |
| **运行内存（RAM）** | 4 GB | 8 GB 及以上 | MCP 进程本身仅占 50–100 MB |
| **可用硬盘空间** | 500 MB | 1 GB 及以上 | Python 虚拟环境 + 双包 + ADB/HDC 工具链总计约 250–350 MB |
| **数据接口** | 1 个 USB 接口或局域网 Wi-Fi | USB 3.0 数据口或 5GHz Wi-Fi | USB 模式请使用支持数据传输的线缆，勿用“仅充电”线 |
| **音频接口（可选）** | 无（外放或不用语音时） | 独立 USB 外置小声卡（约 20 元） | 仅在使用“3.5mm 衰减对录线无损发语音”方案时需要 |

---

## 2. 操作系统与驱动支持矩阵

| 宿主操作系统 | 支持等级 | 核心操控能力 | 语音输入支持（`hold_and_play_audio`） | 驱动与备注 |
| :--- | :--- | :--- | :--- | :--- |
| **Windows 10 / 11（64 位）** | **完整支持（推荐）** | Android 与 HarmonyOS NEXT 全部功能开箱即用 | 原生支持（`winsound` / `winmm`；装 FFmpeg 支持 MP3/M4A） | 绝大多数主流安卓与鸿蒙机型免驱直连 |
| **macOS（Apple Silicon / Intel）** | **核心全支持** | 感知、点击、中文输入、应用控制、文件互传、护栏全支持 | 需自行将播放后端替换为 `afplay` / `ffplay` | ADB / HDC 均有官方 macOS 版本，免驱直连 |
| **Linux（Ubuntu 等 x64/arm64）** | **核心全支持** | 同上，适合树莓派或迷你主机长期挂机 | 需自行将播放后端替换为 `aplay` / `ffplay` | 需配置 udev 规则以允许非 root 用户访问 USB 设备 |

---

## 3. 软件环境与依赖清单

| 软件 / 工具 | 是否必需 | 版本与体积要求 | 用途与获取方式 |
| :--- | :--- | :--- | :--- |
| **Python** | 必需 | Python 3.11+ | 运行 `phone-mcp` / `harmony-mcp` 及依赖包 |
| **Android Platform-Tools (`adb`)** | 操控安卓时必需 | 最新版（约 10 MB） | 用于 Android 及 HarmonyOS 2/3/4；加入 `PATH` 或设置 `PHONE_MCP_ADB_PATH` |
| **HarmonyOS 工具链 (`hdc`)** | 操控鸿蒙 NEXT 时必需 | 建议 `3.1.0e+`（约 25 MB） | 用于 HarmonyOS NEXT 5+；可从 DevEco Studio / Command Line Tools / OpenHarmony 5.1 镜像提取，无需安装完整 IDE |
| **外部 AI 客户端** | 必需 | 支持 STDIO MCP 协议 | DeepSeek Harness (`dsh`)、OpenAI Codex、Claude Desktop、Cursor、Antigravity 等 |
| **FFmpeg** | 可选 | 任意近期稳定版 | 仅在使用 `hold_and_play_audio` 播放 `.mp3` / `.m4a` 等非 `.wav` 音频时需要 |

---

## 4. 被控手机端系统与权限要求

- **Android（含 HarmonyOS 2 / 3 / 4）**：Android 8.0+；开启「USB 调试」或「无线调试」（Android 11+ 支持免 USB 配对直连）。
  - **ColorOS（OPPO / 一加 / 真我）**：开发者选项底部务必开启 **禁止权限监控**。
  - **OriginOS（vivo / iQOO）**：开启 **USB 调试（安全设置）**。
  - **HyperOS / MIUI（小米 / 红米）**：开启 **USB 安装** 与 **USB 调试（安全设置）**。
- **HarmonyOS NEXT（5.0 / 6 / 7 纯血鸿蒙）**：开启「开发者模式 → USB 调试 / 无线调试」，并在手机弹窗确认信任电脑 HDC 公钥（两步授权）；原生支持中文直输，无需额外输入法。

---

## 5. 网络与一键验收标准

- **本地直连无外网依赖**：电脑与手机之间完全走本地 USB 或局域网 Wi-Fi，不经过任何外部中转服务器；仅外部 AI 客户端调用大模型 API 需要互联网。
- **验收命令**：
  ```powershell
  .\.venv\Scripts\phone-mcp.exe doctor
  .\.venv\Scripts\harmony-mcp.exe doctor
  ```
  返回 JSON 中 `"healthy": true` 且 `"blockers": []` 即表示全部配置达标。
