"""Sitemap diff tracking and IndexNow auto-submission for changed URLs."""

from __future__ import annotations

import os
import urllib.parse
from typing import Any

from .utils import http_json, normalize_url


def compute_sitemap_diff(
    pages: list[dict[str, Any]],
    prev_snapshot: dict[str, dict[str, str]],
) -> dict[str, Any]:
    """Compare current crawled pages against the previous snapshot stored in SQLite."""
    cur_map = {
        normalize_url(p["url"]): {
            "url": p["url"],
            "lastmod": p.get("lastmod", ""),
            "content_hash": p.get("content_hash", ""),
        }
        for p in pages
    }
    if not prev_snapshot:
        return {
            "is_baseline": True,
            "added": [],
            "removed": [],
            "updated": [],
            "changed_urls": [],
        }

    added = sorted(v["url"] for k, v in cur_map.items() if k not in prev_snapshot)
    removed = sorted(v["url"] for k, v in prev_snapshot.items() if k not in cur_map)
    updated = []
    for k, cur in cur_map.items():
        if k not in prev_snapshot:
            continue
        prev = prev_snapshot[k]
        lastmod_changed = cur["lastmod"] and cur["lastmod"] != prev.get("lastmod", "")
        hash_changed = cur["content_hash"] and prev.get("content_hash") and cur["content_hash"] != prev.get("content_hash")
        if lastmod_changed or hash_changed:
            updated.append(cur["url"])
    updated.sort()

    changed_urls = sorted(set(added) | set(updated))
    return {
        "is_baseline": False,
        "added": added,
        "removed": removed,
        "updated": updated,
        "changed_urls": changed_urls,
    }


def submit_indexnow(cfg: dict[str, Any], urls: list[str] | None = None) -> dict[str, Any]:
    """Submit URLs to IndexNow if enabled via INDEXNOW_KEY env var or config.json."""
    idx_cfg = cfg.get("indexnow", {})
    env_key = (os.environ.get("INDEXNOW_KEY") or "").strip()
    key = env_key or (idx_cfg.get("key") or "").strip()
    enabled = bool(env_key) or (bool(idx_cfg.get("enabled")) and bool(key))

    if not enabled or not key:
        return {
            "enabled": False,
            "submitted": 0,
            "status": None,
            "message": (
                "IndexNow disabled. Host https://www.vbe.com.vn/<key>.txt and set "
                "INDEXNOW_KEY secret (or indexnow.enabled=true + indexnow.key in config.json)."
            ),
        }

    if urls is not None and len(urls) == 0:
        return {
            "enabled": True,
            "submitted": 0,
            "status": 200,
            "message": "No new or updated URLs to submit.",
        }

    target_urls = (urls or [])[:10000]
    host = urllib.parse.urlsplit(cfg["site_url"]).netloc
    key_location = idx_cfg.get("key_location") or f"{cfg['site_url'].rstrip('/')}/{key}.txt"
    payload = {
        "host": host,
        "key": key,
        "keyLocation": key_location,
        "urlList": target_urls,
    }
    status, _, err = http_json("https://api.indexnow.org/indexnow", method="POST", data=payload, timeout=20)
    ok = status in (200, 202)
    return {
        "enabled": True,
        "submitted": len(target_urls) if ok else 0,
        "status": status,
        "ok": ok,
        "message": f"Submitted {len(target_urls)} URL(s) to IndexNow (HTTP {status})." if ok else f"IndexNow error: {err}",
    }
