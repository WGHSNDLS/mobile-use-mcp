"""Graded safety guardrails and one-time confirmation tokens for harmony-mcp."""

from __future__ import annotations

import hashlib
import secrets
import time
from dataclasses import asdict, dataclass
from typing import Any

from .config import get_settings

_PAYMENT_KEYWORDS = (
    "支付", "付款", "立即支付", "确认付款", "确认支付", "去支付", "去结算",
    "提交订单", "转账", "立即转账", "发红包", "充值", "提现", "免密",
    "指纹支付", "刷脸支付", "pay now", "checkout", "transfer",
)
_CREDENTIAL_KEYWORDS = (
    "支付密码", "交易密码", "锁屏密码", "输入密码", "验证码", "短信验证码",
    "确认登录", "授权登录", "同意并授权", "password", "passcode",
)
_DESTRUCTIVE_KEYWORDS = (
    "卸载", "删除", "彻底删除", "清空", "注销账号", "注销", "恢复出厂", "格式化",
    "uninstall", "delete", "erase",
)
_OUTBOUND_SEND_KEYWORDS = ("发送", "发送消息", "发消息", "发布", "发表", "提交评论", "send", "post", "publish")
_MESSAGING_BUNDLES = {
    "com.tencent.wechat", "com.tencent.mqq", "com.ss.feishu", "com.dingtalk.hmos",
    "com.xingin.xhs_hos", "com.huawei.hmos.mms",
}
_FINANCE_BUNDLES = {"com.alipay.mobile.client", "com.unionpay.hm"}


@dataclass(slots=True)
class GuardrailDecision:
    allowed: bool
    status: str = "ok"
    risk_category: str | None = None
    reason: str | None = None
    confirm_token: str | None = None
    target_summary: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v is not None}


@dataclass(slots=True)
class _PendingConfirmation:
    fingerprint: str
    expires_at: float


_pending: dict[str, _PendingConfirmation] = {}


def clear_confirmations() -> None:
    _pending.clear()


def _fingerprint(action: str, bundle: str | None, label: str, text: str | None) -> str:
    raw = f"{action}|{bundle or ''}|{label.strip().lower()}|{(text or '').strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _purge_expired() -> None:
    now = time.time()
    for k in [k for k, v in _pending.items() if v.expires_at <= now]:
        _pending.pop(k, None)


def is_sensitive_bundle(bundle: str | None) -> bool:
    if not bundle:
        return False
    if bundle in _FINANCE_BUNDLES:
        return True
    lower = bundle.lower()
    return any(m in lower for m in ("bank", "alipay", "wallet", "pay", "icbc", "cmb"))


def evaluate_action(
    *,
    action: str,
    bundle: str | None = None,
    target_label: str = "",
    input_text: str | None = None,
    confirm_token: str | None = None,
    is_locked: bool = False,
) -> GuardrailDecision:
    if is_locked and action != "wait":
        return GuardrailDecision(
            allowed=False,
            status="needs_human_takeover",
            risk_category="device_locked",
            reason="鸿蒙设备当前处于锁屏状态。出于安全策略不存储锁屏密码，请人工解锁后重试。",
        )

    if not get_settings().guardrails_enabled:
        return GuardrailDecision(allowed=True)

    combined = f"{target_label} {input_text or ''}".strip().lower()
    risk_category: str | None = None
    reason: str | None = None

    if any(kw in combined for kw in _PAYMENT_KEYWORDS):
        risk_category = "payment_or_transfer"
        reason = f"检测到涉及支付/转账/订单提交的操作（目标: {target_label or action}），需要人工确认。"
    elif any(kw in combined for kw in _CREDENTIAL_KEYWORDS):
        risk_category = "credentials_or_otp"
        reason = f"检测到涉及密码/验证码/授权登录的操作（目标: {target_label or action}），需要人工确认或接管。"
    elif any(kw in combined for kw in _DESTRUCTIVE_KEYWORDS):
        risk_category = "destructive_action"
        reason = f"检测到涉及删除/卸载/注销的高风险操作（目标: {target_label or action}），需要人工确认。"
    elif action == "hold_and_play_audio" and (
        bundle in _MESSAGING_BUNDLES
        or any(kw in combined for kw in ("按住", "说话", "语音", "发送", "voice", "speak", "hold"))
    ):
        risk_category = "outbound_message"
        reason = f"检测到即将在通讯/语音界面长按录音并播放音频外发（目标: {target_label or action}），需要人工确认。"
    elif action in {"tap", "long_press", "double_tap", "key"} and (
        bundle in _MESSAGING_BUNDLES or any(kw in combined for kw in ("发送", "发布", "发表"))
    ):
        label_clean = target_label.strip().lower()
        if label_clean in _OUTBOUND_SEND_KEYWORDS or any(
            kw in label_clean for kw in ("发送消息", "提交评论", "立即发布", "确认发送")
        ):
            risk_category = "outbound_message"
            reason = f"检测到即将在社交/通讯页面外发消息或发布内容（目标: {target_label or action}），需要人工确认。"
    elif is_sensitive_bundle(bundle) and action in {"tap", "long_press", "type_text"} and any(
        kw in combined for kw in ("确认", "下一步", "同意", "提交", "ok", "confirm")
    ):
        risk_category = "sensitive_app_submit"
        reason = f"当前处于金融/支付类应用 ({bundle}) 的确认操作（目标: {target_label or action}），需要人工确认。"

    if risk_category is None:
        return GuardrailDecision(allowed=True)

    _purge_expired()
    fp = _fingerprint(action, bundle, target_label, input_text)
    if confirm_token and confirm_token in _pending and _pending[confirm_token].fingerprint == fp:
        _pending.pop(confirm_token, None)
        return GuardrailDecision(allowed=True)

    token = f"hcfm_{secrets.token_hex(4)}"
    _pending[token] = _PendingConfirmation(
        fingerprint=fp,
        expires_at=time.time() + get_settings().confirmation_ttl_seconds,
    )
    return GuardrailDecision(
        allowed=False,
        status="needs_confirmation",
        risk_category=risk_category,
        reason=reason,
        confirm_token=token,
        target_summary=target_label or input_text or action,
    )
