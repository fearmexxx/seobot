#!/usr/bin/env python3
"""
VBE Event Agency (www.vbe.com.vn) Automated White-Hat SEO Toolkit (v2.0).

CLI commands:
  daily     Technical + schema + OG image audit, sitemap diff, auto-IndexNow, link graph, regressions & alerts
  weekly    Everything in daily + keyword discovery, optional PSI CWV & GSC, seasonal content briefs & GitHub digest
  discover  Google Autocomplete VN/EN long-tail keyword discovery against current site pages
  cwv       Core Web Vitals audit via Google PageSpeed Insights v5 (requires PAGESPEED_API_KEY)
  gsc       Google Search Console 28d analytics (requires GSC_SERVICE_ACCOUNT_JSON)
  indexnow  Submit sitemap URLs (or --changed-only) to IndexNow
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import json
import sys
import urllib.parse
from typing import Any

from seobot import __version__
from seobot.alerts import (
    detect_regressions,
    dispatch_external_alerts,
    sync_github_issue,
    write_github_step_summary,
)
from seobot.crawler import (
    audit_page,
    check_extra_internal_links,
    check_hreflang_reciprocity,
    check_og_images,
    check_orphan_sitemap_pages,
    find_duplicates,
    parse_sitemap,
)
from seobot.gsc import run_gsc_analysis
from seobot.indexnow import compute_sitemap_diff, submit_indexnow
from seobot.keywords import (
    analyze_keywords,
    detect_cannibalization,
    discover_autocomplete_keywords,
)
from seobot.link_graph import analyze_internal_links
from seobot.pagespeed import run_pagespeed_audit
from seobot.reports import (
    render_content_calendar_markdown,
    render_daily_markdown,
    render_internal_links_markdown,
    render_keywords_markdown,
    render_weekly_markdown,
)
from seobot.seasonal import build_seasonal_plan
from seobot.storage import (
    get_latest_sitemap_snapshot,
    get_previous_audit,
    init_db,
    save_audit_to_db,
    save_cwv_results,
    save_gsc_snapshot,
    save_keyword_discoveries,
    save_sitemap_snapshot,
)
from seobot.utils import REPORTS_DIR, fetch_url, load_config, normalize_url


def _crawl_site(cfg: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    site_url = cfg["site_url"].rstrip("/")
    site_host = urllib.parse.urlsplit(site_url).netloc.lower()

    robots_res = fetch_url(cfg["robots_url"], cfg["user_agent"], cfg["request_timeout_seconds"])
    robots_info = {
        "status": robots_res["status"],
        "has_sitemap": "sitemap:" in (robots_res["body"] or "").lower(),
        "body": robots_res["body"],
    }

    sitemap_entries = parse_sitemap(cfg["sitemap_url"], cfg["user_agent"], cfg["request_timeout_seconds"])
    dedup_entries: list[dict[str, Any]] = []
    seen_locs: set[str] = set()
    for e in sitemap_entries:
        nl = normalize_url(e["loc"])
        if nl not in seen_locs:
            seen_locs.add(nl)
            dedup_entries.append(e)

    pages: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=cfg.get("max_workers", 6)) as ex:
        futs = [ex.submit(audit_page, e, cfg, site_host) for e in dedup_entries]
        for fut in concurrent.futures.as_completed(futs):
            pages.append(fut.result())

    pages.sort(key=lambda x: x["url"])
    return robots_info, pages


def run_audit(mode: str = "daily") -> dict[str, Any]:
    cfg = load_config()
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    conn = init_db()

    site_url = cfg["site_url"].rstrip("/")
    now = dt.datetime.now(dt.timezone.utc)
    date_str = now.strftime("%Y-%m-%d")

    robots_info, pages = _crawl_site(cfg)
    hreflang_warnings = check_hreflang_reciprocity(pages)
    duplicates = find_duplicates(pages)
    keywords = analyze_keywords(pages, cfg["target_keywords"])
    cannibalization = detect_cannibalization(pages, keywords)
    extra_links = check_extra_internal_links(pages, cfg)
    broken_extra = [l for l in extra_links if l["status"] >= 400 or l["status"] == 0]
    orphan_pages = check_orphan_sitemap_pages(pages)
    og_images = check_og_images(pages, cfg)
    link_graph = analyze_internal_links(pages, cfg)

    prev_snapshot = get_latest_sitemap_snapshot(conn)
    sitemap_diff = compute_sitemap_diff(pages, prev_snapshot)

    # Auto-submit changed URLs (added + updated) on non-baseline runs if IndexNow configured
    idx_urls = sitemap_diff["changed_urls"] if not sitemap_diff["is_baseline"] else []
    indexnow_res = submit_indexnow(cfg, urls=idx_urls)

    # Optional / weekly growth intelligence
    discovery = None
    pagespeed = None
    gsc = None
    seasonal_plan = None
    if mode == "weekly":
        discovery = discover_autocomplete_keywords(pages, cfg)
        pagespeed = run_pagespeed_audit(cfg)
        gsc = run_gsc_analysis(cfg, today=now.date())
        seasonal_plan = build_seasonal_plan(pages, keywords, discovery, gsc, cfg, today=now.date())

    # Strip large body text before persisting JSON
    for p in pages:
        p.pop("body_text_lower", None)

    urls_total = len(pages)
    urls_ok = sum(1 for p in pages if p["status"] == 200)
    avg_score = round(sum(p["score"] for p in pages) / urls_total, 1) if urls_total else 0.0
    avg_ttfb_ms = round(sum(p["ttfb_ms"] for p in pages) / urls_total, 1) if urls_total else 0.0
    issues_high = sum(1 for p in pages for i in p["issues"] if i["severity"] == "high")
    issues_medium = sum(1 for p in pages for i in p["issues"] if i["severity"] == "medium")
    issues_low = sum(1 for p in pages for i in p["issues"] if i["severity"] == "low")
    kw_strong_en = sum(1 for k in keywords["en"] if k["coverage"] == "strong")
    kw_strong_vi = sum(1 for k in keywords["vi"] if k["coverage"] == "strong")

    report: dict[str, Any] = {
        "version": __version__,
        "site_url": site_url,
        "run_at": now.isoformat(),
        "run_date": date_str,
        "mode": mode,
        "robots": robots_info,
        "summary": {
            "urls_total": urls_total,
            "urls_ok": urls_ok,
            "avg_score": avg_score,
            "avg_ttfb_ms": avg_ttfb_ms,
            "issues_high": issues_high,
            "issues_medium": issues_medium,
            "issues_low": issues_low,
            "broken_links": len(broken_extra),
            "broken_og_images": len(og_images.get("broken", [])),
            "keyword_strong_en": kw_strong_en,
            "keyword_total_en": len(keywords["en"]),
            "keyword_strong_vi": kw_strong_vi,
            "keyword_total_vi": len(keywords["vi"]),
            "discovered_keywords_en": len(discovery.get("en", [])) if discovery else 0,
            "discovered_keywords_vi": len(discovery.get("vi", [])) if discovery else 0,
            "internal_link_opportunities": link_graph.get("service_link_opportunities_total", 0),
        },
        "sitemap_diff": sitemap_diff,
        "indexnow": indexnow_res,
        "hreflang_warnings": hreflang_warnings,
        "duplicates": duplicates,
        "og_images": og_images,
        "link_graph": link_graph,
        "keywords": keywords,
        "cannibalization": cannibalization,
        "discovery": discovery,
        "pagespeed": pagespeed,
        "gsc": gsc,
        "seasonal_plan": seasonal_plan,
        "orphan_pages": orphan_pages,
        "extra_links_checked": len(extra_links),
        "broken_extra_links": broken_extra,
        "pages": pages,
    }

    save_audit_to_db(conn, report, mode)
    save_sitemap_snapshot(conn, report["run_at"], pages)
    if mode == "weekly":
        save_keyword_discoveries(conn, report["run_at"], discovery)
        save_cwv_results(conn, report["run_at"], pagespeed or {})
        save_gsc_snapshot(conn, report["run_at"], gsc or {})

    prev = get_previous_audit(conn, days_ago_min=0)
    prev_week = get_previous_audit(conn, days_ago_min=6) if mode == "weekly" else None
    conn.close()

    regressions = detect_regressions(report, prev, cfg)
    report["regressions"] = regressions

    daily_md = render_daily_markdown(report, prev, regressions)
    links_md = render_internal_links_markdown(report)

    (REPORTS_DIR / f"daily-{date_str}.md").write_text(daily_md, encoding="utf-8")
    (REPORTS_DIR / "latest-daily.md").write_text(daily_md, encoding="utf-8")
    (REPORTS_DIR / "latest-internal-links.md").write_text(links_md, encoding="utf-8")
    (REPORTS_DIR / f"audit-{date_str}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (REPORTS_DIR / "latest-audit.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if mode == "weekly":
        weekly_md = render_weekly_markdown(report, prev_week, regressions)
        keywords_md = render_keywords_markdown(report)
        calendar_md = render_content_calendar_markdown(report)
        (REPORTS_DIR / f"weekly-{date_str}.md").write_text(weekly_md, encoding="utf-8")
        (REPORTS_DIR / "latest-weekly.md").write_text(weekly_md, encoding="utf-8")
        (REPORTS_DIR / "latest-keywords.md").write_text(keywords_md, encoding="utf-8")
        (REPORTS_DIR / "latest-content-calendar.md").write_text(calendar_md, encoding="utf-8")

    write_github_step_summary(report, prev, regressions, mode)
    issue_res = sync_github_issue(report, prev, regressions, mode, cfg)
    ext_alerts = dispatch_external_alerts(report, regressions, mode)

    print(json.dumps({
        "status": "ok",
        "version": __version__,
        "mode": mode,
        "run_date": date_str,
        "summary": report["summary"],
        "regressions_count": len(regressions),
        "github_issue": issue_res,
        "alerts": ext_alerts,
        "report_path": str(REPORTS_DIR / f"latest-{mode}.md"),
    }, ensure_ascii=False, indent=2))
    return report


def run_discover_command() -> None:
    cfg = load_config()
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    conn = init_db()
    now = dt.datetime.now(dt.timezone.utc)
    _, pages = _crawl_site(cfg)
    keywords = analyze_keywords(pages, cfg["target_keywords"])
    cannibalization = detect_cannibalization(pages, keywords)
    discovery = discover_autocomplete_keywords(pages, cfg)
    save_keyword_discoveries(conn, now.isoformat(), discovery)
    conn.close()

    report = {
        "site_url": cfg["site_url"].rstrip("/"),
        "run_date": now.strftime("%Y-%m-%d"),
        "keywords": keywords,
        "cannibalization": cannibalization,
        "discovery": discovery,
    }
    md = render_keywords_markdown(report)
    (REPORTS_DIR / "latest-keywords.md").write_text(md, encoding="utf-8")
    print(json.dumps({
        "status": "ok",
        "command": "discover",
        "queries_made": discovery["queries_made"],
        "en_found": len(discovery["en"]),
        "vi_found": len(discovery["vi"]),
        "cannibalization": len(cannibalization),
        "report_path": str(REPORTS_DIR / "latest-keywords.md"),
    }, ensure_ascii=False, indent=2))


def run_cwv_command() -> None:
    cfg = load_config()
    now = dt.datetime.now(dt.timezone.utc)
    res = run_pagespeed_audit(cfg)
    if res.get("enabled"):
        conn = init_db()
        save_cwv_results(conn, now.isoformat(), res)
        conn.close()
    print(json.dumps(res, ensure_ascii=False, indent=2))


def run_gsc_command() -> None:
    cfg = load_config()
    now = dt.datetime.now(dt.timezone.utc)
    res = run_gsc_analysis(cfg, today=now.date())
    if res.get("enabled"):
        conn = init_db()
        save_gsc_snapshot(conn, now.isoformat(), res)
        conn.close()
    print(json.dumps(res, ensure_ascii=False, indent=2))


def run_indexnow_command(changed_only: bool = False) -> None:
    cfg = load_config()
    if changed_only:
        conn = init_db()
        prev_snapshot = get_latest_sitemap_snapshot(conn)
        conn.close()
        _, pages = _crawl_site(cfg)
        diff = compute_sitemap_diff(pages, prev_snapshot)
        urls = diff["changed_urls"] if not diff["is_baseline"] else [p["url"] for p in pages]
    else:
        entries = parse_sitemap(cfg["sitemap_url"], cfg["user_agent"], cfg["request_timeout_seconds"])
        urls = [e["loc"] for e in entries]
    res = submit_indexnow(cfg, urls=urls)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if res.get("enabled") and res.get("ok") is False:
        sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description="VBE Event Agency Automated SEO Bot v2.0")
    parser.add_argument(
        "command",
        choices=["daily", "weekly", "discover", "cwv", "gsc", "indexnow"],
        help="Action to run",
    )
    parser.add_argument(
        "--changed-only",
        action="store_true",
        help="For indexnow: submit only URLs added or updated since the last snapshot",
    )
    args = parser.parse_args()
    if args.command == "daily":
        run_audit("daily")
    elif args.command == "weekly":
        run_audit("weekly")
    elif args.command == "discover":
        run_discover_command()
    elif args.command == "cwv":
        run_cwv_command()
    elif args.command == "gsc":
        run_gsc_command()
    elif args.command == "indexnow":
        run_indexnow_command(changed_only=args.changed_only)


if __name__ == "__main__":
    main()
