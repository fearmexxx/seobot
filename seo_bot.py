#!/usr/bin/env python3
"""
VBE Event Agency (www.vbe.com.vn) Automated White-Hat SEO Audit & Monitoring Bot.

Features:
- Fetches robots.txt and sitemap.xml (supports sitemapindex).
- Audits every sitemap URL for HTTP status, TTFB, size, security headers,
  title/meta description, canonical, reciprocal hreflang, OpenGraph,
  Twitter cards, heading hierarchy, word count, image alt coverage,
  JSON-LD schema types, and internal/external links.
- Checks discovered internal links for broken URLs (4xx/5xx).
- Evaluates bilingual (EN/VI) target keyword coverage and content gaps.
- Stores historical snapshots in SQLite to track trends and regressions.
- Generates daily & weekly Markdown + JSON reports.
- Supports optional IndexNow submission (disabled until configured).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import html
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
DATA_DIR = BASE_DIR / "data"
REPORTS_DIR = BASE_DIR / "reports"
DB_PATH = DATA_DIR / "seo_history.db"


def load_config() -> dict[str, Any]:
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def normalize_url(url: str) -> str:
    parsed = urllib.parse.urlsplit(url.strip())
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


def fetch_url(url: str, user_agent: str, timeout: int = 15, method: str = "GET") -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
        },
        method=method,
    )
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
            headers = {k.lower(): v for k, v in resp.headers.items()}
            return {
                "url": url,
                "final_url": resp.geturl(),
                "status": resp.status,
                "ttfb_ms": ttfb_ms,
                "size_bytes": len(body_bytes),
                "headers": headers,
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
        return {
            "url": url,
            "final_url": e.geturl() if hasattr(e, "geturl") else url,
            "status": e.code,
            "ttfb_ms": ttfb_ms,
            "size_bytes": len(body.encode("utf-8")),
            "headers": {k.lower(): v for k, v in e.headers.items()} if e.headers else {},
            "body": body,
            "error": f"HTTP {e.code}",
        }
    except Exception as e:
        ttfb_ms = round((time.perf_counter() - start) * 1000, 1)
        return {
            "url": url,
            "final_url": url,
            "status": 0,
            "ttfb_ms": ttfb_ms,
            "size_bytes": 0,
            "headers": {},
            "body": "",
            "error": str(e),
        }


class SEOHTMLParser(HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.lang = ""
        self.title = ""
        self._in_title = False
        self._in_script = False
        self._script_type = ""
        self._script_buf: list[str] = []
        self._in_style = False
        self._in_noscript = False
        self._in_heading: str | None = None
        self._heading_buf: list[str] = []
        self.headings: dict[str, list[str]] = {"h1": [], "h2": [], "h3": []}
        self.meta_desc = ""
        self.meta_robots = ""
        self.og: dict[str, str] = {}
        self.twitter: dict[str, str] = {}
        self.canonical = ""
        self.hreflangs: list[dict[str, str]] = []
        self.images: list[dict[str, Any]] = []
        self.links: list[dict[str, str]] = []
        self.json_ld_raw: list[str] = []
        self.text_parts: list[str] = []
        self._current_link_href: str | None = None
        self._current_link_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        ad = {k.lower(): (v or "") for k, v in attrs}

        if t == "html":
            self.lang = ad.get("lang", "")
        elif t == "title":
            self._in_title = True
        elif t == "script":
            self._in_script = True
            self._script_type = ad.get("type", "").lower()
            self._script_buf = []
        elif t == "style":
            self._in_style = True
        elif t == "noscript":
            self._in_noscript = True
        elif t in ("h1", "h2", "h3"):
            self._in_heading = t
            self._heading_buf = []
        elif t == "meta":
            name = ad.get("name", "").lower()
            prop = ad.get("property", "").lower()
            content = ad.get("content", "").strip()
            if name == "description" and not self.meta_desc:
                self.meta_desc = content
            elif name == "robots":
                self.meta_robots = content
            if prop.startswith("og:"):
                self.og[prop] = content
            if name.startswith("twitter:"):
                self.twitter[name] = content
        elif t == "link":
            rel = ad.get("rel", "").lower()
            href = ad.get("href", "").strip()
            if "canonical" in rel.split() and href:
                self.canonical = urllib.parse.urljoin(self.base_url, href)
            if "alternate" in rel.split() and ad.get("hreflang") and href:
                self.hreflangs.append({
                    "hreflang": ad["hreflang"].strip(),
                    "href": urllib.parse.urljoin(self.base_url, href),
                })
        elif t == "img":
            src = ad.get("src", "").strip()
            alt = ad.get("alt")
            self.images.append({
                "src": src,
                "has_alt": alt is not None and alt.strip() != "",
                "alt": (alt or "").strip(),
            })
        elif t == "a":
            href = ad.get("href", "").strip()
            if href and not href.startswith(("javascript:", "mailto:", "tel:", "#")):
                self._current_link_href = urllib.parse.urljoin(self.base_url, href)
                self._current_link_text = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "title":
            self._in_title = False
        elif t == "script":
            if self._script_type == "application/ld+json":
                raw = "".join(self._script_buf).strip()
                if raw:
                    self.json_ld_raw.append(raw)
            self._in_script = False
            self._script_type = ""
            self._script_buf = []
        elif t == "style":
            self._in_style = False
        elif t == "noscript":
            self._in_noscript = False
        elif t in ("h1", "h2", "h3") and self._in_heading == t:
            txt = re.sub(r"\s+", " ", "".join(self._heading_buf)).strip()
            if txt:
                self.headings[t].append(txt)
            self._in_heading = None
            self._heading_buf = []
        elif t == "a" and self._current_link_href is not None:
            txt = re.sub(r"\s+", " ", "".join(self._current_link_text)).strip()
            self.links.append({"href": self._current_link_href, "text": txt})
            self._current_link_href = None
            self._current_link_text = []

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        if self._in_script:
            self._script_buf.append(data)
            return
        if self._in_style or self._in_noscript:
            return
        if self._in_heading is not None:
            self._heading_buf.append(data)
        if self._current_link_href is not None:
            self._current_link_text.append(data)
        stripped = data.strip()
        if stripped:
            self.text_parts.append(stripped)


def extract_json_ld_types(raw_blocks: list[str]) -> tuple[list[str], list[str]]:
    types: list[str] = []
    errors: list[str] = []

    def walk(obj: Any) -> None:
        if isinstance(obj, dict):
            tp = obj.get("@type")
            if isinstance(tp, str):
                types.append(tp)
            elif isinstance(tp, list):
                types.extend([str(x) for x in tp])
            for v in obj.values():
                if isinstance(v, (dict, list)):
                    walk(v)
        elif isinstance(obj, list):
            for item in obj:
                walk(item)

    for block in raw_blocks:
        try:
            data = json.loads(block)
            walk(data)
        except Exception as e:
            errors.append(f"Invalid JSON-LD: {e}")

    # preserve order unique
    seen = set()
    uniq = []
    for t in types:
        if t not in seen:
            seen.add(t)
            uniq.append(t)
    return uniq, errors


def parse_sitemap(sitemap_url: str, user_agent: str, timeout: int, visited: set[str] | None = None) -> list[dict[str, Any]]:
    if visited is None:
        visited = set()
    if sitemap_url in visited:
        return []
    visited.add(sitemap_url)

    res = fetch_url(sitemap_url, user_agent, timeout)
    if res["status"] != 200 or not res["body"]:
        return []

    urls: list[dict[str, Any]] = []
    try:
        root = ET.fromstring(res["body"])
    except ET.ParseError:
        return []

    def local_name(tag: str) -> str:
        return tag.split("}", 1)[-1] if "}" in tag else tag

    root_name = local_name(root.tag)
    if root_name == "sitemapindex":
        for child in root:
            if local_name(child.tag) == "sitemap":
                loc_el = next((c for c in child if local_name(c.tag) == "loc"), None)
                if loc_el is not None and loc_el.text:
                    urls.extend(parse_sitemap(loc_el.text.strip(), user_agent, timeout, visited))
    elif root_name == "urlset":
        for child in root:
            if local_name(child.tag) == "url":
                loc = ""
                lastmod = ""
                hreflangs: list[dict[str, str]] = []
                for c in child:
                    cn = local_name(c.tag)
                    if cn == "loc" and c.text:
                        loc = c.text.strip()
                    elif cn == "lastmod" and c.text:
                        lastmod = c.text.strip()
                    elif cn == "link" and c.attrib.get("hreflang") and c.attrib.get("href"):
                        hreflangs.append({
                            "hreflang": c.attrib["hreflang"],
                            "href": c.attrib["href"],
                        })
                if loc:
                    urls.append({"loc": loc, "lastmod": lastmod, "sitemap_hreflangs": hreflangs})
    return urls


def detect_page_lang(url: str, html_lang: str) -> str:
    path = urllib.parse.urlsplit(url).path
    if path == "/vi" or path.startswith("/vi/"):
        return "vi"
    if html_lang.lower().startswith("vi"):
        return "vi"
    return "en"


def audit_page(entry: dict[str, Any], cfg: dict[str, Any], site_host: str) -> dict[str, Any]:
    url = entry["loc"]
    thresholds = cfg["thresholds"]
    res = fetch_url(url, cfg["user_agent"], cfg["request_timeout_seconds"])
    issues: list[dict[str, str]] = []
    score = 100

    def add_issue(severity: str, code: str, message: str, penalty: int) -> None:
        nonlocal score
        issues.append({"severity": severity, "code": code, "message": message})
        score -= penalty

    if res["status"] != 200:
        add_issue("high", "HTTP_STATUS", f"Returned HTTP {res['status']} ({res['error'] or 'non-200'})", 50)
        return {
            "url": url,
            "norm_url": normalize_url(url),
            "final_url": res["final_url"],
            "status": res["status"],
            "ttfb_ms": res["ttfb_ms"],
            "size_kb": round(res["size_bytes"] / 1024, 1),
            "lang": detect_page_lang(url, ""),
            "lastmod": entry.get("lastmod", ""),
            "title": "",
            "title_len": 0,
            "meta_desc": "",
            "meta_desc_len": 0,
            "h1": [],
            "h2_count": 0,
            "h3_count": 0,
            "word_count": 0,
            "canonical": "",
            "meta_robots": "",
            "hreflangs": [],
            "sitemap_hreflangs": entry.get("sitemap_hreflangs", []),
            "og_tags": {},
            "twitter_tags": {},
            "schema_types": [],
            "images_total": 0,
            "images_missing_alt": 0,
            "internal_links": [],
            "external_links_count": 0,
            "security_headers": {},
            "score": max(0, score),
            "issues": issues,
            "body_text_sample": "",
        }

    parser = SEOHTMLParser(res["final_url"])
    parser.feed(res["body"])
    title = re.sub(r"\s+", " ", html.unescape(parser.title)).strip()
    meta_desc = re.sub(r"\s+", " ", parser.meta_desc).strip()
    body_text = re.sub(r"\s+", " ", " ".join(parser.text_parts)).strip()
    words = re.findall(r"[\w\u00C0-\u024F\u1E00-\u1EFF]+", body_text)
    word_count = len(words)
    lang = detect_page_lang(url, parser.lang)
    path_lower = urllib.parse.urlsplit(url).path.lower()
    if (path_lower == "/vi" or path_lower.startswith("/vi/")) and parser.lang and not parser.lang.lower().startswith("vi"):
        add_issue("medium", "HTML_LANG_MISMATCH", f"Vietnamese URL serves <html lang=\"{parser.lang}\"> instead of vi/vi-VN", 5)
    elif not (path_lower == "/vi" or path_lower.startswith("/vi/")) and parser.lang and parser.lang.lower().startswith("vi"):
        add_issue("medium", "HTML_LANG_MISMATCH", f"English URL serves <html lang=\"{parser.lang}\"> instead of en/en-VN", 5)

    if res["ttfb_ms"] > thresholds["slow_ttfb_ms"]:
        add_issue("medium", "SLOW_TTFB", f"Slow response time: {res['ttfb_ms']} ms (> {thresholds['slow_ttfb_ms']} ms)", 8)
    size_kb = round(res["size_bytes"] / 1024, 1)
    if size_kb > thresholds["large_html_kb"]:
        add_issue("low", "LARGE_HTML", f"Large HTML payload: {size_kb} KB (> {thresholds['large_html_kb']} KB)", 4)

    if "noindex" in parser.meta_robots.lower():
        add_issue("high", "NOINDEX", f"Page has meta robots '{parser.meta_robots}'", 35)

    if not title:
        add_issue("high", "MISSING_TITLE", "Missing <title> tag", 15)
    elif len(title) < thresholds["title_min"]:
        add_issue("medium", "TITLE_SHORT", f"Title too short ({len(title)} chars)", 5)
    elif len(title) > thresholds["title_max"]:
        add_issue("low", "TITLE_LONG", f"Title slightly long ({len(title)} chars, ideal <= {thresholds['title_max']})", 2)

    if not meta_desc:
        add_issue("high", "MISSING_META_DESC", "Missing meta description", 12)
    elif len(meta_desc) < thresholds["meta_desc_min"]:
        add_issue("medium", "META_DESC_SHORT", f"Meta description short ({len(meta_desc)} chars)", 5)
    elif len(meta_desc) > thresholds["meta_desc_max"]:
        add_issue("low", "META_DESC_LONG", f"Meta description long ({len(meta_desc)} chars, ideal <= {thresholds['meta_desc_max']})", 2)

    h1_list = parser.headings["h1"]
    if len(h1_list) == 0:
        add_issue("high", "MISSING_H1", "Missing <h1> heading", 10)
    elif len(h1_list) > 1:
        add_issue("medium", "MULTIPLE_H1", f"Multiple <h1> headings ({len(h1_list)})", 6)

    if not parser.canonical:
        add_issue("medium", "MISSING_CANONICAL", "Missing canonical link tag", 7)
    elif normalize_url(parser.canonical) != normalize_url(res["final_url"]):
        add_issue("medium", "CANONICAL_MISMATCH", f"Canonical ({parser.canonical}) != final URL ({res['final_url']})", 6)

    if not parser.og.get("og:title") or not parser.og.get("og:description") or not parser.og.get("og:image"):
        missing_og = [k for k in ("og:title", "og:description", "og:image") if not parser.og.get(k)]
        add_issue("low", "OG_INCOMPLETE", f"Incomplete OpenGraph tags: {', '.join(missing_og)}", 3)

    if not parser.twitter.get("twitter:card"):
        add_issue("low", "MISSING_TWITTER_CARD", "Missing twitter:card meta tag", 2)

    schema_types, schema_errors = extract_json_ld_types(parser.json_ld_raw)
    if schema_errors:
        add_issue("medium", "INVALID_JSONLD", "; ".join(schema_errors), 6)
    elif not schema_types:
        add_issue("medium", "MISSING_SCHEMA", "No JSON-LD structured data found", 6)

    images_total = len(parser.images)
    images_missing_alt = sum(1 for img in parser.images if not img["has_alt"])
    if images_missing_alt > 0:
        add_issue("medium", "IMAGES_MISSING_ALT", f"{images_missing_alt}/{images_total} images missing alt text", min(10, images_missing_alt * 2))

    if word_count < thresholds["min_word_count"]:
        add_issue("medium", "THIN_CONTENT", f"Low word count ({word_count} words < {thresholds['min_word_count']})", 8)

    internal_links = []
    external_links_count = 0
    seen_int = set()
    for lnk in parser.links:
        href = lnk["href"]
        p = urllib.parse.urlsplit(href)
        if p.scheme not in ("http", "https"):
            continue
        if p.netloc.lower() == site_host or p.netloc.lower() == site_host.removeprefix("www.") or f"www.{p.netloc.lower()}" == site_host:
            nu = normalize_url(href)
            if nu not in seen_int and not re.search(r"\.(png|jpg|jpeg|webp|svg|pdf|ico|css|js|xml|txt)$", p.path, re.I):
                seen_int.add(nu)
                internal_links.append(nu)
        else:
            external_links_count += 1

    sec_headers = {
        "hsts": bool(res["headers"].get("strict-transport-security")),
        "x_content_type_options": res["headers"].get("x-content-type-options", ""),
        "x_frame_options": res["headers"].get("x-frame-options", ""),
        "referrer_policy": res["headers"].get("referrer-policy", ""),
    }

    return {
        "url": url,
        "norm_url": normalize_url(url),
        "final_url": res["final_url"],
        "status": res["status"],
        "ttfb_ms": res["ttfb_ms"],
        "size_kb": size_kb,
        "lang": lang,
        "html_lang": parser.lang,
        "lastmod": entry.get("lastmod", ""),
        "title": title,
        "title_len": len(title),
        "meta_desc": meta_desc,
        "meta_desc_len": len(meta_desc),
        "h1": h1_list,
        "h2_count": len(parser.headings["h2"]),
        "h3_count": len(parser.headings["h3"]),
        "word_count": word_count,
        "canonical": parser.canonical,
        "meta_robots": parser.meta_robots,
        "hreflangs": parser.hreflangs,
        "sitemap_hreflangs": entry.get("sitemap_hreflangs", []),
        "og_tags": parser.og,
        "twitter_tags": parser.twitter,
        "schema_types": schema_types,
        "images_total": images_total,
        "images_missing_alt": images_missing_alt,
        "internal_links": internal_links,
        "external_links_count": external_links_count,
        "security_headers": sec_headers,
        "score": max(0, score),
        "issues": issues,
        "body_text_lower": normalize_text(body_text),
    }


def check_hreflang_reciprocity(pages: list[dict[str, Any]]) -> list[dict[str, str]]:
    page_map: dict[str, dict[str, str]] = {}
    for p in pages:
        refs = p["hreflangs"] or p["sitemap_hreflangs"]
        page_map[p["norm_url"]] = {r["hreflang"]: normalize_url(r["href"]) for r in refs}

    warnings: list[dict[str, str]] = []
    for src, mapping in page_map.items():
        for code, target in mapping.items():
            if target == src:
                continue
            if target not in page_map:
                warnings.append({"source": src, "hreflang": code, "target": target, "issue": "Target URL missing from sitemap"})
            elif src not in page_map[target].values():
                warnings.append({"source": src, "hreflang": code, "target": target, "issue": "Missing reciprocal return link"})
    return warnings


def analyze_keywords(pages: list[dict[str, Any]], target_keywords: dict[str, list[str]]) -> dict[str, Any]:
    results: dict[str, list[dict[str, Any]]] = {"en": [], "vi": []}
    for lang in ("en", "vi"):
        lang_pages = [p for p in pages if p["lang"] == lang and p["status"] == 200]
        for kw in target_keywords.get(lang, []):
            kw_norm = normalize_text(kw)
            tokens = [t for t in kw_norm.split() if len(t) > 1]
            in_title = []
            in_h1 = []
            in_desc = []
            in_body = []
            best_partial = (0.0, "")
            def field_matches(field_norm: str) -> bool:
                if kw_norm in field_norm:
                    return True
                if tokens and all(tok in field_norm for tok in tokens):
                    return True
                return False

            for p in lang_pages:
                t_norm = normalize_text(p["title"])
                h_norm = normalize_text(" ".join(p["h1"]))
                d_norm = normalize_text(p["meta_desc"])
                b_norm = p.get("body_text_lower", "")
                if field_matches(t_norm):
                    in_title.append(p["url"])
                if field_matches(h_norm):
                    in_h1.append(p["url"])
                if field_matches(d_norm):
                    in_desc.append(p["url"])
                if kw_norm in b_norm:
                    in_body.append(p["url"])
                if tokens:
                    hits = sum(1 for tok in tokens if tok in (t_norm + " " + h_norm + " " + b_norm))
                    ratio = hits / len(tokens)
                    if ratio > best_partial[0]:
                        best_partial = (ratio, p["url"])

            if in_title and (in_h1 or in_body):
                coverage = "strong"
            elif in_title or in_h1 or in_desc or in_body:
                coverage = "partial"
            else:
                coverage = "missing"

            results[lang].append({
                "keyword": kw,
                "coverage": coverage,
                "in_title": in_title,
                "in_h1": in_h1,
                "in_desc": in_desc,
                "in_body": in_body,
                "best_token_match_ratio": round(best_partial[0], 2),
                "best_candidate_url": best_partial[1],
            })
    return results


def find_duplicates(pages: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    titles = defaultdict(list)
    descs = defaultdict(list)
    for p in pages:
        if p["status"] != 200:
            continue
        if p["title"]:
            titles[p["title"]].append(p["url"])
        if p["meta_desc"]:
            descs[p["meta_desc"]].append(p["url"])
    return {
        "duplicate_titles": [{"value": k, "urls": v} for k, v in titles.items() if len(v) > 1],
        "duplicate_descriptions": [{"value": k, "urls": v} for k, v in descs.items() if len(v) > 1],
    }


def check_extra_internal_links(pages: list[dict[str, Any]], cfg: dict[str, Any]) -> list[dict[str, Any]]:
    sitemap_norms = {p["norm_url"] for p in pages}
    discovered: list[str] = []
    seen = set()
    for p in pages:
        for link in p["internal_links"]:
            if link not in sitemap_norms and link not in seen:
                seen.add(link)
                discovered.append(link)

    to_check = discovered[: cfg.get("max_internal_link_checks", 60)]
    if not to_check:
        return []

    def _chk(url: str) -> dict[str, Any]:
        res = fetch_url(url, cfg["user_agent"], cfg["request_timeout_seconds"], method="HEAD")
        if res["status"] in (403, 405, 0):
            res = fetch_url(url, cfg["user_agent"], cfg["request_timeout_seconds"], method="GET")
        return {"url": url, "status": res["status"], "final_url": res["final_url"], "error": res["error"]}

    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=cfg.get("max_workers", 6)) as ex:
        for r in ex.map(_chk, to_check):
            results.append(r)
    return results


def check_orphan_sitemap_pages(pages: list[dict[str, Any]]) -> list[str]:
    inbound = Counter()
    for p in pages:
        for link in p["internal_links"]:
            if link != p["norm_url"]:
                inbound[link] += 1
    orphans = []
    for p in pages:
        if p["status"] == 200 and inbound[p["norm_url"]] == 0:
            path = urllib.parse.urlsplit(p["url"]).path
            if path not in ("", "/", "/vi"):
                orphans.append(p["url"])
    return orphans


def init_db() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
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


def render_daily_markdown(report: dict[str, Any], prev: dict[str, Any] | None) -> str:
    s = report["summary"]
    lines = [
        f"# VBE SEO Daily Audit — {report['run_date']}",
        "",
        f"- **Site:** {report['site_url']}",
        f"- **Generated (UTC):** {report['run_at']}",
        f"- **Overall Health Score:** **{s['avg_score']}/100**",
        f"- **Sitemap URLs Audited:** {s['urls_ok']}/{s['urls_total']} HTTP 200",
        f"- **Avg Response Time (TTFB):** {s['avg_ttfb_ms']} ms",
        f"- **Issues:** {s['issues_high']} High · {s['issues_medium']} Medium · {s['issues_low']} Low",
        f"- **Broken Extra Internal Links:** {s['broken_links']}",
        f"- **Missing Hreflang Reciprocity:** {len(report['hreflang_warnings'])}",
        f"- **Target Keyword Strong Coverage:** EN {s['keyword_strong_en']}/{s['keyword_total_en']} · VI {s['keyword_strong_vi']}/{s['keyword_total_vi']}",
    ]
    if prev:
        delta_score = round(s["avg_score"] - prev["avg_score"], 1)
        delta_ttfb = round(s["avg_ttfb_ms"] - prev["avg_ttfb_ms"], 1)
        sign_s = "+" if delta_score >= 0 else ""
        sign_t = "+" if delta_ttfb >= 0 else ""
        lines.extend([
            "",
            f"## Trend vs Previous Run ({prev['run_at'][:10]})",
            f"- Score: **{sign_s}{delta_score}** ({prev['avg_score']} → {s['avg_score']})",
            f"- Avg TTFB: **{sign_t}{delta_ttfb} ms** ({prev['avg_ttfb_ms']} → {s['avg_ttfb_ms']} ms)",
            f"- URLs in sitemap: {prev['urls_total']} → {s['urls_total']}",
        ])

    lines.extend(["", "## Site-Level Checks", ""])
    lines.append(f"- `robots.txt`: HTTP {report['robots']['status']} (mentions sitemap: {report['robots']['has_sitemap']})")
    lines.append(f"- `sitemap.xml`: {s['urls_total']} URLs parsed")
    lines.append(f"- Duplicate titles: {len(report['duplicates']['duplicate_titles'])}")
    lines.append(f"- Duplicate meta descriptions: {len(report['duplicates']['duplicate_descriptions'])}")
    lines.append(f"- Orphan sitemap pages (0 inbound internal links from sitemap pages): {len(report['orphan_pages'])}")

    if report["orphan_pages"]:
        lines.append("  - " + ", ".join(report["orphan_pages"][:10]))

    if report["broken_extra_links"]:
        lines.extend(["", "## Broken / Non-200 Extra Internal Links", ""])
        for b in report["broken_extra_links"]:
            lines.append(f"- `{b['url']}` → HTTP {b['status']} ({b.get('error') or ''})")

    if report["hreflang_warnings"]:
        lines.extend(["", "## Hreflang Reciprocity Warnings", ""])
        for w in report["hreflang_warnings"][:20]:
            lines.append(f"- `{w['source']}` (`{w['hreflang']}` → `{w['target']}`): {w['issue']}")

    if report["duplicates"]["duplicate_titles"]:
        lines.extend(["", "## Duplicate Titles", ""])
        for d in report["duplicates"]["duplicate_titles"]:
            lines.append(f"- **{d['value']}**: {', '.join(d['urls'])}")

    if report["duplicates"]["duplicate_descriptions"]:
        lines.extend(["", "## Duplicate Meta Descriptions", ""])
        for d in report["duplicates"]["duplicate_descriptions"]:
            lines.append(f"- **{d['value'][:90]}...**: {', '.join(d['urls'])}")

    lines.extend(["", "## Page-by-Page Audit", "", "| Score | Status | TTFB | Words | Schema | URL | Key Issues |", "|---:|---:|---:|---:|---|---|---|"])
    for p in sorted(report["pages"], key=lambda x: (x["score"], x["url"])):
        short_url = p["url"].replace(report["site_url"], "") or "/"
        schema_str = ", ".join(p["schema_types"][:3]) if p["schema_types"] else "—"
        top_issues = "; ".join(i["code"] for i in p["issues"][:3]) or "OK"
        lines.append(f"| {p['score']} | {p['status']} | {p['ttfb_ms']}ms | {p['word_count']} | {schema_str} | `{short_url}` | {top_issues} |")

    lines.extend(["", "## Keyword Coverage Summary", ""])
    for lang, label in (("en", "English"), ("vi", "Vietnamese")):
        lines.append(f"### {label}")
        lines.append("| Keyword | Status | In Title | In H1 | Best Candidate |")
        lines.append("|---|---|---|---|---|")
        for kw in report["keywords"][lang]:
            cand = kw["best_candidate_url"].replace(report["site_url"], "") or "/"
            lines.append(
                f"| {kw['keyword']} | **{kw['coverage']}** | {len(kw['in_title'])} | {len(kw['in_h1'])} | `{cand}` ({int(kw['best_token_match_ratio']*100)}%) |"
            )
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def render_weekly_markdown(report: dict[str, Any], prev_week: dict[str, Any] | None) -> str:
    s = report["summary"]
    lines = [
        f"# VBE SEO Weekly Growth & Optimization Plan — {report['run_date']}",
        "",
        f"Target: **{report['site_url']}** (VBE Event Agency, Ho Chi Minh City)",
        "",
        "## Executive Snapshot",
        f"- **Health Score:** {s['avg_score']}/100 ({s['urls_ok']}/{s['urls_total']} sitemap URLs healthy)",
        f"- **High / Medium / Low Issues:** {s['issues_high']} / {s['issues_medium']} / {s['issues_low']}",
        f"- **Strong Keyword Coverage:** EN {s['keyword_strong_en']}/{s['keyword_total_en']} · VI {s['keyword_strong_vi']}/{s['keyword_total_vi']}",
    ]
    if prev_week:
        delta = round(s["avg_score"] - prev_week["avg_score"], 1)
        lines.append(f"- **7-Day Score Delta:** {'+' if delta >= 0 else ''}{delta} (vs {prev_week['run_at'][:10]})")

    lines.extend(["", "## Top Priority Technical Fixes", ""])
    issue_counts = Counter()
    issue_examples: dict[str, list[str]] = defaultdict(list)
    for p in report["pages"]:
        for i in p["issues"]:
            key = f"{i['severity'].upper()}: {i['code']}"
            issue_counts[key] += 1
            if len(issue_examples[key]) < 4:
                issue_examples[key].append(p["url"].replace(report["site_url"], "") or "/")

    if not issue_counts:
        lines.append("- No technical issues detected this week.")
    else:
        for key, cnt in issue_counts.most_common(10):
            exs = ", ".join(f"`{u}`" for u in issue_examples[key])
            lines.append(f"- **{key}** ({cnt} pages): e.g. {exs}")

    lines.extend(["", "## Missing / Weak Keyword Opportunities (Content Brief Queue)", ""])
    for lang, label in (("vi", "Vietnamese (Local Buyer Intent)"), ("en", "English (Regional & MNC Intent)")):
        gaps = [k for k in report["keywords"][lang] if k["coverage"] != "strong"]
        lines.append(f"### {label}")
        if not gaps:
            lines.append("- All tracked keywords have strong on-page coverage.")
        else:
            for g in gaps[:8]:
                slug_hint = slugify(g["keyword"])
                lines.append(
                    f"- **`{g['keyword']}`** (`{g['coverage']}`) — create/expand a dedicated section or blog guide "
                    f"(suggested URL slug: `/{'vi/kien-thuc/' if lang == 'vi' else 'blog/'}{slug_hint}`), "
                    f"put exact phrase in `<title>`, `<h1>`, and link back to Services & Contact."
                )
        lines.append("")

    lines.extend([
        "## Weekly Off-Page & Indexing Checklist",
        "- [ ] Check Google Search Console → Performance (queries with high impressions, CTR < 3%, positions 8–20).",
        "- [ ] Submit any newly published `/blog/*` or `/vi/kien-thuc/*` URLs via GSC URL Inspection (or IndexNow once enabled).",
        "- [ ] Publish 1 bilingual case study or planning guide targeting a `missing` keyword above.",
        "- [ ] Confirm Google Business Profile (VBE Agency, 772 EFG Sư Vạn Hạnh, TP.HCM) has 1 fresh event photo + post.",
        "- [ ] Earn 1–2 genuine local/partner mentions (press release, university partner recap, Lexar/Intel/GearVN client credits).",
        "",
    ])
    return "\n".join(lines).strip() + "\n"


def run_audit(mode: str = "daily") -> dict[str, Any]:
    cfg = load_config()
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    conn = init_db()

    site_url = cfg["site_url"].rstrip("/")
    site_host = urllib.parse.urlsplit(site_url).netloc.lower()
    now = dt.datetime.now(dt.timezone.utc)

    robots_res = fetch_url(cfg["robots_url"], cfg["user_agent"], cfg["request_timeout_seconds"])
    robots_info = {
        "status": robots_res["status"],
        "has_sitemap": "sitemap:" in (robots_res["body"] or "").lower(),
        "body": robots_res["body"],
    }

    sitemap_entries = parse_sitemap(cfg["sitemap_url"], cfg["user_agent"], cfg["request_timeout_seconds"])
    # Deduplicate sitemap entries
    dedup_entries = []
    seen_locs = set()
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

    hreflang_warnings = check_hreflang_reciprocity(pages)
    duplicates = find_duplicates(pages)
    keywords = analyze_keywords(pages, cfg["target_keywords"])
    extra_links = check_extra_internal_links(pages, cfg)
    broken_extra = [l for l in extra_links if l["status"] >= 400 or l["status"] == 0]
    orphan_pages = check_orphan_sitemap_pages(pages)

    # Strip large body_text_lower before saving JSON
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

    report = {
        "site_url": site_url,
        "run_at": now.isoformat(),
        "run_date": now.strftime("%Y-%m-%d"),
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
            "keyword_strong_en": kw_strong_en,
            "keyword_total_en": len(keywords["en"]),
            "keyword_strong_vi": kw_strong_vi,
            "keyword_total_vi": len(keywords["vi"]),
        },
        "hreflang_warnings": hreflang_warnings,
        "duplicates": duplicates,
        "keywords": keywords,
        "orphan_pages": orphan_pages,
        "extra_links_checked": len(extra_links),
        "broken_extra_links": broken_extra,
        "pages": pages,
    }

    save_audit_to_db(conn, report, mode)
    prev = get_previous_audit(conn, days_ago_min=0)
    prev_week = get_previous_audit(conn, days_ago_min=6) if mode == "weekly" else None
    conn.close()

    date_str = report["run_date"]
    daily_md = render_daily_markdown(report, prev)

    (REPORTS_DIR / f"daily-{date_str}.md").write_text(daily_md, encoding="utf-8")
    (REPORTS_DIR / "latest-daily.md").write_text(daily_md, encoding="utf-8")
    (REPORTS_DIR / f"audit-{date_str}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (REPORTS_DIR / "latest-audit.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if mode == "weekly":
        weekly_md = render_weekly_markdown(report, prev_week)
        (REPORTS_DIR / f"weekly-{date_str}.md").write_text(weekly_md, encoding="utf-8")
        (REPORTS_DIR / "latest-weekly.md").write_text(weekly_md, encoding="utf-8")

    print(json.dumps({
        "status": "ok",
        "mode": mode,
        "run_date": date_str,
        "summary": report["summary"],
        "report_path": str(REPORTS_DIR / (f"latest-{mode}.md")),
    }, ensure_ascii=False, indent=2))
    return report


def submit_indexnow() -> None:
    cfg = load_config()
    idx = cfg.get("indexnow", {})
    if not idx.get("enabled") or not idx.get("key"):
        print(
            "IndexNow is disabled. To enable: generate a key, host https://www.vbe.com.vn/<key>.txt, "
            "then set indexnow.enabled=true and indexnow.key in config.json."
        )
        return
    sitemap_entries = parse_sitemap(cfg["sitemap_url"], cfg["user_agent"], cfg["request_timeout_seconds"])
    url_list = [e["loc"] for e in sitemap_entries]
    host = urllib.parse.urlsplit(cfg["site_url"]).netloc
    payload = {
        "host": host,
        "key": idx["key"],
        "keyLocation": idx.get("key_location") or f"{cfg['site_url'].rstrip('/')}/{idx['key']}.txt",
        "urlList": url_list[:10000],
    }
    req = urllib.request.Request(
        "https://api.indexnow.org/indexnow",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            print(f"IndexNow submitted {len(payload['urlList'])} URLs — HTTP {resp.status}")
    except urllib.error.HTTPError as e:
        print(f"IndexNow HTTP error: {e.code} {e.reason}")
        sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description="VBE Event Agency Automated SEO Bot")
    parser.add_argument("command", choices=["daily", "weekly", "indexnow"], help="Action to run")
    args = parser.parse_args()
    if args.command == "daily":
        run_audit("daily")
    elif args.command == "weekly":
        run_audit("weekly")
    elif args.command == "indexnow":
        submit_indexnow()


if __name__ == "__main__":
    main()
