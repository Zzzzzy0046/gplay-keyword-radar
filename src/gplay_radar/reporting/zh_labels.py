from __future__ import annotations

import re
from typing import Any

from gplay_radar.models import KeywordScoreRecord, MarketConfig

COUNTRY_ZH: dict[str, str] = {
    "us": "美国",
    "de": "德国",
    "fr": "法国",
    "es": "西班牙",
    "pl": "波兰",
    "br": "巴西",
    "mx": "墨西哥",
    "co": "哥伦比亚",
    "ar": "阿根廷",
    "cl": "智利",
    "pe": "秘鲁",
    "id": "印尼",
    "vn": "越南",
    "ph": "菲律宾",
    "th": "泰国",
    "my": "马来西亚",
    "sg": "新加坡",
    "in": "印度",
    "pk": "巴基斯坦",
    "sa": "沙特",
    "ae": "阿联酋",
    "eg": "埃及",
    "ma": "摩洛哥",
    "tr": "土耳其",
    "gb": "英国",
    "uk": "英国",
    "jp": "日本",
    "kr": "韩国",
    "ca": "加拿大",
    "au": "澳大利亚",
}

REGION_ZH: dict[str, str] = {
    "na": "北美",
    "eu": "欧洲",
    "sea": "东南亚",
    "latam": "拉美",
    "mena": "中东北非",
    "south_asia": "南亚",
    "sea_mena": "东南亚与中东",
}

LANG_ZH: dict[str, str] = {
    "en": "英语",
    "de": "德语",
    "fr": "法语",
    "es": "西语",
    "pt": "葡语",
    "id": "印尼语",
    "vi": "越语",
    "th": "泰语",
    "pl": "波兰语",
    "tr": "土语",
    "ar": "阿语",
    "ja": "日语",
    "ko": "韩语",
}

CATEGORY_ZH: dict[str, str] = {
    "TOOLS": "工具",
    "PRODUCTIVITY": "效率",
    "HEALTH_AND_FITNESS": "健康与健身",
    "PHOTOGRAPHY": "摄影",
    "ENTERTAINMENT": "娱乐",
    "LIFESTYLE": "生活",
    "FINANCE": "金融",
    "EDUCATION": "教育",
    "MUSIC_AND_AUDIO": "音乐音频",
    "VIDEO_PLAYERS": "视频播放",
    "COMMUNICATION": "通讯",
    "PERSONALIZATION": "个性化",
}

SEED_GROUP_ZH: dict[str, str] = {
    "tools_utility": "实用工具词库",
    "productivity_ai": "AI 效率词库",
    "health_wellness": "健康养生词库",
    "media_entertainment": "影音短剧词库",
    "core_de": "德语核心词库",
    "core_fr": "法语核心词库",
    "core_es": "西语核心词库",
    "core_pt": "葡语核心词库",
    "core_id": "印尼语核心词库",
    "core_vi": "越语核心词库",
    "core_th": "泰语核心词库",
    "core_pl": "波兰语核心词库",
    "core_tr": "土语核心词库",
    "core_ar": "阿语核心词库",
}

DEGRADED_ZH: dict[str, str] = {
    "google_trends_429": "Google Trends 触发限流（按中性 5 分处理）",
    "google_trends_skipped": "已手动跳过 Google Trends 验证",
    "serp_degraded": "部分关键词搜索结果抓取受限",
    "suggest_high_error_rate": "部分联想词抓取失败",
    "budget_exhausted_in_charts": "请求预算在榜单阶段耗尽",
    "budget_exhausted_in_suggest": "请求预算在联想词阶段耗尽",
    "budget_exhausted_in_serp": "请求预算在 SERP 阶段耗尽",
    "budget_exhausted_in_app_detail": "请求预算在竞品详情阶段耗尽",
    "budget_exhausted_in_trends": "请求预算在趋势验证阶段耗尽",
    "dingtalk_push_failed": "钉钉推送失败",
}

ECPM_TIER_ZH: dict[str, str] = {
    "T1": "T1 高eCPM",
    "T2": "T2 中高量",
    "T3": "T3 放量低CPI",
}

_PRICE_NOISE_RE = re.compile(
    r"\s*(?:per\s+item|if\s+billed\s+through\s+play)\b",
    flags=re.IGNORECASE,
)

_AI_WORD_RE = re.compile(r"\bai\b", flags=re.IGNORECASE)
_ML_WORD_RE = re.compile(r"\bml\b", flags=re.IGNORECASE)
_WATCH_DEVICE_TERMS = ("smartwatch", "smart watch", "apple watch", "watch face", "watchface", "wear os", "garmin")
_WATCH_VERB_CONTEXT = (
    "cash", "earn", "money", "reward", "paid", "drama", "series", "video",
    "movie", "reel", "short", "tv", "live", "anime", "film", "episode",
)
_HEALTH_TRACKER_CONTEXT = (
    "blood", "pressure", "glucose", "sugar", "heart", "sleep", "calorie",
    "period", "habit", "weight", "fasting", "step", "water", "mood", "bmi",
)


def polish_zh_gloss(keyword: str, zh_gloss: str) -> str:
    """Apply conservative App-domain post-processing to fix common machine-translation traps."""
    zh = (zh_gloss or "").strip()
    if not zh:
        return ""
    kw_l = (keyword or "").lower().strip()

    # 1) 'watch ...' verb context mistranslated as '手表' (preserve legitimate smartwatch terms)
    if "watch" in kw_l and not any(t in kw_l for t in _WATCH_DEVICE_TERMS):
        if "手表现金" in zh:
            zh = zh.replace("手表现金", "看片赚现金")
        elif "手表迷你系列" in zh:
            zh = zh.replace("手表迷你系列", "看迷你短剧")
        elif kw_l.startswith("watch ") and zh.startswith("手表") and any(t in kw_l for t in _WATCH_VERB_CONTEXT):
            zh = "看" + zh[2:]

    # 2) 'ai' mistranslated as '艾' or overly verbose '人工智能'
    if _AI_WORD_RE.search(kw_l):
        if zh.startswith("艾") and len(zh) >= 2 and ("\u4e00" <= zh[1] <= "\u9fff"):
            zh = "AI " + zh[1:]
        zh = zh.replace("人工智能", "AI ")

    # 3) 'reels' mistranslated literally as '卷轴'
    if "reel" in kw_l and "卷轴" in zh:
        zh = zh.replace("卷轴", "短剧")

    # 4) 'generator' mistranslated as '发生器'
    if "generator" in kw_l and "发生器" in zh:
        zh = zh.replace("发生器", "生成器")

    # 5) 'gps' verbose translation
    if "gps" in kw_l and "全球定位系统" in zh:
        zh = zh.replace("全球定位系统", "GPS ")

    # 6) Mobile Legends skin config abbreviation 'ml'
    if "skin" in kw_l and _ML_WORD_RE.search(kw_l):
        zh = re.sub(r"(?i)(?<![a-z])ml(?![a-z])", "无尽对决(MLBB)", zh)

    # 7) Health/wellness 'tracker' -> '记录' instead of '跟踪器'
    if "跟踪器" in zh and any(t in kw_l for t in _HEALTH_TRACKER_CONTEXT):
        zh = zh.replace("跟踪器", "记录")

    # Normalize redundant spaces around ASCII tags
    zh = re.sub(r"\s{2,}", " ", zh).strip()
    return zh


def market_name_zh(country: str, lang: str = "", fallback_label: str = "") -> str:
    c = (country or "").lower()
    l = (lang or "").lower()
    c_zh = COUNTRY_ZH.get(c, c.upper() or fallback_label)
    l_zh = LANG_ZH.get(l, "")
    return f"{c_zh}（{l_zh}）" if l_zh else c_zh


def country_short_zh(country: str) -> str:
    c = (country or "").lower()
    return COUNTRY_ZH.get(c, c.upper())


def region_name_zh(region: str) -> str:
    return REGION_ZH.get((region or "").lower(), region or "-")


def market_ecpm_tier(country: str, markets_map: dict[str, MarketConfig]) -> str:
    m = markets_map.get(country)
    t = (m.ecpm_tier if m and m.ecpm_tier else "").upper()
    if not t:
        r = (m.region if m else "").lower()
        t = "T1" if (country in ("us", "de", "fr", "es", "sg", "ae") or r in ("na",)) else (
            "T2" if country in ("sa", "br", "mx", "tr", "th", "my", "cl", "pl") else "T3"
        )
    return t


def market_tier_sort_key(country: str, markets_map: dict[str, MarketConfig]) -> tuple[int, int, str]:
    t = market_ecpm_tier(country, markets_map)
    return ({"T1": 0, "T2": 1, "T3": 2}.get(t, 3), 0 if country == "us" else 1, country)


def category_zh(category: str) -> str:
    return CATEGORY_ZH.get((category or "").upper(), category or "-")


def format_source_zh(source: str) -> str:
    if not source:
        return "-"
    if source == "manual_inspect":
        return "手动实时验词"
    if source.startswith("chart:"):
        cat = source.split(":", 1)[1]
        return f"品类榜黑马（{category_zh(cat)}）"
    if source.startswith("suggest:"):
        grp = source.split(":", 1)[1]
        if grp.startswith("darkhorse_"):
            cat = grp[len("darkhorse_") :].upper()
            return f"黑马词反推（{category_zh(cat)}）"
        return SEED_GROUP_ZH.get(grp, f"联想词库（{grp}）")
    return source


def format_sources_zh(sources: list[str]) -> str:
    if not sources:
        return "-"
    translated = list(dict.fromkeys(format_source_zh(s) for s in sources))
    return " + ".join(translated[:3])


def format_trends_zh(label: str | None) -> str:
    if not label or label == "-":
        return "暂无数据"
    mapping = {
        "unavailable": "趋势接口限流",
        "skipped": "未开启/已跳过",
        "low_volume": "搜索量偏低",
        "稀疏/低量": "波动稀疏/低量",
    }
    return mapping.get(label, label)


def format_degraded_zh(items: list[str]) -> str:
    if not items:
        return ""
    out: list[str] = []
    for item in items:
        if item in DEGRADED_ZH:
            out.append(DEGRADED_ZH[item])
        elif item.startswith("charts:"):
            parts = item.split(":")
            cat = category_zh(parts[1]) if len(parts) > 1 else ""
            out.append(f"榜单抓取失败（{cat}）")
        else:
            out.append(item)
    return "；".join(dict.fromkeys(out))


def format_installs_zh(val: int | None, fallback: str = "") -> str:
    if val is None:
        return fallback or "-"
    if val >= 100_000_000:
        return f"{val / 100_000_000:.1f}亿"
    if val >= 10_000:
        return f"{val / 10_000:.1f}万" if val < 1_000_000 else f"{val / 10_000:.0f}万"
    if val >= 1_000:
        return f"{val / 1_000:.1f}千"
    return str(val)


def format_velocity_zh(val: float | None) -> str:
    if val is None or val <= 0:
        return "-"
    if val >= 10_000:
        return f"{val / 10_000:.1f}万/天"
    if val >= 1_000:
        return f"{val / 1_000:.1f}千/天"
    return f"{val:.0f}/天"


def clean_price_range_zh(price: str) -> str:
    cleaned = _PRICE_NOISE_RE.sub("", str(price or "")).strip()
    return cleaned.replace(" - ", "–")


def format_app_monetization_zh(app: dict[str, Any]) -> str:
    ads = app.get("contains_ads")
    iap = app.get("offers_iap")
    price = clean_price_range_zh(str(app.get("iap_price_range") or ""))
    if ads is None and iap is None:
        return "待刷新"
    if ads and iap:
        return f"广告+内购（{price}）" if price else "广告+内购"
    if ads:
        return "仅广告"
    if iap:
        return f"仅内购（{price}）" if price else "仅内购"
    return "无变现"


def format_monetization_fit_zh(mon_fit: str | None) -> str:
    if not mon_fit:
        return "数据待补齐"
    mapping = {
        "Ads+IAP混合(D7友好)": "广告+内购混合（D7友好）",
        "纯广告主导(D7极友好)": "纯广告主导（D7极友好）",
        "重订阅/IAP(回本较慢)": "重订阅/内购（回本较慢）",
        "无明显变现(慎入/公用)": "无明显变现（慎入/公用）",
        "混合分布": "广告/内购混合",
        "待补齐": "数据待补齐",
    }
    return mapping.get(mon_fit, mon_fit)


def format_keyword_with_zh(keyword: str, zh_gloss: str = "", *, bold: bool = False) -> str:
    gloss = polish_zh_gloss(keyword, zh_gloss)
    kw_part = f"**{keyword}**" if bold else keyword
    if gloss and gloss.lower() != keyword.lower():
        return f"{kw_part}（{gloss}）"
    return kw_part


def evaluate_opportunity_verdict(s: KeywordScoreRecord) -> tuple[str, str]:
    """Return (verdict_badge, concise Chinese D7-ROI decision advice) purely from measured signals."""
    em = s.signals.get("entry_metrics") or {}
    mon_fit = str(s.signals.get("monetization_fit") or "待补齐")
    risk_tags = list(s.signals.get("risk_tags") or [])
    t_label = format_trends_zh(s.signals.get("trends_label"))

    active_new = int(em.get("active_new_apps_365d", em.get("new_apps_365d", 0)) or 0)
    active_fresh = int(em.get("active_fresh_apps_180d", em.get("fresh_apps_180d", 0)) or 0)
    max_vel = float(em.get("max_daily_installs_new") or 0.0)
    giants5 = int(em.get("giants_top5") or 0)
    small5 = int(em.get("active_small_apps_top5", em.get("small_apps_top5", 0)) or 0)
    ads_n = int(em.get("ads_apps_top10") or 0)
    iap_n = int(em.get("iap_apps_top10") or 0)
    mon_known = int(em.get("monetization_known_count") or 0)
    low_demand = bool(em.get("low_demand_warning"))

    has_severe_risk = any(
        ("版权" in r or "硬件伴侣" in r or "死词" in r or "无明显变现" in r) for r in risk_tags
    )
    is_d7_friendly = ("D7" in mon_fit)

    # 1) Determine verdict badge
    if s.is_brand:
        badge = "🏷️ 品牌词观察"
    elif low_demand or mon_fit == "无明显变现(慎入/公用)" or giants5 >= 3 or s.total_score < 40.0:
        badge = "🔴 暂不建议"
    elif s.total_score >= 58.0 and not has_severe_risk and (active_new >= 1 or is_d7_friendly):
        badge = "🟢 优先深挖"
    else:
        badge = "🟡 谨慎评估"

    # 2) Build concise one-line PM advice
    parts: list[str] = []
    if s.is_brand:
        return badge, f"属于品牌独占搜索词（{s.brand_reason}），不建议直接抢词，仅适合拆解其买量与产品功能。"

    if low_demand:
        parts.append("前排竞品体量过小且趋势偏冷，疑似低量死词，切入难起量")
    elif giants5 >= 3:
        parts.append(f"前 5 名被 {giants5} 款超 5000 万巨头垄断，买量获客成本高")
    elif active_fresh >= 2 or (active_new >= 2 and max_vel >= 500):
        vel_str = f"（最高日增 {format_velocity_zh(max_vel)}）" if max_vel >= 200 else ""
        parts.append(f"近一年有 {active_new} 款有效新包杀入前 10{vel_str}，窗口期明显")
    elif active_new >= 1:
        vel_str = f"（最高日增 {format_velocity_zh(max_vel)}）" if max_vel >= 150 else ""
        parts.append(f"有 {active_new} 款有效新包进入前排{vel_str}、Top 5 中小包 {small5}/5，具备一定切入空间")
    else:
        parts.append(f"近一年缺少高增速新包破局（Top 5 中小包 {small5}/5），存量竞争偏老")

    # Trends clause
    if "飙升" in t_label or "明显上升" in t_label:
        parts.append(f"外部搜索趋势{t_label}")
    elif "回落" in t_label:
        parts.append(f"近 30 天搜索趋势{t_label}，需防范热度见顶")

    # Monetization / D7 ROI clause
    if mon_known >= 4:
        if mon_fit == "纯广告主导(D7极友好)":
            parts.append(f"竞品以广告变现为主（{ads_n}/{mon_known} 含广告），高度适配 7 天回本打法")
        elif mon_fit == "Ads+IAP混合(D7友好)":
            parts.append(f"竞品主流为广告+内购混合（广告 {ads_n}/{mon_known}、内购 {iap_n}/{mon_known}），适合混合变现")
        elif mon_fit == "重订阅/IAP(回本较慢)":
            parts.append(f"头部偏重订阅/内购（内购 {iap_n}/{mon_known}、仅 {ads_n}/{mon_known} 含广告），纯广告 7 天回本偏慢")
        elif mon_fit == "无明显变现(慎入/公用)":
            parts.append(f"前排多数无商业变现（广告 {ads_n}/{mon_known}、内购 {iap_n}/{mon_known}），谨防公用/硬件伴侣坑")
        else:
            # Mixed distribution: check if IAP heavy
            if iap_n >= max(6, ads_n + 3):
                parts.append(f"前排偏内购/订阅（内购 {iap_n}/{mon_known}、广告 {ads_n}/{mon_known}），切入需配合混合变现")
            else:
                parts.append(f"变现呈混合分布（广告 {ads_n}/{mon_known}、内购 {iap_n}/{mon_known}）")

    # Risk clause
    non_mon_risks = [r for r in risk_tags if "订阅" not in r and "死词" not in r and "无明显变现" not in r]
    if non_mon_risks:
        parts.append(f"注意{'、'.join(non_mon_risks)}")

    # Highlight best hybrid/rising reference app if available
    hybrid_ref = next(
        (
            a for a in s.top_apps[:5]
            if a.get("contains_ads") and (a.get("daily_installs") or 0) >= 500
        ),
        None,
    )
    if hybrid_ref and badge != "🔴 暂不建议":
        parts.append(
            f"可优先拆解 #{hybrid_ref['rank']} {hybrid_ref['title']}（日均 {format_velocity_zh(hybrid_ref.get('daily_installs'))}）"
        )

    return badge, "；".join(parts) + "。"
