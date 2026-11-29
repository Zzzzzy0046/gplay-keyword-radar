from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time
import urllib.parse
from collections import defaultdict
from typing import Any

import httpx

from gplay_radar.config import DingTalkConfig
from gplay_radar.models import DarkHorseApp, KeywordScoreRecord, MarketConfig
from gplay_radar.reporting.zh_labels import (
    category_zh,
    country_short_zh,
    evaluate_opportunity_verdict,
    format_degraded_zh,
    format_keyword_with_zh,
    format_monetization_fit_zh,
    format_trends_zh,
    format_velocity_zh,
    market_ecpm_tier,
    market_tier_sort_key,
    region_name_zh,
)

_REGION_DISPLAY_ORDER = ["na", "eu", "sea", "mena", "latam", "south_asia", "sea_mena"]


def sign_dingtalk_webhook(webhook_url: str, secret: str, timestamp_ms: int | None = None) -> str:
    """Append DingTalk HMAC-SHA256 timestamp and sign parameters when secret is configured."""
    if not secret:
        return webhook_url
    ts = str(timestamp_ms if timestamp_ms is not None else int(time.time() * 1000))
    string_to_sign = f"{ts}\n{secret}".encode("utf-8")
    digest = hmac.new(secret.encode("utf-8"), string_to_sign, digestmod=hashlib.sha256).digest()
    sign = urllib.parse.quote_plus(base64.b64encode(digest).decode("utf-8"))
    sep = "&" if "?" in webhook_url else "?"
    return f"{webhook_url}{sep}timestamp={ts}&sign={sign}"


def _github_report_link(rel_path: str) -> str | None:
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if not repo:
        return None
    return f"https://github.com/{repo}/blob/data/{rel_path}"


def _dashboard_public_url() -> str | None:
    explicit = os.environ.get("DASHBOARD_PUBLIC_URL", "").strip()
    if explicit:
        return explicit
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if "/" not in repo:
        return None
    owner, repo_name = repo.split("/", 1)
    if not owner or not repo_name:
        return None
    return f"https://{owner.lower()}.github.io/{repo_name}/data/reports/dashboard/"


def _has_severe_risk(s: KeywordScoreRecord) -> bool:
    risks = list(s.signals.get("risk_tags") or [])
    return any(("版权" in r or "硬件伴侣" in r or "死词" in r or "无明显变现" in r) for r in risks)


def _format_action_links(run_date: str, rel_md_path: str, md_label: str) -> list[str]:
    links: list[str] = []
    dash_url = _dashboard_public_url()
    if dash_url:
        links.append(f"[📊 打开今日可视化决策看板]({dash_url})")
    gh_url = _github_report_link(rel_md_path)
    if gh_url:
        links.append(f"[📄 {md_label}]({gh_url})")
    if not links:
        return []
    return ["", " ｜ ".join(links)]


def build_dingtalk_payload(
    *,
    run_date: str,
    market: MarketConfig,
    run_mode: str,
    scores: list[KeywordScoreRecord],
    dark_horses: list[DarkHorseApp],
    degraded_sources: list[str],
    top_n: int = 8,
) -> dict[str, Any]:
    opportunities = [s for s in scores if not s.is_brand][:top_n]
    mode_txt = "异动对比" if run_mode == "diff" else "基线扫描"
    c_zh = country_short_zh(market.country)
    lines = [
        f"### Google Play 选品热词雷达（{run_date} · {c_zh} · {mode_txt}）",
        "",
    ]
    if degraded_sources:
        lines.append(f"> 降级提醒：{format_degraded_zh(degraded_sources)}")
        lines.append("")

    lines.append("**Top 机会热词（非品牌 · 去重词群）**")
    for idx, s in enumerate(opportunities, start=1):
        em = s.signals.get("entry_metrics") or {}
        t_lbl = format_trends_zh(s.signals.get("trends_label"))
        badge_icon = evaluate_opportunity_verdict(s)[0].split()[0]
        c_size = int(s.signals.get("cluster_size") or 1)
        c_str = f" `+{c_size - 1}`" if c_size > 1 else ""
        mon_zh = format_monetization_fit_zh(s.signals.get("monetization_fit"))
        mon_short = f" · {mon_zh.split('（')[0]}" if mon_zh != "数据待补齐" else ""
        risk_mark = " ⚠️" if s.signals.get("risk_tags") else ""
        kw_disp = format_keyword_with_zh(s.keyword, s.signals.get("zh_gloss", ""), bold=True)
        lines.append(
            f"{idx}. {badge_icon} {kw_disp}{c_str} — `{s.total_score:.1f}分`{mon_short}{risk_mark}\n"
            f"   活新包 {em.get('active_new_apps_365d', em.get('new_apps_365d', 0))} 款 · "
            f"小包 {em.get('active_small_apps_top10', em.get('small_apps_top10', 0))} 款 · 趋势 {t_lbl}"
        )

    if dark_horses:
        lines.append("")
        lines.append("**今日榜单黑马 Top 3**")
        for dh in dark_horses[:3]:
            reason = dh.reasons[0] if dh.reasons else f"#{dh.rank}"
            lines.append(f"- [{category_zh(dh.category)}] **{dh.title}**（{reason}）")

    lines.extend(_format_action_links(run_date, f"data/reports/daily/{run_date}_{market.country}.md", "查看完整中文日报"))

    return {
        "msgtype": "markdown",
        "markdown": {
            "title": f"GP热词雷达 {run_date} ({c_zh})",
            "text": "\n".join(lines),
        },
    }


def _select_top_actionable_picks(
    non_brand: list[KeywordScoreRecord],
    limit: int = 3,
) -> list[KeywordScoreRecord]:
    """Select Top N actionable D7-friendly opportunities with country diversity."""
    ranked = sorted(
        non_brand,
        key=lambda s: (
            0 if evaluate_opportunity_verdict(s)[0].startswith("🟢") else (1 if evaluate_opportunity_verdict(s)[0].startswith("🟡") else 2),
            0 if "D7" in str(s.signals.get("monetization_fit") or "") else 1,
            0 if not _has_severe_risk(s) else 1,
            -s.total_score,
            s.keyword,
        ),
    )
    picks: list[KeywordScoreRecord] = []
    used_countries: set[str] = set()
    for item in ranked:
        if len(picks) >= limit:
            break
        if item.country in used_countries:
            continue
        picks.append(item)
        used_countries.add(item.country)
    if len(picks) < limit:
        picked_ids = {(p.country, p.keyword) for p in picks}
        for item in ranked:
            if len(picks) >= limit:
                break
            if (item.country, item.keyword) not in picked_ids:
                picks.append(item)
                picked_ids.add((item.country, item.keyword))
    return picks


def build_dingtalk_global_payload(
    *,
    run_date: str,
    markets_map: dict[str, MarketConfig],
    scores_all: list[KeywordScoreRecord],
    dark_horses_by_market: dict[str, list[DarkHorseApp]],
    degraded_by_country: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    """Build ONE 3-layer pyramid global morning brief suitable for 10–24+ markets on mobile."""
    scores_by_country: dict[str, list[KeywordScoreRecord]] = defaultdict(list)
    modes_seen: set[str] = set()
    for s in scores_all:
        scores_by_country[s.country].append(s)
        modes_seen.add(s.run_mode)

    countries = sorted(
        set(scores_by_country.keys()) | set(dark_horses_by_market.keys()),
        key=lambda c: market_tier_sort_key(c, markets_map),
    )
    mode_txt = "异动对比" if "diff" in modes_seen else "基线扫描"
    non_brand_all = [s for s in scores_all if not s.is_brand]
    go_total = sum(1 for s in non_brand_all if evaluate_opportunity_verdict(s)[0].startswith("🟢"))
    d7_clean_total = sum(
        1
        for s in non_brand_all
        if "D7" in str(s.signals.get("monetization_fit") or "")
        and not _has_severe_risk(s)
        and not evaluate_opportunity_verdict(s)[0].startswith("🔴")
    )

    # Cross-country dark-horse apps (>=2 countries)
    app_places: dict[str, dict[str, Any]] = {}
    for c, horses in dark_horses_by_market.items():
        for dh in horses:
            entry = app_places.setdefault(
                dh.app_id,
                {"title": dh.title, "installs": dh.installs_str, "min_installs": dh.min_installs, "places": {}},
            )
            if c in ("us", "in") and dh.title:
                entry["title"] = dh.title
            prev = entry["places"].get(c)
            if prev is None or dh.rank < prev:
                entry["places"][c] = dh.rank

    shared = [v for v in app_places.values() if len(v["places"]) >= 2]
    shared.sort(
        key=lambda x: (
            -len(x["places"]),
            x["min_installs"] if x["min_installs"] is not None else 10_000_000_000,
            min(x["places"].values()),
        )
    )

    lines = [
        f"### Google Play 全球热词雷达（{run_date} · {len(countries)}国 · {mode_txt}）",
        "",
        f"> 🟢 优先深挖 **{go_total}** 词 ｜ 💰 D7友好无红线 **{d7_clean_total}** 词 ｜ 🚀 跨国黑马 **{len(shared)}** 款",
        "",
    ]

    # Layer 1: Top 3 actionable picks right now
    top_picks = _select_top_actionable_picks(non_brand_all, limit=3)
    if top_picks:
        lines.append("**⚡ 今日最值得优先拆解 Top 3（D7 回本友好优先）**")
        for idx, o in enumerate(top_picks, start=1):
            badge_icon = evaluate_opportunity_verdict(o)[0].split()[0]
            tier_lbl = market_ecpm_tier(o.country, markets_map)
            c_zh = country_short_zh(o.country)
            em = o.signals.get("entry_metrics") or {}
            vel_zh = format_velocity_zh(em.get("max_daily_installs_new"))
            active_new = int(em.get("active_new_apps_365d", em.get("new_apps_365d", 0)) or 0)
            mon_short = format_monetization_fit_zh(o.signals.get("monetization_fit")).split("（")[0]
            kw_disp = format_keyword_with_zh(o.keyword, o.signals.get("zh_gloss", ""), bold=True)
            flags = ("🆕" if o.signals.get("is_new_in_suggest") else "") + (
                "💰" if "D7" in str(o.signals.get("monetization_fit") or "") else ""
            ) + ("⚠️" if o.signals.get("risk_tags") else "")
            lines.append(
                f"{idx}. {badge_icon} `[{tier_lbl}] {o.country.upper()} {c_zh}` {kw_disp} — `{o.total_score:.1f}分` {flags}\n"
                f"   新包峰值 `{vel_zh}` · 活新包 {active_new} 款 · {mon_short}"
            )
        lines.append("")

    # Layer 2: Regional Top highlights (1 compact line per region so 24 markets remain mobile-friendly)
    countries_by_region: dict[str, list[str]] = defaultdict(list)
    for c in countries:
        opps = [s for s in scores_by_country.get(c, []) if not s.is_brand]
        if not opps:
            continue
        reg = (markets_map[c].region if c in markets_map and markets_map[c].region else "other").lower()
        countries_by_region[reg].append(c)

    if countries_by_region:
        lines.append("**🌍 各大区机会速览（按 eCPM 梯队 · 精选高分国别）**")

        def _region_sort_key(reg: str) -> tuple[int, int, str]:
            tier_ranks = [
                {"T1": 0, "T2": 1, "T3": 2}.get(market_ecpm_tier(c, markets_map), 3)
                for c in countries_by_region[reg]
            ]
            best_tier = min(tier_ranks) if tier_ranks else 3
            order_idx = _REGION_DISPLAY_ORDER.index(reg) if reg in _REGION_DISPLAY_ORDER else 99
            return (best_tier, order_idx, reg)

        for reg in sorted(countries_by_region.keys(), key=_region_sort_key):
            reg_countries = sorted(
                countries_by_region[reg],
                key=lambda c: (
                    market_tier_sort_key(c, markets_map)[0],
                    -max((s.total_score for s in scores_by_country[c] if not s.is_brand), default=0.0),
                    c,
                ),
            )
            # Show up to 2 highest-value countries per region to keep mobile card crisp
            max_per_reg = 2 if len(countries) > 6 else len(reg_countries)
            snippets: list[str] = []
            for c in reg_countries[:max_per_reg]:
                opps = sorted(
                    [s for s in scores_by_country[c] if not s.is_brand],
                    key=lambda x: (-x.total_score, x.keyword),
                )
                if not opps:
                    continue
                top_o = opps[0]
                tier_lbl = market_ecpm_tier(c, markets_map)
                c_zh = country_short_zh(c)
                badge_icon = evaluate_opportunity_verdict(top_o)[0].split()[0]
                kw_disp = format_keyword_with_zh(top_o.keyword, top_o.signals.get("zh_gloss", ""), bold=True)
                snippets.append(f"`[{tier_lbl}] {c.upper()} {c_zh}` {badge_icon} {kw_disp} `{top_o.total_score:.0f}`")
            if snippets:
                lines.append(f"- **{region_name_zh(reg)}**：{' ｜ '.join(snippets)}")

    # Layer 3: Cross-country surging dark horses
    if shared:
        lines.append("")
        lines.append("**🚀 多国同步起量黑马 Top 5**")
        for info in shared[:5]:
            sorted_places = sorted(info["places"].items(), key=lambda kv: kv[1])
            p_txt = " · ".join(f"{country_short_zh(ctry)}#{rk}" for ctry, rk in sorted_places[:5])
            if len(sorted_places) > 5:
                p_txt += f" 等{len(sorted_places)}国"
            lines.append(f"- **{len(info['places'])}国** {info['title']}（`{info['installs'] or '-'}`）· {p_txt}")

    if degraded_by_country:
        notes = [f"{country_short_zh(c)}({format_degraded_zh(v)})" for c, v in degraded_by_country.items() if v]
        if notes:
            lines.append("")
            more = f" 等{len(notes)}国" if len(notes) > 3 else ""
            lines.append(f"> 降级提示：{'；'.join(notes[:3])}{more}")

    lines.extend(
        _format_action_links(
            run_date,
            f"data/reports/daily/{run_date}_global_summary.md",
            "查看完整多国 Markdown 总览",
        )
    )

    return {
        "msgtype": "markdown",
        "markdown": {
            "title": f"GP全球热词雷达 {run_date} ({len(countries)}国)",
            "text": "\n".join(lines),
        },
    }


def post_dingtalk_payload(dingtalk_cfg: DingTalkConfig, payload: dict[str, Any]) -> dict[str, Any]:
    if not dingtalk_cfg.webhook_url:
        raise ValueError("DingTalk push is enabled but webhook_url / DINGTALK_WEBHOOK_URL is empty")
    url = sign_dingtalk_webhook(dingtalk_cfg.webhook_url, dingtalk_cfg.secret)
    resp = httpx.post(url, json=payload, timeout=15.0)
    resp.raise_for_status()
    data = resp.json()
    if data.get("errcode", 0) != 0:
        raise RuntimeError(f"DingTalk API error: {data}")
    return data


def send_dingtalk_daily_summary(
    *,
    dingtalk_cfg: DingTalkConfig,
    run_date: str,
    market: MarketConfig,
    run_mode: str,
    scores: list[KeywordScoreRecord],
    dark_horses: list[DarkHorseApp],
    degraded_sources: list[str],
) -> dict[str, Any]:
    payload = build_dingtalk_payload(
        run_date=run_date,
        market=market,
        run_mode=run_mode,
        scores=scores,
        dark_horses=dark_horses,
        degraded_sources=degraded_sources,
        top_n=dingtalk_cfg.top_n,
    )
    return post_dingtalk_payload(dingtalk_cfg, payload)
