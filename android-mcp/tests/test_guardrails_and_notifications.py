"""Tests for safety guardrails, confirmation tokens, and notification OTP parsing."""

from phone_mcp.guardrails import clear_confirmations, evaluate_action
from phone_mcp.notifications import extract_verification_codes, parse_dumpsys_notifications


def test_high_risk_action_requires_confirmation_and_verifies_token() -> None:
    clear_confirmations()
    decision = evaluate_action(
        action="tap",
        package="com.eg.android.AlipayGphone",
        target_label="确认转账 ¥500.00",
        input_text=None,
        is_locked=False,
    )
    assert decision.allowed is False
    assert decision.status == "needs_confirmation"
    assert decision.risk_category == "payment_or_transfer"
    assert decision.confirm_token is not None

    # Wrong label/target must fail token validation
    wrong = evaluate_action(
        action="tap",
        package="com.eg.android.AlipayGphone",
        target_label="其他按钮",
        confirm_token=decision.confirm_token,
    )
    assert wrong.allowed is True  # low risk label allowed on its own

    # Tampered payment target with same token must still require new confirmation
    tampered = evaluate_action(
        action="tap",
        package="com.eg.android.AlipayGphone",
        target_label="确认转账 ¥9999.00",
        confirm_token=decision.confirm_token,
    )
    assert tampered.allowed is False
    assert tampered.confirm_token != decision.confirm_token

    # Exact target with original token succeeds once, then token is consumed
    approved = evaluate_action(
        action="tap",
        package="com.eg.android.AlipayGphone",
        target_label="确认转账 ¥500.00",
        confirm_token=decision.confirm_token,
    )
    assert approved.allowed is True

    reused = evaluate_action(
        action="tap",
        package="com.eg.android.AlipayGphone",
        target_label="确认转账 ¥500.00",
        confirm_token=decision.confirm_token,
    )
    assert reused.allowed is False
    assert reused.status == "needs_confirmation"


def test_lock_screen_triggers_human_takeover() -> None:
    decision = evaluate_action(action="tap", target_label="设置", is_locked=True)
    assert decision.allowed is False
    assert decision.status == "needs_human_takeover"


def test_low_risk_action_allowed_directly() -> None:
    decision = evaluate_action(
        action="tap",
        package="com.android.settings",
        target_label="设置",
        input_text=None,
        is_locked=False,
    )
    assert decision.allowed is True


def test_notification_otp_extraction() -> None:
    raw = """
NotificationRecord(0x123 pkg=com.android.mms user=UserHandle{0} postTime=1734150000)
  extras={
    android.title=String (10690001)
    android.text=String (【云服务】您的登录验证码为 739104，5分钟内有效，请勿告知他人。)
  }
NotificationRecord(0x124 pkg=com.tencent.mm user=UserHandle{0} postTime=1734150010)
  extras={
    android.title=String (张三)
    android.text=String (中午吃什么？)
  }
"""
    items = parse_dumpsys_notifications(raw, limit=10)
    assert len(items) == 2
    assert items[0]["codes"] == ["739104"]
    assert items[1]["app"] == "微信"
    assert extract_verification_codes("Your OTP code is: 918273") == ["918273"]
