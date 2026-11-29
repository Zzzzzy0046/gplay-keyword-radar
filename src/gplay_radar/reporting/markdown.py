from __future__ import annotations

from collections import defaultdict
from typing import Any

from gplay_radar.config import ReportingConfig
from gplay_radar.models import DarkHorseApp, KeywordScoreRecord, MarketConfig
from gplay_radar.reporting.zh_labels import (
    ECPM_TIER_ZH,
    category_zh,
    country_short_zh,
    evaluate_opportunity_verdict,
    format_app_monetization_zh,
    format_degraded_zh,
    format_installs_zh,
    format_keyword_with_zh,
    format_monetization_fit_zh,
    format_sources_zh,
    format_trends_zh,
    format_velocity_zh,
    market_ecpm_tier,
    market_name_zh,
    market_tier_sort_key,
)


def _play_url(app_id: str, country: str = "us", lang: str = "en") -> str:
    return f"https://play.google.com/store/apps/details?id={app_id}&hl={lang}&gl={country}"


def _format_signal_tags(s: KeywordScoreRecord) -> str:
    parts: list[str] = []
    notes = s.signals.get("momentum_notes") or []
    parts.extend(notes[:2])
    em = s.signals.get("entry_metrics") or {}
    active_fresh = em.get("active_fresh_apps_180d", em.get("fresh_apps_180d", 0))
    active_new = em.get("active_new_apps_365d", em.get("new_apps_365d", 0))
    if active_fresh:
        parts.append(f"半年活新包 {active_fresh} 款")
    elif active_new:
        parts.append(f"一年活新包 {active_new} 款")
    max_vel = em.get("max_daily_installs_new")
    if max_vel and max_vel >= 300:
        parts.append(f"新包最高 {format_velocity_zh(max_vel)}")
    active_small5 = em.get("active_small_apps_top5", em.get("small_apps_top5", 0))
    if active_small5:
        parts.append(f"前5中小包 {active_small5}/5")
    t_label = format_trends_zh(s.signals.get("trends_label"))
    if t_label not in ("暂无数据", "趋势接口限流", "搜索量偏低", "波动稀疏/低量"):
        parts.append(f"趋势 {t_label}")
    risk_tags = s.signals.get("risk_tags") or []
    if risk_tags:
        parts.append(risk_tags[0])
    return " · ".join(parts) if parts else "-"


def render_daily_report(
    *,
    run_date: str,
    market: MarketConfig,
    run_mode: str,
    scores: list[KeywordScoreRecord],
    dark_horses: list[DarkHorseApp],
    stats: dict[str, Any],
    degraded_sources: list[str],
    reporting_cfg: ReportingConfig,
) -> str:
    opportunities = [s for s in scores if not s.is_brand][: reporting_cfg.top_opportunities_limit]
    brand_watch = [s for s in scores if s.is_brand][: reporting_cfg.top_brand_watchlist_limit]
    top_horses = dark_horses[: reporting_cfg.top_dark_horse_apps_limit]

    mkt_zh = market_name_zh(market.country, market.lang, market.label)
    tier_code = market_ecpm_tier(market.country, {market.country: market})
    tier_zh = ECPM_TIER_ZH.get(tier_code, tier_code)
    mode_label = (
        "历史异动对比（Diff 模式 · 同词根严格去伪）"
        if run_mode == "diff"
        else "冷启动基线扫描（Baseline 模式 · 连续跑满 2 天自动开启异动对比）"
    )
    clustered_txt = (
        f"（去重聚为 `{stats['clustered_candidates']}` 个独立词群）"
        if stats.get("clustered_candidates") is not None
        else ""
    )

    lines: list[str] = [
        f"# Google Play 选品热词雷达日报 — {run_date} · {mkt_zh}",
        "",
        f"- **市场定位**：`{tier_zh}` ｜ **运行模式**：{mode_label}",
        f"- **采集概况**：联想词 `{stats.get('suggest_count', 0)}` 条 ｜ 榜单应用 `{stats.get('chart_apps_count', 0)}` 款 ｜ 榜单黑马 `{len(dark_horses)}` 款 ｜ 候选词 `{stats.get('candidates_total', 0)}` 个{clustered_txt} ｜ 深度验词 `{stats.get('enriched_count', 0)}` 个 ｜ 请求 `{stats.get('requests_used', 0)}` 次",
    ]
    if degraded_sources:
        lines.append(f"- **降级提醒**：{format_degraded_zh(degraded_sources)}（不影响其余站内信号排序）")
    lines.append("")

    # Executive 30-second briefing callout
    if opportunities:
        lines.append("> **⚡ 今日 30 秒速览（选品结论前置）**")
        for idx, s in enumerate(opportunities[:3], start=1):
            badge, advice = evaluate_opportunity_verdict(s)
            kw_zh = format_keyword_with_zh(s.keyword, s.signals.get("zh_gloss", ""), bold=True)
            lines.append(f"> {idx}. {badge} {kw_zh}（`{s.total_score:.1f}分`）— {advice}")
        lines.append("")

    # Section 1: Main Opportunity Table
    lines.append("## 一、Top 选品机会热词榜（非品牌 · 去重词群 · 按综合可切入度排序）")
    lines.append("")
    if not opportunities:
        lines.append("> 今日暂无符合条件的非品牌机会词。")
        lines.append("")
    else:
        lines.append("| 排名 | 评估 | 关键词（中文译意） | 总分 | 分项（热/入/趋） | 变现结构 | 核心信号与风险提示 |")
        lines.append("|---:|---|---|---:|---|---|---|")
        for idx, s in enumerate(opportunities, start=1):
            badge, _ = evaluate_opportunity_verdict(s)
            c_size = int(s.signals.get("cluster_size") or 1)
            kw_disp = format_keyword_with_zh(s.keyword, s.signals.get("zh_gloss", ""), bold=True)
            if c_size > 1:
                kw_disp += f" `+{c_size - 1}词`"
            mon_fit = format_monetization_fit_zh(s.signals.get("monetization_fit"))
            sub_scores = f"{s.momentum_score:.0f} / {s.entry_score:.0f} / {s.trends_score:.0f}"
            lines.append(
                f"| {idx} | {badge} | {kw_disp} | **{s.total_score:.1f}** | "
                f"`{sub_scores}` | {mon_fit} | {_format_signal_tags(s)} |"
            )
        lines.append("")

        # Deep-dive cards for Top 6 opportunities with clean Markdown tables
        lines.append("### 重点机会词深度拆解（Top 6 竞品格局与变现证据）")
        lines.append("")
        for idx, s in enumerate(opportunities[:6], start=1):
            em = s.signals.get("entry_metrics") or {}
            t_label = format_trends_zh(s.signals.get("trends_label"))
            mon_fit = format_monetization_fit_zh(s.signals.get("monetization_fit"))
            risk_tags = s.signals.get("risk_tags") or []
            variants = s.signals.get("cluster_variants") or []
            badge, advice = evaluate_opportunity_verdict(s)
            kw_title = format_keyword_with_zh(f"`{s.keyword}`", s.signals.get("zh_gloss", ""))

            lines.append(f"#### {idx}. {kw_title} — **{s.total_score:.1f} 分**（{badge}）")
            lines.append("")
            lines.append(f"> **一句话判断**：{advice}")
            lines.append("")

            mon_known = em.get("monetization_known_count", 0)
            mon_detail = (
                f"含广告 `{em.get('ads_apps_top10', 0)}/{mon_known}`、含内购 `{em.get('iap_apps_top10', 0)}/{mon_known}`"
                if mon_known > 0
                else "缓存待刷新"
            )
            risk_txt = " · ".join(risk_tags) if risk_tags else "无显著红线预警"
            lines.append(
                f"- **发现来源**：{format_sources_zh(s.sources)} ｜ **搜索趋势**：`{t_label}`"
            )
            lines.append(
                f"- **竞争格局（前 10）**：有效新包(<1年) `{em.get('active_new_apps_365d', em.get('new_apps_365d', 0))}` 款"
                f"（近半年 `{em.get('active_fresh_apps_180d', em.get('fresh_apps_180d', 0))}` 款，新包最高增速 `{format_velocity_zh(em.get('max_daily_installs_new'))}`）、"
                f"中小包(<100万) `{em.get('active_small_apps_top10', em.get('small_apps_top10', 0))}` 款、"
                f"前 5 巨头(≥5000万) `{em.get('giants_top5', 0)}` 款、标题精确含词 `{em.get('exact_title_hits', 0)}/10`"
            )
            lines.append(f"- **变现与风险**：`{mon_fit}`（{mon_detail}） ｜ **风险提示**：{risk_txt}")
            if variants:
                lines.append(
                    f"- **同词群合并变体（共 {len(variants)} 个）**："
                    + "、".join(f"`{v}`" for v in variants[:6])
                )
            if s.top_apps:
                lines.append("")
                lines.append("| 排名 | 代表应用（点击直达商店） | 累计安装 | 日均增速 | 上线时间 | 变现与内购价位 | 评分 |")
                lines.append("|---:|---|---:|---:|---|---|---:|")
                for app in s.top_apps[:5]:
                    url = _play_url(app["app_id"], market.country, market.lang)
                    inst = format_installs_zh(app.get("real_installs"), app.get("installs") or "")
                    vel = format_velocity_zh(app.get("daily_installs"))
                    rel = app.get("released") or "未知"
                    age_txt = f"（{app['age_days']}天）" if app.get("age_days") is not None else ""
                    mon_app = format_app_monetization_zh(app)
                    score_txt = f"{app['score']}★" if app.get("score") is not None else "-"
                    lines.append(
                        f"| #{app['rank']} | [{app['title']}]({url})<br><sub>{app['developer']}</sub> | "
                        f"`{inst}` | `{vel}` | {rel}{age_txt} | {mon_app} | {score_txt} |"
                    )
            lines.append("")

    # Section 2: Chart Dark-Horse Apps
    lines.append("## 二、品类榜单黑马应用雷达（低安装冲前排 / 排名飙升）")
    lines.append("")
    if not top_horses:
        lines.append("> 今日榜单暂无新增黑马。")
        lines.append("")
    else:
        lines.append("| 品类 | 榜单 | 排名 | 应用名称 | 安装量级 | 触发信号 | 反推需求词 |")
        lines.append("|---|---|---:|---|---|---|---|")
        for dh in top_horses:
            coll_label = "免费榜" if dh.collection == "topselling_free" else "畅销榜"
            url = _play_url(dh.app_id, market.country, market.lang)
            phrases_txt = "、".join(f"`{p}`" for p in dh.extracted_phrases[:3]) or "-"
            reasons_txt = "；".join(dh.reasons)
            lines.append(
                f"| {category_zh(dh.category)} | {coll_label} | #{dh.rank} | "
                f"[{dh.title}]({url}) | `{dh.installs_str or '-'}` | {reasons_txt} | {phrases_txt} |"
            )
        lines.append("")

    # Section 3: Brand Watchlist
    lines.append("## 三、品牌词飙升观察（已自动从主榜分流）")
    lines.append("")
    if not brand_watch:
        lines.append("> 今日无显著品牌词进入候选池。")
        lines.append("")
    else:
        lines.append("| 关键词（中文译意） | 识别依据 | 原始热度(40) | 头号对应应用 |")
        lines.append("|---|---|---:|---|")
        for s in brand_watch:
            top1_txt = "-"
            if s.top_apps:
                a = s.top_apps[0]
                inst = format_installs_zh(a.get("real_installs"), a.get("installs") or "")
                top1_txt = f"[{a['title']}]({_play_url(a['app_id'], market.country, market.lang)})（`{inst}`）"
            kw_disp = format_keyword_with_zh(s.keyword, s.signals.get("zh_gloss", ""), bold=True)
            lines.append(f"| {kw_disp} | {s.brand_reason} | {s.momentum_score:.1f} | {top1_txt} |")
        lines.append("")

    return "\n".join(lines)


def render_weekly_report(
    *,
    start_date: str,
    end_date: str,
    market: MarketConfig,
    scores: list[KeywordScoreRecord],
    reporting_cfg: ReportingConfig,
) -> str:
    """Aggregate 7 days of daily scores to surface persistent, non-flapping opportunities."""
    by_kw: dict[str, list[KeywordScoreRecord]] = defaultdict(list)
    dates_seen: set[str] = set()
    for s in scores:
        dates_seen.add(s.run_date)
        if not s.is_brand:
            by_kw[s.keyword].append(s)

    rolled: list[dict[str, Any]] = []
    for kw, items in by_kw.items():
        items.sort(key=lambda x: x.run_date)
        days = len(items)
        avg_total = round(sum(i.total_score for i in items) / days, 1)
        max_total = round(max(i.total_score for i in items), 1)
        latest = items[-1]
        zh_gloss = next((i.signals.get("zh_gloss", "") for i in reversed(items) if i.signals.get("zh_gloss")), "")
        # Persistence bonus rewards keywords that stayed hot across multiple days
        weekly_rank_score = round(avg_total + min(12.0, (days - 1) * 3.0), 1)
        rolled.append(
            {
                "keyword": kw,
                "zh_gloss": zh_gloss,
                "days": days,
                "avg_total": avg_total,
                "max_total": max_total,
                "weekly_score": weekly_rank_score,
                "latest": latest,
            }
        )
    rolled.sort(key=lambda r: (-r["weekly_score"], -r["days"], -r["max_total"]))

    mkt_zh = market_name_zh(market.country, market.lang, market.label)
    lines = [
        f"# Google Play 选品热词周报 — {start_date} ~ {end_date} · {mkt_zh}",
        "",
        f"- **统计窗口**：覆盖 `{len(dates_seen)}` 个有效采集日，累计追踪 `{len(by_kw)}` 个非品牌机会词",
        "- **周榜说明**：优先突出**连续多天出现且机会分稳定偏高**的词，自动过滤单日偶发抖动。",
        "",
        "## 持续机会热词周榜（Top 25）",
        "",
    ]
    if not rolled:
        lines.append("> 本周期内暂无评分记录，请先连续运行每日采集任务。")
        return "\n".join(lines)

    lines.append("| 排名 | 评估 | 关键词（中文译意） | 周综合分 | 上榜天数 | 日均 / 峰值 | 变现结构 | 最新核心信号 |")
    lines.append("|---:|---|---|---:|---:|---|---|---|")
    for idx, row in enumerate(rolled[: max(25, reporting_cfg.top_opportunities_limit)], start=1):
        latest: KeywordScoreRecord = row["latest"]
        badge, _ = evaluate_opportunity_verdict(latest)
        kw_disp = format_keyword_with_zh(row["keyword"], row["zh_gloss"], bold=True)
        mon_fit = format_monetization_fit_zh(latest.signals.get("monetization_fit"))
        lines.append(
            f"| {idx} | {badge} | {kw_disp} | **{row['weekly_score']:.1f}** | "
            f"{row['days']}/{max(len(dates_seen), 1)} 天 | `{row['avg_total']:.1f} / {row['max_total']:.1f}` | "
            f"{mon_fit} | {_format_signal_tags(latest)} |"
        )
    lines.append("")
    return "\n".join(lines)


def render_global_summary_report(
    *,
    run_date: str,
    markets_map: dict[str, MarketConfig],
    scores_all: list[KeywordScoreRecord],
    dark_horses_by_market: dict[str, list[DarkHorseApp]],
) -> str:
    """Render cross-market daily executive summary in Chinese ordered by eCPM tier."""
    scores_by_country: dict[str, list[KeywordScoreRecord]] = defaultdict(list)
    for s in scores_all:
        scores_by_country[s.country].append(s)

    countries = sorted(
        set(scores_by_country.keys()) | set(dark_horses_by_market.keys()),
        key=lambda c: market_tier_sort_key(c, markets_map),
    )

    # Aggregate dark-horse apps across markets by app_id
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
                },
            )
            entry["categories"].add(dh.category)
            prev = entry["placements"].get(country)
            if prev is None or dh.rank < prev["rank"]:
                entry["placements"][country] = {
                    "rank": dh.rank,
                    "collection": "免费" if dh.collection == "topselling_free" else "畅销",
                    "category": dh.category,
                }
            if country in ("us", "in") and dh.title:
                entry["title"] = dh.title

    cross_country_horses = [
        info for info in app_markets.values() if len(info["placements"]) >= 2
    ]
    cross_country_horses.sort(
        key=lambda x: (
            -len(x["placements"]),
            x["min_installs"] if x["min_installs"] is not None else 10_000_000_000,
            min(p["rank"] for p in x["placements"].values()),
        )
    )

    country_zh_list = "、".join(f"{country_short_zh(c)}({c.upper()})" for c in countries)
    lines: list[str] = [
        f"# Google Play 多国跨市场选品热词总览 — {run_date}",
        "",
        f"- **覆盖市场**：`{len(countries)}` 个国家（{country_zh_list}）",
        f"- **跨国共现黑马**：`{len(cross_country_horses)}` 款应用（同时在 `≥2` 个国家冲榜的低安装/飙升应用）",
        "",
    ]

    # Global top picks across all markets (prefer T1 & high score without severe risk)
    all_opps = [s for s in scores_all if not s.is_brand]
    if all_opps:
        all_opps.sort(
            key=lambda s: (
                0 if evaluate_opportunity_verdict(s)[0].startswith("🟢") else 1,
                market_tier_sort_key(s.country, markets_map)[0],
                -s.total_score,
            )
        )
        lines.append("> **⚡ 今日全球最值得优先深挖 Top 5**")
        for idx, o in enumerate(all_opps[:5], start=1):
            badge, advice = evaluate_opportunity_verdict(o)
            tier_code = market_ecpm_tier(o.country, markets_map)
            kw_disp = format_keyword_with_zh(o.keyword, o.signals.get("zh_gloss", ""), bold=True)
            lines.append(
                f"> {idx}. `[{tier_code} · {country_short_zh(o.country)}]` {badge} {kw_disp}（`{o.total_score:.1f}分`）— {advice}"
            )
        lines.append("")

    lines.extend(
        [
            "## 一、各国 Top 3 机会热词速览（按 eCPM 价值梯队排序）",
            "",
            "| eCPM 梯队 | 市场 | 黑马数 | Top 3 选品机会词（附中文译意 · 含评估/风险标示） | 单国日报 |",
            "|---|---|---:|---|---|",
        ]
    )

    for c in countries:
        m = markets_map.get(c, MarketConfig(country=c, lang="en", label=c.upper(), region="-"))
        tier_code = market_ecpm_tier(c, markets_map)
        tier_zh = ECPM_TIER_ZH.get(tier_code, tier_code)
        opps = [s for s in scores_by_country.get(c, []) if not s.is_brand]
        opps.sort(key=lambda x: (-x.total_score, x.keyword))
        top3_parts: list[str] = []
        for o in opps[:3]:
            badge_icon = evaluate_opportunity_verdict(o)[0].split()[0]
            extra = ""
            if o.signals.get("is_new_in_suggest"):
                extra += "🆕"
            if o.signals.get("risk_tags"):
                extra += "⚠️"
            c_sz = int(o.signals.get("cluster_size") or 1)
            c_txt = f" `+{c_sz - 1}`" if c_sz > 1 else ""
            kw_disp = format_keyword_with_zh(o.keyword, o.signals.get("zh_gloss", ""), bold=True)
            top3_parts.append(f"{badge_icon} {kw_disp}{c_txt} `{o.total_score:.0f}分`{extra}")
        top3 = "<br>".join(top3_parts) or "-"
        dh_count = len(dark_horses_by_market.get(c, []))
        rel_link = f"[查看 {country_short_zh(c)} 日报]({run_date}_{c}.md)"
        lines.append(
            f"| `{tier_zh}` | {market_name_zh(c, m.lang, m.label)} | {dh_count} | {top3} | {rel_link} |"
        )

    lines.append("")
    lines.append("## 二、跨国同步起量黑马应用雷达（多国共现信号）")
    lines.append("")
    if not cross_country_horses:
        lines.append("> 今日暂无同时在 2 个及以上国家榜单出现的低安装/飙升黑马应用。")
        lines.append("")
    else:
        lines.append("| 覆盖国数 | 应用名称 | 安装量级 | 品类 | 各国榜单占位 |")
        lines.append("|---:|---|---|---|---|")
        for info in cross_country_horses[:25]:
            url = _play_url(info["app_id"], "us", "en")
            cats = "、".join(sorted(category_zh(cat) for cat in info["categories"]))
            places = " · ".join(
                f"{country_short_zh(ctry)} {p['collection']}#{p['rank']}"
                for ctry, p in sorted(info["placements"].items(), key=lambda kv: kv[1]["rank"])
            )
            lines.append(
                f"| **{len(info['placements'])}国** | [{info['title']}]({url}) | "
                f"`{info['installs_str'] or '-'}` | {cats} | {places} |"
            )
        lines.append("")

    return "\n".join(lines)


def render_inspect_card(
    scored: KeywordScoreRecord,
    suggestions: list[str],
    *,
    country: str,
    lang: str,
) -> str:
    """Render a clean, fully localized Chinese terminal inspection card for a single keyword."""
    em = scored.signals.get("entry_metrics") or {}
    mon_fit = format_monetization_fit_zh(scored.signals.get("monetization_fit"))
    risk_tags = scored.signals.get("risk_tags") or []
    t_label = format_trends_zh(scored.signals.get("trends_label"))
    badge, advice = evaluate_opportunity_verdict(scored)
    kw_title = format_keyword_with_zh(scored.keyword, scored.signals.get("zh_gloss", ""))
    mkt_zh = market_name_zh(country, lang)
    brand_txt = (
        f"⚠️ 是 — {scored.brand_reason}" if scored.is_brand else "✅ 否（通用需求词）"
    )
    mon_known = em.get("monetization_known_count", 0)
    mon_detail = (
        f"含广告 {em.get('ads_apps_top10', 0)}/{mon_known} · 含内购 {em.get('iap_apps_top10', 0)}/{mon_known}"
        if mon_known > 0
        else "待刷新"
    )

    sep = "=" * 72
    lines = [
        sep,
        f"🔍 Google Play 选品即时验词报告：{kw_title}",
        f"市场：{mkt_zh} ｜ 综合评分：{scored.total_score:.1f} / 100 ｜ 评估：{badge}",
        sep,
        "",
        "【一句话选品结论】",
        f"> {advice}",
        "",
        "【核心评分与商业画像】",
        f"  · 分项得分：热度 {scored.momentum_score:.1f}/40 ｜ 可切入 {scored.entry_score:.1f}/45 ｜ 趋势 {scored.trends_score:.1f}/15",
        f"  · 品牌属性：{brand_txt}",
        f"  · 变现结构：{mon_fit}（{mon_detail}）",
        f"  · 风险提示：{' · '.join(risk_tags) if risk_tags else '无显著红线预警'}",
        f"  · 搜索趋势：{t_label}",
        "",
        "【SERP 前 10 竞争格局】",
        f"  · 有效新包（<1年）：{em.get('active_new_apps_365d', em.get('new_apps_365d', 0))} 款"
        f"（近半年 {em.get('active_fresh_apps_180d', em.get('fresh_apps_180d', 0))} 款 ｜ 新包最高日增 {format_velocity_zh(em.get('max_daily_installs_new'))}）",
        f"  · 中小体量包（<100万）：{em.get('active_small_apps_top10', em.get('small_apps_top10', 0))} 款"
        f" ｜ 前 5 巨头（≥5000万）：{em.get('giants_top5', 0)} 款"
        f" ｜ 标题精确含词：{em.get('exact_title_hits', 0)}/10",
        "",
        "【搜索前 5 竞品拆解】",
    ]
    if not scored.top_apps:
        lines.append("  （暂无搜索结果）")
    else:
        for app in scored.top_apps:
            inst = format_installs_zh(app.get("real_installs"), app.get("installs") or "")
            rel = app.get("released") or "未知"
            vel = format_velocity_zh(app.get("daily_installs"))
            mon = format_app_monetization_zh(app)
            sc = f"{app['score']}★" if app.get("score") is not None else "暂无评分"
            lines.append(
                f"  #{app['rank']} {app['title']}（{inst} · 日均 {vel} · {rel} 上线 · {sc}）"
            )
            lines.append(f"     变现：{mon} ｜ 开发商：{app['developer']} ｜ 包名：{app['app_id']}")

    lines.append("")
    lines.append(f"【原生联想延伸词（共 {len(suggestions)} 个）】")
    if suggestions:
        for idx, sg in enumerate(suggestions[:8], start=1):
            lines.append(f"  {idx}. {sg}")
    else:
        lines.append("  （暂无联想词）")
    lines.append(sep)
    return "\n".join(lines)
