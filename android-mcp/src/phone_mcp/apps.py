"""Chinese & common Android app name to package name mapping.

Adapted in part from AutoGLM-GUI (Apache-2.0) and extended for daily Chinese
apps and system utilities on ColorOS / OriginOS.
"""

from __future__ import annotations

APP_PACKAGES: dict[str, str] = {
    # Social & Messaging
    "微信": "com.tencent.mm",
    "wechat": "com.tencent.mm",
    "企业微信": "com.tencent.wework",
    "qq": "com.tencent.mobileqq",
    "微博": "com.sina.weibo",
    "飞书": "com.ss.android.lark",
    "钉钉": "com.alibaba.android.rimet",
    "telegram": "org.telegram.messenger",
    "whatsapp": "com.whatsapp",
    # Payment & Finance
    "支付宝": "com.eg.android.AlipayGphone",
    "alipay": "com.eg.android.AlipayGphone",
    "云闪付": "com.unionpay",
    "同花顺": "com.hexin.plat.android",
    # E-commerce
    "淘宝": "com.taobao.taobao",
    "京东": "com.jingdong.app.mall",
    "拼多多": "com.xunmeng.pinduoduo",
    "闲鱼": "com.taobao.idlefish",
    "得物": "com.shizhuang.duapp",
    # Lifestyle & Social
    "小红书": "com.xingin.xhs",
    "知乎": "com.zhihu.android",
    "豆瓣": "com.douban.frodo",
    # Food & Local Services
    "美团": "com.sankuai.meituan",
    "美团外卖": "com.sankuai.meituan.takeoutnew",
    "大众点评": "com.dianping.v1",
    "饿了么": "me.ele",
    "瑞幸咖啡": "com.lucky.luckyclient",
    "肯德基": "com.yek.android.kfc.activitys",
    "麦当劳": "com.mcdonalds.app",
    # Maps & Travel
    "高德地图": "com.autonavi.minimap",
    "百度地图": "com.baidu.BaiduMap",
    "滴滴出行": "com.sdu.didi.psnger",
    "携程": "ctrip.android.view",
    "铁路12306": "com.MobileTicket",
    "12306": "com.MobileTicket",
    "去哪儿": "com.Qunar",
    "去哪儿旅行": "com.Qunar",
    "飞猪": "com.taobao.trip",
    # Video, Audio & Content
    "bilibili": "tv.danmaku.bili",
    "b站": "tv.danmaku.bili",
    "抖音": "com.ss.android.ugc.aweme",
    "快手": "com.smile.gifmaker",
    "腾讯视频": "com.tencent.qqlive",
    "爱奇艺": "com.qiyi.video",
    "优酷": "com.youku.phone",
    "芒果tv": "com.hunantv.imgo.activity",
    "红果短剧": "com.phoenix.read",
    "网易云音乐": "com.netease.cloudmusic",
    "qq音乐": "com.tencent.qqmusic",
    "汽水音乐": "com.luna.music",
    "喜马拉雅": "com.ximalaya.ting.android",
    "剪映": "com.lemon.lv",
    "番茄小说": "com.dragon.read",
    # Productivity & AI
    "豆包": "com.larus.nova",
    "qq邮箱": "com.tencent.androidqqmail",
    "wps": "cn.wps.moffice_eng",
    "今日头条": "com.ss.android.article.news",
    # System Apps (Generic + ColorOS / OriginOS common names)
    "设置": "com.android.settings",
    "settings": "com.android.settings",
    "chrome": "com.android.chrome",
    "短信": "com.android.mms",
    "信息": "com.android.mms",
    "电话": "com.android.dialer",
    "联系人": "com.android.contacts",
    "时钟": "com.android.deskclock",
    "闹钟": "com.android.deskclock",
    "计算器": "com.android.calculator2",
    "相机": "com.android.camera",
    "文件管理": "com.android.fileexplorer",
    "相册": "com.coloros.gallery3d",
    "图库": "com.vivo.gallery",
    "浏览器": "com.heytap.browser",
}

_NORMALIZED_MAP: dict[str, str] = {k.strip().lower(): v for k, v in APP_PACKAGES.items()}


def resolve_package_name(name_or_package: str) -> str | None:
    """Resolve a Chinese/English app alias or return an explicit package name."""
    cleaned = name_or_package.strip()
    if not cleaned:
        return None
    if "." in cleaned and " " not in cleaned:
        return cleaned
    lowered = cleaned.lower()
    if lowered in _NORMALIZED_MAP:
        return _NORMALIZED_MAP[lowered]
    for alias, pkg in _NORMALIZED_MAP.items():
        if lowered in alias or alias in lowered:
            return pkg
    return None


def get_app_alias(package_name: str) -> str | None:
    """Return a human-readable alias for a package name if known."""
    for alias, pkg in APP_PACKAGES.items():
        if pkg == package_name:
            return alias
    return None
