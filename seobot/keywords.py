"""Keyword coverage tracking, cannibalization detection, and autocomplete discovery."""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from typing import Any

from .utils import normalize_text

HUB_PATHS = frozenset(("", "/", "/vi", "/blog", "/vi/kien-thuc", "/services", "/vi/dich-vu", "/work", "/vi/du-an"))
DEFAULT_COMMERCIAL_MODIFIERS = (
    "báo giá",
    "chi phí",
    "giá",
    "công ty",
    "cty",
    "dịch vụ",
    "trọn gói",
    "đơn vị",
    "thuê",
    "agency",
    "company",
    "cost",
    "price",
    "pricing",
    "budget",
    "quote",
    "proposal",
    "planner",
    "organizer",
    "production",
    "services",
    "hcmc",
    "ho chi minh",
    "tphcm",
    "vietnam",
)


def _field_matches(field_norm: str, kw_norm: str, tokens: list[str]) -> bool:
    if kw_norm in field_norm:
        return True
    if tokens and all(tok in field_norm for tok in tokens):
        return True
    return False


def _score_phrase_coverage(kw: str, lang_pages: list[dict[str, Any]]) -> dict[str, Any]:
    kw_norm = normalize_text(kw)
    tokens = [t for t in kw_norm.split() if len(t) > 1]
    in_title: list[str] = []
    in_h1: list[str] = []
    in_desc: list[str] = []
    in_body: list[str] = []
    best_partial = (0.0, "")

    for p in lang_pages:
        t_norm = normalize_text(p.get("title", ""))
        h_norm = normalize_text(" ".join(p.get("h1") or []))
        d_norm = normalize_text(p.get("meta_desc", ""))
        b_norm = p.get("body_text_lower", "")
        if _field_matches(t_norm, kw_norm, tokens):
            in_title.append(p["url"])
        if _field_matches(h_norm, kw_norm, tokens):
            in_h1.append(p["url"])
        if _field_matches(d_norm, kw_norm, tokens):
            in_desc.append(p["url"])
        if kw_norm in b_norm:
            in_body.append(p["url"])
        if tokens:
            hay = f"{t_norm} {h_norm} {b_norm}"
            hits = sum(1 for tok in tokens if tok in hay)
            ratio = hits / len(tokens)
            if ratio > best_partial[0]:
                best_partial = (ratio, p["url"])

    if in_title and (in_h1 or in_body):
        coverage = "strong"
    elif in_title or in_h1 or in_desc or in_body:
        coverage = "partial"
    else:
        coverage = "missing"

    return {
        "keyword": kw,
        "coverage": coverage,
        "in_title": in_title,
        "in_h1": in_h1,
        "in_desc": in_desc,
        "in_body": in_body,
        "best_token_match_ratio": round(best_partial[0], 2),
        "best_candidate_url": best_partial[1],
    }


def analyze_keywords(pages: list[dict[str, Any]], target_keywords: dict[str, list[str]]) -> dict[str, list[dict[str, Any]]]:
    results: dict[str, list[dict[str, Any]]] = {"en": [], "vi": []}
    for lang in ("en", "vi"):
        lang_pages = [p for p in pages if p.get("lang") == lang and p.get("status") == 200]
        for kw in target_keywords.get(lang, []):
            results[lang].append(_score_phrase_coverage(kw, lang_pages))
    return results


def _token_jaccard(a: str, b: str) -> float:
    sa = {t for t in re_split_words(a) if len(t) > 2}
    sb = {t for t in re_split_words(b) if len(t) > 2}
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def re_split_words(text: str) -> list[str]:
    import re

    return re.findall(r"[\w\u00C0-\u024F\u1E00-\u1EFF]+", normalize_text(text))


def detect_cannibalization(
    pages: list[dict[str, Any]],
    keyword_results: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Detect non-hub pages competing on both title & H1 for the same keyword, or near-duplicate titles."""
    conflicts: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, tuple[str, ...]]] = set()

    for lang in ("en", "vi"):
        for kw_entry in keyword_results.get(lang, []):
            both = sorted(set(kw_entry.get("in_title", [])) & set(kw_entry.get("in_h1", [])))
            non_hubs = [
                u for u in both
                if (urllib.parse.urlsplit(u).path.rstrip("/") or "/") not in HUB_PATHS
            ]
            if len(non_hubs) >= 2:
                key = (kw_entry["keyword"], tuple(non_hubs))
                if key not in seen_keys:
                    seen_keys.add(key)
                    conflicts.append({
                        "lang": lang,
                        "keyword": kw_entry["keyword"],
                        "type": "exact_title_h1_overlap",
                        "urls": non_hubs,
                        "recommendation": (
                            f"Differentiate title/H1 focus across {len(non_hubs)} pages or pick one canonical target "
                            "and link the supporting pages to it."
                        ),
                    })

        # Near-duplicate title competition across non-hub pages
        lang_pages = [
            p for p in pages
            if p.get("lang") == lang
            and p.get("status") == 200
            and (urllib.parse.urlsplit(p["url"]).path.rstrip("/") or "/") not in HUB_PATHS
        ]
        for i in range(len(lang_pages)):
            for j in range(i + 1, len(lang_pages)):
                p1, p2 = lang_pages[i], lang_pages[j]
                sim = _token_jaccard(p1.get("title", ""), p2.get("title", ""))
                if sim >= 0.78:
                    pair = tuple(sorted((p1["url"], p2["url"])))
                    key = (f"sim:{sim:.2f}", pair)
                    if key not in seen_keys:
                        seen_keys.add(key)
                        conflicts.append({
                            "lang": lang,
                            "keyword": f"similar titles ({int(sim * 100)}% overlap)",
                            "type": "similar_title",
                            "urls": list(pair),
                            "recommendation": "Check whether these two pages overlap in search intent; consolidate or narrow angle.",
                        })

    return conflicts[:20]


def _classify_intent(phrase: str, modifiers: tuple[str, ...]) -> str:
    p = normalize_text(phrase)
    if any(m in p for m in modifiers):
        return "commercial"
    return "informational"


def discover_autocomplete_keywords(
    pages: list[dict[str, Any]],
    cfg: dict[str, Any],
    sleep_seconds: float = 0.25,
) -> dict[str, Any]:
    """Query Google Autocomplete for VN/EN long-tail keyword ideas & classify intent/coverage."""
    disc_cfg = cfg.get("discovery", {})
    seeds_cfg = disc_cfg.get("seeds", {})
    exclude_terms = [normalize_text(t) for t in disc_cfg.get("exclude_terms", [])]
    tracked_set = {
        normalize_text(k)
        for lang_list in cfg.get("target_keywords", {}).values()
        for k in lang_list
    }
    user_agent = cfg.get("user_agent", "VBE-SEO-Audit-Bot/2.0 (+https://www.vbe.com.vn)")

    results: dict[str, list[dict[str, Any]]] = {"en": [], "vi": []}
    warnings: list[str] = []
    queries_made = 0

    for lang in ("en", "vi"):
        lang_pages = [p for p in pages if p.get("lang") == lang and p.get("status") == 200]
        seen_suggestions: set[str] = set()
        for seed in seeds_cfg.get(lang, []):
            params = urllib.parse.urlencode({
                "client": "firefox",
                "hl": lang,
                "gl": "vn",
                "q": seed,
            })
            url = f"https://suggestqueries.google.com/complete/search?{params}"
            if queries_made > 0 and sleep_seconds > 0:
                time.sleep(sleep_seconds)
            queries_made += 1
            try:
                req = urllib.request.Request(url, headers={"User-Agent": user_agent})
                with urllib.request.urlopen(req, timeout=8) as resp:
                    payload = json.loads(resp.read().decode("utf-8", errors="replace"))
                suggestions = payload[1] if isinstance(payload, list) and len(payload) > 1 and isinstance(payload[1], list) else []
            except Exception as e:
                warnings.append(f"Autocomplete failed for '{seed}' ({lang}): {e}")
                continue

            for raw_s in suggestions:
                s = str(raw_s).strip()
                sn = normalize_text(s)
                if not sn or sn in seen_suggestions or sn in tracked_set:
                    continue
                if any(ex in sn for ex in exclude_terms):
                    continue
                seen_suggestions.add(sn)
                cov = _score_phrase_coverage(s, lang_pages)
                status = "untapped" if cov["coverage"] == "missing" else cov["coverage"]
                intent = _classify_intent(s, DEFAULT_COMMERCIAL_MODIFIERS)
                results[lang].append({
                    "seed": seed,
                    "suggestion": s,
                    "intent": intent,
                    "coverage": status,
                    "best_candidate_url": cov["best_candidate_url"],
                    "best_token_match_ratio": cov["best_token_match_ratio"],
                })

        # Prioritize untapped + commercial intent first
        cov_rank = {"untapped": 0, "partial": 1, "strong": 2}
        intent_rank = {"commercial": 0, "informational": 1}
        results[lang].sort(
            key=lambda x: (
                cov_rank.get(x["coverage"], 3),
                intent_rank.get(x["intent"], 2),
                x["best_token_match_ratio"],
                x["suggestion"],
            )
        )

    return {
        "queries_made": queries_made,
        "en": results["en"],
        "vi": results["vi"],
        "warnings": warnings[:10],
    }
