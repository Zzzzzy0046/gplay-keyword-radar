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
                "zh_gloss": str(s.signals.get("zh_gloss") or ""),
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
        zh_gloss = next((i.signals.get("zh_gloss", "") for i in reversed(items) if i.signals.get("zh_gloss")), "")
        mon_raw = str(latest.signals.get("monetization_fit") or "待补齐")
        tier_code = market_ecpm_tier(country, markets_map)
        weekly_rows.append(
            {
                "country": country,
                "country_zh": country_short_zh(country),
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
    --bg: #F4F1EA;
    --bg-dot: #DDD7C9;
    --surface: #FDFCF8;
    --surface-2: #EDE8DC;
    --surface-hover: #F7F3E8;
    --border: #DCD5C6;
    --border-strong: #BEB5A2;
    --ink: #171614;
    --ink-2: #524E46;
    --ink-3: #868074;
    --accent: #D94E28;
    --accent-soft: #FCECE7;
    --go: #0C7A5B;
    --go-bg: #E3F4EE;
    --warn: #AD6408;
    --warn-bg: #FDF2DC;
    --stop: #BF3628;
    --stop-bg: #FCE9E6;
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
    background-image: radial-gradient(var(--bg-dot) 1px, transparent 1px);
    background-size: 20px 20px;
    line-height: 1.5;
    -webkit-font-smoothing: antialiased;
  }

  /* Masthead */
  .masthead {
    position: sticky;
    top: 0;
    z-index: 40;
    background: rgba(253, 252, 248, 0.94);
    backdrop-filter: blur(10px);
    border-bottom: 1.5px solid var(--ink);
    padding: 12px 24px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    flex-wrap: wrap;
  }

  .brand {
    display: flex;
    align-items: baseline;
    gap: 12px;
  }

  .brand-title {
    font-family: var(--font-serif);
    font-size: 20px;
    font-weight: 800;
    letter-spacing: -0.02em;
    color: var(--ink);
  }

  .brand-date {
    font-family: var(--font-mono);
    font-size: 12px;
    font-weight: 600;
    padding: 2px 8px;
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
    gap: 8px;
    flex-wrap: wrap;
  }

  .tab-btn {
    border: 1px solid var(--border-strong);
    background: var(--surface);
    color: var(--ink-2);
    font-family: var(--font-sans);
    font-size: 13px;
    font-weight: 600;
    padding: 7px 14px;
    border-radius: 4px;
    cursor: pointer;
    transition: all 0.14s ease;
  }

  .tab-btn:hover {
    border-color: var(--ink);
    color: var(--ink);
  }

  .tab-btn.active {
    background: var(--ink);
    color: var(--surface);
    border-color: var(--ink);
  }

  .search-wrap {
    position: relative;
  }

  .search-input {
    width: 240px;
    padding: 7px 28px 7px 11px;
    font-size: 13px;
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
    right: 8px;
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
    padding: 18px 24px 48px;
  }

  /* Editorial KPI Strip */
  .kpi-strip {
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    background: var(--surface);
    border: 1px solid var(--border);
    border-top: 3px solid var(--ink);
    margin-bottom: 16px;
    animation: fadeSlide 0.35s ease both;
  }

  .kpi-cell {
    padding: 14px 18px;
    border-right: 1px solid var(--border);
    display: flex;
    flex-direction: column;
    gap: 3px;
  }

  .kpi-cell:last-child { border-right: none; }

  .kpi-label {
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    color: var(--ink-3);
  }

  .kpi-value {
    font-family: var(--font-mono);
    font-size: 28px;
    font-weight: 700;
    letter-spacing: -0.03em;
    color: var(--ink);
    font-variant-numeric: tabular-nums;
    line-height: 1.15;
  }

  .kpi-value.go { color: var(--go); }
  .kpi-value.accent { color: var(--accent); }

  .kpi-sub {
    font-size: 12px;
    color: var(--ink-2);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  /* Filter Toolbar */
  .filter-bar {
    background: var(--surface);
    border: 1px solid var(--border);
    padding: 12px 16px;
    margin-bottom: 16px;
    display: flex;
    flex-direction: column;
    gap: 10px;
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
    gap: 6px;
    flex-wrap: wrap;
  }

  .filter-title {
    font-size: 11px;
    font-weight: 700;
    color: var(--ink-3);
    margin-right: 4px;
    text-transform: uppercase;
  }

  .pill {
    font-size: 12px;
    font-weight: 600;
    padding: 4px 10px;
    border-radius: 3px;
    border: 1px solid var(--border);
    background: var(--bg);
    color: var(--ink-2);
    cursor: pointer;
    transition: all 0.12s;
    display: inline-flex;
    align-items: center;
    gap: 5px;
  }

  .pill:hover { border-color: var(--ink); color: var(--ink); }

  .pill.active {
    background: var(--ink);
    color: var(--surface);
    border-color: var(--ink);
  }

  .pill.toggle-on {
    background: var(--go-bg);
    color: var(--go);
    border-color: var(--go);
  }

  .pill .cnt {
    font-family: var(--font-mono);
    font-size: 10px;
    opacity: 0.78;
  }

  .sort-select {
    font-size: 12px;
    font-family: var(--font-sans);
    font-weight: 600;
    padding: 5px 10px;
    border: 1px solid var(--border-strong);
    border-radius: 4px;
    background: var(--surface);
    color: var(--ink);
    cursor: pointer;
  }

  /* Main Asymmetric Workspace */
  .workspace {
    display: grid;
    grid-template-columns: minmax(0, 1.48fr) minmax(380px, 1fr);
    gap: 18px;
    align-items: start;
  }

  .panel {
    background: var(--surface);
    border: 1px solid var(--border);
    box-shadow: 0 1px 2px rgba(23, 22, 20, 0.04);
  }

  .panel-header {
    padding: 11px 16px;
    border-bottom: 1px solid var(--border);
    background: var(--surface-2);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
  }

  .panel-title {
    font-size: 13px;
    font-weight: 700;
    color: var(--ink);
    display: flex;
    align-items: center;
    gap: 8px;
  }

  .legend {
    display: flex;
    align-items: center;
    gap: 12px;
    font-size: 11px;
    color: var(--ink-2);
    flex-wrap: wrap;
  }

  .legend-dot {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    display: inline-block;
    margin-right: 4px;
    vertical-align: middle;
  }

  /* Quadrant Chart */
  .quadrant-wrap {
    position: relative;
    padding: 10px 14px 12px;
  }

  .quadrant-svg {
    width: 100%;
    height: 310px;
    display: block;
    user-select: none;
  }

  .q-bubble {
    cursor: pointer;
    transition: opacity 0.14s, stroke-width 0.14s;
  }

  .q-bubble:hover { opacity: 1 !important; stroke-width: 2.5 !important; }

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

  /* Ledger Table */
  .ledger-wrap {
    margin-top: 16px;
  }

  .table-scroll {
    overflow-x: auto;
  }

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
    padding: 9px 12px;
    border-bottom: 1.5px solid var(--border-strong);
    background: var(--surface);
    white-space: nowrap;
  }

  td {
    padding: 10px 12px;
    border-bottom: 1px solid var(--border);
    vertical-align: middle;
  }

  tr.opp-row {
    cursor: pointer;
    transition: background 0.1s;
    border-left: 3px solid transparent;
  }

  tr.opp-row:hover { background: var(--surface-hover); }

  tr.opp-row.selected {
    background: var(--accent-soft);
    border-left: 3px solid var(--accent);
  }

  .kw-main {
    font-weight: 700;
    color: var(--ink);
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }

  .kw-gloss {
    font-size: 12px;
    color: var(--ink-2);
    margin-top: 2px;
  }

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
    font-size: 10px;
    background: var(--surface-2);
    color: var(--ink-2);
    border: 1px solid var(--border);
  }

  .cluster-chip {
    font-family: var(--font-mono);
    font-size: 10px;
    background: var(--surface-2);
    color: var(--ink-2);
    padding: 1px 5px;
    border-radius: 3px;
  }

  .score-cell {
    font-family: var(--font-mono);
    font-variant-numeric: tabular-nums;
    min-width: 82px;
  }

  .score-num {
    font-size: 15px;
    font-weight: 700;
    color: var(--ink);
  }

  .mini-stack {
    display: flex;
    height: 5px;
    width: 68px;
    background: var(--surface-2);
    border-radius: 2px;
    overflow: hidden;
    margin-top: 4px;
  }

  .ms-m { background: #D97724; }
  .ms-e { background: #0C7A5B; }
  .ms-t { background: #2457A6; }

  .mono {
    font-family: var(--font-mono);
    font-variant-numeric: tabular-nums;
  }

  /* Sticky Right Decision Inspector */
  .inspector {
    position: sticky;
    top: 72px;
    max-height: calc(100vh - 90px);
    overflow-y: auto;
  }

  .insp-top {
    padding: 16px 18px;
    border-bottom: 1px solid var(--border);
    background: linear-gradient(180deg, #F8F5EC 0%, #FDFCF8 100%);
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
    font-size: 22px;
    font-weight: 800;
    color: var(--ink);
    line-height: 1.2;
  }

  .insp-gloss {
    font-size: 14px;
    color: var(--ink-2);
    margin-top: 3px;
  }

  .insp-score-row {
    display: flex;
    align-items: flex-end;
    justify-content: space-between;
    gap: 16px;
    margin-top: 12px;
  }

  .insp-big-score {
    font-family: var(--font-mono);
    font-size: 38px;
    font-weight: 800;
    line-height: 1;
    color: var(--ink);
  }

  .insp-big-score small {
    font-size: 13px;
    font-weight: 600;
    color: var(--ink-3);
  }

  .sub-bars {
    flex: 1;
    display: flex;
    flex-direction: column;
    gap: 5px;
  }

  .bar-line {
    display: grid;
    grid-template-columns: 54px 1fr 44px;
    align-items: center;
    gap: 8px;
    font-size: 11px;
    color: var(--ink-2);
  }

  .bar-track {
    height: 7px;
    background: var(--surface-2);
    border-radius: 2px;
    overflow: hidden;
  }

  .bar-fill { height: 100%; border-radius: 2px; }

  .insp-body {
    padding: 16px 18px;
    display: flex;
    flex-direction: column;
    gap: 16px;
  }

  .advice-box {
    background: var(--surface-2);
    border-left: 3.5px solid var(--accent);
    padding: 10px 13px;
    font-size: 13px;
    line-height: 1.55;
    color: var(--ink);
  }

  .section-kicker {
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.05em;
    color: var(--ink-3);
    text-transform: uppercase;
    margin-bottom: 8px;
    display: flex;
    align-items: center;
    justify-content: space-between;
  }

  .mon-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 10px;
  }

  .mon-card {
    border: 1px solid var(--border);
    padding: 9px 11px;
    background: var(--surface);
  }

  .mon-card-top {
    display: flex;
    justify-content: space-between;
    font-size: 12px;
    font-weight: 700;
    margin-bottom: 5px;
  }

  .metric-pills {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }

  .metric-pill {
    font-size: 11px;
    background: var(--bg);
    border: 1px solid var(--border);
    padding: 3px 8px;
    border-radius: 3px;
    color: var(--ink-2);
  }

  .metric-pill strong { color: var(--ink); font-family: var(--font-mono); }

  /* Competitor Cards inside Inspector */
  .comp-list {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  .comp-item {
    border: 1px solid var(--border);
    padding: 10px 12px;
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

  .comp-dev {
    font-size: 11px;
    color: var(--ink-3);
    margin-top: 1px;
  }

  .comp-stats {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-top: 7px;
    flex-wrap: wrap;
    font-size: 11px;
  }

  .vel-bar-wrap {
    margin-top: 6px;
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 11px;
    color: var(--ink-2);
  }

  .vel-track {
    flex: 1;
    height: 6px;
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
  }

  .age-fresh { background: var(--go-bg); color: var(--go); }
  .age-new { background: var(--warn-bg); color: var(--warn); }
  .age-old { background: var(--surface-2); color: var(--ink-3); }

  .spark-box {
    border: 1px solid var(--border);
    padding: 8px 10px;
    background: var(--bg);
  }

  .variant-chips {
    display: flex;
    flex-wrap: wrap;
    gap: 5px;
  }

  .v-chip {
    font-family: var(--font-mono);
    font-size: 11px;
    background: var(--surface-2);
    color: var(--ink-2);
    padding: 2px 7px;
    border-radius: 3px;
  }

  .risk-strip {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }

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
    padding: 6px 11px;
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

  .insp-actions {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-top: 12px;
    flex-wrap: wrap;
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

  .toast.show {
    opacity: 1;
    transform: translateY(0);
  }

  .empty-state {
    padding: 36px 20px;
    text-align: center;
    color: var(--ink-3);
    font-size: 13px;
  }

  @keyframes fadeSlide {
    from { opacity: 0; transform: translateY(6px); }
    to { opacity: 1; transform: translateY(0); }
  }

  @media (max-width: 1100px) {
    .workspace { grid-template-columns: 1fr; }
    .inspector { position: static; max-height: none; }
    .kpi-strip { grid-template-columns: repeat(2, 1fr); }
    .kpi-cell { border-bottom: 1px solid var(--border); }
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
      <button class="tab-btn active" data-tab="matrix">🎯 选品决策矩阵</button>
      <button class="tab-btn" data-tab="horses">🌍 跨国起量黑马</button>
      <button class="tab-btn" data-tab="weekly">📈 7天持续趋势</button>
      <button class="action-btn" id="btnCopyBrief" title="复制当前筛选 Top 5 晨会汇报摘要到剪贴板">📋 复制晨会摘要</button>
      <div class="search-wrap">
        <input id="globalSearch" class="search-input" type="text" placeholder="搜索关键词 / 中文译意 / 应用名..." />
        <span class="search-kbd">/</span>
      </div>
    </div>
  </header>

  <main class="container">
    <section class="kpi-strip" id="kpiStrip"></section>

    <!-- TAB 1: DECISION MATRIX -->
    <section id="tab-matrix">
      <div class="filter-bar">
        <div class="filter-row">
          <div class="pill-group" id="regionPills">
            <span class="filter-title">大区分布</span>
          </div>
          <div class="pill-group">
            <span class="filter-title">排序</span>
            <select id="sortSelect" class="sort-select">
              <option value="score">综合评分（高→低）</option>
              <option value="entry">竞争可切入度（高→低）</option>
              <option value="vel">新包最高日均流速（高→低）</option>
              <option value="cluster">词群覆盖规模（高→低）</option>
              <option value="trends">Google Trends 涨幅（高→低）</option>
            </select>
            <button class="action-btn" id="btnExportCsv" title="导出当前筛选明细表（Excel / WPS 中文直开）">📥 导出 CSV</button>
          </div>
        </div>
        <div class="filter-row">
          <div class="pill-group" id="tierPills">
            <span class="filter-title">eCPM 梯队</span>
          </div>
        </div>
        <div class="filter-row">
          <div class="pill-group" id="countryPills">
            <span class="filter-title">国家市场</span>
          </div>
        </div>
        <div class="filter-row">
          <div class="pill-group" id="quickToggles">
            <span class="filter-title">决策快筛</span>
            <button class="pill" id="togD7">💰 只看 D7 友好（广告/混合）</button>
            <button class="pill" id="togNoRisk">🛡️ 隐藏红线/慢回本风险</button>
            <button class="pill" id="togNew">🚀 只看近一年有活新包</button>
            <button class="pill" id="togBrand">🏷️ 显示品牌观察词</button>
            <button class="pill" id="btnReset">↺ 重置筛选</button>
          </div>
          <div class="brand-sub" id="filterCountLabel"></div>
        </div>
      </div>

      <div class="workspace">
        <div>
          <!-- 2D Opportunity Quadrant -->
          <div class="panel">
            <div class="panel-header">
              <div class="panel-title">
                <span>机会象限分布图（点击气泡立即拆解竞品）</span>
              </div>
              <div class="legend">
                <span><i class="legend-dot" style="background:#0C7A5B"></i>优先深挖 / D7友好</span>
                <span><i class="legend-dot" style="background:#AD6408"></i>谨慎评估</span>
                <span><i class="legend-dot" style="background:#2457A6"></i>重订阅慢回本</span>
                <span><i class="legend-dot" style="background:#BF3628"></i>暂不建议 / 红线</span>
                <span>气泡大小 = 词群规模</span>
              </div>
            </div>
            <div class="quadrant-wrap">
              <svg id="quadrantSvg" class="quadrant-svg" viewBox="0 0 760 310"></svg>
              <div id="qTooltip" class="q-tooltip"></div>
            </div>
          </div>

          <!-- Decision Ledger Table -->
          <div class="panel ledger-wrap">
            <div class="panel-header">
              <div class="panel-title">选品机会明细表（支持键盘 ↑ ↓ 切换右侧拆解）</div>
              <div class="legend">
                <span><i class="legend-dot" style="background:#D97724"></i>热度(40)</span>
                <span><i class="legend-dot" style="background:#0C7A5B"></i>可切入(45)</span>
                <span><i class="legend-dot" style="background:#2457A6"></i>趋势(15)</span>
              </div>
            </div>
            <div class="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>评估</th>
                    <th>市场</th>
                    <th>关键词（中文译意）</th>
                    <th>综合分</th>
                    <th>变现结构</th>
                    <th>新包最高流速</th>
                    <th>趋势 / 风险</th>
                  </tr>
                </thead>
                <tbody id="oppTableBody"></tbody>
              </table>
            </div>
          </div>
        </div>

        <!-- Sticky Right Inspector -->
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
            <button class="pill" data-min="3">≥ 3 国</button>
            <button class="pill" data-min="5">≥ 5 国</button>
            <button class="pill" data-min="8">≥ 8 国</button>
          </div>
          <div class="pill-group" id="horseCategoryPills">
            <span class="filter-title">品类</span>
          </div>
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
          <div class="pill-group" id="weeklyCountryPills">
            <span class="filter-title">国家筛选</span>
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
                <th>评估</th>
                <th>市场</th>
                <th>关键词（中文译意）</th>
                <th>周综合分</th>
                <th>上榜天数</th>
                <th>近 7 日分数走势</th>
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

    const state = {
      tab: "matrix",
      region: "ALL",
      tier: "ALL",
      country: "ALL",
      onlyD7: false,
      hideRisk: false,
      onlyNew: false,
      showBrand: false,
      sortBy: "score",
      search: "",
      selectedId: null,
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

    function bubbleColor(o) {
      if (o.is_brand) return "#868074";
      if (o.verdict_key === "go" && o.is_d7_friendly) return "#0C7A5B";
      if (o.verdict_key === "go") return "#15916D";
      if (o.monetization_fit_raw && o.monetization_fit_raw.includes("重订阅")) return "#2457A6";
      if (o.verdict_key === "stop" || o.risk_tags.some(r => r.includes("版权") || r.includes("死词"))) return "#BF3628";
      return "#AD6408";
    }

    function getFilteredOpps() {
      const q = state.search.trim().toLowerCase();
      let list = DATA.opportunities.filter(o => {
        if (!state.showBrand && o.is_brand) return false;
        if (state.region !== "ALL" && o.region !== state.region) return false;
        if (state.tier !== "ALL" && o.ecpm_tier !== state.tier) return false;
        if (state.country !== "ALL" && o.country !== state.country) return false;
        if (state.onlyD7 && !o.is_d7_friendly) return false;
        if (state.hideRisk && o.has_risk) return false;
        if (state.onlyNew && o.active_new <= 0) return false;
        if (q) {
          const hay = `${o.keyword} ${o.zh_gloss} ${o.country_zh} ${o.region_zh || ""} ${o.country} ${o.advice}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      });

      list = [...list];
      if (state.sortBy === "entry") {
        list.sort((a, b) => b.entry_score - a.entry_score || b.total_score - a.total_score);
      } else if (state.sortBy === "vel") {
        list.sort((a, b) => b.max_vel - a.max_vel || b.total_score - a.total_score);
      } else if (state.sortBy === "cluster") {
        list.sort((a, b) => b.cluster_size - a.cluster_size || b.total_score - a.total_score);
      } else if (state.sortBy === "trends") {
        list.sort((a, b) => (b.trends_slope ?? -999) - (a.trends_slope ?? -999) || b.total_score - a.total_score);
      } else {
        list.sort((a, b) => b.total_score - a.total_score);
      }
      return list;
    }

    function renderKpis() {
      const nonBrand = DATA.opportunities.filter(o => !o.is_brand);
      const goList = nonBrand.filter(o => o.verdict_key === "go");
      const d7Clean = nonBrand.filter(o => o.is_d7_friendly && !o.has_risk && o.verdict_key !== "stop");
      const fastest = [...nonBrand].sort((a, b) => b.max_vel - a.max_vel)[0];
      const fivePlus = DATA.cross_horses.filter(h => h.country_count >= 5).length;

      document.getElementById("metaSub").textContent =
        `覆盖 ${DATA.meta.market_count} 个国家市场 · 生成于 ${DATA.meta.generated_at}`;

      document.getElementById("kpiStrip").innerHTML = `
        <div class="kpi-cell">
          <div class="kpi-label">优先深挖机会词 (🟢)</div>
          <div class="kpi-value go">${goList.length}</div>
          <div class="kpi-sub">跨 ${DATA.meta.market_count} 国共验词 ${nonBrand.length} 个独立词群</div>
        </div>
        <div class="kpi-cell">
          <div class="kpi-label">D7 变现友好且无红线</div>
          <div class="kpi-value accent">${d7Clean.length}</div>
          <div class="kpi-sub">竞品以广告 / 广告+内购为主、非高封号/慢回本</div>
        </div>
        <div class="kpi-cell">
          <div class="kpi-label">最快有效新包日均增速</div>
          <div class="kpi-value">${fastest ? esc(fastest.max_vel_zh) : "-"}</div>
          <div class="kpi-sub">${fastest ? `[${esc(fastest.country_zh)}] ${esc(fastest.keyword)}（${esc(fastest.zh_gloss || "无译意")}）` : "-"}</div>
        </div>
        <div class="kpi-cell">
          <div class="kpi-label">跨国同步起量黑马</div>
          <div class="kpi-value">${DATA.meta.cross_horse_count}</div>
          <div class="kpi-sub">其中 ${fivePlus} 款在 ≥5 个国家同时冲榜</div>
        </div>
      `;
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

    function buildOnePagePitchCard(item) {
      const adsPct = item.mon_known > 0 ? Math.round((item.ads_apps / item.mon_known) * 100) : 0;
      const iapPct = item.mon_known > 0 ? Math.round((item.iap_apps / item.mon_known) * 100) : 0;
      const risks = item.risk_tags.length ? item.risk_tags.join("、") : "无显著红线预警";
      const comps = item.top_apps.slice(0, 5).map(a =>
        `- #${a.rank} **${a.title}**（${a.developer}）｜日均 ${a.vel_zh}｜累计 ${a.installs_zh}｜上线 ${a.released}｜${a.mon_zh}｜${a.play_url}`
      ).join("\n");
      const variants = item.cluster_variants.length ? item.cluster_variants.join(" / ") : "独立单词群";
      return [
        `# 【一页选品立项卡】${item.keyword}${item.zh_gloss ? "（" + item.zh_gloss + "）" : ""}`,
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

    function buildMorningBrief(list) {
      const top5 = list.filter(o => !o.is_brand).slice(0, 5);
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
      if (state.onlyD7) scopeParts.push("仅D7友好");
      if (state.hideRisk) scopeParts.push("无红线");
      const scopeLabel = scopeParts.length ? scopeParts.join(" · ") : `全球 ${DATA.meta.market_count} 国`;

      const lines = [
        `📊 **Google Play 选品晨会摘要（${DATA.meta.run_date} · ${scopeLabel}）**`,
        "",
        "**一、今日最值得拆解 Top 5 机会词**",
      ];
      if (!top5.length) {
        lines.push("- 当前筛选条件下暂无非品牌机会词");
      } else {
        top5.forEach((o, i) => {
          const kwZh = o.zh_gloss ? `${o.keyword}（${o.zh_gloss}）` : o.keyword;
          lines.push(
            `${i + 1}. ${o.verdict_badge} [${o.ecpm_tier}·${o.country_zh}] **${kwZh}** — ${o.total_score.toFixed(1)}分｜新包最高 ${o.max_vel_zh}｜${o.monetization_fit_zh.split("（")[0]}`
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
      const s = String(v ?? "").replace(/"/g, '""');
      return `"${s}"`;
    }

    function exportFilteredCsv(list) {
      if (!list.length) {
        showToast("当前筛选结果为空，无可导出数据");
        return;
      }
      const headers = [
        "日期", "大区", "eCPM梯队", "国家", "评估结论", "关键词", "中文译意",
        "综合分", "热度分", "可切入分", "趋势分", "变现结构", "D7友好",
        "一年活新包", "半年活新包", "新包最高日均流速", "前5中小包", "前5巨头",
        "Google Trends", "风险预警", "词群数", "一句话判断", "Top1代表竞品", "Top1商店链接"
      ];
      const rows = list.map(o => {
        const top1 = (o.top_apps && o.top_apps[0]) ? o.top_apps[0] : {};
        return [
          DATA.meta.run_date,
          o.region_zh || "",
          o.ecpm_tier,
          o.country_zh,
          o.verdict_badge,
          o.keyword,
          o.zh_gloss || "",
          o.total_score,
          o.momentum_score,
          o.entry_score,
          o.trends_score,
          o.monetization_fit_zh,
          o.is_d7_friendly ? "是" : "否",
          o.active_new,
          o.active_fresh,
          o.max_vel_zh,
          o.small_top5,
          o.giants_top5,
          o.trends_label_zh,
          (o.risk_tags || []).join("；"),
          o.cluster_size,
          o.advice,
          top1.title || "",
          top1.play_url || "",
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
      showToast(`已导出 ${list.length} 条选品记录 CSV（支持 Excel / WPS 直开）`);
    }

    function renderFilters() {
      const regWrap = document.getElementById("regionPills");
      const regs = DATA.regions || [];
      regWrap.innerHTML = `<span class="filter-title">大区分布</span>
        <button class="pill ${state.region === "ALL" ? "active" : ""}" data-reg="ALL">全部大区 (${DATA.meta.market_count}国)</button>` +
        regs.map(r => `
          <button class="pill ${state.region === r.region ? "active" : ""}" data-reg="${esc(r.region)}">
            ${esc(r.region_zh)} <span class="cnt">${r.market_count}国${r.go_count > 0 ? "·🟢" + r.go_count : ""}</span>
          </button>
        `).join("");
      regWrap.querySelectorAll("button").forEach(btn => {
        btn.onclick = () => {
          state.region = btn.dataset.reg;
          state.country = "ALL";
          renderAll();
        };
      });

      const tierWrap = document.getElementById("tierPills");
      const tiers = [
        ["ALL", "全部梯队"],
        ["T1", "T1 高eCPM"],
        ["T2", "T2 中高量"],
        ["T3", "T3 放量低CPI"],
      ];
      tierWrap.innerHTML = `<span class="filter-title">eCPM 梯队</span>` + tiers.map(([k, lbl]) => `
        <button class="pill ${state.tier === k ? "active" : ""}" data-tier="${k}">${lbl}</button>
      `).join("");
      tierWrap.querySelectorAll("button").forEach(btn => {
        btn.onclick = () => {
          state.tier = btn.dataset.tier;
          state.country = "ALL";
          renderAll();
        };
      });

      const cWrap = document.getElementById("countryPills");
      const visibleMarkets = DATA.markets.filter(m =>
        (state.region === "ALL" || m.region === state.region) &&
        (state.tier === "ALL" || m.ecpm_tier === state.tier)
      );
      cWrap.innerHTML = `<span class="filter-title">国家市场</span>
        <button class="pill ${state.country === "ALL" ? "active" : ""}" data-c="ALL">全部 (${visibleMarkets.length}国)</button>` +
        visibleMarkets.map(m => `
          <button class="pill ${state.country === m.country ? "active" : ""}" data-c="${m.country}">
            ${esc(m.country_zh)} <span class="cnt">${m.go_count > 0 ? "🟢" + m.go_count : m.opp_count}</span>
          </button>
        `).join("");
      cWrap.querySelectorAll("button").forEach(btn => {
        btn.onclick = () => {
          state.country = btn.dataset.c;
          renderAll();
        };
      });

      document.getElementById("togD7").classList.toggle("toggle-on", state.onlyD7);
      document.getElementById("togNoRisk").classList.toggle("toggle-on", state.hideRisk);
      document.getElementById("togNew").classList.toggle("toggle-on", state.onlyNew);
      document.getElementById("togBrand").classList.toggle("toggle-on", state.showBrand);
    }

    function renderQuadrant(list) {
      const svg = document.getElementById("quadrantSvg");
      const tooltip = document.getElementById("qTooltip");
      const W = 760, H = 310;
      const pad = { top: 22, right: 24, bottom: 38, left: 48 };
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
        <!-- Gold Decision Quadrant -->
        <rect x="${goldX}" y="${pad.top}" width="${W - pad.right - goldX}" height="${goldY - pad.top}" fill="#E3F4EE" fill-opacity="0.45" />
        <rect x="${goldX}" y="${pad.top}" width="${W - pad.right - goldX}" height="${goldY - pad.top}" fill="url(#goldHatch)" />
        <text x="${W - pad.right - 8}" y="${pad.top + 16}" text-anchor="end" font-size="11" font-weight="700" fill="#0C7A5B">★ 黄金决策区（高热 + 易切入）</text>
      `;

      // Grid lines
      [0, 15, 20, 30, 45].forEach(xVal => {
        const x = xScale(xVal);
        const dashed = xVal === 20 ? 'stroke-dasharray="4 3" stroke="#0C7A5B" stroke-opacity="0.5"' : 'stroke="#DDD6C7"';
        out += `<line x1="${x}" y1="${pad.top}" x2="${x}" y2="${H - pad.bottom}" ${dashed} stroke-width="1" />`;
        out += `<text x="${x}" y="${H - pad.bottom + 15}" text-anchor="middle" font-size="10" fill="#868074" font-family="monospace">${xVal}</text>`;
      });
      [0, 15, 30, 45, 55].forEach(yVal => {
        const y = yScale(yVal);
        const dashed = yVal === 30 ? 'stroke-dasharray="4 3" stroke="#0C7A5B" stroke-opacity="0.5"' : 'stroke="#DDD6C7"';
        out += `<line x1="${pad.left}" y1="${y}" x2="${W - pad.right}" y2="${y}" ${dashed} stroke-width="1" />`;
        out += `<text x="${pad.left - 8}" y="${y + 3}" text-anchor="end" font-size="10" fill="#868074" font-family="monospace">${yVal}</text>`;
      });

      // Axis labels
      out += `<text x="${pad.left + pw / 2}" y="${H - 6}" text-anchor="middle" font-size="11" font-weight="700" fill="#524E46">竞争可切入度 Entry Score (0–45) → 越右越容易切入</text>`;
      out += `<text x="14" y="${pad.top + ph / 2}" text-anchor="middle" font-size="11" font-weight="700" fill="#524E46" transform="rotate(-90 14 ${pad.top + ph / 2})">热度 + 趋势 (0–55) →</text>`;

      // Bubbles (render selected last so it stays on top)
      const ordered = [...list].sort((a, b) => (a.id === state.selectedId ? 1 : b.id === state.selectedId ? -1 : a.total_score - b.total_score));
      ordered.forEach((o, i) => {
        // Deterministic tiny jitter to reduce exact overlaps
        const jx = ((i * 17) % 7 - 3) * 0.35;
        const jy = ((i * 13) % 7 - 3) * 0.35;
        const cx = xScale(o.entry_score + jx);
        const cy = yScale(o.heat_score + jy);
        const r = Math.max(5.5, Math.min(15.5, 5 + Math.sqrt(o.cluster_size) * 2.1));
        const col = bubbleColor(o);
        const isSel = o.id === state.selectedId;
        if (isSel) {
          out += `<circle cx="${cx}" cy="${cy}" r="${r + 4.5}" fill="none" stroke="#D94E28" stroke-width="2" />`;
        }
        out += `<circle class="q-bubble" data-id="${o.id}" cx="${cx}" cy="${cy}" r="${r}" fill="${col}" fill-opacity="${isSel ? 0.96 : 0.72}" stroke="${isSel ? '#171614' : '#FDFCF8'}" stroke-width="${isSel ? 2 : 1.2}" />`;
        if (isSel || (o.verdict_key === "go" && list.length <= 45)) {
          const shortLbl = o.zh_gloss ? o.zh_gloss.slice(0, 7) : o.keyword.slice(0, 11);
          out += `<text x="${cx}" y="${cy - r - 4}" text-anchor="middle" font-size="10" font-weight="${isSel ? '700' : '600'}" fill="${isSel ? '#D94E28' : '#171614'}" pointer-events="none">${esc(shortLbl)}</text>`;
        }
      });

      svg.innerHTML = out;

      svg.querySelectorAll(".q-bubble").forEach(el => {
        const item = list.find(x => x.id === el.dataset.id);
        if (!item) return;
        el.addEventListener("mouseenter", ev => {
          const rect = svg.parentElement.getBoundingClientRect();
          tooltip.style.display = "block";
          tooltip.innerHTML = `
            <div style="font-weight:700;margin-bottom:2px;">[${esc(item.country_zh)}] ${esc(item.keyword)}</div>
            <div style="opacity:0.85;margin-bottom:4px;">${esc(item.zh_gloss || "")} · ${esc(item.verdict_badge)}</div>
            <div style="font-family:monospace;font-size:11px;">总分 ${item.total_score} (热${item.momentum_score} / 入${item.entry_score} / 趋${item.trends_score})</div>
            <div style="font-size:11px;margin-top:2px;">变现：${esc(item.monetization_fit_zh)} · 新包最高：${esc(item.max_vel_zh)}</div>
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
      if (!points || points.length < 2) {
        return `<div style="font-size:11px;color:var(--ink-3);">暂无足够日级趋势点位</div>`;
      }
      const W = 280, H = 56, pad = 6;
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
      const firstLbl = points[0].t || "";
      const lastLbl = points[points.length - 1].t || "";
      return `
        <svg viewBox="0 0 ${W} ${H}" style="width:100%;height:56px;display:block;">
          <polygon points="${area}" fill="${color}" fill-opacity="0.13" />
          <polyline points="${poly}" fill="none" stroke="${color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" />
          <circle cx="${coords[coords.length - 1][0]}" cy="${coords[coords.length - 1][1]}" r="3" fill="${color}" />
        </svg>
        <div style="display:flex;justify-content:space-between;font-size:10px;color:var(--ink-3);font-family:monospace;margin-top:2px;">
          <span>${esc(firstLbl)}</span><span>峰值 ${maxV}</span><span>${esc(lastLbl)}</span>
        </div>
      `;
    }

    function renderInspector(item) {
      const panel = document.getElementById("inspectorPanel");
      if (!item) {
        panel.innerHTML = `<div class="empty-state">当前筛选条件下暂无机会词，请放宽左侧筛选条件。</div>`;
        return;
      }
      const adsPct = item.mon_known > 0 ? Math.round((item.ads_apps / item.mon_known) * 100) : 0;
      const iapPct = item.mon_known > 0 ? Math.round((item.iap_apps / item.mon_known) * 100) : 0;
      const maxTopVel = Math.max(...item.top_apps.map(a => a.daily_installs || 0), 1);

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
                  <span class="mono" style="min-width:62px;font-weight:700;">${esc(a.vel_zh)}</span>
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
        ? `<div class="risk-strip">${item.risk_tags.map(r => `<span class="risk-badge">${esc(r)}</span>`).join("")}</div>`
        : `<span class="badge go">✅ 无显著红线预警</span>`;

      const variantHtml = item.cluster_variants.length
        ? `<div class="variant-chips">${item.cluster_variants.map(v => `<span class="v-chip">${esc(v)}</span>`).join("")}</div>`
        : `<span style="font-size:12px;color:var(--ink-3);">独立单词群（无合并变体）</span>`;

      panel.innerHTML = `
        <div class="insp-top">
          <div class="insp-meta">
            <div style="display:flex;gap:6px;align-items:center;">
              <span class="badge tier">${esc(item.ecpm_tier)} · ${esc(item.country_zh)}</span>
              <span class="badge ${item.verdict_key}">${esc(item.verdict_badge)}</span>
              ${item.is_new_in_suggest ? '<span class="badge go">🆕 真新冒头</span>' : ''}
            </div>
            <span style="font-size:11px;color:var(--ink-3)">${esc(item.sources_zh)}</span>
          </div>
          <div class="insp-kw">${esc(item.keyword)}</div>
          <div class="insp-gloss">${esc(item.zh_gloss || "暂无中文译意")}</div>
          <div class="insp-score-row">
            <div class="insp-big-score">${item.total_score.toFixed(1)}<small>/100</small></div>
            <div class="sub-bars">
              <div class="bar-line"><span>热度异动</span><div class="bar-track"><div class="bar-fill ms-m" style="width:${Math.min(100, (item.momentum_score / 40) * 100)}%"></div></div><span class="mono">${item.momentum_score}/40</span></div>
              <div class="bar-line"><span>可切入度</span><div class="bar-track"><div class="bar-fill ms-e" style="width:${Math.min(100, (item.entry_score / 45) * 100)}%"></div></div><span class="mono">${item.entry_score}/45</span></div>
              <div class="bar-line"><span>外部趋势</span><div class="bar-track"><div class="bar-fill ms-t" style="width:${Math.min(100, (item.trends_score / 15) * 100)}%"></div></div><span class="mono">${item.trends_score}/15</span></div>
            </div>
          </div>
          <div class="insp-actions">
            <button class="action-btn primary" id="btnCopyPitch">📋 复制一页立项汇报卡</button>
            <span style="font-size:11px;color:var(--ink-3);">可直接粘贴至飞书 / 钉钉 / Notion</span>
          </div>
        </div>

        <div class="insp-body">
          <div class="advice-box">
            <strong>一句话立项判断：</strong>${esc(item.advice)}
          </div>

          <div>
            <div class="section-kicker"><span>变现结构与风险</span><span>${esc(item.monetization_fit_zh)}</span></div>
            <div class="mon-grid" style="margin-bottom:8px;">
              <div class="mon-card">
                <div class="mon-card-top"><span>含广告占比</span><span class="mono" style="color:var(--go)">${item.mon_known ? item.ads_apps + '/' + item.mon_known + ' (' + adsPct + '%)' : '待补齐'}</span></div>
                <div class="bar-track"><div class="bar-fill" style="width:${adsPct}%;background:var(--go)"></div></div>
              </div>
              <div class="mon-card">
                <div class="mon-card-top"><span>含内购占比</span><span class="mono" style="color:var(--sub)">${item.mon_known ? item.iap_apps + '/' + item.mon_known + ' (' + iapPct + '%)' : '待补齐'}</span></div>
                <div class="bar-track"><div class="bar-fill" style="width:${iapPct}%;background:var(--sub)"></div></div>
              </div>
            </div>
            ${riskHtml}
          </div>

          <div>
            <div class="section-kicker"><span>SERP Top 10 核心格局</span></div>
            <div class="metric-pills">
              <span class="metric-pill">一年活新包 <strong>${item.active_new}</strong>（半年 <strong>${item.active_fresh}</strong>）</span>
              <span class="metric-pill">新包最高流速 <strong>${esc(item.max_vel_zh)}</strong></span>
              <span class="metric-pill">前5中小包 <strong>${item.small_top5}/5</strong></span>
              <span class="metric-pill">前5巨头 <strong>${item.giants_top5}</strong></span>
              <span class="metric-pill">标题精确含词 <strong>${item.exact_title_hits}/10</strong></span>
            </div>
          </div>

          <div>
            <div class="section-kicker"><span>Google Trends 近 14 日走势</span><span>${esc(item.trends_label_zh)}</span></div>
            <div class="spark-box">${renderSparklineSvg(item.trends_series, "#2457A6")}</div>
          </div>

          <div>
            <div class="section-kicker"><span>搜索前 5 竞品实战拆解</span><span>按日均流速可视化对比</span></div>
            <div class="comp-list">${compHtml}</div>
          </div>

          <div>
            <div class="section-kicker"><span>同词群合并变体（共 ${item.cluster_size} 词）</span></div>
            ${variantHtml}
          </div>
        </div>
      `;

      const pitchBtn = document.getElementById("btnCopyPitch");
      if (pitchBtn) {
        pitchBtn.onclick = () => {
          copyText(buildOnePagePitchCard(item), `已复制「${item.keyword}」一页立项汇报卡`);
        };
      }
    }

    function renderMatrix() {
      const list = getFilteredOpps();
      document.getElementById("filterCountLabel").textContent = `当前命中 ${list.length} 个词群`;

      if (!list.length) {
        state.selectedId = null;
      } else if (!list.some(o => o.id === state.selectedId)) {
        state.selectedId = list[0].id;
      }

      renderQuadrant(list);

      const tbody = document.getElementById("oppTableBody");
      if (!list.length) {
        tbody.innerHTML = `<tr><td colspan="7" class="empty-state">没有符合条件的关键词，点击「重置筛选」查看全部。</td></tr>`;
        renderInspector(null);
        return;
      }

      tbody.innerHTML = list.map(o => {
        const selCls = o.id === state.selectedId ? "selected" : "";
        const monCls = o.is_d7_friendly ? "go" : (o.monetization_fit_raw.includes("重订阅") ? "sub" : "brand");
        const mW = Math.round((o.momentum_score / 100) * 100);
        const eW = Math.round((o.entry_score / 100) * 100);
        const tW = Math.round((o.trends_score / 100) * 100);
        return `
          <tr class="opp-row ${selCls}" data-id="${o.id}">
            <td><span class="badge ${o.verdict_key}">${esc(o.verdict_badge)}</span></td>
            <td><span class="badge tier">${esc(o.ecpm_tier)} · ${esc(o.country_zh)}</span></td>
            <td>
              <div class="kw-main">
                <span>${esc(o.keyword)}</span>
                ${o.cluster_size > 1 ? `<span class="cluster-chip">+${o.cluster_size - 1}词</span>` : ""}
                ${o.is_new_in_suggest ? `<span class="badge go">🆕</span>` : ""}
              </div>
              <div class="kw-gloss">${esc(o.zh_gloss || "")}</div>
            </td>
            <td class="score-cell">
              <div class="score-num">${o.total_score.toFixed(1)}</div>
              <div class="mini-stack" title="热 ${o.momentum_score} / 入 ${o.entry_score} / 趋 ${o.trends_score}">
                <span class="ms-m" style="width:${mW}%"></span>
                <span class="ms-e" style="width:${eW}%"></span>
                <span class="ms-t" style="width:${tW}%"></span>
              </div>
            </td>
            <td><span class="badge ${monCls}">${esc(o.monetization_fit_zh.split("（")[0])}</span></td>
            <td class="mono" style="font-weight:700;color:${o.max_vel >= 1000 ? 'var(--go)' : 'var(--ink-2)'}">${esc(o.max_vel_zh)}</td>
            <td style="font-size:12px;">
              <div>${esc(o.trends_label_zh)}</div>
              ${o.risk_tags.length ? `<div style="color:var(--stop);font-size:11px;margin-top:2px;">${esc(o.risk_tags[0])}</div>` : ""}
            </td>
          </tr>
        `;
      }).join("");

      tbody.querySelectorAll("tr.opp-row").forEach(tr => {
        tr.onclick = () => {
          state.selectedId = tr.dataset.id;
          renderMatrix();
        };
      });

      const current = list.find(o => o.id === state.selectedId) || list[0];
      renderInspector(current);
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
          <td><span class="badge ${h.country_count >= 5 ? 'go' : 'warn'} mono">${h.country_count} 国</span></td>
          <td>
            <a class="comp-title" href="${esc(h.play_url)}" target="_blank" rel="noopener">${esc(h.title)} ↗</a>
            <div class="comp-dev">${esc(h.developer)} · ${esc(h.app_id)}</div>
          </td>
          <td class="mono">${esc(h.installs_str)}</td>
          <td>${h.categories.map(c => `<span class="badge tier">${esc(c)}</span>`).join(" ")}</td>
          <td>${h.placements.map(p => `<span class="place-pill">${esc(p.country_zh)} ${esc(p.collection)}#${p.rank}</span>`).join("")}</td>
        </tr>
      `).join("");
    }

    function renderWeekly() {
      const cWrap = document.getElementById("weeklyCountryPills");
      cWrap.innerHTML = `<span class="filter-title">国家筛选</span>
        <button class="pill ${state.weeklyCountry === "ALL" ? "active" : ""}" data-wc="ALL">全部国家</button>` +
        DATA.markets.map(m => `<button class="pill ${state.weeklyCountry === m.country ? "active" : ""}" data-wc="${m.country}">${esc(m.country_zh)}</button>`).join("");
      cWrap.querySelectorAll("button").forEach(btn => {
        btn.onclick = () => { state.weeklyCountry = btn.dataset.wc; renderWeekly(); };
      });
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
        tbody.innerHTML = `<tr><td colspan="8" class="empty-state">暂无匹配的历史记录。</td></tr>`;
        return;
      }

      tbody.innerHTML = list.map(r => {
        const pts = r.daily_points.map(p => ({ t: p.d, v: p.s }));
        let spark = `<span class="mono" style="font-size:11px;color:var(--ink-3)">单日 ${r.avg_score}</span>`;
        if (pts.length >= 2) {
          const W = 110, H = 26, pad = 3;
          const coords = pts.map((p, idx) => {
            const x = pad + (idx / (pts.length - 1)) * (W - pad * 2);
            const y = H - pad - (Math.min(100, Math.max(0, p.v)) / 100) * (H - pad * 2);
            return `${x.toFixed(1)},${y.toFixed(1)}`;
          }).join(" ");
          spark = `<svg viewBox="0 0 ${W} ${H}" style="width:110px;height:26px;display:block;"><polyline points="${coords}" fill="none" stroke="#0C7A5B" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
        }
        return `
          <tr>
            <td><span class="badge ${r.verdict_key}">${esc(r.verdict_badge)}</span></td>
            <td><span class="badge tier">${esc(r.ecpm_tier)} · ${esc(r.country_zh)}</span></td>
            <td>
              <div class="kw-main">${esc(r.keyword)}</div>
              <div class="kw-gloss">${esc(r.zh_gloss || "")}</div>
            </td>
            <td class="mono" style="font-weight:700;font-size:15px;">${r.weekly_score.toFixed(1)}</td>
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
    document.getElementById("togD7").onclick = () => { state.onlyD7 = !state.onlyD7; renderAll(); };
    document.getElementById("togNoRisk").onclick = () => { state.hideRisk = !state.hideRisk; renderAll(); };
    document.getElementById("togNew").onclick = () => { state.onlyNew = !state.onlyNew; renderAll(); };
    document.getElementById("togBrand").onclick = () => { state.showBrand = !state.showBrand; renderAll(); };
    document.getElementById("btnReset").onclick = () => {
      state.region = "ALL"; state.tier = "ALL"; state.country = "ALL"; state.onlyD7 = false;
      state.hideRisk = false; state.onlyNew = false; state.showBrand = false;
      state.search = ""; document.getElementById("globalSearch").value = "";
      renderAll();
    };

    document.getElementById("btnCopyBrief").onclick = () => {
      const brief = buildMorningBrief(getFilteredOpps());
      copyText(brief, "已复制当前筛选 Top 5 晨会汇报摘要");
    };

    document.getElementById("btnExportCsv").onclick = () => {
      exportFilteredCsv(getFilteredOpps());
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

    // Keyboard shortcuts: '/' focuses search, ArrowUp/ArrowDown navigate opportunity rows
    document.addEventListener("keydown", e => {
      if (e.key === "/" && document.activeElement.tagName !== "INPUT") {
        e.preventDefault();
        document.getElementById("globalSearch").focus();
        return;
      }
      if (state.tab === "matrix" && document.activeElement.tagName !== "INPUT" && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
        const list = getFilteredOpps();
        if (!list.length) return;
        const idx = list.findIndex(o => o.id === state.selectedId);
        const nextIdx = e.key === "ArrowDown" ? Math.min(list.length - 1, idx + 1) : Math.max(0, idx - 1);
        if (nextIdx !== idx) {
          e.preventDefault();
          state.selectedId = list[nextIdx].id;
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
