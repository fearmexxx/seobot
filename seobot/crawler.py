"""HTML parser, sitemap crawler, JSON-LD validator, OG image & technical checks."""

from __future__ import annotations

import concurrent.futures
import hashlib
import html
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from html.parser import HTMLParser
from typing import Any

from .utils import fetch_url, normalize_text, normalize_url

CHROME_TAGS = frozenset(("header", "nav", "footer"))
ASSET_EXT_RE = re.compile(r"\.(png|jpg|jpeg|webp|svg|pdf|ico|css|js|xml|txt)$", re.I)


class SEOHTMLParser(HTMLParser):
    """HTML parser that separates chrome (<header>/<nav>/<footer>) from body links."""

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
        self._chrome_depth = 0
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
        self.links: list[dict[str, Any]] = []
        self.json_ld_raw: list[str] = []
        self.text_parts: list[str] = []
        self._current_link_href: str | None = None
        self._current_link_in_body = True
        self._current_link_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        ad = {k.lower(): (v or "") for k, v in attrs}

        if t in CHROME_TAGS:
            self._chrome_depth += 1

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
                self._current_link_in_body = self._chrome_depth == 0
                self._current_link_text = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in CHROME_TAGS and self._chrome_depth > 0:
            self._chrome_depth -= 1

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
            self.links.append({
                "href": self._current_link_href,
                "text": txt,
                "in_body": self._current_link_in_body,
            })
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


def validate_json_ld(raw_blocks: list[str]) -> tuple[list[str], list[str], list[str]]:
    """Return (schema_types, parse_errors, field_warnings) for JSON-LD blocks."""
    types: list[str] = []
    errors: list[str] = []
    warnings: list[str] = []
    seen_warnings: set[str] = set()

    def warn(msg: str) -> None:
        if msg not in seen_warnings:
            seen_warnings.add(msg)
            warnings.append(msg)

    def _has_value(obj: dict[str, Any], key: str) -> bool:
        val = obj.get(key)
        if val is None:
            return False
        if isinstance(val, str):
            return val.strip() != ""
        if isinstance(val, (list, dict)):
            return len(val) > 0
        return True

    def _validate_node(node: dict[str, Any], node_types: list[str], is_top_level: bool) -> None:
        for tp in node_types:
            if tp in ("Article", "BlogPosting", "NewsArticle"):
                missing = [k for k in ("headline", "datePublished", "author", "image") if not _has_value(node, k)]
                if missing:
                    warn(f"{tp} missing: {', '.join(missing)}")
            elif tp in ("Service", "ProfessionalService") and is_top_level:
                missing = []
                if not _has_value(node, "name"):
                    missing.append("name")
                if not any(_has_value(node, k) for k in ("provider", "address", "areaServed")):
                    missing.append("provider/address/areaServed")
                if missing:
                    warn(f"{tp} missing: {', '.join(missing)}")
            elif tp == "FAQPage":
                if not _has_value(node, "mainEntity"):
                    warn("FAQPage missing non-empty mainEntity")
            elif tp == "BreadcrumbList":
                if not _has_value(node, "itemListElement"):
                    warn("BreadcrumbList missing non-empty itemListElement")

    def walk(obj: Any, is_top_level: bool = True) -> None:
        if isinstance(obj, dict):
            tp = obj.get("@type")
            node_types: list[str] = []
            if isinstance(tp, str):
                node_types = [tp]
            elif isinstance(tp, list):
                node_types = [str(x) for x in tp]
            if node_types:
                types.extend(node_types)
                _validate_node(obj, node_types, is_top_level=is_top_level)
            if isinstance(obj.get("@graph"), list):
                for item in obj["@graph"]:
                    walk(item, is_top_level=True)
            for k, v in obj.items():
                if k == "@graph":
                    continue
                if isinstance(v, (dict, list)):
                    walk(v, is_top_level=False)
        elif isinstance(obj, list):
            for item in obj:
                walk(item, is_top_level=is_top_level)

    for block in raw_blocks:
        try:
            data = json.loads(block)
            walk(data, is_top_level=True)
        except Exception as e:
            errors.append(f"Invalid JSON-LD: {e}")

    seen = set()
    uniq_types = []
    for t in types:
        if t not in seen:
            seen.add(t)
            uniq_types.append(t)
    return uniq_types, errors, warnings


def extract_json_ld_types(raw_blocks: list[str]) -> tuple[list[str], list[str]]:
    types, errors, _ = validate_json_ld(raw_blocks)
    return types, errors


def parse_sitemap(
    sitemap_url: str,
    user_agent: str,
    timeout: int,
    visited: set[str] | None = None,
) -> list[dict[str, Any]]:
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


def _is_same_site(netloc: str, site_host: str) -> bool:
    nl = netloc.lower()
    sh = site_host.lower()
    return nl == sh or nl == sh.removeprefix("www.") or f"www.{nl}" == sh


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
            "html_lang": "",
            "lastmod": entry.get("lastmod", ""),
            "content_hash": "",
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
            "schema_warnings": [],
            "images_total": 0,
            "images_missing_alt": 0,
            "internal_links": [],
            "body_internal_links": [],
            "external_links_count": 0,
            "security_headers": {},
            "score": max(0, score),
            "issues": issues,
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
        add_issue(
            "medium",
            "HTML_LANG_MISMATCH",
            f'Vietnamese URL serves <html lang="{parser.lang}"> instead of vi/vi-VN',
            5,
        )
    elif not (path_lower == "/vi" or path_lower.startswith("/vi/")) and parser.lang and parser.lang.lower().startswith("vi"):
        add_issue(
            "medium",
            "HTML_LANG_MISMATCH",
            f'English URL serves <html lang="{parser.lang}"> instead of en/en-VN',
            5,
        )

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

    schema_types, schema_errors, schema_warnings = validate_json_ld(parser.json_ld_raw)
    if schema_errors:
        add_issue("medium", "INVALID_JSONLD", "; ".join(schema_errors), 6)
    elif not schema_types:
        add_issue("medium", "MISSING_SCHEMA", "No JSON-LD structured data found", 6)
    elif schema_warnings:
        add_issue("low", "SCHEMA_INCOMPLETE", "; ".join(schema_warnings[:3]), 2)

    images_total = len(parser.images)
    images_missing_alt = sum(1 for img in parser.images if not img["has_alt"])
    if images_missing_alt > 0:
        add_issue(
            "medium",
            "IMAGES_MISSING_ALT",
            f"{images_missing_alt}/{images_total} images missing alt text",
            min(10, images_missing_alt * 2),
        )

    if word_count < thresholds["min_word_count"]:
        add_issue("medium", "THIN_CONTENT", f"Low word count ({word_count} words < {thresholds['min_word_count']})", 8)

    internal_links: list[str] = []
    body_internal_links: list[dict[str, str]] = []
    external_links_count = 0
    seen_int: set[str] = set()
    seen_body: set[tuple[str, str]] = set()
    for lnk in parser.links:
        href = lnk["href"]
        p = urllib.parse.urlsplit(href)
        if p.scheme not in ("http", "https"):
            continue
        if _is_same_site(p.netloc, site_host):
            nu = normalize_url(href)
            if not ASSET_EXT_RE.search(p.path):
                if nu not in seen_int:
                    seen_int.add(nu)
                    internal_links.append(nu)
                if lnk.get("in_body", True):
                    anchor = (lnk.get("text") or "").strip()[:120]
                    key = (nu, anchor)
                    if key not in seen_body:
                        seen_body.add(key)
                        body_internal_links.append({"url": nu, "anchor": anchor})
        else:
            external_links_count += 1

    fingerprint_src = f"{title}|{meta_desc}|{' / '.join(h1_list)}|{word_count}"
    content_hash = hashlib.sha256(fingerprint_src.encode("utf-8")).hexdigest()[:16]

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
        "content_hash": content_hash,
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
        "schema_warnings": schema_warnings,
        "images_total": images_total,
        "images_missing_alt": images_missing_alt,
        "internal_links": internal_links,
        "body_internal_links": body_internal_links,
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
    seen: set[str] = set()
    for p in pages:
        for link in p["internal_links"]:
            if link not in sitemap_norms and link not in seen:
                seen.add(link)
                discovered.append(link)

    to_check = discovered[: cfg.get("max_internal_link_checks", 60)]
    if not to_check:
        return []

    def _chk(url: str) -> dict[str, Any]:
        res = fetch_url(url, cfg["user_agent"], cfg["request_timeout_seconds"], method="HEAD", retries=1)
        if res["status"] in (403, 405, 0):
            res = fetch_url(url, cfg["user_agent"], cfg["request_timeout_seconds"], method="GET", retries=1)
        return {"url": url, "status": res["status"], "final_url": res["final_url"], "error": res["error"]}

    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=cfg.get("max_workers", 6)) as ex:
        for r in ex.map(_chk, to_check):
            results.append(r)
    return results


def check_og_images(pages: list[dict[str, Any]], cfg: dict[str, Any]) -> dict[str, Any]:
    """Deduplicate and HEAD-check og:image URLs (up to 100 unique images)."""
    img_to_pages: dict[str, list[str]] = defaultdict(list)
    for p in pages:
        if p["status"] != 200:
            continue
        og_img = (p.get("og_tags") or {}).get("og:image", "").strip()
        if og_img.startswith(("http://", "https://")):
            img_to_pages[og_img].append(p["url"])

    unique_imgs = list(img_to_pages.keys())[:100]
    if not unique_imgs:
        return {"checked": 0, "broken": []}

    def _chk_img(img_url: str) -> dict[str, Any]:
        res = fetch_url(img_url, cfg["user_agent"], cfg["request_timeout_seconds"], method="HEAD", retries=1)
        if res["status"] in (403, 405, 0):
            res = fetch_url(img_url, cfg["user_agent"], cfg["request_timeout_seconds"], method="GET", retries=1)
        return {
            "url": img_url,
            "status": res["status"],
            "error": res["error"],
            "pages": img_to_pages[img_url][:5],
        }

    broken: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=cfg.get("max_workers", 6)) as ex:
        for r in ex.map(_chk_img, unique_imgs):
            if r["status"] != 200:
                broken.append(r)
    return {"checked": len(unique_imgs), "broken": broken}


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
