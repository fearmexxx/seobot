"""Google PageSpeed Insights v5 (Core Web Vitals) client — skips cleanly without API key."""

from __future__ import annotations

import os
import urllib.parse
from typing import Any

from .utils import http_json


def _extract_audit_summary(lr: dict[str, Any]) -> dict[str, Any]:
    cats = lr.get("categories") or {}
    audits = lr.get("audits") or {}

    def cat_score(name: str) -> int | None:
        raw = (cats.get(name) or {}).get("score")
        return round(raw * 100) if isinstance(raw, (int, float)) else None

    lcp_ms = (audits.get("largest-contentful-paint") or {}).get("numericValue")
    cls_val = (audits.get("cumulative-layout-shift") or {}).get("numericValue")
    tbt_ms = (audits.get("total-blocking-time") or {}).get("numericValue")
    fcp_ms = (audits.get("first-contentful-paint") or {}).get("numericValue")

    opportunities = []
    for audit_id, audit in audits.items():
        if not isinstance(audit, dict):
            continue
        details = audit.get("details") or {}
        if details.get("type") == "opportunity":
            savings_ms = details.get("overallSavingsMs") or 0
            score = audit.get("score")
            if (score is not None and score < 0.9) and savings_ms > 50:
                opportunities.append({
                    "id": audit_id,
                    "title": audit.get("title", audit_id),
                    "savings_ms": round(savings_ms),
                })
    opportunities.sort(key=lambda x: x["savings_ms"], reverse=True)

    return {
        "performance": cat_score("performance"),
        "seo": cat_score("seo"),
        "accessibility": cat_score("accessibility"),
        "best_practices": cat_score("best-practices"),
        "lcp_ms": round(lcp_ms) if isinstance(lcp_ms, (int, float)) else None,
        "cls": round(cls_val, 3) if isinstance(cls_val, (int, float)) else None,
        "tbt_ms": round(tbt_ms) if isinstance(tbt_ms, (int, float)) else None,
        "fcp_ms": round(fcp_ms) if isinstance(fcp_ms, (int, float)) else None,
        "top_opportunities": opportunities[:3],
    }


def run_pagespeed_audit(cfg: dict[str, Any]) -> dict[str, Any]:
    ps_cfg = cfg.get("pagespeed", {})
    api_key = (os.environ.get("PAGESPEED_API_KEY") or ps_cfg.get("api_key") or "").strip()
    if not api_key:
        return {
            "enabled": False,
            "reason": "PAGESPEED_API_KEY not configured (Google PSI v5 requires a free API key).",
            "results": [],
            "warnings": [],
        }

    urls = ps_cfg.get("urls") or [cfg["site_url"]]
    strategies = ps_cfg.get("strategies") or ["mobile", "desktop"]
    results: list[dict[str, Any]] = []
    warnings: list[str] = []

    for url in urls:
        for strategy in strategies:
            params = [
                ("url", url),
                ("strategy", strategy),
                ("key", api_key),
                ("category", "performance"),
                ("category", "seo"),
                ("category", "accessibility"),
                ("category", "best-practices"),
            ]
            api_url = f"https://www.googleapis.com/pagespeedonline/v5/runPagespeed?{urllib.parse.urlencode(params)}"
            status, payload, err = http_json(api_url, timeout=60)
            if status != 200 or not isinstance(payload, dict) or "lighthouseResult" not in payload:
                warnings.append(f"PSI failed for {url} ({strategy}): {err or f'HTTP {status}'}")
                continue
            metrics = _extract_audit_summary(payload["lighthouseResult"])
            item = {"url": url, "strategy": strategy, **metrics}
            results.append(item)
            if strategy == "mobile":
                if metrics["performance"] is not None and metrics["performance"] < 70:
                    warnings.append(f"Low Mobile Performance ({metrics['performance']}/100) on {url}")
                if metrics["lcp_ms"] is not None and metrics["lcp_ms"] > 2500:
                    warnings.append(f"Slow Mobile LCP ({metrics['lcp_ms']}ms > 2500ms) on {url}")
                if metrics["cls"] is not None and metrics["cls"] > 0.1:
                    warnings.append(f"High Mobile CLS ({metrics['cls']} > 0.1) on {url}")
                if metrics["tbt_ms"] is not None and metrics["tbt_ms"] > 200:
                    warnings.append(f"High Mobile TBT ({metrics['tbt_ms']}ms > 200ms) on {url}")

    return {
        "enabled": True,
        "reason": "",
        "results": results,
        "warnings": warnings,
    }
