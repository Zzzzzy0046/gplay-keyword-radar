from __future__ import annotations

import re
from typing import Any

from gplay_radar.config import ScoringConfig
from gplay_radar.models import (
    AppDetailRecord,
    KeywordCandidate,
    KeywordScoreRecord,
    SerpAppRecord,
    TrendsRecord,
)
from gplay_radar.pipeline.normalize import (
    compact_keyword,
    extract_brand_prefix,
    extract_developer_brand_tokens,
    get_generic_functional_nouns,
    get_stopwords,
    matches_static_blacklist,
    normalize_keyword,
)

# Commercial risk / compliance / uncopyable hardware detection patterns (warning tags only, non-blocking)
_COPYRIGHT_RISK_RE = re.compile(
    r"\b(futebol ao vivo|tv ao vivo|live tv|iptv|free movies|watch movies|video downloader|"
    r"mp3 download|music download|emulator|emulador|emülatör|rom download|pirate|torrent)\b",
    flags=re.IGNORECASE,
)
_HEALTH_COMPLIANCE_RE = re.compile(
    r"\b(blood pressure|heart rate|pulse|oximeter|glucose|diabetes|blutdruck|pulsmesser|"
    r"tension arterielle|tension artérielle|presion arterial|pressao arterial|"
    r"tekanan darah|detak jantung|tansiyon|nabız|قياس ضغط|قياس نبض)\b",
    flags=re.IGNORECASE,
)
_HARDWARE_COMPANION_RE = re.compile(
    r"\b(3d printer|bambu|plaud|smartwatch|smart watch|earbuds|headset|dashcam|drone|"
    r"obd2|obd ii|tonies|bluetooth device|hearing aid|printer companion|gloryfit)\b",
    flags=re.IGNORECASE,
)


_COMMON_ADJECTIVE_MODIFIERS = {
    "deep", "daily", "live", "online", "offline", "easy", "simple", "quick", "fast",
    "best", "good", "real", "full", "free", "mini", "mega", "super", "ultra", "pro",
    "plus", "lite", "max", "auto", "smart", "white", "black", "dark", "light", "high",
    "open", "clean", "clear", "pure", "safe", "secure", "private", "secret", "local",
    "global", "world", "home", "mobile", "phone", "pocket", "instant", "direct",
}


def compute_daily_installs(installs: int | None, age_days: int | None) -> float | None:
    """Compute smoothed daily install velocity (floor denominator at 14 days)."""
    if installs is None or age_days is None:
        return None
    return round(installs / max(age_days, 14), 1)


def detect_brand_keyword(
    keyword: str,
    serp_apps: list[SerpAppRecord],
    details_map: dict[str, AppDetailRecord],
    blacklist: set[str],
    scoring_cfg: ScoringConfig,
    lang: str = "en",
    chart_apps: list[dict[str, Any]] | None = None,
) -> tuple[bool, str]:
    """Identify brand-dominated keywords using static blacklist + Top-3 SERP + chart-origin heuristics."""
    norm_kw = normalize_keyword(keyword)
    matched_static = matches_static_blacklist(norm_kw, blacklist)
    if matched_static:
        return True, f"静态品牌词典命中({matched_static})"

    if not serp_apps:
        return False, ""

    stopwords = get_stopwords(lang)
    generic_nouns = get_generic_functional_nouns(lang)
    norm_tokens = norm_kw.split()
    kw_meaningful = [t for t in norm_tokens if t not in stopwords and len(t) >= 2]

    # Guard against false positives: if every meaningful token is a generic category noun
    # (e.g. "video downloader", "gallery photos", "einfacher wecker", "document reader"),
    # never flag it as a brand keyword.
    if kw_meaningful and all(t in generic_nouns for t in kw_meaningful):
        return False, ""

    kw_compact = compact_keyword(norm_kw)
    kw_non_generic = [
        t for t in norm_tokens if t not in stopwords and t not in generic_nouns and len(t) >= 4
    ]

    def _count_other_serp_hits(brand_token: str, exclude_app_id: str | None = None) -> int:
        bt_compact = compact_keyword(brand_token)
        hits = 0
        for app in serp_apps[:10]:
            if exclude_app_id and app.app_id == exclude_app_id:
                continue
            t_norm = normalize_keyword(app.title)
            if brand_token in t_norm.split() or (len(bt_compact) >= 4 and bt_compact in compact_keyword(t_norm)):
                hits += 1
        return hits

    # Check Top 3 SERP apps for exact, prefix, suffix/internal, or compact brand matches
    for idx, app in enumerate(serp_apps[:3], start=1):
        detail = details_map.get(app.app_id)
        brand_prefix = extract_brand_prefix(app.title)
        bp_tokens = [t for t in brand_prefix.split() if t not in stopwords and t not in generic_nouns and len(t) >= 4]
        bp_compact = compact_keyword(brand_prefix)

        dev_norm = normalize_keyword(app.developer)
        dev_tokens = extract_developer_brand_tokens(app.developer, lang=lang)
        dev_compact = compact_keyword(dev_norm)

        matched_token: str | None = None
        matched_via_dev = False

        # 1) Direct/compact brand prefix match (catches "loop me" vs "LoopMe", "coinscope", etc.)
        if bp_compact and len(bp_compact) >= 4 and not all(t in generic_nouns for t in brand_prefix.split()):
            if (
                norm_kw == brand_prefix
                or kw_compact == bp_compact
                or norm_kw.startswith(f"{brand_prefix} ")
                or norm_kw.endswith(f" {brand_prefix}")
                or (len(bp_tokens) == 1 and bp_tokens[0] in norm_tokens)
            ):
                matched_token = bp_tokens[0] if bp_tokens else brand_prefix

        # 2) Developer brand match (catches "lidl connect" vs "Lidl", "bambu handy" vs "Bambu Lab")
        if not matched_token:
            for dt in dev_tokens:
                if dt in norm_tokens or (len(dt) >= 5 and dt in kw_compact):
                    matched_token = dt
                    matched_via_dev = True
                    break
            if not matched_token and len(dev_compact) >= 4 and not all(t in generic_nouns for t in dev_norm.split()):
                if norm_kw == dev_norm or kw_compact == dev_compact or norm_kw.startswith(f"{dev_norm} "):
                    matched_token = dev_norm
                    matched_via_dev = True

        if not matched_token:
            continue

        # Multi-word query containing a generic noun & anchored by >=2 other SERP apps on non-brand tokens
        if (
            idx == 1
            and len(norm_tokens) >= 2
            and not matched_via_dev
            and (norm_tokens[-1] in generic_nouns or norm_tokens[0] in generic_nouns)
            and not kw_non_generic
        ):
            continue

        other_brand_hits = _count_other_serp_hits(matched_token, exclude_app_id=app.app_id)
        real_installs = (
            detail.real_installs
            if (detail and detail.real_installs is not None)
            else app.min_installs
        )
        ratings = detail.ratings if detail else None
        is_giant = bool(
            (real_installs is not None and real_installs >= scoring_cfg.brand_giant_installs)
            or (ratings is not None and ratings >= scoring_cfg.brand_giant_ratings)
        )

        if other_brand_hits <= 1:
            return True, f"SERP #{idx} 独占品牌词({app.title[:28]})"
        if idx == 1 and is_giant and other_brand_hits <= 2:
            return True, f"SERP #1 巨头品牌词({app.title[:28]})"

    # Check chart-origin coined brand tokens (e.g. "nyxar vpn", "topdrama pro", "bambu handy")
    # Exclude common descriptive adjectives so phrases like "deep sleep" or "daily short" aren't false-flagged
    if chart_apps and kw_non_generic:
        for ch in chart_apps:
            ch_title = str(ch.get("title") or "")
            ch_dev = str(ch.get("developer") or "")
            ch_bp = extract_brand_prefix(ch_title)
            ch_brand_toks = {
                t
                for t in (ch_bp.split() + normalize_keyword(ch_dev).split())
                if len(t) >= 4
                and t not in stopwords
                and t not in generic_nouns
                and t not in _COMMON_ADJECTIVE_MODIFIERS
            }
            for tok in kw_non_generic:
                if (
                    tok in ch_brand_toks
                    and tok not in _COMMON_ADJECTIVE_MODIFIERS
                    and _count_other_serp_hits(tok) <= 1
                ):
                    return True, f"榜单来源品牌词({ch_title[:28]})"

    return False, ""


def compute_momentum_score(candidate: KeywordCandidate, run_mode: str) -> tuple[float, list[str]]:
    """Score 0-40 for keyword momentum / discovery heat."""
    score = 0.0
    notes: list[str] = []

    if run_mode == "diff":
        if candidate.is_new_in_suggest:
            pts = 18.0 if (candidate.comparable_seed_count >= 2 or candidate.prefix_count >= 2) else 14.0
            score += pts
            notes.append("真·联想新冒头")
        elif candidate.suggest_rank_delta is not None and candidate.suggest_rank_delta >= 1.0:
            pts = min(16.0, candidate.suggest_rank_delta * 3.5)
            score += pts
            notes.append(f"联想位上升+{candidate.suggest_rank_delta:.1f}")
        elif candidate.is_exploratory_new:
            if candidate.best_suggest_rank is not None:
                pts = max(3.0, 11.0 - candidate.best_suggest_rank * 1.2)
                score += pts
            notes.append("新探索词")
        elif candidate.best_suggest_rank is not None and candidate.best_suggest_rank <= 3:
            score += 6.0
            notes.append(f"联想前排#{candidate.best_suggest_rank}")
    else:
        # Baseline (Day 1 cold start): rank & multi-prefix strength
        if candidate.best_suggest_rank is not None:
            pts = max(3.0, 15.0 - candidate.best_suggest_rank * 1.5)
            score += pts
            notes.append(f"联想占位#{candidate.best_suggest_rank}")

    if candidate.prefix_count >= 2:
        pts = min(8.0, candidate.prefix_count * 2.5)
        score += pts
        notes.append(f"{candidate.prefix_count}个词根共现")

    if candidate.chart_apps:
        chart_pts = min(16.0, 8.0 + len(candidate.chart_apps) * 4.0)
        has_surge = any((a.get("rank_delta") or 0) >= 15 for a in candidate.chart_apps)
        if has_surge:
            chart_pts = min(18.0, chart_pts + 4.0)
        score += chart_pts
        notes.append(f"关联{len(candidate.chart_apps)}款榜单黑马")

    if len(candidate.cluster_variants) >= 2:
        score += min(3.0, len(candidate.cluster_variants) * 0.8)
        notes.append(f"词群{1 + len(candidate.cluster_variants)}词")

    return round(min(40.0, score), 1), notes


def _classify_monetization_fit(
    ads_count: int,
    iap_count: int,
    hybrid_count: int,
    known_count: int,
) -> tuple[str, float]:
    """Classify SERP Top-10 monetization mix and D7 ROI friendliness adjustment."""
    if known_count < 4:
        return "待补齐", 0.0
    ads_ratio = ads_count / known_count
    iap_ratio = iap_count / known_count
    if ads_ratio >= 0.5 and iap_ratio >= 0.5:
        return "Ads+IAP混合(D7友好)", 2.0
    if ads_ratio >= 0.5 and iap_ratio < 0.5:
        return "纯广告主导(D7极友好)", 2.5
    if ads_ratio < 0.4 and iap_ratio >= 0.5:
        return "重订阅/IAP(回本较慢)", 0.0
    if ads_ratio < 0.3 and iap_ratio < 0.3:
        return "无明显变现(慎入/公用)", -4.0
    return "混合分布", 0.5


def compute_entry_score(
    keyword: str,
    serp_apps: list[SerpAppRecord],
    details_map: dict[str, AppDetailRecord],
    scoring_cfg: ScoringConfig,
    *,
    has_chart_apps: bool = False,
    trends_status: str | None = None,
) -> tuple[float, dict[str, Any]]:
    """Score 0-45 for competition openness, breakout velocity, demand floor & D7 monetization fit."""
    if not serp_apps:
        return 0.0, {"serp_count": 0}

    n = len(serp_apps)
    top5 = serp_apps[:5]
    norm_kw = normalize_keyword(keyword)

    new_apps_365 = 0
    fresh_apps_180 = 0
    active_new_365 = 0
    active_fresh_180 = 0
    breakout_velocity_apps = 0
    known_age_count = 0
    small_apps_top10 = 0
    small_apps_top5 = 0
    active_small_top10 = 0
    active_small_top5 = 0
    zombie_apps_top10 = 0
    giants_top5 = 0
    exact_title_hits = 0

    top5_installs_list: list[int] = []
    max_daily_installs_new: float = 0.0

    ads_count = 0
    iap_count = 0
    hybrid_count = 0
    monetization_known_count = 0

    for idx, app in enumerate(serp_apps, start=1):
        detail = details_map.get(app.app_id)
        age = detail.age_days if detail else None
        installs = (
            detail.real_installs
            if (detail and detail.real_installs is not None)
            else app.min_installs
        )
        daily_vel = compute_daily_installs(installs, age)

        is_active = bool(
            (installs is not None and installs >= scoring_cfg.min_active_installs)
            or (daily_vel is not None and daily_vel >= scoring_cfg.min_active_daily_installs)
        )
        if installs is not None:
            if idx <= 5:
                top5_installs_list.append(installs)
            if not is_active:
                zombie_apps_top10 += 1

        if age is not None:
            known_age_count += 1
            if age <= scoring_cfg.new_app_age_days:
                new_apps_365 += 1
                if is_active:
                    active_new_365 += 1
                if daily_vel is not None:
                    if daily_vel > max_daily_installs_new:
                        max_daily_installs_new = daily_vel
                    if daily_vel >= scoring_cfg.breakout_daily_installs:
                        breakout_velocity_apps += 1
            if age <= scoring_cfg.fresh_app_age_days:
                fresh_apps_180 += 1
                if is_active:
                    active_fresh_180 += 1

        if installs is not None:
            if installs < scoring_cfg.small_app_max_installs:
                small_apps_top10 += 1
                if is_active:
                    active_small_top10 += 1
                if idx <= 5:
                    small_apps_top5 += 1
                    if is_active:
                        active_small_top5 += 1
            if idx <= 5 and installs >= scoring_cfg.giant_app_min_installs:
                giants_top5 += 1

        if norm_kw and norm_kw in normalize_keyword(app.title):
            exact_title_hits += 1

        if detail and (detail.contains_ads is not None or detail.offers_iap is not None):
            monetization_known_count += 1
            has_ads = bool(detail.contains_ads)
            has_iap = bool(detail.offers_iap)
            if has_ads:
                ads_count += 1
            if has_iap:
                iap_count += 1
            if has_ads and has_iap:
                hybrid_count += 1

    # 1. Active new entrant share + velocity breakout (0-16 pts)
    age_denom = max(known_age_count, 1)
    new_share = active_new_365 / age_denom
    fresh_share = active_fresh_180 / age_denom
    vel_bonus = min(3.0, breakout_velocity_apps * 1.5)
    new_pts = min(16.0, new_share * 13.0 + fresh_share * 7.0 + vel_bonus) if known_age_count > 0 else 4.0

    # 2. Active small/mid app presence (0-14 pts) — ignores <10k dead zombie apps!
    small_share_10 = active_small_top10 / n
    small_share_5 = active_small_top5 / max(len(top5), 1)
    small_pts = min(14.0, small_share_10 * 10.0 + small_share_5 * 6.0)

    # 3. Non-monopoly headroom in Top 5 (0-8 pts)
    non_giant_ratio = 1.0 - (giants_top5 / max(len(top5), 1))
    headroom_pts = non_giant_ratio * 8.0

    # 4. ASO supply gap (0-7 pts)
    exact_ratio = exact_title_hits / n
    gap_pts = max(0.0, (1.0 - exact_ratio) * 7.0)

    # 5. Monetization fit adjustment (D7 ROI ads-first preference)
    monetization_fit, mon_adj = _classify_monetization_fit(
        ads_count, iap_count, hybrid_count, monetization_known_count
    )

    raw_entry = max(0.0, min(45.0, new_pts + small_pts + headroom_pts + gap_pts + mon_adj))

    # 6. Demand floor guard: dead zero-volume keywords where even Top 5 has <50K max installs
    top5_max_installs = max(top5_installs_list) if top5_installs_list else None
    low_demand_warning = bool(
        top5_max_installs is not None
        and top5_max_installs < scoring_cfg.demand_floor_top5_max_installs
        and not has_chart_apps
        and trends_status in (None, "empty", "sparse", "unavailable")
    )
    if low_demand_warning:
        raw_entry *= 0.5

    total_entry = round(min(45.0, max(0.0, raw_entry)), 1)
    metrics = {
        "serp_count": n,
        "new_apps_365d": new_apps_365,
        "fresh_apps_180d": fresh_apps_180,
        "active_new_apps_365d": active_new_365,
        "active_fresh_apps_180d": active_fresh_180,
        "breakout_velocity_apps": breakout_velocity_apps,
        "max_daily_installs_new": round(max_daily_installs_new, 1),
        "small_apps_top10": small_apps_top10,
        "small_apps_top5": small_apps_top5,
        "active_small_apps_top10": active_small_top10,
        "active_small_apps_top5": active_small_top5,
        "zombie_apps_top10": zombie_apps_top10,
        "giants_top5": giants_top5,
        "exact_title_hits": exact_title_hits,
        "top5_max_installs": top5_max_installs,
        "low_demand_warning": low_demand_warning,
        "monetization_known_count": monetization_known_count,
        "ads_apps_top10": ads_count,
        "iap_apps_top10": iap_count,
        "hybrid_apps_top10": hybrid_count,
        "monetization_fit": monetization_fit,
    }
    return total_entry, metrics


def detect_commercial_risk_tags(
    keyword: str,
    serp_apps: list[SerpAppRecord],
    details_map: dict[str, AppDetailRecord],
    entry_metrics: dict[str, Any],
) -> list[str]:
    """Identify actionable commercial/policy/uncopyable risks as warning badges (never blocks output)."""
    tags: list[str] = []
    norm_kw = normalize_keyword(keyword)

    if _COPYRIGHT_RISK_RE.search(norm_kw):
        tags.append("⚠️ 版权/侵权高封号风险")
    if _HEALTH_COMPLIANCE_RE.search(norm_kw):
        tags.append("⚠️ 医疗健康合规敏感")

    # Hardware companion check across keyword + top 3 SERP titles/summaries
    top3_blob = " ".join(
        f"{a.title} {(details_map.get(a.app_id).summary if details_map.get(a.app_id) else '')}"
        for a in serp_apps[:3]
    )
    if _HARDWARE_COMPANION_RE.search(norm_kw) or (
        entry_metrics.get("monetization_fit") == "无明显变现(慎入/公用)"
        and _HARDWARE_COMPANION_RE.search(top3_blob)
    ):
        tags.append("⚠️ 硬件伴侣/实体依赖")

    mon_fit = entry_metrics.get("monetization_fit", "")
    if mon_fit == "重订阅/IAP(回本较慢)":
        tags.append("⏳ 重订阅/回本偏慢")
    elif mon_fit == "无明显变现(慎入/公用)":
        tags.append("⚠️ 竞品无明显变现")

    if entry_metrics.get("low_demand_warning"):
        tags.append("⚠️ 低量疑似死词")

    return tags


def compute_trends_score(trends: TrendsRecord | None) -> tuple[float, str]:
    """Score 0-15 for Google Trends 7d vs 21d slope (guards sparse single-spike noise)."""
    if trends is None:
        return 5.0, "unavailable"
    if trends.status == "skipped":
        return 5.0, "skipped"
    if trends.status == "unavailable":
        return 5.0, "unavailable"
    if trends.status == "sparse":
        return 4.0, "稀疏/低量"
    if trends.status == "empty" or trends.slope_pct is None:
        return 4.0, "low_volume"

    slope = trends.slope_pct
    if slope >= 60.0:
        return 15.0, f"飙升({slope:+.0f}%)"
    if slope >= 30.0:
        return 12.5, f"明显上升({slope:+.0f}%)"
    if slope >= 15.0:
        return 9.5, f"温和上升({slope:+.0f}%)"
    if slope >= -10.0:
        return 5.5, f"平稳({slope:+.0f}%)"
    return 1.5, f"回落({slope:+.0f}%)"


def score_keyword(
    candidate: KeywordCandidate,
    serp_apps: list[SerpAppRecord],
    details_map: dict[str, AppDetailRecord],
    trends: TrendsRecord | None,
    *,
    run_date: str,
    country: str,
    lang: str,
    run_mode: str,
    scoring_cfg: ScoringConfig,
) -> KeywordScoreRecord:
    blacklist = set(scoring_cfg.blacklist_terms)
    is_brand, brand_reason = detect_brand_keyword(
        candidate.keyword,
        serp_apps,
        details_map,
        blacklist,
        scoring_cfg,
        lang=lang,
        chart_apps=candidate.chart_apps,
    )
    momentum_score, momentum_notes = compute_momentum_score(candidate, run_mode)
    entry_score, entry_metrics = compute_entry_score(
        candidate.keyword,
        serp_apps,
        details_map,
        scoring_cfg,
        has_chart_apps=bool(candidate.chart_apps),
        trends_status=(trends.status if trends else None),
    )
    trends_score, trends_label = compute_trends_score(trends)
    risk_tags = detect_commercial_risk_tags(
        candidate.keyword, serp_apps, details_map, entry_metrics
    )

    raw_total = momentum_score + entry_score + trends_score
    total_score = round(raw_total * 0.35 if is_brand else raw_total, 1)

    top_apps_summary: list[dict[str, Any]] = []
    for app in serp_apps[:5]:
        detail = details_map.get(app.app_id)
        real_inst = detail.real_installs if detail else app.min_installs
        age_d = detail.age_days if detail else None
        top_apps_summary.append(
            {
                "rank": app.rank,
                "app_id": app.app_id,
                "title": app.title,
                "developer": app.developer,
                "installs": (detail.installs_str if detail and detail.installs_str else app.installs_str),
                "real_installs": real_inst,
                "released": detail.released if detail else None,
                "age_days": age_d,
                "daily_installs": compute_daily_installs(real_inst, age_d),
                "ratings": detail.ratings if detail else None,
                "score": detail.score if (detail and detail.score is not None) else app.score,
                "contains_ads": detail.contains_ads if detail else None,
                "offers_iap": detail.offers_iap if detail else None,
                "iap_price_range": detail.iap_price_range if detail else "",
            }
        )

    signals = {
        "momentum_notes": momentum_notes,
        "best_suggest_rank": candidate.best_suggest_rank,
        "suggest_rank_delta": candidate.suggest_rank_delta,
        "is_new_in_suggest": candidate.is_new_in_suggest,
        "is_exploratory_new": candidate.is_exploratory_new,
        "prefix_count": candidate.prefix_count,
        "cluster_variants": candidate.cluster_variants[:8],
        "cluster_size": 1 + len(candidate.cluster_variants),
        "chart_apps": candidate.chart_apps,
        "entry_metrics": entry_metrics,
        "monetization_fit": entry_metrics.get("monetization_fit", "待补齐"),
        "risk_tags": risk_tags,
        "trends_label": trends_label,
        "trends_slope_pct": trends.slope_pct if trends else None,
        "trends_avg_7d": trends.avg_7d if trends else None,
    }

    return KeywordScoreRecord(
        run_date=run_date,
        country=country,
        lang=lang,
        keyword=candidate.keyword,
        run_mode=run_mode,
        sources=candidate.sources,
        is_brand=is_brand,
        brand_reason=brand_reason,
        momentum_score=momentum_score,
        entry_score=entry_score,
        trends_score=trends_score,
        total_score=total_score,
        signals=signals,
        top_apps=top_apps_summary,
    )
