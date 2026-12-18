# android-mcp（`phone-mcp`）

面向外部 AI Agent 的 **Android（含 HarmonyOS 2 / 3 / 4）手机操控 MCP Server + 1:1 CLI 工具包**，基于 USB / Wi-Fi ADB 与 `uiautomator2`，针对国产主力机（ColorOS / OriginOS / HyperOS）深度优化。

> 完整的双平台架构、DeepSeek Harness / Codex / Claude / Cursor 接入示例与语音对录线方案，请先阅读根目录总手册：[`../README.md`](../README.md)。

---

## 安装

```powershell
# 在仓库根目录安装
python -m venv .venv
.\.venv\Scripts\pip.exe install -e .\android-mcp
```

---

## 环境与真机检查

```powershell
# 查看已连接安卓设备
phone-mcp devices

# 运行全链路健康体检（ADB、uiautomator2、锁屏、UI树、截图、输入法）
phone-mcp doctor
```

### 国产 ROM 权限要点
- **ColorOS（OPPO / 一加 / 真我）**：开发者选项底部务必打开 **禁止权限监控**。
- **OriginOS（vivo / iQOO）**：开启 **USB 调试（安全设置）**。
- **HyperOS / MIUI（小米 / 红米）**：开启 **USB 调试**、**USB 安装**、**USB 调试（安全设置）**。

---

## MCP Server 启动与配置

```powershell
# STDIO 模式启动（由 MCP 客户端自动拉起，通常无需手动执行）
phone-mcp serve
# 或
python -m phone_mcp serve
```

标准 JSON 配置模板见 [`config.example.json`](config.example.json)，配套 Agent 操作规范见 [`skills/android-phone-use/SKILL.md`](skills/android-phone-use/SKILL.md)。

---

## 全部 11 个 MCP 工具

1. `device_status`：查看在线设备列表与基础状态
2. `doctor`：全链路环境与权限自检
3. `observe`：获取屏幕状态与紧凑 UI 元素树（默认 `include_screenshot=False, som=False`）
4. `act`：原子交互（`tap`, `double_tap`, `long_press`, `type_text`, `swipe`, `scroll_find`, `key`, `wait`），默认附带 `post_observe`
5. `batch_act`：单次锁内顺序执行多步低风险操作（默认步间 `120ms`）
6. `app_control`：启动 / 强停 / 查询当前应用 / 列出应用 / 亮屏（内置常用中文 App 别名）
7. `get_notifications`：读取通知栏并提取中英文短信/App 验证码（OTP）
8. `sync_clipboard`：读取或写入手机剪贴板
9. `transfer_media`：推送/拉取媒体文件，支持触发 MediaStore 刷新与本机播放
10. `hold_and_play_audio`：长按录音按钮 + 播放本机 PC 音频 + `finally` 保证抬手
11. `wait_for_human`：锁屏、`FLAG_SECURE` 或人脸/支付场景暂停等待人工接管
12. `wifi_connect`：零命令行免 USB 无线配对直连、USB 一键转无线或断开无线（连后自动体检）

---

## 常用 CLI 命令示例

```powershell
phone-mcp observe --max-elements 50
phone-mcp observe --som
phone-mcp app launch "设置"
phone-mcp act tap --text "蓝牙"
phone-mcp act type_text --input "Wi-Fi" --submit
phone-mcp act swipe --direction up
phone-mcp act key --key home
phone-mcp notifications --only-otp --limit 10
phone-mcp clipboard write --text "测试剪贴板"
phone-mcp clipboard read
phone-mcp media push ./demo.jpg
phone-mcp hold-audio ./sample.wav --text "按住 说话"
phone-mcp wifi-ui                                    # 打开本地浏览器无线配对表单向导
phone-mcp wifi enable                                # USB 一键转无线
phone-mcp wifi connect 192.168.1.10:36307            # 已配对直接无线重连
```

---

## 运行单元测试

```powershell
pytest tests -v
```
