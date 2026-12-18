"""Graded safety guardrails, confirmation tokens, and human-takeover triggers."""

from __future__ import annotations

import hashlib
import secrets
import time
from dataclasses import asdict, dataclass
from typing import Any

from .config import get_settings

_PAYMENT_KEYWORDS = (
    "支付",
    "付款",
    "立即支付",
    "确认付款",
    "确认支付",
    "去支付",
    "去结算",
    "提交订单",
    "转账",
    "立即转账",
    "发红包",
    "塞钱进红包",
    "充值",
    "提现",
    "免密",
    "指纹支付",
    "刷脸支付",
    "pay now",
    "checkout",
    "transfer",
)

_CREDENTIAL_KEYWORDS = (
    "支付密码",
    "交易密码",
    "锁屏密码",
    "输入密码",
    "验证码",
    "短信验证码",
    "确认登录",
    "授权登录",
    "同意并授权",
    "password",
    "passcode",
)

_DESTRUCTIVE_KEYWORDS = (
    "卸载",
    "删除",
    "彻底删除",
    "清空",
    "注销账号",
    "注销",
    "恢复出厂",
    "格式化",
    "uninstall",
    "delete",
    "erase",
)

_OUTBOUND_SEND_KEYWORDS = (
    "发送",
    "发送消息",
    "发消息",
    "发布",
    "发表",
    "提交评论",
    "send",
    "post",
    "publish",
)

_MESSAGING_PACKAGES = {
    "com.tencent.mm",
    "com.tencent.wework",
    "com.tencent.mobileqq",
    "com.ss.android.lark",
    "com.alibaba.android.rimet",
    "com.xingin.xhs",
    "com.sina.weibo",
    "com.android.mms",
    "org.telegram.messenger",
    "com.whatsapp",
}

_FINANCE_PACKAGES = {
    "com.eg.android.AlipayGphone",
    "com.unionpay",
    "com.hexin.plat.android",
}


@dataclass(slots=True)
class GuardrailDecision:
    """Result of evaluating an action against safety rules."""

    allowed: bool
    status: str = "ok"  # ok | needs_confirmation | needs_human_takeover
    risk_category: str | None = None
    reason: str | None = None
    confirm_token: str | None = None
    target_summary: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v is not None}


@dataclass(slots=True)
class _PendingConfirmation:
    fingerprint: str
    risk_category: str
    reason: str
    expires_at: float


_pending_tokens: dict[str, _PendingConfirmation] = {}


def _purge_expired() -> None:
    now = time.time()
    expired = [k for k, v in _pending_tokens.items() if v.expires_at <= now]
    for k in expired:
        _pending_tokens.pop(k, None)


def clear_confirmations() -> None:
    """Clear stored confirmation tokens (primarily for tests)."""
    _pending_tokens.clear()


def _fingerprint(action: str, package: str | None, label: str, text: str | None) -> str:
    raw = f"{action}|{package or ''}|{label.strip().lower()}|{(text or '').strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def issue_confirmation_token(
    *,
    action: str,
    package: str | None,
    label: str,
    text: str | None,
    risk_category: str,
    reason: str,
) -> str:
    """Create a short-lived one-time confirmation token bound to this action."""
    _purge_expired()
    ttl = get_settings().confirmation_ttl_seconds
    token = f"cfm_{secrets.token_hex(4)}"
    _pending_tokens[token] = _PendingConfirmation(
        fingerprint=_fingerprint(action, package, label, text),
        risk_category=risk_category,
        reason=reason,
        expires_at=time.time() + ttl,
    )
    return token


def consume_confirmation_token(
    token: str | None,
    *,
    action: str,
    package: str | None,
    label: str,
    text: str | None,
) -> bool:
    """Validate and consume a one-time confirmation token if it matches the action."""
    if not token:
        return False
    _purge_expired()
    record = _pending_tokens.get(token)
    if record is None:
        return False
    expected = _fingerprint(action, package, label, text)
    if record.fingerprint != expected:
        return False
    _pending_tokens.pop(token, None)
    return True


def is_sensitive_package(package: str | None) -> bool:
    """Heuristic check for payment, banking, or password manager packages."""
    if not package:
        return False
    if package in _FINANCE_PACKAGES:
        return True
    pkg_lower = package.lower()
    return any(
        marker in pkg_lower
        for marker in ("bank", "chinamworld", "cmb", "icbc", "alipay", "wallet", "pay", "keyguard")
    )


def evaluate_action(
    *,
    action: str,
    package: str | None = None,
    target_label: str = "",
    input_text: str | None = None,
    confirm_token: str | None = None,
    is_locked: bool = False,
) -> GuardrailDecision:
    """Evaluate whether a UI action may proceed, needs confirmation, or requires human takeover."""
    if is_locked and action != "wait":
        return GuardrailDecision(
            allowed=False,
            status="needs_human_takeover",
            risk_category="device_locked",
            reason="手机当前处于锁屏状态。出于安全策略不存储锁屏密码，请人工解锁后重试。",
        )

    if not get_settings().guardrails_enabled:
        return GuardrailDecision(allowed=True)

    combined = f"{target_label} {input_text or ''}".strip().lower()
    risk_category: str | None = None
    reason: str | None = None

    if any(kw in combined for kw in _PAYMENT_KEYWORDS):
        risk_category = "payment_or_transfer"
        reason = f"检测到涉及支付/转账/订单提交的操作（目标: {target_label or action}），需要人工确认后才可执行。"
    elif any(kw in combined for kw in _CREDENTIAL_KEYWORDS):
        risk_category = "credentials_or_otp"
        reason = f"检测到涉及密码/验证码/授权登录的操作（目标: {target_label or action}），需要人工确认或人工接管。"
    elif any(kw in combined for kw in _DESTRUCTIVE_KEYWORDS):
        risk_category = "destructive_action"
        reason = f"检测到涉及删除/卸载/注销的高风险操作（目标: {target_label or action}），需要人工确认后才可执行。"
    elif action == "hold_and_play_audio" and (
        package in _MESSAGING_PACKAGES
        or any(kw in combined for kw in ("按住", "说话", "语音", "发送", "voice", "speak", "hold"))
    ):
        risk_category = "outbound_message"
        reason = f"检测到即将在通讯/语音界面长按录音并播放音频外发（目标: {target_label or action}），需要人工确认。"
    elif action in {"tap", "long_press", "double_tap", "key"} and (
        package in _MESSAGING_PACKAGES or any(kw in combined for kw in ("发送", "发布", "发表"))
    ):
        # Match exact/short send button labels or explicit send keywords to avoid false positives on search/back
        label_clean = target_label.strip().lower()
        if label_clean in _OUTBOUND_SEND_KEYWORDS or any(
            kw in label_clean for kw in ("发送消息", "提交评论", "立即发布", "确认发送")
        ) or (action == "key" and (input_text or "").lower() == "enter" and package in _MESSAGING_PACKAGES):
            risk_category = "outbound_message"
            reason = f"检测到即将在社交/通讯页面外发消息或发布内容（目标: {target_label or action}），需要人工确认。"
    elif is_sensitive_package(package) and action in {"tap", "long_press", "type_text"} and any(
        kw in combined for kw in ("确认", "下一步", "同意", "提交", "ok", "confirm")
    ):
        risk_category = "sensitive_app_submit"
        reason = f"当前处于金融/支付类应用 ({package}) 的确认操作（目标: {target_label or action}），需要人工确认。"

    if risk_category is None:
        return GuardrailDecision(allowed=True)

    if consume_confirmation_token(
        confirm_token,
        action=action,
        package=package,
        label=target_label,
        text=input_text,
    ):
        return GuardrailDecision(allowed=True)

    token = issue_confirmation_token(
        action=action,
        package=package,
        label=target_label,
        text=input_text,
        risk_category=risk_category,
        reason=reason or "高风险操作需确认",
    )
    return GuardrailDecision(
        allowed=False,
        status="needs_confirmation",
        risk_category=risk_category,
        reason=reason,
        confirm_token=token,
        target_summary=target_label or input_text or action,
    )
