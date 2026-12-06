from __future__ import annotations

import argparse
import logging
import sys
from datetime import date
from pathlib import Path

from gplay_radar.collectors.app_detail import AppDetailCollector
from gplay_radar.collectors.charts import ChartsCollector
from gplay_radar.collectors.http_client import ThrottledHttpClient
from gplay_radar.collectors.serp import SerpCollector
from gplay_radar.collectors.suggest import SuggestCollector
from gplay_radar.collectors.trends import TrendsCollector
from gplay_radar.config import load_config
from gplay_radar.pipeline.runner import RadarPipeline
from gplay_radar.reporting.markdown import render_inspect_card
from gplay_radar.storage.db import connect_db, init_db, merge_sqlite_dbs, prune_sqlite_db


def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def _cmd_init_db(config_path: Path) -> int:
    cfg = load_config(config_path)
    conn = connect_db(cfg.storage.db_path)
    init_db(conn)
    conn.close()
    print(f"Initialized SQLite database at: {cfg.storage.db_path}")
    return 0


def _cmd_check_health(config_path: Path) -> int:
    cfg = load_config(config_path)
    proxy = cfg.resolved_proxy()
    print(f"Proxy: {proxy or '(none / direct)'}")
    http = ThrottledHttpClient(cfg.network, proxy=proxy)
    trends = TrendsCollector(http, timeframe=cfg.funnel.trends_timeframe)
    ok = True
    try:
        sug = SuggestCollector(http).fetch("pdf scanner", country="us", lang="en")
        print(f"[OK] Suggest (IJ4APc): {len(sug)} items -> {sug[:3]}")
    except Exception as exc:
        ok = False
        print(f"[FAIL] Suggest (IJ4APc): {exc}")

    try:
        charts = ChartsCollector(http).fetch_chart("TOOLS", "topselling_free", count=10, country="us", lang="en")
        print(f"[OK] Charts (vyAe2 TOOLS): {len(charts)} items -> #1 {charts[0].title} ({charts[0].installs_str})")
    except Exception as exc:
        ok = False
        print(f"[FAIL] Charts (vyAe2): {exc}")

    try:
        serp = SerpCollector(http).search("pdf scanner", country="us", lang="en", top_n=3)
        print(f"[OK] SERP Search: {len(serp)} items -> #1 {serp[0].title}")
        det = AppDetailCollector(http).fetch(serp[0].app_id, country="us", lang="en")
        print(f"[OK] App Detail: {det.app_id} released={det.released} installs={det.real_installs}")
    except Exception as exc:
        ok = False
        print(f"[FAIL] SERP/Detail: {exc}")

    try:
        tr = trends.fetch_keyword("pdf scanner", country="us", lang="en")
        print(f"[{tr.status.upper()}] Google Trends: avg7d={tr.avg_7d} slope={tr.slope_pct}%")
    except Exception as exc:
        print(f"[WARN] Google Trends: {exc}")
    finally:
        trends.close()
        http.close()

    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="gplay-radar",
        description="Google Play Keyword Monitoring & Opportunity Discovery Radar",
    )
    parser.add_argument(
        "--config",
        default="config.yaml",
        help="Path to config.yaml (default: ./config.yaml)",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable debug logs")

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="Initialize SQLite database tables")
    sub.add_parser("check-health", help="Verify live connectivity to all 4 public data sources")

    merge_p = sub.add_parser("merge-db", help="Merge shard SQLite databases into one target database")
    merge_p.add_argument("--target", required=True, help="Target SQLite DB path")
    merge_p.add_argument("sources", nargs="+", help="Source shard SQLite DB path(s)")

    prune_p = sub.add_parser("prune-db", help="Prune expired snapshots, trim chart descriptions, and vacuum SQLite DB")
    prune_p.add_argument("--db", help="SQLite DB path (defaults to storage.db_path in config.yaml)")
    prune_p.add_argument("--date", help="Reference date (YYYY-MM-DD, defaults to today)")
    prune_p.add_argument("--chart-days", type=int, default=14, help="Days to retain chart_snapshots (default: 14)")
    prune_p.add_argument("--serp-days", type=int, default=14, help="Days to retain serp_snapshots (default: 14)")
    prune_p.add_argument("--suggest-days", type=int, default=21, help="Days to retain suggest_snapshots (default: 21)")
    prune_p.add_argument("--trends-days", type=int, default=30, help="Days to retain trends_snapshots (default: 30)")
    prune_p.add_argument("--cache-days", type=int, default=30, help="Days to retain apps_cache (default: 30)")
    prune_p.add_argument("--scores-days", type=int, default=90, help="Days to retain keyword_scores & runs (default: 90)")

    run_parser = sub.add_parser("run", help="Run daily or weekly monitoring pipeline")
    run_sub = run_parser.add_subparsers(dest="run_type", required=True)

    daily_p = run_sub.add_parser("daily", help="Run daily discovery, enrichment, scoring & report")
    daily_p.add_argument("--date", help="Override run date (YYYY-MM-DD)")
    daily_p.add_argument("--market", help="Filter country code(s), e.g. us or de,vn,th,br,sa")
    daily_p.add_argument("--region", help="Filter region(s): na, eu, sea, latam, mena, south_asia")
    daily_p.add_argument("--no-trends", action="store_true", help="Skip Google Trends step")
    daily_p.add_argument("--no-push", action="store_true", help="Skip DingTalk push")
    daily_p.add_argument(
        "--shard-only",
        action="store_true",
        help="Skip cross-market summary/dashboard/push (used in parallel CI shards before merge-db + publish)",
    )

    publish_p = run_sub.add_parser(
        "publish",
        help="Publish global summary, interactive dashboard, optional weekly rollup, and DingTalk card from SQLite",
    )
    publish_p.add_argument("--date", help="Run date (YYYY-MM-DD)")
    publish_p.add_argument("--weekly", action="store_true", help="Also regenerate 7-day rolling weekly reports")
    publish_p.add_argument("--market", help="Optional country filter for weekly reports")
    publish_p.add_argument("--region", help="Optional region filter for weekly reports")
    publish_p.add_argument("--no-push", action="store_true", help="Skip DingTalk push")

    weekly_p = run_sub.add_parser("weekly", help="Generate 7-day rolling opportunity weekly report")
    weekly_p.add_argument("--date", help="End date of 7-day window (YYYY-MM-DD)")
    weekly_p.add_argument("--market", help="Filter country code(s), e.g. us or de,br")
    weekly_p.add_argument("--region", help="Filter region(s): na, eu, sea, latam, mena, south_asia")

    global_p = run_sub.add_parser("global-summary", help="Regenerate cross-market daily summary from SQLite")
    global_p.add_argument("--date", help="Run date (YYYY-MM-DD)")

    dash_p = run_sub.add_parser("dashboard", help="Generate interactive Chinese HTML visual decision dashboard")
    dash_p.add_argument("--date", help="Run date (YYYY-MM-DD)")

    insp_p = sub.add_parser("inspect", help="Live-inspect opportunity score for a single keyword")
    insp_p.add_argument("keyword", help="Keyword to inspect, e.g. 'coin identifier'")
    insp_p.add_argument("--country", default="us", help="Store country code (default: us)")
    insp_p.add_argument("--lang", default="en", help="Store language code (default: en)")
    insp_p.add_argument("--no-trends", action="store_true", help="Skip Google Trends")

    args = parser.parse_args(argv)
    _setup_logging(args.verbose)
    config_path = Path(args.config)

    if args.command == "init-db":
        return _cmd_init_db(config_path)
    if args.command == "check-health":
        return _cmd_check_health(config_path)
    if args.command == "merge-db":
        stats = merge_sqlite_dbs(args.target, args.sources)
        print(
            f"Merged {stats['sources_merged']} shard DB(s) into {args.target} "
            f"(new_runs={stats['new_runs']}, rows_written={stats['rows_written']})"
        )
        return 0
    if args.command == "prune-db":
        target_db = Path(args.db) if args.db else load_config(config_path).storage.db_path
        ref_date = date.fromisoformat(args.date) if args.date else None
        stats = prune_sqlite_db(
            target_db,
            ref_date=ref_date,
            keep_chart_days=args.chart_days,
            keep_serp_days=args.serp_days,
            keep_suggest_days=args.suggest_days,
            keep_trends_days=args.trends_days,
            keep_app_cache_days=args.cache_days,
            keep_scores_days=args.scores_days,
        )
        mb_before = stats["size_before_bytes"] / (1024 * 1024)
        mb_after = stats["size_after_bytes"] / (1024 * 1024)
        print(
            f"Pruned {target_db}: descriptions_cleared={stats['descriptions_cleared']}, "
            f"rows_deleted={stats['rows_deleted']}, size={mb_before:.2f}MB -> {mb_after:.2f}MB"
        )
        return 0

    cfg = load_config(config_path)
    pipeline = RadarPipeline(cfg)
    try:
        if args.command == "run" and args.run_type == "daily":
            ref_date = date.fromisoformat(args.date) if args.date else None
            summaries = pipeline.run_daily(
                run_date=ref_date,
                market_filter=args.market,
                region_filter=args.region,
                skip_trends=args.no_trends,
                skip_push=args.no_push,
                skip_publish=args.shard_only,
            )
            for s in summaries:
                print(
                    f"[{s.status.upper()}] {s.run_date} ({s.country.upper()}/{s.lang}) | mode={s.mode} | "
                    f"suggests={s.suggest_count} | charts={s.chart_apps_count} | dark_horses={s.dark_horse_count} | "
                    f"opportunities={s.scored_opportunities_count} | requests={s.requests_used}"
                )
                print(f"Report saved to: {s.report_path}")
            if summaries and summaries[-1].global_summary_path:
                print(f"Global summary saved to: {summaries[-1].global_summary_path}")
            if summaries and summaries[-1].dashboard_path:
                print(f"Visual dashboard saved to: {summaries[-1].dashboard_path}")
            return 0

        if args.command == "run" and args.run_type == "publish":
            ref_date = date.fromisoformat(args.date) if args.date else None
            pub = pipeline.publish_daily(
                run_date=ref_date,
                skip_push=args.no_push,
                run_weekly=args.weekly,
                market_filter=args.market,
                region_filter=args.region,
            )
            if pub.get("global_summary_path"):
                print(f"Global summary saved to: {pub['global_summary_path']}")
            if pub.get("dashboard_path"):
                print(f"Visual dashboard saved to: {pub['dashboard_path']}")
            if pub.get("dingtalk_preview_path"):
                print(f"DingTalk preview saved to: {pub['dingtalk_preview_path']}")
            for wp in pub.get("weekly_paths") or []:
                print(f"Weekly report saved to: {wp}")
            if pub.get("dingtalk_pushed"):
                print("DingTalk summary pushed successfully.")
            return 0

        if args.command == "run" and args.run_type == "weekly":
            ref_date = date.fromisoformat(args.date) if args.date else None
            paths = pipeline.run_weekly(
                end_date=ref_date,
                market_filter=args.market,
                region_filter=args.region,
            )
            for p in paths:
                print(f"Weekly report saved to: {p}")
            return 0

        if args.command == "run" and args.run_type == "global-summary":
            ref_date = date.fromisoformat(args.date) if args.date else None
            gpath = pipeline.generate_global_summary(run_date=ref_date)
            if gpath:
                print(f"Global summary saved to: {gpath}")
            else:
                print("Need at least 2 markets with data on that date to generate global summary.")
            return 0

        if args.command == "run" and args.run_type == "dashboard":
            ref_date = date.fromisoformat(args.date) if args.date else None
            dpath = pipeline.generate_dashboard(run_date=ref_date)
            if dpath:
                print(f"Visual dashboard saved to: {dpath}")
            else:
                print("No scored keyword data found on that date to build dashboard.")
            return 0

        if args.command == "inspect":
            scored, suggestions = pipeline.inspect_keyword(
                args.keyword,
                country=args.country,
                lang=args.lang,
                skip_trends=args.no_trends,
            )
            print(render_inspect_card(scored, suggestions, country=args.country, lang=args.lang))
            return 0
    finally:
        pipeline.close()

    return 0


if __name__ == "__main__":
    sys.exit(main())
