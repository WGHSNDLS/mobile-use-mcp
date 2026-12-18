"""Common HarmonyOS NEXT app alias -> (bundle_name, ability_name) mapping."""

from __future__ import annotations

HARMONY_APPS: dict[str, tuple[str, str]] = {
    "微信": ("com.tencent.wechat", "EntryAbility"),
    "wechat": ("com.tencent.wechat", "EntryAbility"),
    "qq": ("com.tencent.mqq", "EntryAbility"),
    "支付宝": ("com.alipay.mobile.client", "EntryAbility"),
    "alipay": ("com.alipay.mobile.client", "EntryAbility"),
    "淘宝": ("com.taobao.taobao4hmos", "EntryAbility"),
    "京东": ("com.jd.hm.mall", "EntryAbility"),
    "美团": ("com.sankuai.hmeituan", "EntryAbility"),
    "小红书": ("com.xingin.xhs_hos", "EntryAbility"),
    "抖音": ("com.ss.hm.ugc.aweme", "EntryAbility"),
    "bilibili": ("yylx.danmaku.bili", "EntryAbility"),
    "b站": ("yylx.danmaku.bili", "EntryAbility"),
    "高德地图": ("com.amap.hmapp", "EntryAbility"),
    "滴滴出行": ("com.sdu.didi.hmos.psnger", "EntryAbility"),
    "网易云音乐": ("com.netease.cloudmusic.hm", "EntryAbility"),
    "飞书": ("com.ss.feishu", "EntryAbility"),
    "钉钉": ("com.dingtalk.hmos", "EntryAbility"),
    "wps": ("cn.wps.mobileoffice.hap", "EntryAbility"),
    "铁路12306": ("com.chinarailway.ticketingHM", "EntryAbility"),
    "12306": ("com.chinarailway.ticketingHM", "EntryAbility"),
    "设置": ("com.huawei.hmos.settings", "com.huawei.hmos.settings.MainAbility"),
    "settings": ("com.huawei.hmos.settings", "com.huawei.hmos.settings.MainAbility"),
    "相册": ("com.huawei.hmos.photos", "com.huawei.hmos.photos.MainAbility"),
    "浏览器": ("com.huawei.hmos.browser", "MainAbility"),
    "相机": ("com.huawei.hmos.camera", "com.huawei.hmos.camera.MainAbility"),
    "文件管理": ("com.huawei.hmos.files", "EntryAbility"),
}

_NORMALIZED: dict[str, tuple[str, str]] = {k.strip().lower(): v for k, v in HARMONY_APPS.items()}


def resolve_bundle_ability(name_or_bundle: str) -> tuple[str, str] | None:
    """Resolve Chinese/English alias or explicit bundle name to `(bundle, ability)`."""
    cleaned = name_or_bundle.strip()
    if not cleaned:
        return None
    if "/" in cleaned and "." in cleaned.split("/", 1)[0]:
        bundle, ability = cleaned.split("/", 1)
        return (bundle.strip(), ability.strip() or "EntryAbility")
    if "." in cleaned and " " not in cleaned:
        for bundle, ability in HARMONY_APPS.values():
            if bundle == cleaned:
                return (bundle, ability)
        return (cleaned, "EntryAbility")

    lowered = cleaned.lower()
    if lowered in _NORMALIZED:
        return _NORMALIZED[lowered]
    for alias, pair in _NORMALIZED.items():
        if lowered in alias or alias in lowered:
            return pair
    return None


def get_app_alias(bundle_name: str) -> str | None:
    for alias, (bundle, _) in HARMONY_APPS.items():
        if bundle == bundle_name:
            return alias
    return None
