"""SQLite persistence for historical audits, sitemap snapshots, CWV, GSC & keyword discovery."""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path
from typing import Any

from .utils import DATA_DIR, DB_PATH, normalize_url


def init_db(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS audits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_at TEXT NOT NULL,
            mode TEXT NOT NULL,
            urls_total INTEGER NOT NULL,
            urls_ok INTEGER NOT NULL,
            avg_score REAL NOT NULL,
            avg_ttfb_ms REAL NOT NULL,
            issues_high INTEGER NOT NULL,
            issues_medium INTEGER NOT NULL,
            issues_low INTEGER NOT NULL,
            broken_links INTEGER NOT NULL,
            summary_json TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sitemap_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_at TEXT NOT NULL,
            url TEXT NOT NULL,
            lastmod TEXT NOT NULL,
            content_hash TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS cwv_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_at TEXT NOT NULL,
            url TEXT NOT NULL,
            strategy TEXT NOT NULL,
            performance INTEGER,
            seo INTEGER,
            accessibility INTEGER,
            lcp_ms INTEGER,
            cls REAL,
            tbt_ms INTEGER,
            fcp_ms INTEGER
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS gsc_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_at TEXT NOT NULL,
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL,
            total_clicks INTEGER NOT NULL,
            total_impressions INTEGER NOT NULL,
            avg_ctr REAL NOT NULL,
            avg_position REAL NOT NULL,
            payload_json TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS keyword_discoveries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_at TEXT NOT NULL,
            lang TEXT NOT NULL,
            seed TEXT NOT NULL,
            suggestion TEXT NOT NULL,
            intent TEXT NOT NULL,
            coverage TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def save_audit_to_db(conn: sqlite3.Connection, report: dict[str, Any], mode: str) -> None:
    s = report["summary"]
    compact = {
        "avg_score": s["avg_score"],
        "avg_ttfb_ms": s["avg_ttfb_ms"],
        "urls_total": s["urls_total"],
        "urls_ok": s["urls_ok"],
        "issues_high": s["issues_high"],
        "issues_medium": s["issues_medium"],
        "issues_low": s["issues_low"],
        "broken_links": s["broken_links"],
        "keyword_strong_en": s["keyword_strong_en"],
        "keyword_strong_vi": s["keyword_strong_vi"],
        "page_scores": {p["url"]: p["score"] for p in report["pages"]},
    }
    conn.execute(
        """
        INSERT INTO audits (
            run_at, mode, urls_total, urls_ok, avg_score, avg_ttfb_ms,
            issues_high, issues_medium, issues_low, broken_links, summary_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            report["run_at"],
            mode,
            s["urls_total"],
            s["urls_ok"],
            s["avg_score"],
            s["avg_ttfb_ms"],
            s["issues_high"],
            s["issues_medium"],
            s["issues_low"],
            s["broken_links"],
            json.dumps(compact, ensure_ascii=False),
        ),
    )
    conn.commit()


def get_previous_audit(conn: sqlite3.Connection, days_ago_min: int = 0) -> dict[str, Any] | None:
    if days_ago_min <= 0:
        row = conn.execute(
            "SELECT run_at, summary_json FROM audits ORDER BY id DESC LIMIT 1 OFFSET 1"
        ).fetchone()
    else:
        cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days_ago_min)).isoformat()
        row = conn.execute(
            "SELECT run_at, summary_json FROM audits WHERE run_at <= ? ORDER BY id DESC LIMIT 1",
            (cutoff,),
        ).fetchone()
        if not row:
            row = conn.execute(
                "SELECT run_at, summary_json FROM audits ORDER BY id ASC LIMIT 1"
            ).fetchone()
    if not row:
        return None
    return {"run_at": row[0], **json.loads(row[1])}


def get_latest_sitemap_snapshot(conn: sqlite3.Connection) -> dict[str, dict[str, str]]:
    row = conn.execute("SELECT MAX(run_at) FROM sitemap_snapshots").fetchone()
    if not row or not row[0]:
        return {}
    rows = conn.execute(
        "SELECT url, lastmod, content_hash FROM sitemap_snapshots WHERE run_at = ?",
        (row[0],),
    ).fetchall()
    return {
        normalize_url(u): {"url": u, "lastmod": lm, "content_hash": ch}
        for u, lm, ch in rows
    }


def save_sitemap_snapshot(conn: sqlite3.Connection, run_at: str, pages: list[dict[str, Any]]) -> None:
    conn.executemany(
        "INSERT INTO sitemap_snapshots (run_at, url, lastmod, content_hash) VALUES (?, ?, ?, ?)",
        [(run_at, p["url"], p.get("lastmod", ""), p.get("content_hash", "")) for p in pages],
    )
    conn.commit()


def save_cwv_results(conn: sqlite3.Connection, run_at: str, cwv: dict[str, Any]) -> None:
    if not cwv or not cwv.get("enabled") or not cwv.get("results"):
        return
    conn.executemany(
        """
        INSERT INTO cwv_history (
            run_at, url, strategy, performance, seo, accessibility,
            lcp_ms, cls, tbt_ms, fcp_ms
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                run_at,
                r["url"],
                r["strategy"],
                r.get("performance"),
                r.get("seo"),
                r.get("accessibility"),
                r.get("lcp_ms"),
                r.get("cls"),
                r.get("tbt_ms"),
                r.get("fcp_ms"),
            )
            for r in cwv["results"]
        ],
    )
    conn.commit()


def save_gsc_snapshot(conn: sqlite3.Connection, run_at: str, gsc: dict[str, Any]) -> None:
    if not gsc or not gsc.get("enabled"):
        return
    s = gsc.get("summary", {})
    w = gsc.get("window", {})
    conn.execute(
        """
        INSERT INTO gsc_history (
            run_at, start_date, end_date, total_clicks, total_impressions,
            avg_ctr, avg_position, payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_at,
            w.get("start", ""),
            w.get("end", ""),
            int(s.get("clicks", 0)),
            int(s.get("impressions", 0)),
            float(s.get("ctr", 0.0)),
            float(s.get("position", 0.0)),
            json.dumps(gsc, ensure_ascii=False),
        ),
    )
    conn.commit()


def save_keyword_discoveries(conn: sqlite3.Connection, run_at: str, discovery: dict[str, Any] | None) -> None:
    if not discovery:
        return
    rows = []
    for lang in ("en", "vi"):
        for item in discovery.get(lang, []):
            rows.append((
                run_at,
                lang,
                item.get("seed", ""),
                item.get("suggestion", ""),
                item.get("intent", ""),
                item.get("coverage", ""),
            ))
    if rows:
        conn.executemany(
            """
            INSERT INTO keyword_discoveries (run_at, lang, seed, suggestion, intent, coverage)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        conn.commit()
