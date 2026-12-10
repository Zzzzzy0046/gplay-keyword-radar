from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from gplay_radar.models import (
    DarkHorseApp,
    KeywordScoreRecord,
    MarketConfig,
    TrendsRecord,
)
from gplay_radar.reporting.zh_labels import (
    ECPM_TIER_ZH,
    category_zh,
    country_short_zh,
    evaluate_opportunity_verdict,
    format_app_monetization_zh,
    format_installs_zh,
    format_monetization_fit_zh,
    format_sources_zh,
    format_trends_zh,
    format_velocity_zh,
    market_ecpm_tier,
    market_name_zh,
    market_tier_sort_key,
    polish_zh_gloss,
    region_name_zh,
)

_REGION_ORDER = ["na", "eu", "sea", "latam", "mena", "south_asia", "sea_mena"]


def _play_url(app_id: str, country: str = "us", lang: str = "en") -> str:
    return f"https://play.google.com/store/apps/details?id={app_id}&hl={lang}&gl={country}"


def _verdict_key(badge: str) -> str:
    if badge.startswith("🟢"):
        return "go"
    if badge.startswith("🟡"):
        return "warn"
    if badge.startswith("🔴"):
        return "stop"
    return "brand"


def build_dashboard_payload(
    *,
    run_date: str,
    markets_map: dict[str, MarketConfig],
    scores_all: list[KeywordScoreRecord],
    dark_horses_by_market: dict[str, list[DarkHorseApp]],
    trends_all: dict[tuple[str, str], TrendsRecord] | None = None,
    weekly_scores: list[KeywordScoreRecord] | None = None,
) -> dict[str, Any]:
    """Serialize SQLite scores, dark horses, Trends series, and 7d history into dashboard JSON."""
    trends_map = trends_all or {}
    scores_by_country: dict[str, list[KeywordScoreRecord]] = defaultdict(list)
    for s in scores_all:
        scores_by_country[s.country].append(s)

    countries = sorted(
        set(scores_by_country.keys()) | set(dark_horses_by_market.keys()),
        key=lambda c: market_tier_sort_key(c, markets_map),
    )

    opportunities: list[dict[str, Any]] = []
    go_count_by_country: dict[str, int] = defaultdict(int)
    opp_count_by_country: dict[str, int] = defaultdict(int)

    for idx, s in enumerate(scores_all):
        tier_code = market_ecpm_tier(s.country, markets_map)
        badge, advice = evaluate_opportunity_verdict(s)
        v_key = _verdict_key(badge)
        em = s.signals.get("entry_metrics") or {}
        mon_raw = str(s.signals.get("monetization_fit") or "待补齐")
        mon_zh = format_monetization_fit_zh(mon_raw)
        is_d7 = "D7" in mon_raw
        risk_tags = list(s.signals.get("risk_tags") or [])
        tr_rec = trends_map.get((s.country, s.keyword))
        tr_series = [
            {"t": str(p.get("time", "")), "v": int(p.get("value", 0))}
            for p in (tr_rec.series if tr_rec and tr_rec.series else [])
            if not p.get("is_partial")
        ]

        if not s.is_brand:
            opp_count_by_country[s.country] += 1
            if v_key == "go":
                go_count_by_country[s.country] += 1

        top_apps_clean: list[dict[str, Any]] = []
        for app in s.top_apps[:5]:
            top_apps_clean.append(
                {
                    "rank": app.get("rank", 0),
                    "app_id": app.get("app_id", ""),
                    "title": app.get("title", ""),
                    "developer": app.get("developer", ""),
                    "play_url": _play_url(str(app.get("app_id", "")), s.country, s.lang),
                    "installs_zh": format_installs_zh(app.get("real_installs"), str(app.get("installs") or "")),
                    "real_installs": app.get("real_installs") or 0,
                    "daily_installs": float(app.get("daily_installs") or 0.0),
                    "vel_zh": format_velocity_zh(app.get("daily_installs")),
                    "released": app.get("released") or "未知",
                    "age_days": app.get("age_days"),
                    "mon_zh": format_app_monetization_zh(app),
                    "contains_ads": app.get("contains_ads"),
                    "offers_iap": app.get("offers_iap"),
                    "score": app.get("score"),
                }
            )

        active_new = int(em.get("active_new_apps_365d", em.get("new_apps_365d", 0)) or 0)
        active_fresh = int(em.get("active_fresh_apps_180d", em.get("fresh_apps_180d", 0)) or 0)
        max_vel = float(em.get("max_daily_installs_new") or 0.0)
        small5 = int(em.get("active_small_apps_top5", em.get("small_apps_top5", 0)) or 0)
        small10 = int(em.get("active_small_apps_top10", em.get("small_apps_top10", 0)) or 0)

        m_cfg = markets_map.get(s.country)
        reg_code = (m_cfg.region if m_cfg and m_cfg.region else "other").lower()
        clean_gloss = polish_zh_gloss(s.keyword, str(s.signals.get("zh_gloss") or ""))

        opportunities.append(
            {
                "id": f"{s.country}_{idx}",
                "country": s.country,
                "country_zh": country_short_zh(s.country),
                "market_zh": market_name_zh(s.country, s.lang),
                "region": reg_code,
                "region_zh": region_name_zh(reg_code),
                "lang": s.lang,
                "ecpm_tier": tier_code,
                "ecpm_tier_zh": ECPM_TIER_ZH.get(tier_code, tier_code),
                "run_mode": s.run_mode,
                "keyword": s.keyword,
                "zh_gloss": clean_gloss,
                "is_brand": s.is_brand,
                "brand_reason": s.brand_reason,
                "verdict_key": v_key,
                "verdict_badge": badge,
                "advice": advice,
                "total_score": round(float(s.total_score), 1),
                "momentum_score": round(float(s.momentum_score), 1),
                "entry_score": round(float(s.entry_score), 1),
                "trends_score": round(float(s.trends_score), 1),
                "heat_score": round(float(s.momentum_score) + float(s.trends_score), 1),
                "cluster_size": int(s.signals.get("cluster_size") or 1),
                "cluster_variants": list(s.signals.get("cluster_variants") or [])[:8],
                "sources_zh": format_sources_zh(s.sources),
                "momentum_notes": list(s.signals.get("momentum_notes") or [])[:3],
                "is_new_in_suggest": bool(s.signals.get("is_new_in_suggest")),
                "monetization_fit_raw": mon_raw,
                "monetization_fit_zh": mon_zh,
                "is_d7_friendly": is_d7,
                "ads_apps": int(em.get("ads_apps_top10") or 0),
                "iap_apps": int(em.get("iap_apps_top10") or 0),
                "mon_known": int(em.get("monetization_known_count") or 0),
                "active_new": active_new,
                "active_fresh": active_fresh,
                "max_vel": round(max_vel, 1),
                "max_vel_zh": format_velocity_zh(max_vel),
                "small_top5": small5,
                "small_top10": small10,
                "giants_top5": int(em.get("giants_top5") or 0),
                "exact_title_hits": int(em.get("exact_title_hits") or 0),
                "risk_tags": risk_tags,
                "has_risk": bool(risk_tags),
                "trends_label_zh": format_trends_zh(s.signals.get("trends_label")),
                "trends_slope": s.signals.get("trends_slope_pct"),
                "trends_series": tr_series,
                "top_apps": top_apps_clean,
            }
        )

    opportunities.sort(
        key=lambda o: (
            1 if o["is_brand"] else 0,
            {"go": 0, "warn": 1, "stop": 2, "brand": 3}.get(o["verdict_key"], 3),
            -o["total_score"],
        )
    )

    markets_list: list[dict[str, Any]] = []
    region_stats: dict[str, dict[str, int]] = defaultdict(lambda: {"market_count": 0, "go_count": 0, "opp_count": 0})
    for c in countries:
        m = markets_map.get(c, MarketConfig(country=c, lang="en", label=c.upper(), region="other"))
        reg_code = (m.region or "other").lower()
        tier_code = market_ecpm_tier(c, markets_map)
        m_opp = opp_count_by_country.get(c, 0)
        m_go = go_count_by_country.get(c, 0)
        region_stats[reg_code]["market_count"] += 1
        region_stats[reg_code]["opp_count"] += m_opp
        region_stats[reg_code]["go_count"] += m_go
        markets_list.append(
            {
                "country": c,
                "country_zh": country_short_zh(c),
                "market_zh": market_name_zh(c, m.lang, m.label),
                "region": reg_code,
                "region_zh": region_name_zh(reg_code),
                "lang": m.lang,
                "ecpm_tier": tier_code,
                "ecpm_tier_zh": ECPM_TIER_ZH.get(tier_code, tier_code),
                "opp_count": m_opp,
                "go_count": m_go,
                "dark_horse_count": len(dark_horses_by_market.get(c, [])),
            }
        )

    regions_list = [
        {
            "region": r,
            "region_zh": region_name_zh(r),
            "market_count": region_stats[r]["market_count"],
            "go_count": region_stats[r]["go_count"],
            "opp_count": region_stats[r]["opp_count"],
        }
        for r in sorted(
            region_stats.keys(),
            key=lambda x: (_REGION_ORDER.index(x) if x in _REGION_ORDER else 99, x),
        )
    ]

    # Cross-country dark-horse apps (>=2 markets)
    app_markets: dict[str, dict[str, Any]] = {}
    for country, horses in dark_horses_by_market.items():
        for dh in horses:
            entry = app_markets.setdefault(
                dh.app_id,
                {
                    "app_id": dh.app_id,
                    "title": dh.title,
                    "developer": dh.developer,
                    "installs_str": dh.installs_str,
                    "min_installs": dh.min_installs,
                    "placements": {},
                    "categories": set(),
                    "collections": set(),
                },
            )
            entry["categories"].add(category_zh(dh.category))
            entry["collections"].add("免费榜" if dh.collection == "topselling_free" else "畅销榜")
            prev = entry["placements"].get(country)
            if prev is None or dh.rank < prev["rank"]:
                entry["placements"][country] = {
                    "country": country,
                    "country_zh": country_short_zh(country),
                    "rank": dh.rank,
                    "collection": "免费" if dh.collection == "topselling_free" else "畅销",
                }
            if country in ("us", "in") and dh.title:
                entry["title"] = dh.title

    cross_horses: list[dict[str, Any]] = []
    for info in app_markets.values():
        if len(info["placements"]) < 2:
            continue
        sorted_places = sorted(info["placements"].values(), key=lambda p: p["rank"])
        cross_horses.append(
            {
                "app_id": info["app_id"],
                "title": info["title"],
                "developer": info["developer"],
                "play_url": _play_url(info["app_id"], "us", "en"),
                "installs_str": info["installs_str"] or "-",
                "min_installs": info["min_installs"] if info["min_installs"] is not None else 10_000_000_000,
                "country_count": len(sorted_places),
                "best_rank": sorted_places[0]["rank"],
                "categories": sorted(info["categories"]),
                "collections": sorted(info["collections"]),
                "placements": sorted_places,
            }
        )
    cross_horses.sort(key=lambda x: (-x["country_count"], x["min_installs"], x["best_rank"]))

    # 7-day rolling persistence rollup across markets
    weekly_rows: list[dict[str, Any]] = []
    dates_by_country: dict[str, set[str]] = defaultdict(set)
    grouped_w: dict[tuple[str, str], list[KeywordScoreRecord]] = defaultdict(list)
    for ws in (weekly_scores or scores_all):
        dates_by_country[ws.country].add(ws.run_date)
        if not ws.is_brand:
            grouped_w[(ws.country, ws.keyword)].append(ws)

    for (country, kw), items in grouped_w.items():
        items.sort(key=lambda x: x.run_date)
        days = len(items)
        total_days = max(len(dates_by_country[country]), 1)
        avg_s = round(sum(i.total_score for i in items) / days, 1)
        max_s = round(max(i.total_score for i in items), 1)
        latest = items[-1]
        badge, advice = evaluate_opportunity_verdict(latest)
        raw_gloss = next((i.signals.get("zh_gloss", "") for i in reversed(items) if i.signals.get("zh_gloss")), "")
        zh_gloss = polish_zh_gloss(kw, str(raw_gloss))
        mon_raw = str(latest.signals.get("monetization_fit") or "待补齐")
        tier_code = market_ecpm_tier(country, markets_map)
        m_cfg = markets_map.get(country)
        reg_code = (m_cfg.region if m_cfg and m_cfg.region else "other").lower()
        weekly_rows.append(
            {
                "country": country,
                "country_zh": country_short_zh(country),
                "region": reg_code,
                "region_zh": region_name_zh(reg_code),
                "ecpm_tier": tier_code,
                "keyword": kw,
                "zh_gloss": zh_gloss,
                "days_seen": days,
                "total_days": total_days,
                "avg_score": avg_s,
                "max_score": max_s,
                "weekly_score": round(avg_s + min(12.0, (days - 1) * 3.0), 1),
                "verdict_badge": badge,
                "verdict_key": _verdict_key(badge),
                "advice": advice,
                "monetization_fit_zh": format_monetization_fit_zh(mon_raw),
                "is_d7_friendly": "D7" in mon_raw,
                "daily_points": [{"d": i.run_date[-5:], "s": round(float(i.total_score), 1)} for i in items],
            }
        )
    weekly_rows.sort(key=lambda r: (-r["days_seen"], -r["weekly_score"], -r["max_score"]))

    return {
        "meta": {
            "run_date": run_date,
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "market_count": len(markets_list),
            "region_count": len(regions_list),
            "cross_horse_count": len(cross_horses),
        },
        "regions": regions_list,
        "markets": markets_list,
        "opportunities": opportunities,
        "cross_horses": cross_horses[:120],
        "weekly": weekly_rows[:180],
    }


_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Google Play 选品决策看板 — __RUN_DATE__</title>
<style>
  :root {
    --bg: #F5F2EB;
    --bg-dot: #E2DCCE;
    --surface: #FDFCF9;
    --surface-2: #F0ECE1;
    --surface-hover: #F8F4EA;
    --border: #DFD9CB;
    --border-strong: #C5BCA9;
    --ink: #171614;
    --ink-2: #4E4A42;
    --ink-3: #837D71;
    --accent: #D94E28;
    --accent-soft: #FCECE7;
    --go: #0C7A5B;
    --go-bg: #E2F4ED;
    --warn: #A86007;
    --warn-bg: #FCF1DA;
    --stop: #BC3527;
    --stop-bg: #FBE9E7;
    --sub: #2457A6;
    --sub-bg: #E7EFFB;
    --font-serif: "Songti SC", "Noto Serif SC", Georgia, "Times New Roman", serif;
    --font-sans: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", -apple-system, BlinkMacSystemFont, sans-serif;
    --font-mono: "JetBrains Mono", "SF Mono", ui-monospace, Menlo, Consolas, monospace;
  }

  * { box-sizing: border-box; margin: 0; padding: 0; }

  body {
    font-family: var(--font-sans);
    color: var(--ink);
    background-color: var(--bg);
    background-image: radial-gradient(var(--bg-dot) 0.9px, transparent 0.9px);
    background-size: 22px 22px;
    line-height: 1.5;
    -webkit-font-smoothing: antialiased;
  }

  /* Masthead */
  .masthead {
    position: sticky;
    top: 0;
    z-index: 50;
    background: rgba(253, 252, 249, 0.96);
    backdrop-filter: blur(10px);
    border-bottom: 1.5px solid var(--ink);
    padding: 10px 24px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 14px;
    flex-wrap: wrap;
  }

  .brand {
    display: flex;
    align-items: baseline;
    gap: 10px;
    flex-wrap: wrap;
  }

  .brand-title {
    font-family: var(--font-serif);
    font-size: 19px;
    font-weight: 800;
    letter-spacing: -0.02em;
    color: var(--ink);
  }

  .brand-date {
    font-family: var(--font-mono);
    font-size: 11px;
    font-weight: 700;
    padding: 2px 7px;
    background: var(--ink);
    color: var(--surface);
    border-radius: 3px;
  }

  .brand-sub {
    font-size: 12px;
    color: var(--ink-3);
  }

  .nav-group {
    display: flex;
    align-items: center;
    gap: 7px;
    flex-wrap: wrap;
  }

  .tab-btn {
    border: 1px solid var(--border-strong);
    background: var(--surface);
    color: var(--ink-2);
    font-family: var(--font-sans);
    font-size: 12.5px;
    font-weight: 600;
    padding: 6px 12px;
    border-radius: 4px;
    cursor: pointer;
    transition: all 0.14s ease;
  }

  .tab-btn:hover { border-color: var(--ink); color: var(--ink); }
  .tab-btn.active { background: var(--ink); color: var(--surface); border-color: var(--ink); }

  .search-wrap { position: relative; }

  .search-input {
    width: 225px;
    padding: 6px 26px 6px 10px;
    font-size: 12.5px;
    font-family: var(--font-sans);
    border: 1px solid var(--border-strong);
    border-radius: 4px;
    background: var(--surface);
    color: var(--ink);
    outline: none;
    transition: border-color 0.15s;
  }

  .search-input:focus {
    border-color: var(--accent);
    box-shadow: 0 0 0 2px var(--accent-soft);
  }

  .search-kbd {
    position: absolute;
    right: 7px;
    top: 50%;
    transform: translateY(-50%);
    font-family: var(--font-mono);
    font-size: 10px;
    color: var(--ink-3);
    border: 1px solid var(--border);
    padding: 0 4px;
    border-radius: 3px;
    pointer-events: none;
  }

  /* Container */
  .container {
    max-width: 1580px;
    margin: 0 auto;
    padding: 14px 24px 48px;
  }

  /* Compact 1-Line Editorial KPI Bar */
  .kpi-bar {
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    background: var(--surface);
    border: 1px solid var(--border);
    border-top: 2.5px solid var(--ink);
    margin-bottom: 12px;
  }

  .kpi-cell {
    padding: 9px 15px;
    border-right: 1px solid var(--border);
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 10px;
    min-width: 0;
  }

  .kpi-cell:last-child { border-right: none; }

  .kpi-left { min-width: 0; }

  .kpi-label {
    font-size: 11px;
    font-weight: 700;
    color: var(--ink-3);
    letter-spacing: 0.02em;
  }

  .kpi-sub {
    font-size: 11px;
    color: var(--ink-2);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .kpi-value {
    font-family: var(--font-mono);
    font-size: 22px;
    font-weight: 800;
    letter-spacing: -0.03em;
    color: var(--ink);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }

  .kpi-value.go { color: var(--go); }
  .kpi-value.accent { color: var(--accent); }

  /* 30-Second Top 3 Executive Spotlight */
  .spotlight-section {
    margin-bottom: 12px;
  }

  .spotlight-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 7px;
  }

  .spotlight-kicker {
    font-size: 12px;
    font-weight: 800;
    color: var(--ink);
    display: flex;
    align-items: center;
    gap: 6px;
  }

  .spotlight-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 10px;
  }

  .spot-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-left: 3.5px solid var(--go);
    padding: 10px 13px;
    cursor: pointer;
    transition: transform 0.12s ease, border-color 0.12s ease, box-shadow 0.12s ease;
    display: flex;
    flex-direction: column;
    gap: 5px;
  }

  .spot-card:hover {
    border-color: var(--ink);
    border-left-color: var(--accent);
    transform: translateY(-1px);
    box-shadow: 0 3px 10px rgba(23, 22, 20, 0.07);
  }

  .spot-card.active {
    background: var(--accent-soft);
    border-color: var(--accent);
    border-left-color: var(--accent);
  }

  .spot-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
  }

  .spot-market {
    font-size: 11px;
    font-weight: 700;
    color: var(--ink-2);
    font-family: var(--font-mono);
  }

  .spot-score {
    font-family: var(--font-mono);
    font-size: 16px;
    font-weight: 800;
    color: var(--go);
  }

  .spot-title {
    font-size: 14.5px;
    font-weight: 800;
    color: var(--ink);
    line-height: 1.25;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .spot-kw {
    font-family: var(--font-mono);
    font-size: 11.5px;
    color: var(--ink-3);
    font-weight: 500;
    margin-left: 6px;
  }

  .spot-meta {
    font-size: 11.5px;
    color: var(--ink-2);
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }

  .spot-meta strong { color: var(--ink); font-family: var(--font-mono); }

  /* Ultra-Compact 2-Row Filter Bar */
  .filter-bar {
    background: var(--surface);
    border: 1px solid var(--border);
    padding: 9px 14px;
    margin-bottom: 14px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  .filter-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
  }

  .pill-group {
    display: flex;
    align-items: center;
    gap: 5px;
    flex-wrap: wrap;
  }

  .filter-title {
    font-size: 11px;
    font-weight: 700;
    color: var(--ink-3);
    margin-right: 2px;
    white-space: nowrap;
  }

  .divider-v {
    width: 1px;
    height: 16px;
    background: var(--border-strong);
    margin: 0 4px;
  }

  .pill {
    font-size: 12px;
    font-weight: 600;
    padding: 4px 9px;
    border-radius: 3px;
    border: 1px solid var(--border);
    background: var(--bg);
    color: var(--ink-2);
    cursor: pointer;
    transition: all 0.12s;
    display: inline-flex;
    align-items: center;
    gap: 4px;
    white-space: nowrap;
  }

  .pill:hover { border-color: var(--ink); color: var(--ink); }
  .pill.active { background: var(--ink); color: var(--surface); border-color: var(--ink); }
  .pill.toggle-on { background: var(--go-bg); color: var(--go); border-color: var(--go); }
  .pill .cnt { font-family: var(--font-mono); font-size: 10.5px; opacity: 0.78; }

  .sort-select, .country-select {
    font-size: 12px;
    font-family: var(--font-sans);
    font-weight: 600;
    padding: 4px 8px;
    border: 1px solid var(--border-strong);
    border-radius: 4px;
    background: var(--surface);
    color: var(--ink);
    cursor: pointer;
  }

  .country-select { max-width: 190px; }

  .ghost-btn {
    background: transparent;
    border: none;
    font-size: 12px;
    font-weight: 600;
    color: var(--ink-2);
    cursor: pointer;
    padding: 2px 6px;
    border-radius: 3px;
  }

  .ghost-btn:hover { background: var(--surface-2); color: var(--ink); }

  /* Main Asymmetric Workspace */
  .workspace {
    display: grid;
    grid-template-columns: minmax(0, 1.42fr) minmax(390px, 1fr);
    gap: 16px;
    align-items: start;
  }

  .panel {
    background: var(--surface);
    border: 1px solid var(--border);
    box-shadow: 0 1px 2px rgba(23, 22, 20, 0.04);
  }

  .panel-header {
    padding: 9px 14px;
    border-bottom: 1px solid var(--border);
    background: var(--surface-2);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
  }

  .panel-title {
    font-size: 12.5px;
    font-weight: 700;
    color: var(--ink);
    display: flex;
    align-items: center;
    gap: 8px;
  }

  .legend {
    display: flex;
    align-items: center;
    gap: 10px;
    font-size: 11px;
    color: var(--ink-2);
    flex-wrap: wrap;
  }

  .legend-dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    display: inline-block;
    margin-right: 4px;
    vertical-align: middle;
  }

  /* Quadrant Chart */
  .quadrant-wrap {
    position: relative;
    padding: 8px 12px 10px;
  }

  .quadrant-svg {
    width: 100%;
    height: 270px;
    display: block;
    user-select: none;
  }

  .q-bubble {
    cursor: pointer;
    transition: opacity 0.14s, stroke-width 0.14s;
  }

  .q-bubble:hover { opacity: 1 !important; stroke-width: 2.4 !important; }

  .q-tooltip {
    position: absolute;
    pointer-events: none;
    background: var(--ink);
    color: var(--surface);
    padding: 8px 11px;
    border-radius: 4px;
    font-size: 12px;
    line-height: 1.45;
    box-shadow: 0 6px 18px rgba(0, 0, 0, 0.22);
    z-index: 20;
    max-width: 290px;
    display: none;
  }

  /* De-cluttered 5-Column Ledger Table */
  .ledger-wrap { margin-top: 12px; }
  .table-scroll { overflow-x: auto; }

  table {
    width: 100%;
    border-collapse: collapse;
    font-size: 13px;
  }

  th {
    text-align: left;
    font-size: 11px;
    font-weight: 700;
    color: var(--ink-3);
    padding: 8px 11px;
    border-bottom: 1.5px solid var(--border-strong);
    background: var(--surface);
    white-space: nowrap;
  }

  td {
    padding: 10px 11px;
    border-bottom: 1px solid var(--border);
    vertical-align: middle;
  }

  tr.opp-row {
    cursor: pointer;
    transition: background 0.1s;
    border-left: 3.5px solid transparent;
  }

  tr.opp-row.v-go { border-left-color: var(--go); }
  tr.opp-row.v-warn { border-left-color: #D49B42; }
  tr.opp-row.v-stop { border-left-color: #D8A9A4; }
  tr.opp-row.v-brand { border-left-color: var(--border-strong); }

  tr.opp-row:hover { background: var(--surface-hover); }

  tr.opp-row.selected {
    background: var(--accent-soft);
    border-left-color: var(--accent) !important;
  }

  .score-box {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 4px;
    min-width: 62px;
  }

  .score-pill {
    font-family: var(--font-mono);
    font-size: 14px;
    font-weight: 800;
    padding: 1px 7px;
    border-radius: 3px;
    font-variant-numeric: tabular-nums;
  }

  .score-pill.go { background: var(--go-bg); color: var(--go); }
  .score-pill.warn { background: var(--warn-bg); color: var(--warn); }
  .score-pill.stop { background: var(--stop-bg); color: var(--stop); }
  .score-pill.brand { background: var(--surface-2); color: var(--ink-2); }

  .mini-stack {
    display: flex;
    height: 4px;
    width: 56px;
    background: var(--surface-2);
    border-radius: 2px;
    overflow: hidden;
  }

  .ms-m { background: #D97724; }
  .ms-e { background: #0C7A5B; }
  .ms-t { background: #2457A6; }

  /* Chinese-First Keyword Cell */
  .kw-primary {
    font-size: 14px;
    font-weight: 700;
    color: var(--ink);
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
    line-height: 1.3;
  }

  .kw-raw {
    font-family: var(--font-mono);
    font-size: 11.5px;
    color: var(--ink-3);
    margin-top: 2px;
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }

  .multi-chip {
    font-size: 10.5px;
    font-weight: 700;
    background: var(--sub-bg);
    color: var(--sub);
    padding: 1px 6px;
    border-radius: 3px;
    white-space: nowrap;
  }

  .mkt-main { font-weight: 700; font-size: 13px; color: var(--ink); white-space: nowrap; }
  .mkt-sub { font-size: 11px; color: var(--ink-3); font-family: var(--font-mono); white-space: nowrap; }

  .vel-main { font-family: var(--font-mono); font-size: 12.5px; font-weight: 700; color: var(--ink); white-space: nowrap; }
  .vel-main.fast { color: var(--go); }
  .mon-sub { font-size: 11.5px; margin-top: 2px; white-space: nowrap; }
  .mon-sub.d7 { color: var(--go); font-weight: 600; }
  .mon-sub.sub { color: var(--sub); font-weight: 600; }
  .mon-sub.muted { color: var(--ink-3); }

  .signal-cell { font-size: 11.5px; line-height: 1.4; min-width: 110px; }
  .sig-up { color: var(--go); font-weight: 700; }
  .sig-down { color: var(--warn); font-weight: 600; }
  .sig-risk { color: var(--stop); font-weight: 600; }
  .sig-muted { color: var(--border-strong); }

  .badge {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    font-size: 11px;
    font-weight: 700;
    padding: 2px 7px;
    border-radius: 3px;
    white-space: nowrap;
  }

  .badge.go { background: var(--go-bg); color: var(--go); }
  .badge.warn { background: var(--warn-bg); color: var(--warn); }
  .badge.stop { background: var(--stop-bg); color: var(--stop); }
  .badge.brand { background: var(--surface-2); color: var(--ink-2); }
  .badge.sub { background: var(--sub-bg); color: var(--sub); }
  .badge.tier {
    font-family: var(--font-mono);
    font-size: 10.5px;
    background: var(--surface-2);
    color: var(--ink-2);
    border: 1px solid var(--border);
  }

  .cluster-chip {
    font-family: var(--font-mono);
    font-size: 10px;
    background: var(--surface-2);
    color: var(--ink-2);
    padding: 0 5px;
    border-radius: 3px;
  }

  .mono {
    font-family: var(--font-mono);
    font-variant-numeric: tabular-nums;
  }

  /* Sticky Right Decision Inspector */
  .inspector {
    position: sticky;
    top: 64px;
    max-height: calc(100vh - 78px);
    overflow-y: auto;
  }

  .country-switcher {
    padding: 8px 16px;
    background: var(--sub-bg);
    border-bottom: 1px solid #CCDDF5;
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }

  .cs-label {
    font-size: 11px;
    font-weight: 700;
    color: var(--sub);
    margin-right: 2px;
  }

  .cs-btn {
    font-size: 11.5px;
    font-weight: 600;
    padding: 2px 8px;
    border-radius: 3px;
    border: 1px solid #B8D0F0;
    background: var(--surface);
    color: var(--sub);
    cursor: pointer;
    font-family: var(--font-sans);
  }

  .cs-btn:hover { border-color: var(--sub); }
  .cs-btn.active { background: var(--sub); color: #fff; border-color: var(--sub); }

  .insp-top {
    padding: 14px 16px;
    border-bottom: 1px solid var(--border);
    background: linear-gradient(180deg, #F8F5EC 0%, #FDFCF9 100%);
  }

  .insp-meta {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 8px;
    flex-wrap: wrap;
  }

  .insp-kw {
    font-family: var(--font-serif);
    font-size: 21px;
    font-weight: 800;
    color: var(--ink);
    line-height: 1.25;
  }

  .insp-gloss {
    font-family: var(--font-mono);
    font-size: 12.5px;
    color: var(--ink-3);
    margin-top: 2px;
  }

  .advice-box {
    margin-top: 10px;
    background: var(--surface-2);
    border-left: 3.5px solid var(--accent);
    padding: 9px 12px;
    font-size: 13px;
    line-height: 1.55;
    color: var(--ink);
  }

  .insp-score-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 14px;
    margin-top: 11px;
  }

  .insp-big-score {
    font-family: var(--font-mono);
    font-size: 32px;
    font-weight: 800;
    line-height: 1;
    color: var(--ink);
  }

  .insp-big-score small { font-size: 12px; font-weight: 600; color: var(--ink-3); }

  .sub-bars { flex: 1; display: flex; flex-direction: column; gap: 4px; }

  .bar-line {
    display: grid;
    grid-template-columns: 50px 1fr 40px;
    align-items: center;
    gap: 7px;
    font-size: 11px;
    color: var(--ink-2);
  }

  .bar-track {
    height: 6px;
    background: var(--surface-2);
    border-radius: 2px;
    overflow: hidden;
  }

  .bar-fill { height: 100%; border-radius: 2px; }

  .insp-body {
    padding: 14px 16px;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }

  .section-kicker {
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.04em;
    color: var(--ink-3);
    margin-bottom: 7px;
    display: flex;
    align-items: center;
    justify-content: space-between;
  }

  .stat-trio {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 8px;
  }

  .stat-mini {
    border: 1px solid var(--border);
    background: var(--bg);
    padding: 7px 9px;
  }

  .stat-mini-lbl { font-size: 10.5px; color: var(--ink-3); font-weight: 600; }
  .stat-mini-val { font-family: var(--font-mono); font-size: 15px; font-weight: 800; color: var(--ink); margin-top: 1px; }

  .mon-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 8px;
  }

  .mon-card {
    border: 1px solid var(--border);
    padding: 8px 10px;
    background: var(--surface);
  }

  .mon-card-top {
    display: flex;
    justify-content: space-between;
    font-size: 11.5px;
    font-weight: 700;
    margin-bottom: 4px;
  }

  .trends-inline {
    font-size: 11.5px;
    color: var(--ink-3);
    background: var(--bg);
    border: 1px dashed var(--border);
    padding: 6px 10px;
    display: flex;
    align-items: center;
    justify-content: space-between;
  }

  /* Competitor Cards inside Inspector */
  .comp-list { display: flex; flex-direction: column; gap: 7px; }

  .comp-item {
    border: 1px solid var(--border);
    padding: 9px 11px;
    background: var(--surface);
    transition: border-color 0.12s;
  }

  .comp-item:hover { border-color: var(--border-strong); }

  .comp-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 8px;
  }

  .comp-title {
    font-size: 13px;
    font-weight: 700;
    color: var(--ink);
    text-decoration: none;
  }

  .comp-title:hover { color: var(--accent); text-decoration: underline; }
  .comp-dev { font-size: 11px; color: var(--ink-3); margin-top: 1px; }

  .comp-stats {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-top: 6px;
    flex-wrap: wrap;
    font-size: 11px;
  }

  .vel-bar-wrap {
    margin-top: 5px;
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 11px;
    color: var(--ink-2);
  }

  .vel-track {
    flex: 1;
    height: 5px;
    background: var(--surface-2);
    border-radius: 2px;
    overflow: hidden;
  }

  .vel-fill {
    height: 100%;
    background: linear-gradient(90deg, #0C7A5B, #16A07A);
  }

  .age-tag {
    font-family: var(--font-mono);
    font-size: 10px;
    font-weight: 700;
    padding: 1px 6px;
    border-radius: 3px;
    white-space: nowrap;
  }

  .age-fresh { background: var(--go-bg); color: var(--go); }
  .age-new { background: var(--warn-bg); color: var(--warn); }
  .age-old { background: var(--surface-2); color: var(--ink-3); }

  .spark-box {
    border: 1px solid var(--border);
    padding: 8px 10px;
    background: var(--bg);
  }

  .variant-chips { display: flex; flex-wrap: wrap; gap: 5px; }

  .v-chip {
    font-family: var(--font-mono);
    font-size: 11px;
    background: var(--surface-2);
    color: var(--ink-2);
    padding: 2px 7px;
    border-radius: 3px;
  }

  .risk-strip { display: flex; flex-wrap: wrap; gap: 6px; }

  .risk-badge {
    font-size: 11px;
    font-weight: 700;
    background: var(--stop-bg);
    color: var(--stop);
    border: 1px solid #F0C4BE;
    padding: 2px 8px;
    border-radius: 3px;
  }

  .place-pill {
    display: inline-block;
    font-size: 11px;
    font-family: var(--font-mono);
    background: var(--bg);
    border: 1px solid var(--border);
    padding: 1px 6px;
    border-radius: 3px;
    margin: 2px 3px 2px 0;
  }

  .hidden { display: none !important; }

  .action-btn {
    border: 1px solid var(--border-strong);
    background: var(--surface);
    color: var(--ink);
    font-family: var(--font-sans);
    font-size: 12px;
    font-weight: 700;
    padding: 5px 10px;
    border-radius: 4px;
    cursor: pointer;
    transition: all 0.14s ease;
    display: inline-flex;
    align-items: center;
    gap: 5px;
    white-space: nowrap;
  }

  .action-btn:hover {
    border-color: var(--accent);
    color: var(--accent);
    background: var(--accent-soft);
  }

  .action-btn.primary {
    background: var(--accent);
    color: var(--surface);
    border-color: var(--accent);
  }

  .action-btn.primary:hover {
    background: #BC3E1C;
    border-color: #BC3E1C;
    color: var(--surface);
  }

  .toast {
    position: fixed;
    right: 24px;
    bottom: 24px;
    z-index: 90;
    background: var(--ink);
    color: var(--surface);
    padding: 10px 16px;
    border-radius: 4px;
    border-left: 4px solid var(--accent);
    font-size: 13px;
    font-weight: 600;
    box-shadow: 0 8px 24px rgba(23, 22, 20, 0.24);
    opacity: 0;
    transform: translateY(10px);
    pointer-events: none;
    transition: opacity 0.2s ease, transform 0.2s ease;
  }

  .toast.show { opacity: 1; transform: translateY(0); }

  .empty-state {
    padding: 36px 20px;
    text-align: center;
    color: var(--ink-3);
    font-size: 13px;
  }

  @media (max-width: 1120px) {
    .workspace { grid-template-columns: 1fr; }
    .inspector { position: static; max-height: none; }
    .kpi-bar { grid-template-columns: repeat(2, 1fr); }
    .kpi-cell { border-bottom: 1px solid var(--border); }
    .spotlight-grid { grid-template-columns: 1fr; }
  }
</style>
</head>
<body>
  <header class="masthead">
    <div class="brand">
      <div class="brand-title">Google Play 选品决策雷达</div>
      <span class="brand-date" id="runDateBadge">__RUN_DATE__</span>
      <span class="brand-sub" id="metaSub">零成本多国买量与广告变现选品终端</span>
    </div>
    <div class="nav-group">
      <button class="tab-btn active" data-tab="matrix">🎯 选品矩阵</button>
      <button class="tab-btn" data-tab="horses">🌍 跨国黑马</button>
      <button class="tab-btn" data-tab="weekly">📈 7天趋势</button>
      <button class="action-btn" id="btnCopyBrief" title="复制当前筛选 Top 5 晨会汇报摘要">📋 复制晨会摘要</button>
      <div class="search-wrap">
        <input id="globalSearch" class="search-input" type="text" placeholder="搜索中文 / 英文词 / 应用名..." />
        <span class="search-kbd">/</span>
      </div>
    </div>
  </header>

  <main class="container">
    <section class="kpi-bar" id="kpiStrip"></section>

    <!-- TAB 1: DECISION MATRIX -->
    <section id="tab-matrix">
      <!-- 30-Second Executive Top 3 Spotlight -->
      <div class="spotlight-section" id="spotlightSection">
        <div class="spotlight-head">
          <div class="spotlight-kicker">
            <span>⚡ 今日 30 秒必看 Top 3（优先 D7 变现友好 · 点击直达右侧竞品拆解）</span>
          </div>
          <button class="ghost-btn" id="btnToggleSpotlight">▾ 收起推荐</button>
        </div>
        <div class="spotlight-grid" id="spotlightGrid"></div>
      </div>

      <!-- Ultra-Compact 2-Row Filter Bar -->
      <div class="filter-bar">
        <div class="filter-row">
          <div class="pill-group" id="verdictPills"></div>
          <div class="pill-group">
            <span class="filter-title">排序</span>
            <select id="sortSelect" class="sort-select">
              <option value="score">综合评分（高→低）</option>
              <option value="vel">新包最高流速（高→低）</option>
              <option value="entry">竞争可切入度（高→低）</option>
              <option value="countries">跨国共现国数（高→低）</option>
              <option value="trends">Trends 涨幅（高→低）</option>
            </select>
            <button class="action-btn" id="btnExportCsv" title="导出当前筛选明细表（Excel / WPS 中文直开）">📥 导出 CSV</button>
          </div>
        </div>

        <div class="filter-row">
          <div class="pill-group">
            <div class="pill-group" id="regionPills"></div>
            <span class="divider-v"></span>
            <div class="pill-group" id="tierPills"></div>
            <span class="divider-v"></span>
            <select id="countrySelect" class="country-select" title="按单个国家细筛"></select>
          </div>
          <div class="brand-sub" id="filterCountLabel"></div>
        </div>

        <!-- Contextual Country Pills (auto-shown only when a single region is selected) -->
        <div class="filter-row hidden" id="countryPillsRow">
          <div class="pill-group" id="countryPills"></div>
        </div>
      </div>

      <div class="workspace">
        <div>
          <!-- Collapsible 2D Opportunity Quadrant -->
          <div class="panel">
            <div class="panel-header">
              <div class="panel-title">
                <span>机会象限图（默认聚焦高价值机会 · 防重叠标签）</span>
                <button class="ghost-btn" id="btnToggleQuadrant">▾ 收起</button>
              </div>
              <div class="legend">
                <span><i class="legend-dot" style="background:#0C7A5B"></i>优先深挖</span>
                <span><i class="legend-dot" style="background:#AD6408"></i>谨慎评估</span>
                <span><i class="legend-dot" style="background:#2457A6"></i>重订阅慢回本</span>
                <span><i class="legend-dot" style="background:#BF3628"></i>暂不建议/风险</span>
              </div>
            </div>
            <div class="quadrant-wrap" id="quadrantWrap">
              <svg id="quadrantSvg" class="quadrant-svg" viewBox="0 0 760 270"></svg>
              <div id="qTooltip" class="q-tooltip"></div>
            </div>
          </div>

          <!-- Clean 5-Column Decision Table -->
          <div class="panel ledger-wrap">
            <div class="panel-header">
              <div class="panel-title">选品机会清单（键盘 ↑ ↓ 快速翻阅右侧拆解）</div>
              <div class="legend">
                <span><i class="legend-dot" style="background:#D97724"></i>热度</span>
                <span><i class="legend-dot" style="background:#0C7A5B"></i>可切入</span>
                <span><i class="legend-dot" style="background:#2457A6"></i>趋势</span>
              </div>
            </div>
            <div class="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>评分</th>
                    <th>选品方向（中文译意 · 原词）</th>
                    <th>核心市场</th>
                    <th>新包流速与变现</th>
                    <th>趋势 / 预警</th>
                  </tr>
                </thead>
                <tbody id="oppTableBody"></tbody>
              </table>
            </div>
          </div>
        </div>

        <!-- Sticky Conclusion-First Right Inspector -->
        <aside class="panel inspector" id="inspectorPanel"></aside>
      </div>
    </section>

    <!-- TAB 2: CROSS-COUNTRY DARK HORSES -->
    <section id="tab-horses" class="hidden">
      <div class="filter-bar">
        <div class="filter-row">
          <div class="pill-group" id="horseMinCountries">
            <span class="filter-title">跨国覆盖</span>
            <button class="pill active" data-min="2">≥ 2 国</button>
            <button class="pill" data-min="5">≥ 5 国</button>
            <button class="pill" data-min="10">≥ 10 国</button>
            <button class="pill" data-min="15">≥ 15 国</button>
          </div>
          <div class="pill-group" id="horseCategoryPills"></div>
          <div class="pill-group" id="horseCollPills">
            <span class="filter-title">榜单</span>
            <button class="pill active" data-coll="ALL">全部</button>
            <button class="pill" data-coll="免费榜">仅免费榜</button>
            <button class="pill" data-coll="畅销榜">仅畅销榜</button>
          </div>
        </div>
      </div>
      <div class="panel">
        <div class="panel-header">
          <div class="panel-title">跨国同步起量黑马应用雷达（多国共现验证）</div>
          <div class="brand-sub" id="horseCountLabel"></div>
        </div>
        <div class="table-scroll">
          <table>
            <thead>
              <tr>
                <th>覆盖国数</th>
                <th>应用名称（点击直达商店）</th>
                <th>安装量级</th>
                <th>品类</th>
                <th>各国榜单占位</th>
              </tr>
            </thead>
            <tbody id="horseTableBody"></tbody>
          </table>
        </div>
      </div>
    </section>

    <!-- TAB 3: 7-DAY PERSISTENCE -->
    <section id="tab-weekly" class="hidden">
      <div class="filter-bar">
        <div class="filter-row">
          <div class="pill-group">
            <span class="filter-title">国家筛选</span>
            <select id="weeklyCountrySelect" class="country-select"></select>
          </div>
          <div class="pill-group">
            <button class="pill" id="weeklyMultiDay">🔥 只看多日连续上榜（≥2天）</button>
            <button class="pill" id="weeklyD7Only">💰 只看 D7 友好</button>
          </div>
        </div>
      </div>
      <div class="panel">
        <div class="panel-header">
          <div class="panel-title">近 7 天持续机会热词追踪（过滤单日偶发抖动）</div>
          <div class="brand-sub" id="weeklyCountLabel"></div>
        </div>
        <div class="table-scroll">
          <table>
            <thead>
              <tr>
                <th>评分</th>
                <th>市场</th>
                <th>选品方向（中文译意 · 原词）</th>
                <th>上榜天数</th>
                <th>近 7 日走势</th>
                <th>日均 / 峰值</th>
                <th>变现结构</th>
              </tr>
            </thead>
            <tbody id="weeklyTableBody"></tbody>
          </table>
        </div>
      </div>
    </section>
  </main>
  <div id="toast" class="toast" role="status" aria-live="polite"></div>

  <script id="radar-data" type="application/json">__PAYLOAD_JSON__</script>
  <script>
  (function () {
    const DATA = JSON.parse(document.getElementById("radar-data").textContent);

    const NOISE_TRENDS = new Set(["趋势接口限流", "搜索量偏低", "波动稀疏/低量", "暂无数据", "未开启/已跳过"]);

    const state = {
      tab: "matrix",
      verdictMode: "actionable", // actionable (🟢+🟡) | go (🟢) | d7clean | all
      groupByKeyword: true,
      showBrand: false,
      region: "ALL",
      tier: "ALL",
      country: "ALL",
      sortBy: "score",
      search: "",
      selectedId: null,
      spotlightCollapsed: false,
      quadrantCollapsed: false,
      horseMin: 2,
      horseCat: "ALL",
      horseColl: "ALL",
      weeklyCountry: "ALL",
      weeklyMultiDay: false,
      weeklyD7Only: false,
    };

    function esc(str) {
      return String(str ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
    }

    function shortMonLabel(o) {
      const raw = o.monetization_fit_raw || "";
      if (raw.includes("纯广告")) return { text: "纯广告 · D7极友好", cls: "d7" };
      if (raw.includes("Ads+IAP")) return { text: "广告+内购 · D7友好", cls: "d7" };
      if (raw.includes("重订阅")) return { text: "重订阅 · 回本偏慢", cls: "sub" };
      if (raw.includes("无明显变现")) return { text: "无明显变现", cls: "muted" };
      if (raw.includes("混合分布")) return { text: "广告/内购混合", cls: "muted" };
      return { text: o.monetization_fit_zh.split("（")[0], cls: "muted" };
    }

    function bubbleColor(o) {
      if (o.is_brand) return "#868074";
      if (o.verdict_key === "go" && o.is_d7_friendly) return "#0C7A5B";
      if (o.verdict_key === "go") return "#15916D";
      if (o.monetization_fit_raw && o.monetization_fit_raw.includes("重订阅")) return "#2457A6";
      if (o.verdict_key === "stop" || o.risk_tags.some(r => r.includes("版权") || r.includes("死词"))) return "#BF3628";
      return "#AD6408";
    }

    function hasSevereRisk(o) {
      return (o.risk_tags || []).some(r => r.includes("版权") || r.includes("硬件伴侣") || r.includes("死词") || r.includes("无明显变现"));
    }

    let toastTimer = null;
    function showToast(msg) {
      const el = document.getElementById("toast");
      if (!el) return;
      el.textContent = msg;
      el.classList.add("show");
      if (toastTimer) clearTimeout(toastTimer);
      toastTimer = setTimeout(() => el.classList.remove("show"), 2600);
    }

    function copyText(text, successMsg) {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(
          () => showToast(successMsg),
          () => fallbackCopy(text, successMsg)
        );
      } else {
        fallbackCopy(text, successMsg);
      }
    }

    function fallbackCopy(text, successMsg) {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.left = "-9999px";
      document.body.appendChild(ta);
      ta.select();
      try {
        document.execCommand("copy");
        showToast(successMsg);
      } catch (e) {
        showToast("复制失败，请手动选中复制");
      } finally {
        document.body.removeChild(ta);
      }
    }

    function getBaseFilteredOpps() {
      const q = state.search.trim().toLowerCase();
      return DATA.opportunities.filter(o => {
        if (!state.showBrand && o.is_brand) return false;
        if (!o.is_brand) {
          if (state.verdictMode === "actionable" && o.verdict_key === "stop") return false;
          if (state.verdictMode === "go" && o.verdict_key !== "go") return false;
          if (state.verdictMode === "d7clean" && (!o.is_d7_friendly || o.has_risk || o.verdict_key === "stop")) return false;
        }
        if (state.region !== "ALL" && o.region !== state.region) return false;
        if (state.tier !== "ALL" && o.ecpm_tier !== state.tier) return false;
        if (state.country !== "ALL" && o.country !== state.country) return false;
        if (q) {
          const hay = `${o.keyword} ${o.zh_gloss} ${o.country_zh} ${o.region_zh || ""} ${o.country} ${o.advice}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      });
    }

    function buildDisplayRows() {
      const raw = getBaseFilteredOpps();
      let rows;

      if (state.groupByKeyword && state.country === "ALL") {
        const byKw = new Map();
        raw.forEach(o => {
          const k = `${o.is_brand ? "B:" : "O:"}${o.keyword}`;
          if (!byKw.has(k)) byKw.set(k, []);
          byKw.get(k).push(o);
        });
        rows = Array.from(byKw.values()).map(siblings => {
          siblings.sort((a, b) => b.total_score - a.total_score || b.max_vel - a.max_vel);
          // Keep user's selected sibling active if inside this group
          const activeSib = siblings.find(s => s.id === state.selectedId) || siblings[0];
          return {
            primary: activeSib,
            best: siblings[0],
            siblings,
            countryCount: siblings.length,
          };
        });
      } else {
        rows = raw.map(o => ({
          primary: o,
          best: o,
          siblings: [o],
          countryCount: 1,
        }));
      }

      if (state.sortBy === "entry") {
        rows.sort((a, b) => b.best.entry_score - a.best.entry_score || b.best.total_score - a.best.total_score);
      } else if (state.sortBy === "vel") {
        rows.sort((a, b) => b.best.max_vel - a.best.max_vel || b.best.total_score - a.best.total_score);
      } else if (state.sortBy === "countries") {
        rows.sort((a, b) => b.countryCount - a.countryCount || b.best.total_score - a.best.total_score);
      } else if (state.sortBy === "trends") {
        rows.sort((a, b) => (b.best.trends_slope ?? -999) - (a.best.trends_slope ?? -999) || b.best.total_score - a.best.total_score);
      } else {
        rows.sort((a, b) => b.best.total_score - a.best.total_score);
      }
      return rows;
    }

    function getTop3Spotlight() {
      const nonBrand = DATA.opportunities.filter(o => !o.is_brand && o.verdict_key !== "stop");
      const ranked = [...nonBrand].sort((a, b) => {
        const aGo = a.verdict_key === "go" ? 0 : 1;
        const bGo = b.verdict_key === "go" ? 0 : 1;
        if (aGo !== bGo) return aGo - bGo;
        const aD7 = a.is_d7_friendly ? 0 : 1;
        const bD7 = b.is_d7_friendly ? 0 : 1;
        if (aD7 !== bD7) return aD7 - bD7;
        const aRisk = hasSevereRisk(a) ? 1 : 0;
        const bRisk = hasSevereRisk(b) ? 1 : 0;
        if (aRisk !== bRisk) return aRisk - bRisk;
        return b.total_score - a.total_score;
      });
      const picks = [];
      const seenKw = new Set();
      for (const item of ranked) {
        if (picks.length >= 3) break;
        if (seenKw.has(item.keyword)) continue;
        seenKw.add(item.keyword);
        picks.push(item);
      }
      return picks;
    }

    function buildOnePagePitchCard(item) {
      const adsPct = item.mon_known > 0 ? Math.round((item.ads_apps / item.mon_known) * 100) : 0;
      const iapPct = item.mon_known > 0 ? Math.round((item.iap_apps / item.mon_known) * 100) : 0;
      const risks = item.risk_tags.length ? item.risk_tags.join("、") : "无显著红线预警";
      const comps = item.top_apps.slice(0, 5).map(a =>
        `- #${a.rank} **${a.title}**（${a.developer}）｜日均 ${a.vel_zh}｜累计 ${a.installs_zh}｜上线 ${a.released}｜${a.mon_zh}｜${a.play_url}`
      ).join("\n");
      const variants = item.cluster_variants.length ? item.cluster_variants.join(" / ") : "独立单词群";
      return [
        `# 【一页选品立项卡】${item.zh_gloss ? item.zh_gloss + " · " : ""}${item.keyword}`,
        `- **发现日期**：${DATA.meta.run_date} ｜ **目标市场**：${item.region_zh || ""} · ${item.ecpm_tier} ${item.country_zh}（${item.country.toUpperCase()}）`,
        `- **决策评级**：${item.verdict_badge} ｜ **综合分**：${item.total_score.toFixed(1)}/100（热度 ${item.momentum_score}/40 · 可切入 ${item.entry_score}/45 · 趋势 ${item.trends_score}/15）`,
        "",
        `## 1. 一句话立项判断`,
        `${item.advice}`,
        "",
        `## 2. D7 ROI 变现结构与风险评估`,
        `- **竞品变现定位**：${item.monetization_fit_zh}`,
        `- **前排含广告占比**：${item.mon_known ? item.ads_apps + "/" + item.mon_known + " (" + adsPct + "%)" : "待补齐"} ｜ **含内购占比**：${item.mon_known ? item.iap_apps + "/" + item.mon_known + " (" + iapPct + "%)" : "待补齐"}`,
        `- **商业风险提示**：${risks}`,
        "",
        `## 3. 窗口期与流量增速证据`,
        `- 近一年有效活新包：**${item.active_new} 款**（近半年 **${item.active_fresh} 款**）`,
        `- 新包最高日均流速：**${item.max_vel_zh}**`,
        `- 前 5 中小包占比：**${item.small_top5}/5** ｜ 前 5 巨头（≥5000万）数：**${item.giants_top5}**`,
        `- 外部 Google Trends：**${item.trends_label_zh}** ｜ 标题精确含词：**${item.exact_title_hits}/10**`,
        "",
        `## 4. 前 5 头部竞品标杆`,
        comps || "- 暂无竞品明细",
        "",
        `## 5. 同词群覆盖变体（共 ${item.cluster_size} 词）`,
        variants,
      ].join("\n");
    }

    function buildMorningBrief(rows) {
      const top5 = rows.filter(r => !r.primary.is_brand).slice(0, 5);
      const topHorses = DATA.cross_horses.slice(0, 3);
      const scopeParts = [];
      if (state.region !== "ALL") {
        const regObj = (DATA.regions || []).find(r => r.region === state.region);
        scopeParts.push(regObj ? regObj.region_zh : state.region);
      }
      if (state.tier !== "ALL") scopeParts.push(state.tier);
      if (state.country !== "ALL") {
        const mObj = DATA.markets.find(m => m.country === state.country);
        scopeParts.push(mObj ? mObj.country_zh : state.country.toUpperCase());
      }
      const scopeLabel = scopeParts.length ? scopeParts.join(" · ") : `全球 ${DATA.meta.market_count} 国`;

      const lines = [
        `📊 **Google Play 选品晨会摘要（${DATA.meta.run_date} · ${scopeLabel}）**`,
        "",
        "**一、今日最值得拆解 Top 5 机会词**",
      ];
      if (!top5.length) {
        lines.push("- 当前筛选条件下暂无非品牌机会词");
      } else {
        top5.forEach((r, i) => {
          const o = r.primary;
          const kwZh = o.zh_gloss ? `${o.zh_gloss}（${o.keyword}）` : o.keyword;
          const multiTxt = r.countryCount > 1 ? ` [${r.countryCount}国共现]` : "";
          lines.push(
            `${i + 1}. ${o.verdict_badge} [${o.ecpm_tier}·${o.country_zh}] **${kwZh}**${multiTxt} — ${o.total_score.toFixed(1)}分｜新包最高 ${o.max_vel_zh}｜${o.monetization_fit_zh.split("（")[0]}`
          );
          lines.push(`   判断：${o.advice}`);
        });
      }
      if (topHorses.length) {
        lines.push("");
        lines.push("**二、跨国同步起量黑马 Top 3**");
        topHorses.forEach((h, i) => {
          const pTxt = h.placements.slice(0, 4).map(p => `${p.country_zh}#${p.rank}`).join(" · ");
          lines.push(`${i + 1}. **${h.country_count}国** ${h.title}（${h.installs_str}）— ${pTxt}`);
        });
      }
      return lines.join("\n");
    }

    function csvCell(v) {
      return `"${String(v ?? "").replace(/"/g, '""')}"`;
    }

    function exportFilteredCsv(list) {
      if (!list.length) {
        showToast("当前筛选结果为空，无可导出数据");
        return;
      }
      const headers = [
        "日期", "大区", "eCPM梯队", "国家", "评估结论", "中文译意", "原关键词",
        "综合分", "热度分", "可切入分", "趋势分", "变现结构", "D7友好",
        "一年活新包", "半年活新包", "新包最高日均流速", "前5中小包", "前5巨头",
        "Google Trends", "风险预警", "词群数", "一句话判断", "Top1代表竞品", "Top1商店链接"
      ];
      const rows = list.map(o => {
        const top1 = (o.top_apps && o.top_apps[0]) ? o.top_apps[0] : {};
        return [
          DATA.meta.run_date, o.region_zh || "", o.ecpm_tier, o.country_zh, o.verdict_badge,
          o.zh_gloss || "", o.keyword, o.total_score, o.momentum_score, o.entry_score, o.trends_score,
          o.monetization_fit_zh, o.is_d7_friendly ? "是" : "否", o.active_new, o.active_fresh,
          o.max_vel_zh, o.small_top5, o.giants_top5, o.trends_label_zh, (o.risk_tags || []).join("；"),
          o.cluster_size, o.advice, top1.title || "", top1.play_url || "",
        ].map(csvCell).join(",");
      });
      const csv = "\uFEFF" + [headers.map(csvCell).join(","), ...rows].join("\r\n");
      const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `gplay_radar_${DATA.meta.run_date}.csv`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      showToast(`已导出 ${list.length} 条选品记录 CSV`);
    }

    function renderKpis() {
      const nonBrand = DATA.opportunities.filter(o => !o.is_brand);
      const goList = nonBrand.filter(o => o.verdict_key === "go");
      const d7Clean = nonBrand.filter(o => o.is_d7_friendly && !o.has_risk && o.verdict_key !== "stop");
      const fastest = [...nonBrand].sort((a, b) => b.max_vel - a.max_vel)[0];
      const tenPlus = DATA.cross_horses.filter(h => h.country_count >= 10).length;

      document.getElementById("metaSub").textContent =
        `${DATA.meta.region_count || 6} 大区 · ${DATA.meta.market_count} 国 · 更新于 ${DATA.meta.generated_at}`;

      document.getElementById("kpiStrip").innerHTML = `
        <div class="kpi-cell">
          <div class="kpi-left">
            <div class="kpi-label">优先深挖机会 (🟢)</div>
            <div class="kpi-sub">共验 ${nonBrand.length} 个词群</div>
          </div>
          <div class="kpi-value go">${goList.length}</div>
        </div>
        <div class="kpi-cell">
          <div class="kpi-left">
            <div class="kpi-label">D7 友好且无红线</div>
            <div class="kpi-sub">广告 / 广告+内购主导</div>
          </div>
          <div class="kpi-value accent">${d7Clean.length}</div>
        </div>
        <div class="kpi-cell">
          <div class="kpi-left">
            <div class="kpi-label">最快有效新包增速</div>
            <div class="kpi-sub">${fastest ? `[${esc(fastest.country_zh)}] ${esc(fastest.zh_gloss || fastest.keyword)}` : "-"}</div>
          </div>
          <div class="kpi-value">${fastest ? esc(fastest.max_vel_zh) : "-"}</div>
        </div>
        <div class="kpi-cell">
          <div class="kpi-left">
            <div class="kpi-label">跨国同步起量黑马</div>
            <div class="kpi-sub">${tenPlus} 款在 ≥10 国同时冲榜</div>
          </div>
          <div class="kpi-value">${DATA.meta.cross_horse_count}</div>
        </div>
      `;
    }

    function renderSpotlight() {
      const grid = document.getElementById("spotlightGrid");
      const btn = document.getElementById("btnToggleSpotlight");
      btn.textContent = state.spotlightCollapsed ? "▸ 展开推荐" : "▾ 收起推荐";
      grid.classList.toggle("hidden", state.spotlightCollapsed);
      if (state.spotlightCollapsed) return;

      const picks = getTop3Spotlight();
      if (!picks.length) {
        document.getElementById("spotlightSection").classList.add("hidden");
        return;
      }
      document.getElementById("spotlightSection").classList.remove("hidden");

      grid.innerHTML = picks.map((p, idx) => {
        const mon = shortMonLabel(p);
        const isSel = p.id === state.selectedId;
        const primaryTitle = p.zh_gloss || p.keyword;
        const subKw = p.zh_gloss ? `<span class="spot-kw">${esc(p.keyword)}</span>` : "";
        return `
          <div class="spot-card ${isSel ? "active" : ""}" data-id="${p.id}">
            <div class="spot-top">
              <span class="spot-market">#${idx + 1} · ${esc(p.ecpm_tier)} · ${esc(p.country_zh)}（${esc(p.region_zh)}）</span>
              <span class="spot-score">${p.total_score.toFixed(1)}</span>
            </div>
            <div class="spot-title">${esc(primaryTitle)}${subKw}</div>
            <div class="spot-meta">
              <span>新包峰值 <strong>${esc(p.max_vel_zh)}</strong></span>
              <span>· 活新包 <strong>${p.active_new}</strong> 款</span>
              <span>· ${esc(mon.text)}</span>
            </div>
          </div>
        `;
      }).join("");

      grid.querySelectorAll(".spot-card").forEach(card => {
        card.onclick = () => {
          const targetId = card.dataset.id;
          state.selectedId = targetId;
          // Ensure the picked item is visible if current filters hide it
          const visible = buildDisplayRows();
          const inList = visible.some(r => r.siblings.some(s => s.id === targetId));
          if (!inList) {
            state.verdictMode = "actionable";
            state.region = "ALL";
            state.tier = "ALL";
            state.country = "ALL";
            state.search = "";
            document.getElementById("globalSearch").value = "";
          }
          renderAll();
        };
      });
    }

    function renderFilters() {
      const nonBrand = DATA.opportunities.filter(o => !o.is_brand);
      const cntActionable = nonBrand.filter(o => o.verdict_key !== "stop").length;
      const cntGo = nonBrand.filter(o => o.verdict_key === "go").length;
      const cntD7 = nonBrand.filter(o => o.is_d7_friendly && !o.has_risk && o.verdict_key !== "stop").length;

      const vWrap = document.getElementById("verdictPills");
      const modes = [
        ["actionable", "⭐ 值得关注", cntActionable],
        ["go", "🟢 优先深挖", cntGo],
        ["d7clean", "💰 D7友好无红线", cntD7],
        ["all", "全部含红灯", nonBrand.length],
      ];
      vWrap.innerHTML =
        `<span class="filter-title">决策视角</span>` +
        modes.map(([k, lbl, c]) => `
          <button class="pill ${state.verdictMode === k ? "active" : ""}" data-vm="${k}">${lbl} <span class="cnt">${c}</span></button>
        `).join("") +
        `<span class="divider-v"></span>
         <button class="pill ${state.groupByKeyword ? "toggle-on" : ""}" id="togGroup" title="将多个国家出现的同一关键词合并为一行对比">🧩 同词聚合</button>
         <button class="pill ${state.showBrand ? "toggle-on" : ""}" id="togBrand">🏷️ 品牌词</button>
         <button class="ghost-btn" id="btnReset">↺ 重置</button>`;

      vWrap.querySelectorAll("button[data-vm]").forEach(btn => {
        btn.onclick = () => { state.verdictMode = btn.dataset.vm; renderAll(); };
      });
      document.getElementById("togGroup").onclick = () => { state.groupByKeyword = !state.groupByKeyword; renderAll(); };
      document.getElementById("togBrand").onclick = () => { state.showBrand = !state.showBrand; renderAll(); };
      document.getElementById("btnReset").onclick = () => {
        state.verdictMode = "actionable";
        state.groupByKeyword = true;
        state.showBrand = false;
        state.region = "ALL";
        state.tier = "ALL";
        state.country = "ALL";
        state.search = "";
        document.getElementById("globalSearch").value = "";
        renderAll();
      };

      // Region pills
      const regWrap = document.getElementById("regionPills");
      const regs = DATA.regions || [];
      regWrap.innerHTML = `<span class="filter-title">大区</span>
        <button class="pill ${state.region === "ALL" ? "active" : ""}" data-reg="ALL">全部</button>` +
        regs.map(r => `
          <button class="pill ${state.region === r.region ? "active" : ""}" data-reg="${esc(r.region)}">
            ${esc(r.region_zh)}${r.go_count > 0 ? `<span class="cnt">🟢${r.go_count}</span>` : ""}
          </button>
        `).join("");
      regWrap.querySelectorAll("button").forEach(btn => {
        btn.onclick = () => {
          state.region = btn.dataset.reg;
          state.country = "ALL";
          renderAll();
        };
      });

      // Tier pills
      const tierWrap = document.getElementById("tierPills");
      const tiers = [["ALL", "全梯队"], ["T1", "T1"], ["T2", "T2"], ["T3", "T3"]];
      tierWrap.innerHTML = tiers.map(([k, lbl]) => `
        <button class="pill ${state.tier === k ? "active" : ""}" data-tier="${k}">${lbl}</button>
      `).join("");
      tierWrap.querySelectorAll("button").forEach(btn => {
        btn.onclick = () => {
          state.tier = btn.dataset.tier;
          state.country = "ALL";
          renderAll();
        };
      });

      // Compact Country Dropdown (always available without creating a 25-pill wall!)
      const visibleMarkets = DATA.markets
        .filter(m => (state.region === "ALL" || m.region === state.region) && (state.tier === "ALL" || m.ecpm_tier === state.tier))
        .sort((a, b) => b.go_count - a.go_count || b.opp_count - a.opp_count);

      const cSel = document.getElementById("countrySelect");
      cSel.innerHTML =
        `<option value="ALL">🌍 全部国家 (${visibleMarkets.length}国)</option>` +
        visibleMarkets.map(m => {
          const goTag = m.go_count > 0 ? ` 🟢${m.go_count}` : "";
          return `<option value="${m.country}" ${state.country === m.country ? "selected" : ""}>[${m.ecpm_tier}] ${esc(m.country_zh)}${goTag} (${m.opp_count}词)</option>`;
        }).join("");
      cSel.onchange = () => {
        state.country = cSel.value;
        renderAll();
      };

      // Contextual Country Pills Row: ONLY expand inline when a single region is active (1-6 countries)
      const cRow = document.getElementById("countryPillsRow");
      const cWrap = document.getElementById("countryPills");
      if (state.region !== "ALL" && visibleMarkets.length > 1) {
        cRow.classList.remove("hidden");
        cWrap.innerHTML = `<span class="filter-title">细分国家</span>
          <button class="pill ${state.country === "ALL" ? "active" : ""}" data-c="ALL">本大区全部 (${visibleMarkets.length}国)</button>` +
          visibleMarkets.map(m => `
            <button class="pill ${state.country === m.country ? "active" : ""}" data-c="${m.country}">
              ${esc(m.country_zh)} <span class="cnt">${m.go_count > 0 ? "🟢" + m.go_count : m.opp_count}</span>
            </button>
          `).join("");
        cWrap.querySelectorAll("button").forEach(btn => {
          btn.onclick = () => { state.country = btn.dataset.c; renderAll(); };
        });
      } else {
        cRow.classList.add("hidden");
      }
    }

    function renderQuadrant(rows) {
      const wrap = document.getElementById("quadrantWrap");
      const toggleBtn = document.getElementById("btnToggleQuadrant");
      toggleBtn.textContent = state.quadrantCollapsed ? "▸ 展开" : "▾ 收起";
      wrap.classList.toggle("hidden", state.quadrantCollapsed);
      if (state.quadrantCollapsed) return;

      const svg = document.getElementById("quadrantSvg");
      const tooltip = document.getElementById("qTooltip");
      const W = 760, H = 270;
      const pad = { top: 20, right: 24, bottom: 34, left: 46 };
      const pw = W - pad.left - pad.right;
      const ph = H - pad.top - pad.bottom;

      const xScale = v => pad.left + (Math.min(45, Math.max(0, v)) / 45) * pw;
      const yScale = v => pad.top + ph - (Math.min(55, Math.max(0, v)) / 55) * ph;

      const goldX = xScale(20);
      const goldY = yScale(30);

      let out = `
        <defs>
          <pattern id="goldHatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <line x1="0" y1="0" x2="0" y2="8" stroke="#0C7A5B" stroke-opacity="0.14" stroke-width="2" />
          </pattern>
        </defs>
        <rect x="${goldX}" y="${pad.top}" width="${W - pad.right - goldX}" height="${goldY - pad.top}" fill="#E2F4ED" fill-opacity="0.48" />
        <rect x="${goldX}" y="${pad.top}" width="${W - pad.right - goldX}" height="${goldY - pad.top}" fill="url(#goldHatch)" />
        <text x="${W - pad.right - 8}" y="${pad.top + 15}" text-anchor="end" font-size="11" font-weight="700" fill="#0C7A5B">★ 黄金决策区（高热 + 易切入）</text>
      `;

      [0, 15, 20, 30, 45].forEach(xVal => {
        const x = xScale(xVal);
        const dashed = xVal === 20 ? 'stroke-dasharray="4 3" stroke="#0C7A5B" stroke-opacity="0.5"' : 'stroke="#E0D9CA"';
        out += `<line x1="${x}" y1="${pad.top}" x2="${x}" y2="${H - pad.bottom}" ${dashed} stroke-width="1" />`;
        out += `<text x="${x}" y="${H - pad.bottom + 14}" text-anchor="middle" font-size="10" fill="#837D71" font-family="monospace">${xVal}</text>`;
      });
      [0, 15, 30, 45, 55].forEach(yVal => {
        const y = yScale(yVal);
        const dashed = yVal === 30 ? 'stroke-dasharray="4 3" stroke="#0C7A5B" stroke-opacity="0.5"' : 'stroke="#E0D9CA"';
        out += `<line x1="${pad.left}" y1="${y}" x2="${W - pad.right}" y2="${y}" ${dashed} stroke-width="1" />`;
        out += `<text x="${pad.left - 8}" y="${y + 3}" text-anchor="end" font-size="10" fill="#837D71" font-family="monospace">${yVal}</text>`;
      });

      out += `<text x="${pad.left + pw / 2}" y="${H - 5}" text-anchor="middle" font-size="10.5" font-weight="700" fill="#4E4A42">竞争可切入度 Entry (0–45) → 越右越容易进前排</text>`;
      out += `<text x="13" y="${pad.top + ph / 2}" text-anchor="middle" font-size="10.5" font-weight="700" fill="#4E4A42" transform="rotate(-90 13 ${pad.top + ph / 2})">热度 + 趋势 →</text>`;

      // Compute positions first
      const nodes = rows.map((r, i) => {
        const o = r.primary;
        const jx = ((i * 19) % 9 - 4) * 0.32;
        const jy = ((i * 13) % 9 - 4) * 0.32;
        const cx = xScale(o.entry_score + jx);
        const cy = yScale(o.heat_score + jy);
        const rad = Math.max(5.5, Math.min(14.5, 5 + Math.sqrt(o.cluster_size + (r.countryCount - 1) * 2) * 1.9));
        return { r, o, cx, cy, rad, isSel: o.id === state.selectedId };
      });

      // Draw bubbles (selected on top)
      const ordered = [...nodes].sort((a, b) => (a.isSel ? 1 : b.isSel ? -1 : a.o.total_score - b.o.total_score));
      ordered.forEach(n => {
        const col = bubbleColor(n.o);
        if (n.isSel) {
          out += `<circle cx="${n.cx}" cy="${n.cy}" r="${n.rad + 4.5}" fill="none" stroke="#D94E28" stroke-width="2" />`;
        }
        out += `<circle class="q-bubble" data-id="${n.o.id}" cx="${n.cx}" cy="${n.cy}" r="${n.rad}" fill="${col}" fill-opacity="${n.isSel ? 0.96 : 0.72}" stroke="${n.isSel ? '#171614' : '#FDFCF9'}" stroke-width="${n.isSel ? 2 : 1.2}" />`;
      });

      // Anti-overlap greedy placement for Selected + Top 10 high-value labels
      const labelTargets = [...nodes]
        .sort((a, b) => (a.isSel ? -1 : b.isSel ? 1 : b.o.total_score - a.o.total_score))
        .slice(0, 12);
      const placedBoxes = [];

      function overlaps(box) {
        return placedBoxes.some(b => !(box.x2 < b.x1 || box.x1 > b.x2 || box.y2 < b.y1 || box.y1 > b.y2));
      }

      labelTargets.forEach(n => {
        if (!n.isSel && n.o.verdict_key === "stop") return;
        const rawLbl = n.o.zh_gloss || n.o.keyword;
        const shortLbl = rawLbl.length > 8 ? rawLbl.slice(0, 8) + "…" : rawLbl;
        const estW = shortLbl.length * 9.2 + 8;
        const estH = 14;
        const candidates = [
          { x: n.cx, y: n.cy - n.rad - 5, anchor: "middle", x1: n.cx - estW / 2, y1: n.cy - n.rad - 5 - estH, x2: n.cx + estW / 2, y2: n.cy - n.rad - 3 },
          { x: n.cx, y: n.cy + n.rad + 12, anchor: "middle", x1: n.cx - estW / 2, y1: n.cy + n.rad + 1, x2: n.cx + estW / 2, y2: n.cy + n.rad + 14 },
          { x: n.cx + n.rad + 5, y: n.cy + 3, anchor: "start", x1: n.cx + n.rad + 3, y1: n.cy - 8, x2: n.cx + n.rad + 5 + estW, y2: n.cy + 6 },
        ];
        const chosen = candidates.find(c =>
          c.x1 >= pad.left && c.x2 <= W - pad.right && c.y1 >= pad.top && c.y2 <= H - pad.bottom && !overlaps(c)
        );
        if (chosen || n.isSel) {
          const c = chosen || candidates[0];
          placedBoxes.push(c);
          out += `<text x="${c.x}" y="${c.y}" text-anchor="${c.anchor}" font-size="10.5" font-weight="${n.isSel ? '800' : '600'}" fill="${n.isSel ? '#D94E28' : '#171614'}" stroke="#FDFCF9" stroke-width="3" paint-order="stroke" pointer-events="none">${esc(shortLbl)}</text>`;
        }
      });

      svg.innerHTML = out;

      svg.querySelectorAll(".q-bubble").forEach(el => {
        const node = nodes.find(x => x.o.id === el.dataset.id);
        if (!node) return;
        const item = node.o;
        el.addEventListener("mouseenter", ev => {
          const rect = svg.parentElement.getBoundingClientRect();
          const titleLine = item.zh_gloss ? `${item.zh_gloss}（${item.keyword}）` : item.keyword;
          const multiLine = node.r.countryCount > 1 ? ` · 共 ${node.r.countryCount} 国出现` : "";
          tooltip.style.display = "block";
          tooltip.innerHTML = `
            <div style="font-weight:700;margin-bottom:2px;">[${esc(item.country_zh)}] ${esc(titleLine)}</div>
            <div style="opacity:0.88;margin-bottom:3px;">${esc(item.verdict_badge)}${multiLine}</div>
            <div style="font-family:monospace;font-size:11px;">总分 ${item.total_score} (热${item.momentum_score} / 入${item.entry_score} / 趋${item.trends_score})</div>
            <div style="font-size:11px;margin-top:2px;">新包峰值 ${esc(item.max_vel_zh)} · ${esc(shortMonLabel(item).text)}</div>
          `;
          const x = Math.min(rect.width - 280, Math.max(8, ev.clientX - rect.left + 12));
          const y = Math.max(8, ev.clientY - rect.top - 78);
          tooltip.style.left = x + "px";
          tooltip.style.top = y + "px";
        });
        el.addEventListener("mouseleave", () => { tooltip.style.display = "none"; });
        el.addEventListener("click", () => {
          state.selectedId = item.id;
          renderMatrix();
        });
      });
    }

    function renderSparklineSvg(points, color) {
      const W = 280, H = 52, pad = 5;
      const vals = points.map(p => p.v);
      const maxV = Math.max(...vals, 10);
      const minV = Math.min(...vals, 0);
      const span = Math.max(maxV - minV, 1);
      const coords = points.map((p, idx) => {
        const x = pad + (idx / (points.length - 1)) * (W - pad * 2);
        const y = H - pad - ((p.v - minV) / span) * (H - pad * 2);
        return [x.toFixed(1), y.toFixed(1)];
      });
      const poly = coords.map(c => c.join(",")).join(" ");
      const area = `${pad},${H - pad} ${poly} ${W - pad},${H - pad}`;
      return `
        <svg viewBox="0 0 ${W} ${H}" style="width:100%;height:52px;display:block;">
          <polygon points="${area}" fill="${color}" fill-opacity="0.13" />
          <polyline points="${poly}" fill="none" stroke="${color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" />
          <circle cx="${coords[coords.length - 1][0]}" cy="${coords[coords.length - 1][1]}" r="3" fill="${color}" />
        </svg>
        <div style="display:flex;justify-content:space-between;font-size:10px;color:var(--ink-3);font-family:monospace;margin-top:2px;">
          <span>${esc(points[0].t || "")}</span><span>峰值 ${maxV}</span><span>${esc(points[points.length - 1].t || "")}</span>
        </div>
      `;
    }

    function renderInspector(rowObj) {
      const panel = document.getElementById("inspectorPanel");
      if (!rowObj || !rowObj.primary) {
        panel.innerHTML = `<div class="empty-state">当前筛选条件下暂无机会词，请切换视角或放宽筛选条件。</div>`;
        return;
      }
      const item = rowObj.primary;
      const siblings = rowObj.siblings || [item];
      const adsPct = item.mon_known > 0 ? Math.round((item.ads_apps / item.mon_known) * 100) : 0;
      const iapPct = item.mon_known > 0 ? Math.round((item.iap_apps / item.mon_known) * 100) : 0;
      const maxTopVel = Math.max(...item.top_apps.map(a => a.daily_installs || 0), 1);

      // Multi-country switcher bar when grouped across >=2 countries
      const switcherHtml = siblings.length > 1
        ? `<div class="country-switcher">
             <span class="cs-label">🌍 ${siblings.length}国同词对比：</span>
             ${siblings.map(s => `
               <button class="cs-btn ${s.id === item.id ? "active" : ""}" data-sib="${s.id}">
                 ${esc(s.country_zh)} ${s.total_score.toFixed(0)}
               </button>
             `).join("")}
           </div>`
        : "";

      const compHtml = item.top_apps.length
        ? item.top_apps.map(a => {
            const velPct = Math.max(4, Math.round(((a.daily_installs || 0) / maxTopVel) * 100));
            const ageCls = a.age_days != null && a.age_days <= 180 ? "age-fresh" : (a.age_days != null && a.age_days <= 365 ? "age-new" : "age-old");
            const ageTxt = a.age_days != null ? (a.age_days <= 365 ? `${a.age_days}天新包` : `${Math.round(a.age_days / 365 * 10) / 10}年老包`) : "上线未知";
            return `
              <div class="comp-item">
                <div class="comp-head">
                  <div>
                    <a class="comp-title" href="${esc(a.play_url)}" target="_blank" rel="noopener">#${a.rank} ${esc(a.title)} ↗</a>
                    <div class="comp-dev">${esc(a.developer)} · ${esc(a.released)}</div>
                  </div>
                  <span class="age-tag ${ageCls}">${ageTxt}</span>
                </div>
                <div class="vel-bar-wrap">
                  <span class="mono" style="min-width:60px;font-weight:700;">${esc(a.vel_zh)}</span>
                  <div class="vel-track"><div class="vel-fill" style="width:${velPct}%"></div></div>
                  <span class="mono" style="color:var(--ink-3)">累计 ${esc(a.installs_zh)}</span>
                </div>
                <div class="comp-stats">
                  <span class="badge ${a.contains_ads ? 'go' : (a.offers_iap ? 'sub' : 'brand')}">${esc(a.mon_zh)}</span>
                  <span class="mono" style="color:var(--ink-2)">${a.score != null ? a.score + "★" : "暂无评分"}</span>
                </div>
              </div>
            `;
          }).join("")
        : `<div class="empty-state" style="padding:14px;">暂无 SERP 竞品记录</div>`;

      const riskHtml = item.risk_tags.length
        ? `<div class="risk-strip" style="margin-top:7px;">${item.risk_tags.map(r => `<span class="risk-badge">${esc(r)}</span>`).join("")}</div>`
        : "";

      // Smart collapsible Trends block: full sparkline only when >=2 real data points exist
      const trendsHtml = (item.trends_series && item.trends_series.length >= 2)
        ? `<div>
             <div class="section-kicker"><span>Google Trends 近 14 日走势</span><span>${esc(item.trends_label_zh)}</span></div>
             <div class="spark-box">${renderSparklineSvg(item.trends_series, "#2457A6")}</div>
           </div>`
        : `<div class="trends-inline">
             <span>Google Trends 外部热度</span>
             <strong>${esc(item.trends_label_zh)}（未影响站内排名）</strong>
           </div>`;

      const mainTitle = item.zh_gloss || item.keyword;
      const subTitle = item.zh_gloss ? `${item.keyword} · ${item.sources_zh}` : item.sources_zh;

      panel.innerHTML = `
        ${switcherHtml}
        <div class="insp-top">
          <div class="insp-meta">
            <div style="display:flex;gap:5px;align-items:center;flex-wrap:wrap;">
              <span class="badge tier">${esc(item.ecpm_tier)} · ${esc(item.country_zh)} · ${esc(item.region_zh)}</span>
              <span class="badge ${item.verdict_key}">${esc(item.verdict_badge)}</span>
              ${item.is_new_in_suggest ? '<span class="badge go">🆕 新冒头</span>' : ''}
            </div>
            <button class="action-btn primary" id="btnCopyPitch">📋 复制一页立项卡</button>
          </div>
          <div class="insp-kw">${esc(mainTitle)}</div>
          <div class="insp-gloss">${esc(subTitle)}</div>

          <div class="advice-box">
            <strong>⚡ 立项判断：</strong>${esc(item.advice)}
          </div>

          <div class="insp-score-row">
            <div class="insp-big-score">${item.total_score.toFixed(1)}<small>/100</small></div>
            <div class="sub-bars">
              <div class="bar-line"><span>热度</span><div class="bar-track"><div class="bar-fill ms-m" style="width:${Math.min(100, (item.momentum_score / 40) * 100)}%"></div></div><span class="mono">${item.momentum_score}/40</span></div>
              <div class="bar-line"><span>可切入</span><div class="bar-track"><div class="bar-fill ms-e" style="width:${Math.min(100, (item.entry_score / 45) * 100)}%"></div></div><span class="mono">${item.entry_score}/45</span></div>
              <div class="bar-line"><span>趋势</span><div class="bar-track"><div class="bar-fill ms-t" style="width:${Math.min(100, (item.trends_score / 15) * 100)}%"></div></div><span class="mono">${item.trends_score}/15</span></div>
            </div>
          </div>
        </div>

        <div class="insp-body">
          <div class="stat-trio">
            <div class="stat-mini">
              <div class="stat-mini-lbl">一年活新包</div>
              <div class="stat-mini-val" style="color:${item.active_new >= 2 ? 'var(--go)' : 'var(--ink)'}">${item.active_new} <span style="font-size:11px;font-weight:500;color:var(--ink-3)">(半年${item.active_fresh})</span></div>
            </div>
            <div class="stat-mini">
              <div class="stat-mini-lbl">新包峰值流速</div>
              <div class="stat-mini-val" style="color:${item.max_vel >= 1000 ? 'var(--go)' : 'var(--ink)'}">${esc(item.max_vel_zh)}</div>
            </div>
            <div class="stat-mini">
              <div class="stat-mini-lbl">前5中小包 / 巨头</div>
              <div class="stat-mini-val">${item.small_top5}/5 <span style="font-size:11px;font-weight:500;color:var(--ink-3)">· 巨头${item.giants_top5}</span></div>
            </div>
          </div>

          <div>
            <div class="section-kicker"><span>变现结构（${esc(item.monetization_fit_zh)}）</span></div>
            <div class="mon-grid">
              <div class="mon-card">
                <div class="mon-card-top"><span>含广告</span><span class="mono" style="color:var(--go)">${item.mon_known ? item.ads_apps + '/' + item.mon_known + ' (' + adsPct + '%)' : '待补齐'}</span></div>
                <div class="bar-track"><div class="bar-fill" style="width:${adsPct}%;background:var(--go)"></div></div>
              </div>
              <div class="mon-card">
                <div class="mon-card-top"><span>含内购</span><span class="mono" style="color:var(--sub)">${item.mon_known ? item.iap_apps + '/' + item.mon_known + ' (' + iapPct + '%)' : '待补齐'}</span></div>
                <div class="bar-track"><div class="bar-fill" style="width:${iapPct}%;background:var(--sub)"></div></div>
              </div>
            </div>
            ${riskHtml}
          </div>

          ${trendsHtml}

          <div>
            <div class="section-kicker"><span>搜索前 5 竞品实战拆解</span><span>日均流速直观对比</span></div>
            <div class="comp-list">${compHtml}</div>
          </div>

          ${item.cluster_variants.length ? `
          <div>
            <div class="section-kicker"><span>同词群合并变体（共 ${item.cluster_size} 词）</span></div>
            <div class="variant-chips">${item.cluster_variants.map(v => `<span class="v-chip">${esc(v)}</span>`).join("")}</div>
          </div>` : ""}
        </div>
      `;

      const pitchBtn = document.getElementById("btnCopyPitch");
      if (pitchBtn) {
        pitchBtn.onclick = () => {
          copyText(buildOnePagePitchCard(item), `已复制「${item.zh_gloss || item.keyword}」一页立项汇报卡`);
        };
      }

      panel.querySelectorAll(".cs-btn").forEach(btn => {
        btn.onclick = () => {
          state.selectedId = btn.dataset.sib;
          renderMatrix();
        };
      });
    }

    function renderSignalCell(o) {
      const lines = [];
      if (o.trends_label_zh && !NOISE_TRENDS.has(o.trends_label_zh)) {
        const isUp = o.trends_label_zh.includes("上升") || o.trends_label_zh.includes("飙升");
        const isDown = o.trends_label_zh.includes("回落");
        const cls = isUp ? "sig-up" : (isDown ? "sig-down" : "");
        const icon = isUp ? "📈 " : (isDown ? "📉 " : "");
        lines.push(`<div class="${cls}">${icon}${esc(o.trends_label_zh)}</div>`);
      }
      if (o.risk_tags && o.risk_tags.length) {
        lines.push(`<div class="sig-risk">${esc(o.risk_tags[0])}</div>`);
      }
      if (!lines.length) {
        return `<span class="sig-muted">—</span>`;
      }
      return lines.join("");
    }

    function renderMatrix() {
      const rows = buildDisplayRows();
      const totalRaw = getBaseFilteredOpps().length;
      const labelText = state.groupByKeyword && state.country === "ALL" && rows.length < totalRaw
        ? `显示 ${rows.length} 个独立机会方向（聚合自 ${totalRaw} 条国别记录）`
        : `当前命中 ${rows.length} 条记录`;
      document.getElementById("filterCountLabel").textContent = labelText;

      if (!rows.length) {
        state.selectedId = null;
      } else if (!rows.some(r => r.primary.id === state.selectedId)) {
        state.selectedId = rows[0].primary.id;
      }

      renderSpotlight();
      renderQuadrant(rows);

      const tbody = document.getElementById("oppTableBody");
      if (!rows.length) {
        tbody.innerHTML = `<tr><td colspan="5" class="empty-state">当前筛选条件下暂无符合的词，可点击「重置」或切换至「全部含红灯」。</td></tr>`;
        renderInspector(null);
        return;
      }

      tbody.innerHTML = rows.map(r => {
        const o = r.primary;
        const selCls = o.id === state.selectedId ? "selected" : "";
        const mon = shortMonLabel(o);
        const primaryTitle = o.zh_gloss || o.keyword;
        const multiChip = r.countryCount > 1
          ? `<span class="multi-chip">🌍 ${r.countryCount}国${r.countryCount <= 3 ? "：" + r.siblings.map(s => s.country_zh).join("·") : ""}</span>`
          : "";
        return `
          <tr class="opp-row v-${o.verdict_key} ${selCls}" data-id="${o.id}">
            <td>
              <div class="score-box">
                <span class="score-pill ${o.verdict_key}">${o.total_score.toFixed(1)}</span>
                <div class="mini-stack" title="热 ${o.momentum_score} / 入 ${o.entry_score} / 趋 ${o.trends_score}">
                  <span class="ms-m" style="width:${Math.round(o.momentum_score)}%"></span>
                  <span class="ms-e" style="width:${Math.round(o.entry_score)}%"></span>
                  <span class="ms-t" style="width:${Math.round(o.trends_score)}%"></span>
                </div>
              </div>
            </td>
            <td>
              <div class="kw-primary">
                <span>${esc(primaryTitle)}</span>
                ${multiChip}
                ${o.is_new_in_suggest ? `<span class="badge go" style="font-size:10px;padding:1px 5px;">🆕 新</span>` : ""}
              </div>
              <div class="kw-raw">
                ${o.zh_gloss ? `<span>${esc(o.keyword)}</span>` : ""}
                ${o.cluster_size > 1 ? `<span class="cluster-chip">+${o.cluster_size - 1}同义词</span>` : ""}
              </div>
            </td>
            <td>
              <div class="mkt-main">${esc(o.country_zh)}</div>
              <div class="mkt-sub">${esc(o.ecpm_tier)} · ${esc(o.region_zh)}</div>
            </td>
            <td>
              <div class="vel-main ${o.max_vel >= 1000 ? 'fast' : ''}">
                ${esc(o.max_vel_zh)} <span style="font-weight:500;color:var(--ink-3);font-size:11px;">· 活新包 ${o.active_new}</span>
              </div>
              <div class="mon-sub ${mon.cls}">${esc(mon.text)}</div>
            </td>
            <td class="signal-cell">${renderSignalCell(o)}</td>
          </tr>
        `;
      }).join("");

      tbody.querySelectorAll("tr.opp-row").forEach(tr => {
        tr.onclick = () => {
          state.selectedId = tr.dataset.id;
          renderMatrix();
        };
      });

      const activeRow = rows.find(r => r.primary.id === state.selectedId) || rows[0];
      renderInspector(activeRow);
    }

    function renderHorses() {
      const cats = Array.from(new Set(DATA.cross_horses.flatMap(h => h.categories))).sort();
      const catWrap = document.getElementById("horseCategoryPills");
      catWrap.innerHTML = `<span class="filter-title">品类</span>
        <button class="pill ${state.horseCat === "ALL" ? "active" : ""}" data-cat="ALL">全部</button>` +
        cats.map(c => `<button class="pill ${state.horseCat === c ? "active" : ""}" data-cat="${esc(c)}">${esc(c)}</button>`).join("");
      catWrap.querySelectorAll("button").forEach(btn => {
        btn.onclick = () => { state.horseCat = btn.dataset.cat; renderHorses(); };
      });

      const q = state.search.trim().toLowerCase();
      const list = DATA.cross_horses.filter(h => {
        if (h.country_count < state.horseMin) return false;
        if (state.horseCat !== "ALL" && !h.categories.includes(state.horseCat)) return false;
        if (state.horseColl !== "ALL" && !h.collections.includes(state.horseColl)) return false;
        if (q && !`${h.title} ${h.developer} ${h.categories.join(" ")}`.toLowerCase().includes(q)) return false;
        return true;
      });

      document.getElementById("horseCountLabel").textContent = `命中 ${list.length} 款跨国黑马应用`;
      const tbody = document.getElementById("horseTableBody");
      if (!list.length) {
        tbody.innerHTML = `<tr><td colspan="5" class="empty-state">暂无匹配的跨国黑马应用。</td></tr>`;
        return;
      }
      tbody.innerHTML = list.map(h => `
        <tr>
          <td><span class="badge ${h.country_count >= 10 ? 'go' : 'warn'} mono">${h.country_count} 国</span></td>
          <td>
            <a class="comp-title" href="${esc(h.play_url)}" target="_blank" rel="noopener">${esc(h.title)} ↗</a>
            <div class="comp-dev">${esc(h.developer)} · ${esc(h.app_id)}</div>
          </td>
          <td class="mono">${esc(h.installs_str)}</td>
          <td>${h.categories.map(c => `<span class="badge tier">${esc(c)}</span>`).join(" ")}</td>
          <td>${h.placements.slice(0, 8).map(p => `<span class="place-pill">${esc(p.country_zh)} ${esc(p.collection)}#${p.rank}</span>`).join("")}${h.placements.length > 8 ? `<span class="place-pill">+${h.placements.length - 8}国</span>` : ""}</td>
        </tr>
      `).join("");
    }

    function renderWeekly() {
      const wSel = document.getElementById("weeklyCountrySelect");
      wSel.innerHTML = `<option value="ALL">全部国家 (${DATA.markets.length}国)</option>` +
        DATA.markets.map(m => `<option value="${m.country}" ${state.weeklyCountry === m.country ? "selected" : ""}>[${m.ecpm_tier}] ${esc(m.country_zh)}</option>`).join("");
      wSel.onchange = () => { state.weeklyCountry = wSel.value; renderWeekly(); };

      document.getElementById("weeklyMultiDay").classList.toggle("toggle-on", state.weeklyMultiDay);
      document.getElementById("weeklyD7Only").classList.toggle("toggle-on", state.weeklyD7Only);

      const q = state.search.trim().toLowerCase();
      const list = DATA.weekly.filter(r => {
        if (state.weeklyCountry !== "ALL" && r.country !== state.weeklyCountry) return false;
        if (state.weeklyMultiDay && r.days_seen < 2) return false;
        if (state.weeklyD7Only && !r.is_d7_friendly) return false;
        if (q && !`${r.keyword} ${r.zh_gloss} ${r.country_zh}`.toLowerCase().includes(q)) return false;
        return true;
      });

      document.getElementById("weeklyCountLabel").textContent = `共追踪 ${list.length} 个词（优先连续多天上榜）`;
      const tbody = document.getElementById("weeklyTableBody");
      if (!list.length) {
        tbody.innerHTML = `<tr><td colspan="7" class="empty-state">暂无匹配的历史记录。</td></tr>`;
        return;
      }

      tbody.innerHTML = list.map(r => {
        const pts = r.daily_points.map(p => ({ t: p.d, v: p.s }));
        let spark = `<span class="mono" style="font-size:11px;color:var(--ink-3)">单日 ${r.avg_score}</span>`;
        if (pts.length >= 2) {
          const W = 110, H = 24, pad = 3;
          const coords = pts.map((p, idx) => {
            const x = pad + (idx / (pts.length - 1)) * (W - pad * 2);
            const y = H - pad - (Math.min(100, Math.max(0, p.v)) / 100) * (H - pad * 2);
            return `${x.toFixed(1)},${y.toFixed(1)}`;
          }).join(" ");
          spark = `<svg viewBox="0 0 ${W} ${H}" style="width:110px;height:24px;display:block;"><polyline points="${coords}" fill="none" stroke="#0C7A5B" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
        }
        return `
          <tr>
            <td><span class="score-pill ${r.verdict_key}">${r.weekly_score.toFixed(1)}</span></td>
            <td><div class="mkt-main">${esc(r.country_zh)}</div><div class="mkt-sub">${esc(r.ecpm_tier)}</div></td>
            <td>
              <div class="kw-primary">${esc(r.zh_gloss || r.keyword)}</div>
              ${r.zh_gloss ? `<div class="kw-raw">${esc(r.keyword)}</div>` : ""}
            </td>
            <td class="mono"><span class="badge ${r.days_seen >= 2 ? 'go' : 'brand'}">${r.days_seen}/${r.total_days} 天</span></td>
            <td>${spark}</td>
            <td class="mono">${r.avg_score} / ${r.max_score}</td>
            <td><span class="badge ${r.is_d7_friendly ? 'go' : 'brand'}">${esc(r.monetization_fit_zh.split("（")[0])}</span></td>
          </tr>
        `;
      }).join("");
    }

    function renderAll() {
      renderFilters();
      if (state.tab === "matrix") renderMatrix();
      else if (state.tab === "horses") renderHorses();
      else renderWeekly();
    }

    // Bind global controls
    document.querySelectorAll(".tab-btn").forEach(btn => {
      btn.onclick = () => {
        state.tab = btn.dataset.tab;
        document.querySelectorAll(".tab-btn").forEach(b => b.classList.toggle("active", b === btn));
        ["matrix", "horses", "weekly"].forEach(t => {
          document.getElementById(`tab-${t}`).classList.toggle("hidden", state.tab !== t);
        });
        renderAll();
      };
    });

    document.getElementById("sortSelect").onchange = e => { state.sortBy = e.target.value; renderMatrix(); };
    document.getElementById("btnToggleSpotlight").onclick = () => { state.spotlightCollapsed = !state.spotlightCollapsed; renderSpotlight(); };
    document.getElementById("btnToggleQuadrant").onclick = () => { state.quadrantCollapsed = !state.quadrantCollapsed; renderQuadrant(buildDisplayRows()); };

    document.getElementById("btnCopyBrief").onclick = () => {
      copyText(buildMorningBrief(buildDisplayRows()), "已复制当前筛选 Top 5 晨会汇报摘要");
    };

    document.getElementById("btnExportCsv").onclick = () => {
      exportFilteredCsv(getBaseFilteredOpps());
    };

    document.getElementById("globalSearch").addEventListener("input", e => {
      state.search = e.target.value;
      renderAll();
    });

    document.querySelectorAll("#horseMinCountries button").forEach(btn => {
      btn.onclick = () => {
        state.horseMin = Number(btn.dataset.min);
        document.querySelectorAll("#horseMinCountries button").forEach(b => b.classList.toggle("active", b === btn));
        renderHorses();
      };
    });

    document.querySelectorAll("#horseCollPills button").forEach(btn => {
      btn.onclick = () => {
        state.horseColl = btn.dataset.coll;
        document.querySelectorAll("#horseCollPills button").forEach(b => b.classList.toggle("active", b === btn));
        renderHorses();
      };
    });

    document.getElementById("weeklyMultiDay").onclick = () => { state.weeklyMultiDay = !state.weeklyMultiDay; renderWeekly(); };
    document.getElementById("weeklyD7Only").onclick = () => { state.weeklyD7Only = !state.weeklyD7Only; renderWeekly(); };

    // Keyboard shortcuts: '/' focuses search, ArrowUp/ArrowDown navigate table rows
    document.addEventListener("keydown", e => {
      if (e.key === "/" && document.activeElement.tagName !== "INPUT") {
        e.preventDefault();
        document.getElementById("globalSearch").focus();
        return;
      }
      if (state.tab === "matrix" && document.activeElement.tagName !== "INPUT" && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
        const rows = buildDisplayRows();
        if (!rows.length) return;
        const idx = rows.findIndex(r => r.primary.id === state.selectedId);
        const nextIdx = e.key === "ArrowDown" ? Math.min(rows.length - 1, idx + 1) : Math.max(0, idx - 1);
        if (nextIdx !== idx) {
          e.preventDefault();
          state.selectedId = rows[nextIdx].primary.id;
          renderMatrix();
        }
      }
    });

    renderKpis();
    renderAll();
  })();
  </script>
</body>
</html>
"""


def render_html_dashboard(
    *,
    run_date: str,
    markets_map: dict[str, MarketConfig],
    scores_all: list[KeywordScoreRecord],
    dark_horses_by_market: dict[str, list[DarkHorseApp]],
    trends_all: dict[tuple[str, str], TrendsRecord] | None = None,
    weekly_scores: list[KeywordScoreRecord] | None = None,
) -> str:
    """Render a zero-dependency, self-contained Chinese interactive HTML decision dashboard."""
    payload = build_dashboard_payload(
        run_date=run_date,
        markets_map=markets_map,
        scores_all=scores_all,
        dark_horses_by_market=dark_horses_by_market,
        trends_all=trends_all,
        weekly_scores=weekly_scores,
    )
    safe_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    return _HTML_TEMPLATE.replace("__RUN_DATE__", run_date).replace("__PAYLOAD_JSON__", safe_json)
