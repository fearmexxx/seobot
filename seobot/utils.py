"""Shared constants, text helpers, and retry-aware HTTP utilities."""

from __future__ import annotations

import json
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "config.json"
DATA_DIR = BASE_DIR / "data"
REPORTS_DIR = BASE_DIR / "reports"
DB_PATH = DATA_DIR / "seo_history.db"


def load_config(config_path: Path | None = None) -> dict[str, Any]:
    path = config_path or CONFIG_PATH
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def normalize_url(url: str) -> str:
    parsed = urllib.parse.urlsplit((url or "").strip())
    scheme = parsed.scheme.lower() or "https"
    netloc = parsed.netloc.lower()
    path = parsed.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    return urllib.parse.urlunsplit((scheme, netloc, path, parsed.query, ""))


def normalize_text(text: str) -> str:
    s = re.sub(r"\s+", " ", (text or "").strip()).lower()
    s = s.replace("tp.hcm", "tphcm").replace("tp. hcm", "tphcm").replace("tp hcm", "tphcm")
    s = s.replace("year-end", "year end")
    return s


def slugify(text: str) -> str:
    s = (text or "").lower().replace("đ", "d")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def short_path(url: str, site_url: str) -> str:
    base = site_url.rstrip("/")
    if url == base or url == base + "/":
        return "/"
    return url.replace(base, "") or "/"


def fetch_url(
    url: str,
    user_agent: str,
    timeout: int = 15,
    method: str = "GET",
    retries: int = 2,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    req_headers = {
        "User-Agent": user_agent,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
    }
    if headers:
        req_headers.update(headers)

    last_result: dict[str, Any] = {
        "url": url,
        "final_url": url,
        "status": 0,
        "ttfb_ms": 0.0,
        "size_bytes": 0,
        "headers": {},
        "body": "",
        "error": "unknown",
    }

    for attempt in range(retries + 1):
        req = urllib.request.Request(url, headers=req_headers, method=method)
        start = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body_bytes = b"" if method == "HEAD" else resp.read()
                ttfb_ms = round((time.perf_counter() - start) * 1000, 1)
                charset = resp.headers.get_content_charset() or "utf-8"
                try:
                    body = body_bytes.decode(charset, errors="replace")
                except LookupError:
                    body = body_bytes.decode("utf-8", errors="replace")
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                return {
                    "url": url,
                    "final_url": resp.geturl(),
                    "status": resp.status,
                    "ttfb_ms": ttfb_ms,
                    "size_bytes": len(body_bytes),
                    "headers": resp_headers,
                    "body": body,
                    "error": None,
                }
        except urllib.error.HTTPError as e:
            ttfb_ms = round((time.perf_counter() - start) * 1000, 1)
            body = ""
            if method != "HEAD":
                try:
                    body = e.read().decode("utf-8", errors="replace")
                except Exception:
                    body = ""
            last_result = {
                "url": url,
                "final_url": e.geturl() if hasattr(e, "geturl") else url,
                "status": e.code,
                "ttfb_ms": ttfb_ms,
                "size_bytes": len(body.encode("utf-8")),
                "headers": {k.lower(): v for k, v in e.headers.items()} if e.headers else {},
                "body": body,
                "error": f"HTTP {e.code}",
            }
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(0.5 * (2 ** attempt))
                continue
            return last_result
        except Exception as e:
            ttfb_ms = round((time.perf_counter() - start) * 1000, 1)
            last_result = {
                "url": url,
                "final_url": url,
                "status": 0,
                "ttfb_ms": ttfb_ms,
                "size_bytes": 0,
                "headers": {},
                "body": "",
                "error": str(e),
            }
            if attempt < retries:
                time.sleep(0.5 * (2 ** attempt))
                continue
            return last_result
    return last_result


def http_json(
    url: str,
    method: str = "GET",
    data: dict[str, Any] | list[Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 20,
    form_encoded: bool = False,
) -> tuple[int, Any, str | None]:
    req_headers = {"Accept": "application/json"}
    body_bytes: bytes | None = None
    if data is not None:
        if form_encoded and isinstance(data, dict):
            body_bytes = urllib.parse.urlencode(data).encode("utf-8")
            req_headers["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            body_bytes = json.dumps(data, ensure_ascii=False).encode("utf-8")
            req_headers["Content-Type"] = "application/json; charset=utf-8"
    if headers:
        req_headers.update(headers)

    req = urllib.request.Request(url, data=body_bytes, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            if not raw.strip():
                return resp.status, None, None
            try:
                return resp.status, json.loads(raw), None
            except json.JSONDecodeError:
                return resp.status, raw, None
    except urllib.error.HTTPError as e:
        raw = ""
        try:
            raw = e.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        parsed: Any = raw
        try:
            parsed = json.loads(raw)
        except Exception:
            pass
        return e.code, parsed, f"HTTP {e.code}: {raw[:300]}"
    except Exception as e:
        return 0, None, str(e)
