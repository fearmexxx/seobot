"""Regression detection, GitHub Step Summary, rolling GitHub Issue digests, Telegram & webhook alerts."""

from __future__ import annotations

import os
import urllib.parse
from pathlib import Path
from typing import Any

from .utils import http_json, short_path


def detect_regressions(
    report: dict[str, Any],
    prev: dict[str, Any] | None,
    cfg: dict[str, Any],
) -> list[dict[str, str]]:
    threshold = float((cfg.get("alerts") or {}).get("score_drop_threshold", 2.0))
    s = report["summary"]
    regressions: list[dict[str, str]] = []

    if prev:
        delta = round(s["avg_score"] - prev["avg_score"], 1)
        if delta <= -threshold:
            regressions.append({
                "severity": "high",
                "code": "SCORE_DROP",
                "message": f"Health score dropped by {abs(delta)} pts ({prev['avg_score']} → {s['avg_score']})",
            })

    non_200 = s["urls_total"] - s["urls_ok"]
    if non_200 > 0:
        regressions.append({
            "severity": "high",
            "code": "NON_200_PAGES",
            "message": f"{non_200} sitemap URL(s) did not return HTTP 200",
        })

    if s.get("issues_high", 0) > 0:
        regressions.append({
            "severity": "high",
            "code": "HIGH_ISSUES",
            "message": f"{s['issues_high']} high-severity technical issue(s) detected",
        })

    if s.get("broken_links", 0) > 0:
        regressions.append({
            "severity": "high",
            "code": "BROKEN_LINKS",
            "message": f"{s['broken_links']} broken extra internal link(s) detected",
        })

    broken_og = (report.get("og_images") or {}).get("broken") or []
    if broken_og:
        regressions.append({
            "severity": "medium",
            "code": "BROKEN_OG_IMAGES",
            "message": f"{len(broken_og)} broken og:image URL(s) detected",
        })

    hreflang_w = report.get("hreflang_warnings") or []
    if hreflang_w:
        regressions.append({
            "severity": "medium",
            "code": "HREFLANG_WARNINGS",
            "message": f"{len(hreflang_w)} hreflang reciprocity warning(s) detected",
        })

    removed_urls = (report.get("sitemap_diff") or {}).get("removed") or []
    if removed_urls:
        regressions.append({
            "severity": "medium",
            "code": "SITEMAP_REMOVED",
            "message": f"{len(removed_urls)} URL(s) removed from sitemap since last run",
        })

    cwv = report.get("pagespeed") or {}
    if cwv.get("enabled"):
        slow_mobile = [
            r for r in cwv.get("results", [])
            if r.get("strategy") == "mobile" and r.get("performance") is not None and r["performance"] < 70
        ]
        if slow_mobile:
            regressions.append({
                "severity": "medium",
                "code": "LOW_CWV_MOBILE",
                "message": f"{len(slow_mobile)} key page(s) scored < 70 Mobile Performance in PageSpeed Insights",
            })

    return regressions


def _build_digest_body(
    report: dict[str, Any],
    prev: dict[str, Any] | None,
    regressions: list[dict[str, str]],
    mode: str,
) -> str:
    s = report["summary"]
    site_url = report["site_url"]
    delta_str = ""
    if prev:
        d = round(s["avg_score"] - prev["avg_score"], 1)
        delta_str = f" ({'+' if d >= 0 else ''}{d} vs {prev['run_at'][:10]})"

    diff = report.get("sitemap_diff") or {}
    disc = report.get("discovery") or {}
    cwv = report.get("pagespeed") or {}
    gsc = report.get("gsc") or {}
    lg = report.get("link_graph") or {}
    idx = report.get("indexnow") or {}

    diff_summary = (
        "Baseline snapshot"
        if diff.get("is_baseline")
        else f"+{len(diff.get('added', []))} added / ~{len(diff.get('updated', []))} updated / -{len(diff.get('removed', []))} removed"
    )
    lines = [
        f"## VBE SEO {mode.title()} Summary — {report['run_date']}",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Health Score | **{s['avg_score']}/100**{delta_str} |",
        f"| Sitemap URLs Healthy | **{s['urls_ok']}/{s['urls_total']}** (HTTP 200) |",
        f"| Avg TTFB | {s['avg_ttfb_ms']} ms |",
        f"| Issues (H / M / L) | {s['issues_high']} / {s['issues_medium']} / {s['issues_low']} |",
        f"| Broken Links / OG Images | {s['broken_links']} / {len((report.get('og_images') or {}).get('broken') or [])} |",
        f"| Tracked Keywords Strong | EN {s['keyword_strong_en']}/{s['keyword_total_en']} · VI {s['keyword_strong_vi']}/{s['keyword_total_vi']} |",
        f"| Sitemap Diff | {diff_summary} |",
        f"| Internal Link Opps | {lg.get('service_link_opportunities_total', 0)} contextual body links |",
        f"| IndexNow | {'Active (' + str(idx.get('submitted', 0)) + ' sent)' if idx.get('enabled') else 'Off (set `INDEXNOW_KEY`)'} |",
        f"| Core Web Vitals (PSI) | {'Active (' + str(len(cwv.get('results', []))) + ' checks)' if cwv.get('enabled') else 'Off (set `PAGESPEED_API_KEY`)'} |",
        f"| Search Console (GSC) | {'Active (' + str(gsc.get('summary', {}).get('clicks', 0)) + ' clicks / 28d)' if gsc.get('enabled') else 'Off (set `GSC_SERVICE_ACCOUNT_JSON`)'} |",
    ]

    if regressions:
        lines.extend(["", "### Regressions / Alerts"])
        for r in regressions:
            lines.append(f"- **[{r['severity'].upper()}] `{r['code']}`**: {r['message']}")
    else:
        lines.extend(["", "### Regressions / Alerts", "- None — all checks stable."])

    if disc:
        untapped_vi = [x for x in disc.get("vi", []) if x.get("coverage") == "untapped"][:3]
        untapped_en = [x for x in disc.get("en", []) if x.get("coverage") == "untapped"][:3]
        if untapped_vi or untapped_en:
            lines.extend(["", "### Top Untapped Long-Tail Keywords"])
            for x in untapped_vi:
                lines.append(f"- **[VI · {x['intent']}]** `{x['suggestion']}`")
            for x in untapped_en:
                lines.append(f"- **[EN · {x['intent']}]** `{x['suggestion']}`")

    opps = lg.get("service_link_opportunities") or []
    if opps:
        lines.extend(["", "### Top Contextual Internal Link Wins"])
        for o in opps[:5]:
            lines.append(
                f"- `{short_path(o['source'], site_url)}` → `{short_path(o['target'], site_url)}` "
                f"(anchor: *\"{o['suggested_anchor']}\"*)"
            )

    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if repo:
        lines.extend([
            "",
            f"Full reports: [Weekly Plan](https://github.com/{repo}/blob/main/reports/latest-weekly.md) · "
            f"[Keywords](https://github.com/{repo}/blob/main/reports/latest-keywords.md) · "
            f"[Internal Links](https://github.com/{repo}/blob/main/reports/latest-internal-links.md) · "
            f"[Content Calendar](https://github.com/{repo}/blob/main/reports/latest-content-calendar.md)",
        ])

    return "\n".join(lines).strip() + "\n"


def write_github_step_summary(
    report: dict[str, Any],
    prev: dict[str, Any] | None,
    regressions: list[dict[str, str]],
    mode: str,
) -> bool:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if not summary_path:
        return False
    try:
        body = _build_digest_body(report, prev, regressions, mode)
        with open(summary_path, "a", encoding="utf-8") as f:
            f.write(body + "\n")
        return True
    except Exception:
        return False


def _ensure_label(repo: str, headers: dict[str, str], name: str, color: str, desc: str) -> None:
    url = f"https://api.github.com/repos/{repo}/labels"
    status, _, _ = http_json(url, method="POST", data={"name": name, "color": color, "description": desc}, headers=headers)
    # 201 created, 422 already exists — ignore both
    _ = status


def sync_github_issue(
    report: dict[str, Any],
    prev: dict[str, Any] | None,
    regressions: list[dict[str, str]],
    mode: str,
    cfg: dict[str, Any],
) -> dict[str, Any]:
    if not (cfg.get("alerts") or {}).get("github_issue_enabled", True):
        return {"enabled": False, "action": "disabled_in_config"}
    token = (os.environ.get("GITHUB_TOKEN") or "").strip()
    repo = (os.environ.get("GITHUB_REPOSITORY") or "").strip()
    if not token or not repo:
        return {"enabled": False, "action": "skipped_no_env"}

    if mode == "daily" and not regressions:
        return {"enabled": True, "action": "skipped_no_regression"}

    label = "seo-digest" if mode == "weekly" else "seo-alert"
    color = "0E8A16" if mode == "weekly" else "D93F0B"
    title = "VBE Weekly SEO Digest & Growth Plan" if mode == "weekly" else "VBE SEO Alert: Regression Detected"
    body = _build_digest_body(report, prev, regressions, mode)

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }

    _ensure_label(repo, headers, label, color, f"Automated VBE SEO bot ({mode})")

    list_url = f"https://api.github.com/repos/{repo}/issues?state=open&labels={urllib.parse.quote(label)}&per_page=10"
    status, issues, err = http_json(list_url, method="GET", headers=headers)
    if status != 200 or not isinstance(issues, list):
        return {"enabled": True, "action": "error", "error": err or f"HTTP {status}"}

    existing = next((i for i in issues if "pull_request" not in i and i.get("title") == title), None)
    if existing:
        num = existing["number"]
        patch_url = f"https://api.github.com/repos/{repo}/issues/{num}"
        http_json(patch_url, method="PATCH", data={"body": body}, headers=headers)
        comment_url = f"https://api.github.com/repos/{repo}/issues/{num}/comments"
        comment_msg = (
            f"Updated **{report['run_date']}** ({mode}) — Score **{report['summary']['avg_score']}/100**, "
            f"{report['summary']['urls_ok']}/{report['summary']['urls_total']} healthy, "
            f"{len(regressions)} alert(s)."
        )
        c_status, _, c_err = http_json(comment_url, method="POST", data={"body": comment_msg}, headers=headers)
        return {
            "enabled": True,
            "action": "updated",
            "issue_number": num,
            "url": existing.get("html_url", ""),
            "comment_ok": c_status in (200, 201),
            "error": c_err,
        }

    create_url = f"https://api.github.com/repos/{repo}/issues"
    c_status, created, c_err = http_json(
        create_url,
        method="POST",
        data={"title": title, "body": body, "labels": [label]},
        headers=headers,
    )
    if c_status in (200, 201) and isinstance(created, dict):
        return {
            "enabled": True,
            "action": "created",
            "issue_number": created.get("number"),
            "url": created.get("html_url", ""),
        }
    return {"enabled": True, "action": "error", "error": c_err or f"HTTP {c_status}"}


def send_telegram_alert(text: str) -> dict[str, Any]:
    token = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
    if not token or not chat_id:
        return {"enabled": False}
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    status, _, err = http_json(
        url,
        method="POST",
        data={"chat_id": chat_id, "text": text[:3900], "disable_web_page_preview": True},
        timeout=15,
    )
    return {"enabled": True, "ok": status == 200, "status": status, "error": err}


def send_webhook_alert(payload: dict[str, Any]) -> dict[str, Any]:
    webhook_url = (os.environ.get("ALERT_WEBHOOK_URL") or "").strip()
    if not webhook_url:
        return {"enabled": False}
    status, _, err = http_json(webhook_url, method="POST", data=payload, timeout=15)
    return {"enabled": True, "ok": 200 <= status < 300, "status": status, "error": err}


def dispatch_external_alerts(
    report: dict[str, Any],
    regressions: list[dict[str, str]],
    mode: str,
) -> dict[str, Any]:
    if mode != "weekly" and not regressions:
        return {"telegram": {"skipped": True}, "webhook": {"skipped": True}}

    s = report["summary"]
    alert_line = f"{len(regressions)} regression(s)" if regressions else "No regressions"
    summary_text = (
        f"[VBE SEO {mode.upper()}] {report['run_date']}\n"
        f"Score: {s['avg_score']}/100 | Healthy: {s['urls_ok']}/{s['urls_total']} | TTFB: {s['avg_ttfb_ms']}ms\n"
        f"Keywords strong: EN {s['keyword_strong_en']}/{s['keyword_total_en']} · VI {s['keyword_strong_vi']}/{s['keyword_total_vi']}\n"
        f"Alerts: {alert_line}"
    )
    if regressions:
        summary_text += "\n" + "\n".join(f"- {r['code']}: {r['message']}" for r in regressions[:5])

    tg = send_telegram_alert(summary_text)
    wh = send_webhook_alert({
        "site": report["site_url"],
        "mode": mode,
        "run_date": report["run_date"],
        "summary": s,
        "regressions": regressions,
        "text": summary_text,
    })
    return {"telegram": tg, "webhook": wh}
