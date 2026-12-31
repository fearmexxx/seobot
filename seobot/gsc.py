"""Zero-dependency Google Search Console Search Analytics client (RS256 via openssl)."""

from __future__ import annotations

import base64
import datetime as dt
import json
import os
import subprocess
import tempfile
import time
import urllib.parse
from collections import defaultdict
from pathlib import Path
from typing import Any

from .utils import http_json, normalize_text

GSC_SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
TOKEN_URL = "https://oauth2.googleapis.com/token"


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _sign_rs256_jwt(header_b64: str, payload_b64: str, private_key_pem: str) -> str:
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    pem_path = ""
    try:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".pem", delete=False, encoding="utf-8") as tmp:
            tmp.write(private_key_pem)
            pem_path = tmp.name
        os.chmod(pem_path, 0o600)
        proc = subprocess.run(
            ["openssl", "dgst", "-sha256", "-sign", pem_path],
            input=signing_input,
            capture_output=True,
            check=True,
            timeout=15,
        )
        return _b64url(proc.stdout)
    finally:
        if pem_path and os.path.exists(pem_path):
            try:
                os.unlink(pem_path)
            except OSError:
                pass


def _get_access_token(service_account: dict[str, Any]) -> str:
    now = int(time.time())
    header = {"alg": "RS256", "typ": "JWT"}
    payload = {
        "iss": service_account["client_email"],
        "scope": GSC_SCOPE,
        "aud": service_account.get("token_uri") or TOKEN_URL,
        "iat": now,
        "exp": now + 3600,
    }
    header_b64 = _b64url(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_b64 = _b64url(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig_b64 = _sign_rs256_jwt(header_b64, payload_b64, service_account["private_key"])
    assertion = f"{header_b64}.{payload_b64}.{sig_b64}"

    status, resp, err = http_json(
        payload["aud"],
        method="POST",
        data={
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": assertion,
        },
        form_encoded=True,
        timeout=20,
    )
    if status != 200 or not isinstance(resp, dict) or not resp.get("access_token"):
        raise RuntimeError(f"GSC OAuth token exchange failed: {err or f'HTTP {status}'}")
    return str(resp["access_token"])


def _load_service_account() -> dict[str, Any] | None:
    raw = (os.environ.get("GSC_SERVICE_ACCOUNT_JSON") or "").strip()
    if not raw:
        return None
    if raw.startswith("{"):
        return json.loads(raw)
    p = Path(raw)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    raise ValueError("GSC_SERVICE_ACCOUNT_JSON is neither valid JSON nor an existing file path.")


def _query_gsc(
    site_url: str,
    access_token: str,
    start_date: str,
    end_date: str,
    dimensions: list[str],
    row_limit: int = 500,
) -> list[dict[str, Any]]:
    encoded_site = urllib.parse.quote(site_url, safe="")
    endpoint = f"https://searchconsole.googleapis.com/webmasters/v3/sites/{encoded_site}/searchAnalytics/query"
    body = {
        "startDate": start_date,
        "endDate": end_date,
        "dimensions": dimensions,
        "rowLimit": row_limit,
    }
    status, resp, err = http_json(
        endpoint,
        method="POST",
        data=body,
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=25,
    )
    if status != 200 or not isinstance(resp, dict):
        raise RuntimeError(f"GSC query failed ({dimensions}): {err or f'HTTP {status}'}")
    return resp.get("rows") or []


def _summarize_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    total_clicks = sum(r.get("clicks", 0) for r in rows)
    total_impr = sum(r.get("impressions", 0) for r in rows)
    avg_ctr = (total_clicks / total_impr) if total_impr else 0.0
    avg_pos = (
        sum(r.get("position", 0.0) * r.get("impressions", 0) for r in rows) / total_impr
        if total_impr
        else 0.0
    )
    return {
        "clicks": int(total_clicks),
        "impressions": int(total_impr),
        "ctr": round(avg_ctr, 4),
        "position": round(avg_pos, 2),
    }


def run_gsc_analysis(cfg: dict[str, Any], today: dt.date | None = None) -> dict[str, Any]:
    gsc_cfg = cfg.get("gsc", {})
    try:
        sa = _load_service_account()
    except Exception as e:
        return {"enabled": False, "reason": f"Invalid GSC_SERVICE_ACCOUNT_JSON: {e}", "summary": {}}

    if not sa:
        return {
            "enabled": False,
            "reason": "GSC_SERVICE_ACCOUNT_JSON not configured.",
            "summary": {},
        }

    site_url = (os.environ.get("GSC_SITE_URL") or gsc_cfg.get("site_url") or cfg["site_url"]).strip()
    min_pos = float(gsc_cfg.get("striking_distance_min_pos", 4.5))
    max_pos = float(gsc_cfg.get("striking_distance_max_pos", 20.0))
    low_ctr = float(gsc_cfg.get("low_ctr_threshold", 0.03))

    base_date = today or dt.datetime.now(dt.timezone.utc).date()
    cur_end = (base_date - dt.timedelta(days=2)).isoformat()
    cur_start = (base_date - dt.timedelta(days=30)).isoformat()
    prev_end = (base_date - dt.timedelta(days=31)).isoformat()
    prev_start = (base_date - dt.timedelta(days=58)).isoformat()

    try:
        token = _get_access_token(sa)
        cur_query_rows = _query_gsc(site_url, token, cur_start, cur_end, ["query"], 500)
        cur_qp_rows = _query_gsc(site_url, token, cur_start, cur_end, ["query", "page"], 1000)
        cur_page_rows = _query_gsc(site_url, token, cur_start, cur_end, ["page"], 500)
        prev_page_rows = _query_gsc(site_url, token, prev_start, prev_end, ["page"], 500)
    except Exception as e:
        return {
            "enabled": False,
            "reason": str(e),
            "site_url": site_url,
            "summary": {},
        }

    cur_sum = _summarize_rows(cur_page_rows)
    prev_sum = _summarize_rows(prev_page_rows)

    # Striking distance queries
    striking = []
    for r in cur_query_rows:
        pos = r.get("position", 99.0)
        impr = r.get("impressions", 0)
        if min_pos <= pos <= max_pos and impr >= 20:
            striking.append({
                "query": r["keys"][0],
                "clicks": int(r.get("clicks", 0)),
                "impressions": int(impr),
                "ctr": round(r.get("ctr", 0.0), 4),
                "position": round(pos, 1),
            })
    striking.sort(key=lambda x: x["impressions"], reverse=True)

    # Low CTR opportunities
    low_ctr_opps = []
    for r in cur_qp_rows:
        pos = r.get("position", 99.0)
        impr = r.get("impressions", 0)
        ctr = r.get("ctr", 0.0)
        if pos <= 10.0 and impr >= 50 and ctr < low_ctr:
            low_ctr_opps.append({
                "query": r["keys"][0],
                "page": r["keys"][1],
                "clicks": int(r.get("clicks", 0)),
                "impressions": int(impr),
                "ctr": round(ctr, 4),
                "position": round(pos, 1),
            })
    low_ctr_opps.sort(key=lambda x: x["impressions"], reverse=True)

    # Query cannibalization across 2+ URLs
    by_query: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in cur_qp_rows:
        q, page = r["keys"][0], r["keys"][1]
        by_query[q].append({
            "page": page,
            "clicks": int(r.get("clicks", 0)),
            "impressions": int(r.get("impressions", 0)),
            "position": round(r.get("position", 0.0), 1),
        })
    cannibalization = []
    for q, entries in by_query.items():
        if len(entries) < 2:
            continue
        entries.sort(key=lambda x: x["impressions"], reverse=True)
        total_impr = sum(e["impressions"] for e in entries)
        if total_impr >= 20 and entries[1]["impressions"] >= total_impr * 0.15:
            cannibalization.append({
                "query": q,
                "total_impressions": total_impr,
                "pages": entries[:4],
            })
    cannibalization.sort(key=lambda x: x["total_impressions"], reverse=True)

    # Auto-discovered queries not in config target_keywords
    tracked = {
        normalize_text(k)
        for vals in cfg.get("target_keywords", {}).values()
        for k in vals
    }
    auto_discovered = []
    for r in cur_query_rows:
        q = r["keys"][0]
        impr = r.get("impressions", 0)
        if impr >= 20 and normalize_text(q) not in tracked:
            auto_discovered.append({
                "query": q,
                "clicks": int(r.get("clicks", 0)),
                "impressions": int(impr),
                "ctr": round(r.get("ctr", 0.0), 4),
                "position": round(r.get("position", 0.0), 1),
            })
    auto_discovered.sort(key=lambda x: x["impressions"], reverse=True)

    # Page movers vs prior 28d
    cur_map = {r["keys"][0]: int(r.get("clicks", 0)) for r in cur_page_rows}
    prev_map = {r["keys"][0]: int(r.get("clicks", 0)) for r in prev_page_rows}
    movers = []
    for page in set(cur_map) | set(prev_map):
        delta = cur_map.get(page, 0) - prev_map.get(page, 0)
        if delta != 0:
            movers.append({
                "page": page,
                "clicks": cur_map.get(page, 0),
                "prev_clicks": prev_map.get(page, 0),
                "delta": delta,
            })
    gainers = sorted([m for m in movers if m["delta"] > 0], key=lambda x: x["delta"], reverse=True)[:10]
    losers = sorted([m for m in movers if m["delta"] < 0], key=lambda x: x["delta"])[:10]

    return {
        "enabled": True,
        "site_url": site_url,
        "window": {"start": cur_start, "end": cur_end, "prev_start": prev_start, "prev_end": prev_end},
        "summary": {
            **cur_sum,
            "delta_clicks": cur_sum["clicks"] - prev_sum["clicks"],
            "delta_impressions": cur_sum["impressions"] - prev_sum["impressions"],
            "delta_ctr": round(cur_sum["ctr"] - prev_sum["ctr"], 4),
            "delta_position": round(cur_sum["position"] - prev_sum["position"], 2),
        },
        "striking_distance": striking[:25],
        "low_ctr_opportunities": low_ctr_opps[:20],
        "cannibalization": cannibalization[:15],
        "auto_discovered_queries": auto_discovered[:25],
        "page_gainers": gainers,
        "page_losers": losers,
    }
