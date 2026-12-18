---
name: android-phone-use
description: Control an attached Android phone via phone-mcp (MCP or CLI), handle ColorOS/OriginOS quirks, sync notifications/OTP, clipboard, and PC-to-phone media/audio.
---

# Android Phone Use (`phone-mcp`)

Use this skill whenever the user asks you to inspect or operate their Android phone, grab an SMS/app verification code, sync clipboard or media/audio between PC and phone, or automate a multi-step mobile workflow.

## 1. Fast Loop: `observe(no screenshot)` -> `act` (with `post_observe`) -> `batch_act`

1. **First session or connection error**: Run `doctor` (or `phone-mcp doctor`) once to verify USB debugging, screen/lock state, and ColorOS/OriginOS simulated-input permissions (`禁止权限监控` / `USB调试（安全设置）`).
2. **Text-only `observe` by default — DO NOT take screenshots every step**:
   - Always call `observe(include_screenshot=False, som=False)` first. Returning screenshots adds ADB transfer + vision-token latency on every turn.
   - Only pass `include_screenshot=True, som=True` when the element list is empty, targets lack readable `text`/`content_desc` (custom canvas, game, unlabeled icon grid/WebView), or two consecutive actions failed to change the screen.
3. **Prefer `ref` and `post_observe` — skip redundant `observe` calls**:
   - Call `act(action="tap", ref="e3")` or `act(action="input", ref="e4", input_text="...", submit=True)`.
   - By default `act(..., observe_after=True)` and `batch_act(..., observe_after=True)` already return `post_observe` with updated `e1, e2...` refs. Read `post_observe` directly for the next step instead of calling `observe` again after every tap.
   - Use `batch_act` when a sequence of steps is deterministic (e.g., tap search input -> type text -> press enter).
   - Only fall back to coordinates (`x`, `y` in `0..1000` normalized or pixel space) when an element is missing from the UI tree.

## 2. Human Takeover & Safety Guardrails

- **Lock screen / Protected screens (`FLAG_SECURE`)**: If `observe` or `act` returns `status="needs_human_takeover"` (locked phone, payment/password keyboard, CAPTCHA), **do not guess or try PINs**. Call `wait_for_human(reason=...)` and ask the user to unlock or complete the step on the phone, then resume with `observe`.
- **High-risk actions (`needs_confirmation`)**: Transfers, payments, uninstall/delete, sending external messages, or submitting OTP/password actions will pause and return a `confirm_token` plus a summary.
  - Present the exact action and target to the user.
  - Only re-call `act(..., confirm_token=...)` after explicit user confirmation.

## 3. Cross-Device PC <-> Phone Shortcuts

- **OTP / Verification codes**: Call `get_notifications(extract_codes=True)` instead of switching away from the current app to SMS.
- **Clipboard sync**:
  - PC -> Phone: `sync_clipboard(mode="pc_to_phone")`
  - Phone -> PC: `sync_clipboard(mode="phone_to_pc")`
- **PC-generated audio / images / files to Phone**:
  - `transfer_media(mode="push", local_path="...", media_type="audio", play=True)` pushes to `/sdcard/Music/phone_mcp/`, triggers Android `MediaStore` scanning, and launches playback directly.
- **Voice input via PC audio (WeChat hold-to-talk / voice messages)**:
  - Non-root Android cannot inject software audio directly into microphone HAL. Use `hold_and_play_audio(audio_path="...", ref="eX")` (or `text="按住 说话"`) to hold the record button (`touch.down`), play the PC-generated `.wav`/`.mp3` via speaker or 3.5mm/USB-C mic loopback cable, and automatically release (`touch.up`).
  - Always obtain user confirmation (`confirm_token`) before sending outbound voice messages. If a USB-C audio adapter occupies the USB port, pass `device_id="<phone-ip>:<port>"` over Wireless ADB.
- **Open app by Chinese alias or DeepLink**:
  - `app_control(action="launch", target="微信")`
  - `app_control(action="open_url", target="https://...")`

## 4. ROM-Specific Notes (ColorOS / OriginOS)

- If `tap` / `keyevent` silently fails (`INJECT_EVENTS` / `SecurityException`):
  - **ColorOS / Realme UI**: Developer Options -> enable `禁止权限监控` (Disable permission monitoring) and `USB调试（安全设置）`.
  - **OriginOS / vivo**: Developer Options -> enable `USB调试（安全设置）` / `允许模拟点击`.
- Always check whether a soft keyboard changed IME after typing; `phone-mcp` attempts to restore the original IME after fallback input.

## 5. Conversational Wireless Pairing (Zero PowerShell for the User)

- When the user wants to connect wirelessly (without USB), **never ask the user to open PowerShell or run CLI commands manually**.
- Guide the user directly in the chat dialog:
  1. Ask them to enable `开发者选项 -> 无线调试` on the same Wi-Fi and send the **IP:port** (plus **pairing IP:port** and **6-digit pairing code** from `使用配对码配对设备` on first-time pairing).
  2. Call `wifi_connect(action="connect", address=..., pair_address=..., pair_code=..., auto_doctor=True)` in the backend.
  3. If `wifi_connect` returns `status="paired_need_refresh_port"` (pairing succeeded, but the debug port refreshed and returned 10061), tell the user pairing is already done, ask only for the **new debug port** shown on the phone's Wireless Debugging page, and call `wifi_connect(action="connect", ip=..., port=...)` without re-pairing.
  4. If the phone is already attached via USB and the user wants to unplug it, simply call `wifi_connect(action="enable")`.
