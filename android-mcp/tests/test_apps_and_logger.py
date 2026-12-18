"""Tests for Chinese app alias mapping and logger redaction."""

from phone_mcp.apps import get_app_alias, resolve_package_name
from phone_mcp.logger import redact_text, sanitize_payload


def test_app_alias_resolution() -> None:
    assert resolve_package_name("微信") == "com.tencent.mm"
    assert resolve_package_name("WeChat") == "com.tencent.mm"
    assert resolve_package_name("com.tencent.mm") == "com.tencent.mm"
    assert resolve_package_name("支付宝") == "com.eg.android.AlipayGphone"
    assert get_app_alias("com.tencent.mm") == "微信"
    assert resolve_package_name("不存在的未知应用XYZ") is None


def test_redact_text_masks_sensitive_tokens() -> None:
    sample = "您的验证码是 482910，请勿泄露"
    masked = redact_text(sample)
    assert masked == f"<redacted len={len(sample)}>"
    assert "482910" not in masked

    payload = sanitize_payload(
        {
            "action": "type_text",
            "input_text": "mysecret123",
            "package": "com.test",
            "note": "code 482910",
        }
    )
    assert payload["input_text"] == "<redacted len=11>"
    assert payload["package"] == "com.test"
    assert "482910" not in payload["note"]
