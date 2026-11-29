from __future__ import annotations

from collections import defaultdict
from statistics import median
from typing import Any

from gplay_radar.config import ChartsConfig
from gplay_radar.models import ChartAppRecord, DarkHorseApp, KeywordCandidate, SuggestRecord
from gplay_radar.pipeline.normalize import (
    core_tokens,
    extract_phrases_from_chart_app,
    is_valid_candidate_keyword,
    normalize_keyword,
)


def detect_chart_dark_horses(
    today_charts: list[ChartAppRecord],
    prev_ranks: dict[tuple[str, str, str], int],
    charts_cfg: ChartsConfig,
    has_prev_snapshot: bool,
    blacklist: set[str] | None = None,
    lang: str = "en",
) -> list[DarkHorseApp]:
    """Identify breakout / dark-horse apps from today's Top Free & Top Grossing charts."""
    horses: list[DarkHorseApp] = []
    seen_keys: set[tuple[str, str, str]] = set()

    for app in today_charts:
        key = (app.category, app.collection, app.app_id)
        if key in seen_keys:
            continue

        prev_rank = prev_ranks.get(key) if has_prev_snapshot else None
        rank_delta = (prev_rank - app.rank) if prev_rank is not None else None
        reasons: list[str] = []

        # Signal 1: Low/mid install app ranking high (works even on Day 1 cold start!)
        is_top_zone = (app.collection == "topselling_free" and app.rank <= 50) or (
            app.collection == "topgrossing" and app.rank <= 35
        )
        if (
            is_top_zone
            and app.min_installs is not None
            and app.min_installs <= charts_cfg.dark_horse_max_installs
        ):
            reasons.append(f"低安装进前排({app.installs_str} @ #{app.rank})")

        # Signal 2: Rank surge vs previous chart snapshot
        if rank_delta is not None and rank_delta >= charts_cfg.dark_horse_rank_jump:
            reasons.append(f"榜单飙升(+{rank_delta}位: #{prev_rank}->#{app.rank})")

        # Signal 3: New entry into Top 60
        if has_prev_snapshot and prev_rank is None and app.rank <= 60:
            reasons.append(f"新进榜(#{app.rank})")

        if not reasons:
            continue

        seen_keys.add(key)
        phrases = extract_phrases_from_chart_app(
            app.title,
            description=app.description,
            blacklist=blacklist,
            lang=lang,
            developer=app.developer,
        )
        horses.append(
            DarkHorseApp(
                app_id=app.app_id,
                title=app.title,
                developer=app.developer,
                category=app.category,
                collection=app.collection,
                rank=app.rank,
                prev_rank=prev_rank,
                rank_delta=rank_delta,
                installs_str=app.installs_str,
                min_installs=app.min_installs,
                reasons=reasons,
                extracted_phrases=phrases,
            )
        )

    # Sort dark horses by rank surge / low installs / high rank
    def _sort_key(h: DarkHorseApp) -> tuple[int, int, int]:
        surge_bonus = h.rank_delta if (h.rank_delta and h.rank_delta > 0) else 0
        installs_val = h.min_installs if h.min_installs is not None else 10_000_000_000
        return (-len(h.reasons), -surge_bonus, h.rank if installs_val <= 500_000 else h.rank + 40)

    horses.sort(key=_sort_key)
    return horses


def build_keyword_candidates(
    today_suggests: list[SuggestRecord],
    history_suggests: list[dict[str, Any]],
    dark_horses: list[DarkHorseApp],
    blacklist: set[str],
    lang: str = "en",
) -> tuple[str, list[KeywordCandidate]]:
    """Combine Suggest diff signals (strictly apples-to-apples per seed) and Chart dark-horse phrases."""
    has_history = len(history_suggests) > 0
    run_mode = "diff" if has_history else "baseline"

    # Historical lookup:
    # 1) hist_seen_seeds: seeds queried at least once in prior lookback window
    # 2) hist_seed_daily[(seed_query, suggestion)][run_date] = best rank on that seed
    # 3) hist_daily_best[suggestion][run_date] = global best rank across all seeds
    hist_seen_seeds: set[str] = set()
    hist_seed_daily: dict[tuple[str, str], dict[str, int]] = defaultdict(dict)
    hist_daily_best: dict[str, dict[str, int]] = defaultdict(dict)
    for row in history_suggests:
        seed_q = " ".join(str(row.get("seed_query") or "").strip().lower().split())
        if seed_q:
            hist_seen_seeds.add(seed_q)
        kw = normalize_keyword(row["suggestion"])
        if not kw:
            continue
        rdate = str(row["run_date"])
        rank = int(row["rank"])
        if rdate not in hist_daily_best[kw] or rank < hist_daily_best[kw][rdate]:
            hist_daily_best[kw][rdate] = rank
        if seed_q:
            sk = (seed_q, kw)
            if rdate not in hist_seed_daily[sk] or rank < hist_seed_daily[sk][rdate]:
                hist_seed_daily[sk][rdate] = rank

    # Aggregate today's suggestions
    cand_map: dict[str, KeywordCandidate] = {}
    suggest_seeds_per_kw: dict[str, set[str]] = defaultdict(set)
    today_seed_ranks: dict[str, dict[str, int]] = defaultdict(dict)
    sources_per_kw: dict[str, set[str]] = defaultdict(set)

    for rec in today_suggests:
        kw = normalize_keyword(rec.suggestion)
        if not is_valid_candidate_keyword(kw, blacklist=blacklist, lang=lang):
            continue
        seed_q = " ".join(str(rec.seed_query or "").strip().lower().split())
        if kw not in cand_map:
            cand_map[kw] = KeywordCandidate(keyword=kw)
        c = cand_map[kw]
        if c.best_suggest_rank is None or rec.rank < c.best_suggest_rank:
            c.best_suggest_rank = rec.rank
        if seed_q:
            suggest_seeds_per_kw[kw].add(seed_q)
            if seed_q not in today_seed_ranks[kw] or rec.rank < today_seed_ranks[kw][seed_q]:
                today_seed_ranks[kw][seed_q] = rec.rank
        sources_per_kw[kw].add(f"suggest:{rec.group_name}")

    # Attach chart dark-horse phrases
    for dh in dark_horses:
        dh_summary = {
            "app_id": dh.app_id,
            "title": dh.title,
            "developer": dh.developer,
            "category": dh.category,
            "collection": dh.collection,
            "rank": dh.rank,
            "rank_delta": dh.rank_delta,
            "installs": dh.installs_str,
            "reasons": dh.reasons,
        }
        for phrase in dh.extracted_phrases:
            kw = normalize_keyword(phrase)
            if not is_valid_candidate_keyword(kw, blacklist=blacklist, lang=lang):
                continue
            if kw not in cand_map:
                cand_map[kw] = KeywordCandidate(keyword=kw)
            c = cand_map[kw]
            if not any(existing["app_id"] == dh.app_id for existing in c.chart_apps):
                c.chart_apps.append(dh_summary)
            sources_per_kw[kw].add(f"chart:{dh.category}")

    # Compute apples-to-apples diff attributes and pre-enrichment ranking score
    candidates: list[KeywordCandidate] = []
    for kw, c in cand_map.items():
        today_seeds = suggest_seeds_per_kw.get(kw, set())
        c.prefix_count = len(today_seeds)
        c.sources = sorted(sources_per_kw.get(kw, set()))

        comparable_seeds = [s for s in today_seeds if s in hist_seen_seeds]
        c.comparable_seed_count = len(comparable_seeds)

        prior_days = hist_daily_best.get(kw, {})
        c.seen_days_7d = len(prior_days)

        if has_history and c.best_suggest_rank is not None:
            if not prior_days:
                if comparable_seeds:
                    # Truly NEW suggestion appearing under a previously-tracked seed!
                    c.is_new_in_suggest = True
                else:
                    # Exploratory discovery from newly rotated a-z or newly injected dark-horse seed
                    c.is_exploratory_new = True
            elif comparable_seeds:
                # Prefer same-seed apples-to-apples rank delta to avoid seed-mix distortion
                per_seed_deltas: list[tuple[float, float]] = []
                for s in comparable_seeds:
                    hist_for_seed = hist_seed_daily.get((s, kw))
                    if hist_for_seed:
                        prev_med_s = float(median(hist_for_seed.values()))
                        per_seed_deltas.append((prev_med_s - today_seed_ranks[kw][s], prev_med_s))
                if per_seed_deltas:
                    best_delta, best_prev = max(per_seed_deltas, key=lambda x: x[0])
                    c.prev_median_suggest_rank = round(best_prev, 2)
                    c.suggest_rank_delta = round(best_delta, 2)
                else:
                    # Keyword existed under another seed, now also broke into this tracked seed
                    best_comp_rank = min(today_seed_ranks[kw][s] for s in comparable_seeds)
                    prev_med = float(median(prior_days.values()))
                    c.prev_median_suggest_rank = round(prev_med, 2)
                    c.suggest_rank_delta = round(prev_med - best_comp_rank, 2)

        # Pre-score determines which Top K clustered candidates spend SERP enrichment budget
        pre = 0.0
        if run_mode == "diff":
            if c.is_new_in_suggest:
                pre += 22.0
                if c.comparable_seed_count >= 2 or c.prefix_count >= 2:
                    pre += 8.0
            elif c.suggest_rank_delta is not None and c.suggest_rank_delta > 0:
                pre += min(18.0, c.suggest_rank_delta * 3.5)
            elif c.is_exploratory_new and c.chart_apps:
                # Modest boost for dark-horse verified exploratory discovery (never hijacks true diffs)
                pre += 4.0

        if c.best_suggest_rank is not None:
            pre += max(1.0, 12.0 - c.best_suggest_rank)
        pre += min(10.0, c.prefix_count * 3.0)
        if c.chart_apps:
            pre += min(20.0, 10.0 + len(c.chart_apps) * 4.0)
            if c.best_suggest_rank is not None:
                pre += 6.0  # dual-signal convergence: Chart dark horse + Suggest confirmed
        # Slight preference for specific 2-3 word demand queries over vague single words
        word_count = len(kw.split())
        if 2 <= word_count <= 3:
            pre += 3.0

        c.pre_score = round(pre, 2)
        candidates.append(c)

    candidates.sort(key=lambda x: (-x.pre_score, x.best_suggest_rank or 99, x.keyword))
    return run_mode, candidates


def cluster_keyword_candidates(
    candidates: list[KeywordCandidate],
    lang: str = "en",
) -> list[KeywordCandidate]:
    """Deduplicate near-identical n-gram variants before SERP so one niche never hogs top slots."""
    if len(candidates) <= 1:
        return list(candidates)

    clusters: list[tuple[KeywordCandidate, list[set[str]]]] = []
    for cand in candidates:
        cand_toks = set(core_tokens(cand.keyword, lang=lang))
        matched_idx: int | None = None

        if cand_toks:
            for idx, (rep, member_sets) in enumerate(clusters):
                for m_toks in member_sets:
                    if not m_toks:
                        continue
                    inter = cand_toks & m_toks
                    if cand_toks == m_toks:
                        matched_idx = idx
                        break
                    smaller_len = min(len(cand_toks), len(m_toks))
                    if smaller_len >= 2 and (cand_toks.issubset(m_toks) or m_toks.issubset(cand_toks)):
                        matched_idx = idx
                        break
                    union_len = len(cand_toks | m_toks)
                    if len(inter) >= 2 and union_len > 0 and (len(inter) / union_len) >= 0.65:
                        matched_idx = idx
                        break
                if matched_idx is not None:
                    break

        if matched_idx is None:
            clusters.append((cand, [cand_toks]))
        else:
            matched_rep, member_sets = clusters[matched_idx]
            if cand_toks and cand_toks not in member_sets and len(member_sets) < 8:
                member_sets.append(cand_toks)
            if cand.keyword not in matched_rep.cluster_variants:
                matched_rep.cluster_variants.append(cand.keyword)
            # Merge sources and chart_apps into representative without losing evidence
            merged_sources = set(matched_rep.sources) | set(cand.sources)
            matched_rep.sources = sorted(merged_sources)
            existing_app_ids = {a["app_id"] for a in matched_rep.chart_apps}
            for app in cand.chart_apps:
                if app["app_id"] not in existing_app_ids:
                    matched_rep.chart_apps.append(app)
                    existing_app_ids.add(app["app_id"])
            if cand.is_new_in_suggest and not matched_rep.is_new_in_suggest:
                matched_rep.is_new_in_suggest = True
                matched_rep.is_exploratory_new = False

    representatives: list[KeywordCandidate] = []
    for rep, _ in clusters:
        if rep.cluster_variants:
            rep.pre_score = round(rep.pre_score + min(4.0, len(rep.cluster_variants) * 1.0), 2)
        representatives.append(rep)

    representatives.sort(key=lambda x: (-x.pre_score, x.best_suggest_rank or 99, x.keyword))
    return representatives
