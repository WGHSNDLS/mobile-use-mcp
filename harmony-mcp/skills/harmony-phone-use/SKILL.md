---
name: harmony-phone-use
description: Control a HarmonyOS NEXT (5+) device via harmony-mcp (hdc + uitest) with text-first UI observation, guardrails, and PC audio voice input.
---

# HarmonyOS NEXT Phone Use (`harmony-mcp`)

Use this skill for **HarmonyOS NEXT (5+)** devices connected via Huawei `hdc`. (For HarmonyOS 2/3/4 Android-compatible phones, use Android `phone-mcp` instead.)

## 1. Fast Loop
1. Run `doctor` once on first connection to verify `hdc`, USB debugging, `uitest dumpLayout`, and `snapshot_display`.
2. Always call `observe(include_screenshot=False, som=False)` first; only enable screenshots when elements lack labels.
3. Rely on `act(..., observe_after=True)` and `batch_act(..., observe_after=True)` `post_observe` output to avoid redundant `observe` calls.

## 2. Guardrails & Voice Input
- Never guess lock PINs; pause via `wait_for_human` if locked or on payment/2FA screens.
- Obtain explicit user confirmation (`confirm_token`) for payments, deletes, and outbound messages/voice (`hold_and_play_audio`).

## 3. Conversational Wireless Pairing (Zero PowerShell for the User)
- When the user wants to connect a HarmonyOS NEXT phone wirelessly, **do not ask them to run shell commands manually**.
- Ask them to turn on `开发者选项 -> 无线调试` on the same Wi-Fi and send the shown `IP:port` in chat, then call `wifi_connect(action="connect", address=..., auto_doctor=True)` directly.
- If the phone is currently connected via USB and the user wants to unplug, call `wifi_connect(action="enable")`.
