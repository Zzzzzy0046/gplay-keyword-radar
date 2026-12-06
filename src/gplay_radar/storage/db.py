from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from pathlib import Path

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    run_date TEXT NOT NULL,
    mode TEXT NOT NULL,
    country TEXT NOT NULL,
    lang TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    requests_used INTEGER DEFAULT 0,
    degraded_sources_json TEXT DEFAULT '[]',
    notes TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS suggest_snapshots (
    run_date TEXT NOT NULL,
    country TEXT NOT NULL,
    lang TEXT NOT NULL,
    seed_query TEXT NOT NULL,
    suggestion TEXT NOT NULL,
    rank INTEGER NOT NULL,
    group_name TEXT NOT NULL,
    PRIMARY KEY (run_date, country, lang, seed_query, suggestion)
);
CREATE INDEX IF NOT EXISTS idx_suggest_lookup
    ON suggest_snapshots (country, lang, run_date, suggestion);

CREATE TABLE IF NOT EXISTS chart_snapshots (
    run_date TEXT NOT NULL,
    country TEXT NOT NULL,
    lang TEXT NOT NULL,
    category TEXT NOT NULL,
    collection TEXT NOT NULL,
    rank INTEGER NOT NULL,
    app_id TEXT NOT NULL,
    title TEXT NOT NULL,
    developer TEXT NOT NULL,
    installs_str TEXT DEFAULT '',
    min_installs INTEGER,
    score REAL,
    description TEXT DEFAULT '',
    PRIMARY KEY (run_date, country, lang, category, collection, rank)
);
CREATE INDEX IF NOT EXISTS idx_chart_app_lookup
    ON chart_snapshots (country, lang, category, collection, run_date, app_id);

CREATE TABLE IF NOT EXISTS apps_cache (
    app_id TEXT NOT NULL,
    country TEXT NOT NULL,
    lang TEXT NOT NULL,
    title TEXT NOT NULL,
    developer TEXT NOT NULL,
    genre_id TEXT DEFAULT '',
    released TEXT,
    age_days INTEGER,
    installs_str TEXT DEFAULT '',
    real_installs INTEGER,
    ratings INTEGER,
    score REAL,
    summary TEXT DEFAULT '',
    updated_ts INTEGER,
    fetched_at TEXT NOT NULL,
    contains_ads INTEGER,
    offers_iap INTEGER,
    iap_price_range TEXT DEFAULT '',
    is_free INTEGER,
    reviews_count INTEGER,
    PRIMARY KEY (app_id, country, lang)
);

CREATE TABLE IF NOT EXISTS serp_snapshots (
    run_date TEXT NOT NULL,
    country TEXT NOT NULL,
    lang TEXT NOT NULL,
    keyword TEXT NOT NULL,
    rank INTEGER NOT NULL,
    app_id TEXT NOT NULL,
    title TEXT NOT NULL,
    developer TEXT NOT NULL,
    installs_str TEXT DEFAULT '',
    min_installs INTEGER,
    score REAL,
    PRIMARY KEY (run_date, country, lang, keyword, rank)
);
CREATE INDEX IF NOT EXISTS idx_serp_lookup
    ON serp_snapshots (country, lang, run_date, keyword);

CREATE TABLE IF NOT EXISTS trends_snapshots (
    run_date TEXT NOT NULL,
    country TEXT NOT NULL,
    lang TEXT NOT NULL,
    keyword TEXT NOT NULL,
    avg_7d REAL,
    avg_prev21d REAL,
    slope_pct REAL,
    latest_value INTEGER,
    peak_value INTEGER,
    series_json TEXT DEFAULT '[]',
    status TEXT NOT NULL,
    PRIMARY KEY (run_date, country, lang, keyword)
);

CREATE TABLE IF NOT EXISTS keyword_scores (
    run_date TEXT NOT NULL,
    country TEXT NOT NULL,
    lang TEXT NOT NULL,
    keyword TEXT NOT NULL,
    run_mode TEXT NOT NULL,
    sources_json TEXT DEFAULT '[]',
    is_brand INTEGER NOT NULL DEFAULT 0,
    brand_reason TEXT DEFAULT '',
    momentum_score REAL NOT NULL,
    entry_score REAL NOT NULL,
    trends_score REAL NOT NULL,
    total_score REAL NOT NULL,
    signals_json TEXT DEFAULT '{}',
    top_apps_json TEXT DEFAULT '[]',
    PRIMARY KEY (run_date, country, lang, keyword)
);
CREATE INDEX IF NOT EXISTS idx_scores_date
    ON keyword_scores (country, lang, run_date, total_score DESC);

CREATE TABLE IF NOT EXISTS keyword_translations (
    keyword TEXT NOT NULL,
    src_lang TEXT NOT NULL,
    zh_text TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (keyword, src_lang)
);
"""


def connect_db(db_path: str | Path) -> sqlite3.Connection:
    if str(db_path) != ":memory:":
        path = Path(db_path)
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    if str(db_path) != ":memory:":
        conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


_APPS_CACHE_MIGRATIONS: list[tuple[str, str]] = [
    ("contains_ads", "INTEGER"),
    ("offers_iap", "INTEGER"),
    ("iap_price_range", "TEXT DEFAULT ''"),
    ("is_free", "INTEGER"),
    ("reviews_count", "INTEGER"),
]


def _migrate_schema(conn: sqlite3.Connection) -> None:
    """Safely add new columns to pre-existing SQLite databases without data loss."""
    existing_cols = {
        row[1] for row in conn.execute("PRAGMA table_info(apps_cache)").fetchall()
    }
    for col_name, col_def in _APPS_CACHE_MIGRATIONS:
        if col_name not in existing_cols:
            conn.execute(f"ALTER TABLE apps_cache ADD COLUMN {col_name} {col_def}")


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_SQL)
    _migrate_schema(conn)
    conn.commit()


_SNAPSHOT_TABLES = (
    "suggest_snapshots",
    "chart_snapshots",
    "serp_snapshots",
    "trends_snapshots",
    "keyword_scores",
)


def merge_sqlite_dbs(
    target_db_path: str | Path,
    source_db_paths: list[str | Path],
) -> dict[str, int]:
    """Safely merge multiple parallel-shard SQLite databases into one target database.

    - Preserves fresher `apps_cache` and `keyword_translations` rows via timestamp upsert.
    - Uses `runs` diff detection so each shard overwrites only the `(run_date, country, lang)`
      scopes it actually executed, while preserving untouched markets from other shards.
    """
    target_path = Path(target_db_path)
    target_conn = connect_db(target_path)
    init_db(target_conn)

    target_resolved = target_path.resolve() if str(target_db_path) != ":memory:" else None
    stats: dict[str, int] = {"sources_merged": 0, "new_runs": 0, "rows_written": 0}

    try:
        for raw_src in source_db_paths:
            src_path = Path(raw_src)
            if not src_path.exists() or src_path.stat().st_size == 0:
                continue
            if target_resolved is not None and src_path.resolve() == target_resolved:
                continue

            target_conn.execute("ATTACH DATABASE ? AS src", (str(src_path),))
            try:
                src_tables = {
                    r[0]
                    for r in target_conn.execute(
                        "SELECT name FROM src.sqlite_master WHERE type='table'"
                    ).fetchall()
                }

                new_scopes: list[tuple[str, str, str]] = []
                src_has_runs = False
                if "runs" in src_tables:
                    src_has_runs = (
                        target_conn.execute("SELECT COUNT(*) FROM src.runs").fetchone()[0] > 0
                    )
                    new_scope_rows = target_conn.execute(
                        """
                        SELECT DISTINCT run_date, country, lang
                        FROM src.runs
                        WHERE run_id NOT IN (SELECT run_id FROM main.runs)
                        """
                    ).fetchall()
                    new_scopes = [(r[0], r[1], r[2]) for r in new_scope_rows]

                    runs_cols = _common_columns(target_conn, "runs")
                    if runs_cols:
                        col_sql = ", ".join(runs_cols)
                        cur = target_conn.execute(
                            f"INSERT OR REPLACE INTO main.runs ({col_sql}) SELECT {col_sql} FROM src.runs"
                        )
                        stats["new_runs"] += len(new_scopes)
                        stats["rows_written"] += max(cur.rowcount, 0)

                # Merge snapshot tables safely without letting stale baseline copies clobber fresh shards
                for tbl in _SNAPSHOT_TABLES:
                    if tbl not in src_tables:
                        continue
                    cols = _common_columns(target_conn, tbl)
                    if not cols:
                        continue
                    col_sql = ", ".join(cols)
                    if new_scopes:
                        cur = target_conn.execute(
                            f"INSERT OR IGNORE INTO main.{tbl} ({col_sql}) SELECT {col_sql} FROM src.{tbl}"
                        )
                        stats["rows_written"] += max(cur.rowcount, 0)
                        for r_date, ctry, lng in new_scopes:
                            cur2 = target_conn.execute(
                                f"""
                                INSERT OR REPLACE INTO main.{tbl} ({col_sql})
                                SELECT {col_sql} FROM src.{tbl}
                                WHERE run_date = ? AND country = ? AND lang = ?
                                """,
                                (r_date, ctry, lng),
                            )
                            stats["rows_written"] += max(cur2.rowcount, 0)
                    elif not src_has_runs:
                        cur = target_conn.execute(
                            f"INSERT OR REPLACE INTO main.{tbl} ({col_sql}) SELECT {col_sql} FROM src.{tbl}"
                        )
                        stats["rows_written"] += max(cur.rowcount, 0)
                    else:
                        cur = target_conn.execute(
                            f"INSERT OR IGNORE INTO main.{tbl} ({col_sql}) SELECT {col_sql} FROM src.{tbl}"
                        )
                        stats["rows_written"] += max(cur.rowcount, 0)

                # Merge apps_cache keeping the freshest fetched_at (and populated monetization fields)
                if "apps_cache" in src_tables:
                    cols = _common_columns(target_conn, "apps_cache")
                    pk_cols = {"app_id", "country", "lang"}
                    update_cols = [c for c in cols if c not in pk_cols]
                    if cols and update_cols:
                        col_sql = ", ".join(cols)
                        set_sql = ", ".join(f"{c} = excluded.{c}" for c in update_cols)
                        where_sql = (
                            "excluded.fetched_at > apps_cache.fetched_at "
                            "OR (excluded.fetched_at = apps_cache.fetched_at "
                            "AND (excluded.contains_ads IS NOT NULL OR apps_cache.contains_ads IS NULL))"
                            if "contains_ads" in cols
                            else "excluded.fetched_at >= apps_cache.fetched_at"
                        )
                        cur = target_conn.execute(
                            f"""
                            INSERT INTO main.apps_cache ({col_sql})
                            SELECT {col_sql} FROM src.apps_cache WHERE 1=1
                            ON CONFLICT(app_id, country, lang) DO UPDATE SET {set_sql}
                            WHERE {where_sql}
                            """
                        )
                        stats["rows_written"] += max(cur.rowcount, 0)

                # Merge permanent keyword translation gloss cache
                if "keyword_translations" in src_tables:
                    cols = _common_columns(target_conn, "keyword_translations")
                    if {"keyword", "src_lang", "zh_text", "updated_at"}.issubset(set(cols)):
                        cur = target_conn.execute(
                            """
                            INSERT INTO main.keyword_translations (keyword, src_lang, zh_text, updated_at)
                            SELECT keyword, src_lang, zh_text, updated_at FROM src.keyword_translations WHERE 1=1
                            ON CONFLICT(keyword, src_lang) DO UPDATE SET
                                zh_text = excluded.zh_text,
                                updated_at = excluded.updated_at
                            WHERE excluded.updated_at >= keyword_translations.updated_at
                            """
                        )
                        stats["rows_written"] += max(cur.rowcount, 0)

                target_conn.commit()
                stats["sources_merged"] += 1
            finally:
                target_conn.commit()
                target_conn.execute("DETACH DATABASE src")
    finally:
        target_conn.close()

    return stats


def _common_columns(conn: sqlite3.Connection, table_name: str) -> list[str]:
    main_cols = [r[1] for r in conn.execute(f"PRAGMA main.table_info({table_name})").fetchall()]
    src_cols = {r[1] for r in conn.execute(f"PRAGMA src.table_info({table_name})").fetchall()}
    return [c for c in main_cols if c in src_cols]


def prune_sqlite_db(
    db_path: str | Path,
    *,
    ref_date: date | None = None,
    keep_chart_days: int = 14,
    keep_serp_days: int = 14,
    keep_suggest_days: int = 21,
    keep_trends_days: int = 30,
    keep_app_cache_days: int = 30,
    keep_scores_days: int = 90,
    vacuum: bool = True,
) -> dict[str, int]:
    """Prune expired raw snapshots, clear historical chart descriptions, and compact SQLite DB."""
    path = Path(db_path)
    is_memory = str(db_path) == ":memory:"
    size_before = path.stat().st_size if (not is_memory and path.exists()) else 0

    conn = connect_db(db_path)
    init_db(conn)
    anchor = ref_date or date.today()
    anchor_str = anchor.isoformat()

    stats: dict[str, int] = {
        "descriptions_cleared": 0,
        "rows_deleted": 0,
        "size_before_bytes": size_before,
        "size_after_bytes": size_before,
    }

    try:
        # 1) Strip unused chart descriptions (only latest day English[:220] is ever read)
        cur = conn.execute(
            """
            UPDATE chart_snapshots
            SET description = ''
            WHERE description != '' AND (run_date < ? OR lang != 'en')
            """,
            (anchor_str,),
        )
        stats["descriptions_cleared"] += max(cur.rowcount, 0)
        cur2 = conn.execute(
            """
            UPDATE chart_snapshots
            SET description = SUBSTR(description, 1, 220)
            WHERE run_date >= ? AND lang = 'en' AND LENGTH(description) > 220
            """,
            (anchor_str,),
        )
        stats["descriptions_cleared"] += max(cur2.rowcount, 0)

        # 2) Rolling retention across snapshot tables (keep keyword_translations permanently)
        retention_rules: list[tuple[str, str, int]] = [
            ("chart_snapshots", "run_date", keep_chart_days),
            ("serp_snapshots", "run_date", keep_serp_days),
            ("suggest_snapshots", "run_date", keep_suggest_days),
            ("trends_snapshots", "run_date", keep_trends_days),
            ("keyword_scores", "run_date", keep_scores_days),
            ("runs", "run_date", keep_scores_days),
        ]
        for tbl, col, keep_days in retention_rules:
            if keep_days <= 0:
                continue
            cutoff = (anchor - timedelta(days=keep_days - 1)).isoformat()
            dcur = conn.execute(f"DELETE FROM {tbl} WHERE {col} < ?", (cutoff,))
            stats["rows_deleted"] += max(dcur.rowcount, 0)

        if keep_app_cache_days > 0:
            cache_cutoff = (anchor - timedelta(days=keep_app_cache_days - 1)).isoformat()
            dcur = conn.execute(
                "DELETE FROM apps_cache WHERE SUBSTR(fetched_at, 1, 10) < ?",
                (cache_cutoff,),
            )
            stats["rows_deleted"] += max(dcur.rowcount, 0)

        conn.commit()

        if not is_memory:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            if vacuum:
                conn.execute("VACUUM;")
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
    finally:
        conn.close()

    if not is_memory and path.exists():
        stats["size_after_bytes"] = path.stat().st_size
    return stats
