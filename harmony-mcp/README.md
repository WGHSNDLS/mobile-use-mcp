# harmony-mcp（HarmonyOS NEXT 5+）

面向外部 AI Agent 的 **HarmonyOS NEXT（5.0 / 6 / 7 纯血鸿蒙）操控 MCP Server + 1:1 CLI 工具包**，基于华为官方 `hdc`、`uitest`、`uinput` 与 `aa`/`bm` 命令构建。

> 若你的设备为 **HarmonyOS 2 / 3 / 4（兼容安卓 APK）**，请使用 [`../android-mcp`](../android-mcp/README.md)。完整的双平台接入指南（含 DeepSeek Harness、Codex、Claude、Cursor）请阅读根目录 [`../README.md`](../README.md)。

---

## 安装

```powershell
# 在仓库根目录安装
python -m venv .venv
.\.venv\Scripts\pip.exe install -e .\harmony-mcp
```

---

## 获取 `hdc.exe` 与真机自检

1. 从华为 DevEco Studio / Command Line Tools，或华为云 OpenHarmony 5.1 开源镜像提取 `hdc.exe`（含同目录依赖库 `libusb_shared.dll` 等）。
2. 将 `hdc.exe` 所在目录加入 `PATH`，或设置环境变量 `HARMONY_MCP_HDC_PATH`。
3. 手机端开启「设置 → 关于本机（连点软件版本）→ 开发者选项 → USB 调试」，连接电脑后在手机弹窗中点击 **允许 USB 调试**。
4. 运行自检：

```powershell
harmony-mcp devices
harmony-mcp doctor
```

---

## MCP Server 启动与配置

```powershell
harmony-mcp serve
# 或
python -m harmony_mcp serve
```

标准 JSON 配置模板见 [`config.example.json`](config.example.json)，配套 Agent 操作规范见 [`skills/harmony-phone-use/SKILL.md`](skills/harmony-phone-use/SKILL.md)。

---

## 全部 9 个 MCP 工具

1. `device_status`：查看在线鸿蒙设备（自动识别并提示 `Unauthorized` 未授权状态）
2. `doctor`：体检 `hdc`、亮屏/锁屏状态（`DisplayPowerManagerService`）、`uitest dumpLayout` 与 `snapshot_display`
3. `observe`：解析 ArkUI 布局树（默认无截图，按需输出 SoM 标注图）
4. `act`：原子动作（`tap`, `double_tap`, `long_press`, `type_text`, `swipe`, `scroll_find`, `key`, `wait`），原生支持中文直输，默认附带 `post_observe`
5. `batch_act`：单次连续执行多步低风险动作
6. `app_control`：启动 / 强停 Ability、查询当前前台应用（按 `AbilityRecord ID` 精准匹配 `FOREGROUND`）、列举包名、亮屏
7. `transfer_media`：通过 `hdc file send / recv` 双向传输文件
8. `hold_and_play_audio`：使用 `uinput -T -d/-u` 按住录音键并播放 PC 本地音频，结束后强制释放
9. `wait_for_human`：锁屏、支付或生物识别场景暂停等待人工接管
10. `wifi_connect`：免 USB 无线 HDC 直连、USB 一键转无线或断开无线（连后自动体检）

---

## 常用 CLI 命令示例

```powershell
harmony-mcp observe --max-elements 40
harmony-mcp observe --som
harmony-mcp app launch "设置"
harmony-mcp act tap --text "星闪和蓝牙"
harmony-mcp act type_text --id homPageSearchInput --input "蓝牙"
harmony-mcp act key --key back
harmony-mcp act key --key home
harmony-mcp media push ./demo.jpg /data/local/tmp/demo.jpg
harmony-mcp hold-audio ./sample.wav --text "按住 说话"
harmony-mcp wifi enable
harmony-mcp wifi connect 192.168.1.20:5555
harmony-mcp wifi disconnect 192.168.1.20:5555
```

---

## 运行单元测试

```powershell
pytest tests -v
```
