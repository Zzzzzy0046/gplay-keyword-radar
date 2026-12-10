from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from gplay_radar.collectors.http_client import parse_installs, ThrottledHttpClient
from gplay_radar.collectors.trends import TrendsCollector, parse_trends_multiline
from gplay_radar.config import NetworkConfig, ScoringConfig
from gplay_radar.models import (
    AppDetailRecord,
    ChartAppRecord,
    KeywordCandidate,
    MarketConfig,
    SerpAppRecord,
    SuggestRecord,
    TrendsRecord,
)
from gplay_radar.pipeline.diff import cluster_keyword_candidates
from gplay_radar.pipeline.normalize import extract_phrases_from_chart_app
from gplay_radar.pipeline.runner import prune_old_dashboards
from gplay_radar.pipeline.scoring import detect_brand_keyword, score_keyword
from gplay_radar.reporting.dashboard import build_dashboard_payload, render_html_dashboard
from gplay_radar.reporting.dingtalk import build_dingtalk_global_payload
from gplay_radar.reporting.markdown import render_daily_report, render_inspect_card
from gplay_radar.reporting.zh_labels import clean_price_range_zh, evaluate_opportunity_verdict, polish_zh_gloss
from gplay_radar.storage.db import connect_db, init_db, merge_sqlite_dbs, prune_sqlite_db
from gplay_radar.storage.repository import RadarRepository


def _app(
    rank: int,
    app_id: str,
    title: str,
    dev: str,
    installs: int,
    age_days: int,
    *,
    contains_ads: bool | None = True,
    offers_iap: bool | None = True,
    iap_price: str = "$2.99 - $49.99",
    summary: str = "",
):
    serp = SerpAppRecord("kw", rank, app_id, title, dev, f"{installs:,}+", installs, 4.5)
    detail = AppDetailRecord(
        app_id=app_id,
        country="us",
        lang="en",
        title=title,
        developer=dev,
        genre_id="TOOLS",
        released="2026-06-01",
        age_days=age_days,
        installs_str=f"{installs:,}+",
        real_installs=installs,
        ratings=2000,
        score=4.5,
        summary=summary,
        updated_ts=None,
        fetched_at="2026-11-28T00:00:00+00:00",
        contains_ads=contains_ads,
        offers_iap=offers_iap,
        iap_price_range=iap_price,
        is_free=True,
        reviews_count=500,
    )
    return serp, detail


class TestOptimizations(unittest.TestCase):
    def test_parse_installs_handles_abbreviations_and_localized_numbers(self) -> None:
        self.assertEqual(parse_installs("10.000.000+"), 10_000_000)
        self.assertEqual(parse_installs("+10,000,000"), 10_000_000)
        self.assertEqual(parse_installs("10M+"), 10_000_000)
        self.assertEqual(parse_installs("1.5M+"), 1_500_000)
        self.assertEqual(parse_installs("500K+"), 500_000)
        self.assertEqual(parse_installs("10 Mio.+"), 10_000_000)
        self.assertEqual(parse_installs("100 Tsd.+"), 100_000)
        self.assertEqual(parse_installs("1B+"), 1_000_000_000)

    def test_trends_sparse_spike_and_cutoff_artifact_guards(self) -> None:
        # 1) Single-day spike (27 zeros + one 100): must be marked sparse, NOT +286% surge
        spike_tl = [{"formattedAxisTime": f"D{i}", "value": [0], "isPartial": False} for i in range(26)]
        spike_tl.append({"formattedAxisTime": "D26", "value": [100], "isPartial": False})
        spike_tl.append({"formattedAxisTime": "D27", "value": [0], "isPartial": False})
        rec_spike = parse_trends_multiline(")]}',\n" + json.dumps({"default": {"timelineData": spike_tl}}), "ranked gym workouts")
        self.assertEqual(rec_spike.status, "sparse")
        self.assertIsNone(rec_spike.slope_pct)

        # 2) Leading zero-block cutoff artifact (14 zeros then steady ~70 for 14 days): must be flat, NOT +194%
        cutoff_tl = [{"formattedAxisTime": f"Z{i}", "value": [0], "isPartial": False} for i in range(14)]
        cutoff_tl += [{"formattedAxisTime": f"A{i}", "value": [70], "isPartial": False} for i in range(14)]
        rec_cutoff = parse_trends_multiline(")]}',\n" + json.dumps({"default": {"timelineData": cutoff_tl}}), "coin identifier")
        self.assertEqual(rec_cutoff.status, "ok")
        self.assertIsNotNone(rec_cutoff.slope_pct)
        self.assertLess(abs(rec_cutoff.slope_pct or 0.0), 10.0)

        # 3) hasData=false points skipped cleanly
        hd_tl = [{"formattedAxisTime": f"M{i}", "value": [0], "hasData": [False], "isPartial": False} for i in range(10)]
        hd_tl += [{"formattedAxisTime": f"P{i}", "value": [50], "hasData": [True], "isPartial": False} for i in range(14)]
        rec_hd = parse_trends_multiline(")]}',\n" + json.dumps({"default": {"timelineData": hd_tl}}), "pdf scanner")
        self.assertEqual(rec_hd.status, "ok")
        self.assertEqual(rec_hd.slope_pct, 0.0)

    def test_trends_per_market_reset_with_circuit_breaker(self) -> None:
        http = ThrottledHttpClient(NetworkConfig(min_delay_seconds=0.0, max_delay_seconds=0.0))
        tc = TrendsCollector(http)
        try:
            tc.degraded = True
            tc._consecutive_429 = 2
            tc.reset_for_market()
            self.assertFalse(tc.degraded)  # recovers after 1 degraded market

            tc.degraded = True
            tc.reset_for_market()
            self.assertFalse(tc.degraded)  # recovers after 2nd degraded market

            tc.degraded = True
            tc.reset_for_market()
            self.assertTrue(tc.degraded)  # 3rd consecutive degraded market trips global breaker
        finally:
            tc.close()
            http.close()

    def test_candidate_clustering_merges_near_duplicate_variants(self) -> None:
        cands = [
            KeywordCandidate(keyword="tv futebol ao vivo", pre_score=40.0, sources=["chart:ENTERTAINMENT"]),
            KeywordCandidate(keyword="tv futebol ao vivo brasil", pre_score=38.0, sources=["suggest:dh"]),
            KeywordCandidate(keyword="futebol ao vivo", pre_score=36.0, sources=["suggest:dh"]),
            KeywordCandidate(keyword="tv futebol", pre_score=34.0, sources=["suggest:dh"]),
            KeywordCandidate(keyword="contador de calorias", pre_score=30.0, sources=["suggest:core_pt"]),
        ]
        clustered = cluster_keyword_candidates(cands, lang="pt")
        self.assertEqual(len(clustered), 2)
        self.assertEqual(clustered[0].keyword, "tv futebol ao vivo")
        self.assertEqual(len(clustered[0].cluster_variants), 3)
        self.assertEqual(clustered[1].keyword, "contador de calorias")

    def test_chart_phrase_extraction_skips_developer_brands_and_dangling_fillers(self) -> None:
        self.assertEqual(extract_phrases_from_chart_app("LIDL Connect", developer="Lidl", lang="de"), [])
        self.assertEqual(extract_phrases_from_chart_app("Bambu Handy", developer="Bambu Lab", lang="en"), [])
        pt_phrases = extract_phrases_from_chart_app("TV Futebol Ao Vivo", developer="Indie", lang="pt")
        self.assertNotIn("tv futebol ao", pt_phrases)

    def test_brand_detection_fixes_false_negatives_and_false_positives(self) -> None:
        cfg = ScoringConfig(blacklist_terms=["google"])

        # False negative 1: space-split brand "loop me" vs #1 "LoopMe"
        p_loop = [
            _app(1, "com.loopme", "LoopMe", "LoopMe Group AB", 20_000, 300),
            _app(2, "com.other", "Random Filter App", "OtherDev", 500_000, 200),
        ]
        is_b, _ = detect_brand_keyword("loop me", [p[0] for p in p_loop], {p[1].app_id: p[1] for p in p_loop}, set(), cfg)
        self.assertTrue(is_b)

        # False negative 2: suffix brand "ai translator lingofy" vs #1 "Lingofy: AI Translator"
        p_lingo = [
            _app(1, "com.lingofy", "Lingofy: AI Translator", "Factictionary", 500, 90),
            _app(2, "com.tr2", "Voice Translator Pro", "Other", 1_000_000, 500),
        ]
        is_b2, _ = detect_brand_keyword("ai translator lingofy", [p[0] for p in p_lingo], {p[1].app_id: p[1] for p in p_lingo}, set(), cfg)
        self.assertTrue(is_b2)

        # False negative 3: chart-origin coined brand "nyxar vpn" not even #1 in SERP
        p_vpn = [
            _app(1, "com.clearvpn", "ClearVPN - Fast VPN", "MacPaw", 1_500_000, 1000),
            _app(2, "com.starvpn", "StarVPN Proxy", "Star Inc", 800_000, 900),
        ]
        is_b3, _ = detect_brand_keyword(
            "nyxar vpn",
            [p[0] for p in p_vpn],
            {p[1].app_id: p[1] for p in p_vpn},
            set(),
            cfg,
            lang="de",
            chart_apps=[{"title": "Nyxar VPN", "developer": "Auralis"}],
        )
        self.assertTrue(is_b3)

        # False positives fixed: generic everyday category terms never flagged as brand
        p_vd = [
            _app(1, "com.inshot.vd", "Video Downloader", "InShot Inc.", 239_000_000, 2000),
            _app(2, "com.other.vd", "All Video Saver", "Dev2", 5_000_000, 500),
        ]
        is_b4, _ = detect_brand_keyword("video downloader", [p[0] for p in p_vd], {p[1].app_id: p[1] for p in p_vd}, set(), cfg)
        self.assertFalse(is_b4)

        p_de = [
            _app(1, "com.moula.wecker", "Einfacher Wecker", "Moula Software", 52_000_000, 3000),
            _app(2, "com.alarm2", "Wecker & Timer", "Dev2", 2_000_000, 1000),
        ]
        is_b5, _ = detect_brand_keyword("einfacher wecker", [p[0] for p in p_de], {p[1].app_id: p[1] for p in p_de}, set(), cfg, lang="de")
        self.assertFalse(is_b5)

    def test_monetization_fit_zombie_filter_demand_floor_and_risk_tags(self) -> None:
        cfg = ScoringConfig()

        # Zombie dead puddle: all <2K installs, no ads/IAP, sparse Trends -> penalized & tagged
        zombies = [
            _app(i, f"com.z{i}", f"Random Utility {i}", f"Dev{i}", 500, 100, contains_ads=False, offers_iap=False)
            for i in range(1, 7)
        ]
        z_score = score_keyword(
            KeywordCandidate(keyword="obscure dead query", best_suggest_rank=5),
            [p[0] for p in zombies],
            {p[1].app_id: p[1] for p in zombies},
            TrendsRecord("obscure dead query", 0.0, 0.0, None, 0, 0, status="sparse"),
            run_date="2026-11-28",
            country="us",
            lang="en",
            run_mode="diff",
            scoring_cfg=cfg,
        )
        self.assertTrue(z_score.signals["entry_metrics"]["low_demand_warning"])
        self.assertIn("⚠️ 低量疑似死词", z_score.signals["risk_tags"])
        self.assertIn("⚠️ 竞品无明显变现", z_score.signals["risk_tags"])
        self.assertLess(z_score.entry_score, 12.0)

        # Healthy Ads+IAP breakout niche with copyright risk badge (e.g. BR futebol ao vivo)
        healthy = [
            _app(i, f"com.f{i}", f"TV Futebol {i}", f"Dev{i}", 400_000, 150, contains_ads=True, offers_iap=False)
            for i in range(1, 7)
        ]
        h_score = score_keyword(
            KeywordCandidate(keyword="tv futebol ao vivo", best_suggest_rank=1, is_new_in_suggest=True),
            [p[0] for p in healthy],
            {p[1].app_id: p[1] for p in healthy},
            TrendsRecord("tv futebol ao vivo", 60.0, 55.0, 9.0, 60, 75, status="ok"),
            run_date="2026-11-28",
            country="br",
            lang="pt",
            run_mode="diff",
            scoring_cfg=cfg,
        )
        self.assertEqual(h_score.signals["monetization_fit"], "纯广告主导(D7极友好)")
        self.assertIn("⚠️ 版权/侵权高封号风险", h_score.signals["risk_tags"])
        self.assertGreater(h_score.entry_score, 35.0)

    def test_sqlite_auto_migration_and_dynamic_age_recompute(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        # Simulate pre-upgrade legacy apps_cache without the 5 new columns
        conn.execute(
            """
            CREATE TABLE apps_cache (
                app_id TEXT NOT NULL, country TEXT NOT NULL, lang TEXT NOT NULL,
                title TEXT NOT NULL, developer TEXT NOT NULL, genre_id TEXT DEFAULT '',
                released TEXT, age_days INTEGER, installs_str TEXT DEFAULT '',
                real_installs INTEGER, ratings INTEGER, score REAL, summary TEXT DEFAULT '',
                updated_ts INTEGER, fetched_at TEXT NOT NULL,
                PRIMARY KEY (app_id, country, lang)
            )
            """
        )
        conn.execute(
            """
            INSERT INTO apps_cache VALUES
            ('com.old', 'us', 'en', 'Old App', 'Dev', 'TOOLS', '2026-11-01', 10,
             '100,000+', 120000, 500, 4.4, 'sum', NULL, '2026-11-27T00:00:00+00:00')
            """
        )
        conn.commit()

        # init_db must safely migrate without dropping existing rows
        init_db(conn)
        repo = RadarRepository(conn)
        cached = repo.get_cached_app("com.old", "us", "en", ttl_days=30, ref_date=date(2026, 11, 28))
        self.assertIsNotNone(cached)
        self.assertEqual(cached.age_days, 27)  # dynamically recomputed from 2026-11-01 to 2026-11-28!
        self.assertIsNone(cached.contains_ads)
        conn.close()

    def test_dingtalk_global_orders_by_ecpm_tier_and_links_pages_dashboard(self) -> None:
        markets = {
            "id": MarketConfig(country="id", lang="id", label="ID", region="sea", ecpm_tier="T3"),
            "br": MarketConfig(country="br", lang="pt", label="BR", region="latam", ecpm_tier="T2"),
            "us": MarketConfig(country="us", lang="en", label="US", region="na", ecpm_tier="T1"),
        }
        cfg = ScoringConfig()
        p = [_app(1, "com.a", "Tool A", "Dev", 300_000, 120)]
        scores = [
            score_keyword(KeywordCandidate("kw id"), [p[0][0]], {p[0][1].app_id: p[0][1]}, None, run_date="2026-11-28", country="id", lang="id", run_mode="diff", scoring_cfg=cfg),
            score_keyword(KeywordCandidate("kw br"), [p[0][0]], {p[0][1].app_id: p[0][1]}, None, run_date="2026-11-28", country="br", lang="pt", run_mode="diff", scoring_cfg=cfg),
            score_keyword(KeywordCandidate("kw us"), [p[0][0]], {p[0][1].app_id: p[0][1]}, None, run_date="2026-11-28", country="us", lang="en", run_mode="diff", scoring_cfg=cfg),
        ]
        with patch.dict(os.environ, {"GITHUB_REPOSITORY": "Zzzzzy0046/gplay-keyword-radar", "DASHBOARD_PUBLIC_URL": ""}):
            payload = build_dingtalk_global_payload(
                run_date="2026-11-28",
                markets_map=markets,
                scores_all=scores,
                dark_horses_by_market={},
            )
        txt = payload["markdown"]["text"]
        self.assertIn("今日最值得优先拆解 Top 3", txt)
        self.assertIn("各大区机会速览", txt)
        reg_section = txt.split("各大区机会速览", 1)[1]
        self.assertLess(reg_section.index("[T1] US"), reg_section.index("[T2] BR"))
        self.assertLess(reg_section.index("[T2] BR"), reg_section.index("[T3] ID"))
        self.assertIn("https://zzzzzy0046.github.io/gplay-keyword-radar/data/reports/dashboard/", txt)
        self.assertIn("美国", txt)
        self.assertIn("巴西", txt)
        self.assertIn("东南亚", txt)

    def test_chinese_inspect_card_daily_report_and_translation_cache(self) -> None:
        from gplay_radar.config import ReportingConfig

        cfg = ScoringConfig()
        pairs = [
            _app(1, "com.a1", "Fast PDF Tool", "Indie1", 300_000, 120, contains_ads=True, offers_iap=True, iap_price="$2.99 - $29.99 per item"),
            _app(2, "com.a2", "Smart Scan", "Indie2", 250_000, 150, contains_ads=True, offers_iap=False, iap_price=""),
            _app(3, "com.a3", "Doc Scan Pro", "Indie3", 180_000, 90, contains_ads=True, offers_iap=True, iap_price="$4.99 per item"),
            _app(4, "com.a4", "Lite Scan", "Indie4", 120_000, 200, contains_ads=True, offers_iap=False, iap_price=""),
        ]
        s = score_keyword(
            KeywordCandidate(
                keyword="coin identifier",
                sources=["suggest:tools_utility", "chart:TOOLS"],
                best_suggest_rank=1,
                is_new_in_suggest=True,
                prefix_count=2,
            ),
            [p[0] for p in pairs],
            {p[1].app_id: p[1] for p in pairs},
            TrendsRecord("coin identifier", 70.0, 35.0, 100.0, 75, 100, status="ok"),
            run_date="2026-11-28",
            country="us",
            lang="en",
            run_mode="diff",
            scoring_cfg=cfg,
        )
        s.signals["zh_gloss"] = "硬币识别"
        badge, advice = evaluate_opportunity_verdict(s)
        self.assertEqual(badge, "🟢 优先深挖")
        self.assertIn("广告", advice)

        card = render_inspect_card(s, ["coin identifier free"], country="us", lang="en")
        self.assertIn("选品即时验词报告：coin identifier（硬币识别）", card)
        self.assertIn("【一句话选品结论】", card)
        self.assertIn("美国（英语）", card)
        self.assertNotIn("per item", card)

        daily_md = render_daily_report(
            run_date="2026-11-28",
            market=MarketConfig(country="us", lang="en", label="US (English)", ecpm_tier="T1"),
            run_mode="diff",
            scores=[s],
            dark_horses=[],
            stats={"requests_used": 10, "suggest_count": 5, "chart_apps_count": 20, "candidates_total": 10, "clustered_candidates": 4, "enriched_count": 1},
            degraded_sources=[],
            reporting_cfg=ReportingConfig(),
        )
        self.assertIn("今日 30 秒速览", daily_md)
        self.assertIn("硬币识别", daily_md)
        self.assertIn("工具", daily_md)
        self.assertIn("| 排名 | 代表应用（点击直达商店） | 累计安装 |", daily_md)

        # Verify SQLite translation cache roundtrip
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_db(conn)
        repo = RadarRepository(conn)
        repo.save_translations({"coin identifier": "硬币识别"}, "en")
        self.assertEqual(repo.get_translations(["coin identifier"], "en"), {"coin identifier": "硬币识别"})
        conn.close()

    def test_html_dashboard_and_eu_price_cleanup(self) -> None:
        self.assertEqual(clean_price_range_zh("€0.09 - €21.99 if billed through Play"), "€0.09–€21.99")
        self.assertEqual(clean_price_range_zh("$2.99 - $49.99 per item"), "$2.99–$49.99")

        cfg = ScoringConfig()
        # Ensure "deep sleep" from chart app "White Noise Deep Sleep Sounds" is NOT falsely flagged as brand
        p_sleep = [
            _app(1, "com.sleep1", "Sleep Sounds - relaxing sounds", "Craftsman", 9_000_000, 1500),
            _app(2, "com.sleep2", "White Noise Baby Sleep", "Dev2", 2_000_000, 900),
        ]
        is_b_sleep, _ = detect_brand_keyword(
            "deep sleep",
            [p[0] for p in p_sleep],
            {p[1].app_id: p[1] for p in p_sleep},
            set(),
            cfg,
            chart_apps=[{"title": "White Noise Deep Sleep Sounds", "developer": "KiteFaster"}],
        )
        self.assertFalse(is_b_sleep)

        # Build HTML dashboard and verify valid embedded payload
        s = score_keyword(
            KeywordCandidate(keyword="universal tv remote control", best_suggest_rank=1, is_new_in_suggest=True),
            [p[0] for p in p_sleep],
            {p[1].app_id: p[1] for p in p_sleep},
            TrendsRecord("universal tv remote control", 60.0, 40.0, 50.0, 65, 80, series=[{"time": "Nov 28", "value": 60, "is_partial": False}], status="ok"),
            run_date="2026-11-29",
            country="us",
            lang="en",
            run_mode="diff",
            scoring_cfg=cfg,
        )
        s.signals["zh_gloss"] = "万能电视遥控器"
        markets_map = {"us": MarketConfig(country="us", lang="en", label="US", region="na", ecpm_tier="T1")}
        payload = build_dashboard_payload(
            run_date="2026-11-29",
            markets_map=markets_map,
            scores_all=[s],
            dark_horses_by_market={},
        )
        self.assertEqual(payload["meta"]["market_count"], 1)
        self.assertEqual(payload["meta"]["region_count"], 1)
        self.assertEqual(payload["regions"][0]["region"], "na")
        self.assertEqual(payload["opportunities"][0]["region_zh"], "北美")
        self.assertEqual(payload["opportunities"][0]["zh_gloss"], "万能电视遥控器")

        html = render_html_dashboard(
            run_date="2026-11-29",
            markets_map=markets_map,
            scores_all=[s],
            dark_horses_by_market={},
        )
        self.assertIn("<!DOCTYPE html>", html)
        self.assertIn("Google Play 选品决策雷达", html)
        self.assertIn("万能电视遥控器", html)
        self.assertIn("regionPills", html)
        self.assertIn("btnCopyBrief", html)
        self.assertIn("btnExportCsv", html)
        self.assertIn("btnCopyPitch", html)
        self.assertIn("buildOnePagePitchCard", html)
        self.assertIn("spotlightGrid", html)
        self.assertIn("verdictPills", html)
        self.assertIn("countrySelect", html)
        self.assertIn("btnToggleQuadrant", html)
        self.assertIn("buildDisplayRows", html)

    def test_polish_zh_gloss_fixes_app_store_mistranslations(self) -> None:
        self.assertEqual(polish_zh_gloss("watch cash", "手表现金"), "看片赚现金")
        self.assertEqual(polish_zh_gloss("watch mini series", "手表迷你系列"), "看迷你短剧")
        # Legitimate smartwatch terms must NOT be mangled
        self.assertEqual(polish_zh_gloss("smart watch face", "智能手表表盘"), "智能手表表盘")
        self.assertEqual(polish_zh_gloss("ai hairstyle", "艾发型"), "AI 发型")
        self.assertEqual(polish_zh_gloss("ai dance generator", "人工智能舞蹈发生器"), "AI 舞蹈生成器")
        self.assertEqual(polish_zh_gloss("love reels", "爱情卷轴"), "爱情短剧")
        self.assertEqual(polish_zh_gloss("config skin ml", "配置皮肤ml"), "配置皮肤无尽对决(MLBB)")
        self.assertEqual(polish_zh_gloss("gps tracker", "全球定位系统跟踪器"), "GPS 跟踪器")
        self.assertEqual(polish_zh_gloss("blood pressure tracker", "血压跟踪器"), "血压记录")

    def test_merge_sqlite_dbs_preserves_shards_and_freshest_cache(self) -> None:
        cfg = ScoringConfig()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            base_db = tmp_path / "base.db"
            shard1_db = tmp_path / "shard1.db"
            shard2_db = tmp_path / "shard2.db"

            # Create shared baseline DB with an older cached app & older US score
            c_base = connect_db(base_db)
            init_db(c_base)
            r_base = RadarRepository(c_base)
            old_detail = _app(1, "com.shared", "Shared Old", "Dev", 100_000, 300, contains_ads=None, offers_iap=None)[1]
            old_detail.fetched_at = "2026-11-20T00:00:00+00:00"
            r_base.save_app_detail(old_detail)
            r_base.start_run("old_us", "2026-11-29", "daily", "us", "en")
            r_base.finish_run("old_us", "success", 10, [])
            old_s = score_keyword(KeywordCandidate("old kw"), [_app(1, "com.shared", "Shared Old", "Dev", 100_000, 300)[0]], {"com.shared": old_detail}, None, run_date="2026-11-29", country="us", lang="en", run_mode="diff", scoring_cfg=cfg)
            old_s.total_score = 33.0
            r_base.save_keyword_scores([old_s])
            c_base.close()

            # Fork two parallel shards from the same baseline DB
            shutil.copy2(base_db, shard1_db)
            shutil.copy2(base_db, shard2_db)

            # Shard 1 re-runs US and refreshes com.shared with fresh monetization fields
            c1 = connect_db(shard1_db)
            r1 = RadarRepository(c1)
            r1.start_run("new_us", "2026-11-29", "daily", "us", "en")
            r1.finish_run("new_us", "success", 25, [])
            fresh_detail = _app(1, "com.shared", "Shared Fresh", "Dev", 250_000, 300, contains_ads=True, offers_iap=True)[1]
            fresh_detail.fetched_at = "2026-11-29T01:10:00+00:00"
            r1.save_app_detail(fresh_detail)
            new_us = score_keyword(KeywordCandidate("old kw"), [_app(1, "com.shared", "Shared Fresh", "Dev", 250_000, 300)[0]], {"com.shared": fresh_detail}, None, run_date="2026-11-29", country="us", lang="en", run_mode="diff", scoring_cfg=cfg)
            new_us.total_score = 77.5
            r1.save_keyword_scores([new_us])
            r1.save_translations({"old kw": "旧词新译"}, "en")
            c1.close()

            # Shard 2 runs VN (still carrying the stale US baseline row & stale com.shared cache!)
            c2 = connect_db(shard2_db)
            r2 = RadarRepository(c2)
            r2.start_run("new_vn", "2026-11-29", "daily", "vn", "vi")
            r2.finish_run("new_vn", "success", 18, [])
            vn_score = score_keyword(KeywordCandidate("quét pdf"), [_app(1, "com.vn1", "PDF VN", "DevVN", 200_000, 90)[0]], {}, None, run_date="2026-11-29", country="vn", lang="vi", run_mode="baseline", scoring_cfg=cfg)
            vn_score.total_score = 68.0
            r2.save_keyword_scores([vn_score])
            r2.save_translations({"quét pdf": "PDF扫描"}, "vi")
            c2.close()

            # Merge shard1 then shard2 into base_db: shard2 must NOT overwrite shard1's fresh US score or fresh app cache!
            stats = merge_sqlite_dbs(base_db, [shard1_db, shard2_db])
            self.assertEqual(stats["sources_merged"], 2)
            self.assertEqual(stats["new_runs"], 2)

            c_check = connect_db(base_db)
            r_check = RadarRepository(c_check)
            merged_scores = {(s.country, s.keyword): s.total_score for s in r_check.get_scores_for_date_all_markets("2026-11-29")}
            self.assertEqual(merged_scores[("us", "old kw")], 77.5)
            self.assertEqual(merged_scores[("vn", "quét pdf")], 68.0)
            cached_shared = r_check.get_cached_app("com.shared", "us", "en", ttl_days=30, ref_date=date(2026, 11, 29))
            self.assertIsNotNone(cached_shared)
            self.assertEqual(cached_shared.title, "Shared Fresh")
            self.assertTrue(cached_shared.contains_ads)
            self.assertEqual(r_check.get_translations(["old kw"], "en"), {"old kw": "旧词新译"})
            self.assertEqual(r_check.get_translations(["quét pdf"], "vi"), {"quét pdf": "PDF扫描"})
            c_check.close()

    def test_prune_old_dashboards_keeps_14_days_and_index(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            for name in ("index.html", "2026-11-10.html", "2026-11-15.html", "2026-11-16.html", "2026-11-29.html"):
                (d / name).write_text("ok", encoding="utf-8")
            removed = prune_old_dashboards(d, ref_date=date(2026, 11, 29), keep_days=14)
            self.assertEqual(sorted(removed), ["2026-11-10.html", "2026-11-15.html"])
            remaining = sorted(p.name for p in d.glob("*.html"))
            self.assertEqual(remaining, ["2026-11-16.html", "2026-11-29.html", "index.html"])

    def test_prune_sqlite_db_trims_descriptions_and_enforces_retention(self) -> None:
        cfg = ScoringConfig()
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "radar.db"
            conn = connect_db(db_path)
            init_db(conn)
            repo = RadarRepository(conn)

            long_desc = "Identify coins fast " * 30  # >500 chars
            # Non-English chart batch must strip description on write; English caps at 220 chars
            repo.save_chart_batch(
                "2026-12-06", "us", "en",
                [ChartAppRecord("TOOLS", "topselling_free", 1, "com.en", "EnApp", "Dev", "100K+", 100_000, 4.5, long_desc)],
            )
            repo.save_chart_batch(
                "2026-12-06", "br", "pt",
                [ChartAppRecord("TOOLS", "topselling_free", 1, "com.br", "BrApp", "Dev", "100K+", 100_000, 4.5, long_desc)],
            )
            # Yesterday English chart & expired 20-day-old chart
            repo.save_chart_batch(
                "2026-12-05", "us", "en",
                [ChartAppRecord("TOOLS", "topselling_free", 1, "com.en", "EnApp", "Dev", "100K+", 100_000, 4.5, long_desc)],
            )
            repo.save_chart_batch(
                "2026-11-10", "us", "en",
                [ChartAppRecord("TOOLS", "topselling_free", 1, "com.old", "OldApp", "Dev", "100K+", 100_000, 4.5, long_desc)],
            )
            # Expired vs retained suggest & translations & apps_cache
            repo.save_suggest_batch("2026-11-01", "us", "en", [SuggestRecord("s", "old sug", 1, "g")])
            repo.save_suggest_batch("2026-12-01", "us", "en", [SuggestRecord("s", "new sug", 1, "g")])
            old_det = _app(1, "com.oldcache", "OldCache", "Dev", 10_000, 100)[1]
            old_det.fetched_at = "2026-10-01T00:00:00+00:00"
            repo.save_app_detail(old_det)
            fresh_det = _app(1, "com.freshcache", "FreshCache", "Dev", 10_000, 100)[1]
            fresh_det.fetched_at = "2026-12-05T00:00:00+00:00"
            repo.save_app_detail(fresh_det)
            repo.save_translations({"coin identifier": "硬币识别"}, "en")
            # 100-day old score vs recent score
            s_old = score_keyword(KeywordCandidate("old"), [_app(1, "com.a", "A", "D", 100_000, 100)[0]], {}, None, run_date="2026-08-01", country="us", lang="en", run_mode="diff", scoring_cfg=cfg)
            s_new = score_keyword(KeywordCandidate("new"), [_app(1, "com.a", "A", "D", 100_000, 100)[0]], {}, None, run_date="2026-12-06", country="us", lang="en", run_mode="diff", scoring_cfg=cfg)
            repo.save_keyword_scores([s_old, s_new])
            conn.close()

            stats = prune_sqlite_db(db_path, ref_date=date(2026, 12, 6))
            self.assertGreaterEqual(stats["descriptions_cleared"], 1)
            self.assertGreaterEqual(stats["rows_deleted"], 4)

            c2 = connect_db(db_path)
            r2 = RadarRepository(c2)
            # Today's US description preserved (<=220); BR empty; yesterday US cleared; 2026-11-10 deleted
            us_today = r2.get_charts_for_date("2026-12-06", "us", "en")
            self.assertEqual(len(us_today), 1)
            self.assertLessEqual(len(us_today[0].description), 220)
            self.assertTrue(len(us_today[0].description) > 0)
            br_today = r2.get_charts_for_date("2026-12-06", "br", "pt")
            self.assertEqual(br_today[0].description, "")
            us_yest = r2.get_charts_for_date("2026-12-05", "us", "en")
            self.assertEqual(us_yest[0].description, "")
            self.assertEqual(r2.get_charts_for_date("2026-11-10", "us", "en"), [])
            # Suggest, cache, scores, and permanent translations verified
            self.assertEqual(r2.get_suggest_for_date("2026-11-01", "us", "en"), [])
            self.assertEqual(len(r2.get_suggest_for_date("2026-12-01", "us", "en")), 1)
            self.assertIsNone(r2.get_cached_app("com.oldcache", "us", "en", ttl_days=365, ref_date=date(2026, 12, 6)))
            self.assertIsNotNone(r2.get_cached_app("com.freshcache", "us", "en", ttl_days=30, ref_date=date(2026, 12, 6)))
            self.assertEqual(r2.get_scores_for_date_all_markets("2026-08-01"), [])
            self.assertEqual(len(r2.get_scores_for_date_all_markets("2026-12-06")), 1)
            self.assertEqual(r2.get_translations(["coin identifier"], "en"), {"coin identifier": "硬币识别"})
            c2.close()


if __name__ == "__main__":
    unittest.main()
