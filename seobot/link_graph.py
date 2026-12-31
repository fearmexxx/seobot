"""Contextual (body-only) internal link graph analysis & recommendation engine."""

from __future__ import annotations

import urllib.parse
from collections import Counter, defaultdict
from typing import Any

from .utils import normalize_text, normalize_url


def _is_article_or_case(url: str) -> bool:
    path = urllib.parse.urlsplit(url).path
    return (
        path.startswith("/blog/")
        or path.startswith("/vi/kien-thuc/")
        or path.startswith("/work/")
        or path.startswith("/vi/du-an/")
    )


def _is_blog_post(url: str) -> bool:
    path = urllib.parse.urlsplit(url).path
    return path.startswith("/blog/") or path.startswith("/vi/kien-thuc/")


def _is_money_page(url: str) -> bool:
    path = urllib.parse.urlsplit(url).path.rstrip("/") or "/"
    return (
        path in ("/contact", "/vi/lien-he", "/calculator", "/services", "/vi/dich-vu")
        or path.startswith("/services/")
        or path.startswith("/vi/dich-vu/")
    )


def _page_match_text(p: dict[str, Any]) -> str:
    slug = urllib.parse.urlsplit(p["url"]).path.replace("-", " ").replace("/", " ")
    h1 = " ".join(p.get("h1") or [])
    return normalize_text(f"{p.get('title', '')} {h1} {slug} {p.get('meta_desc', '')}")


def analyze_internal_links(pages: list[dict[str, Any]], cfg: dict[str, Any]) -> dict[str, Any]:
    """Analyze body-only internal links and emit contextual link opportunities."""
    site_url = cfg["site_url"].rstrip("/")
    ok_pages = [p for p in pages if p.get("status") == 200]
    page_by_norm = {p["norm_url"]: p for p in ok_pages}

    body_inbound: Counter[str] = Counter()
    body_outbound: dict[str, set[str]] = defaultdict(set)

    for p in ok_pages:
        src = p["norm_url"]
        for bl in p.get("body_internal_links", []):
            tgt = normalize_url(bl["url"])
            if tgt == src:
                continue
            if tgt not in body_outbound[src]:
                body_outbound[src].add(tgt)
                body_inbound[tgt] += 1

    # Money-page authority table (contextual body links only)
    money_page_authority = []
    for p in ok_pages:
        if _is_money_page(p["url"]):
            money_page_authority.append({
                "url": p["url"],
                "lang": p.get("lang", "en"),
                "body_inbound": body_inbound[p["norm_url"]],
                "body_outbound": len(body_outbound[p["norm_url"]]),
            })
    money_page_authority.sort(key=lambda x: (x["body_inbound"], x["url"]))

    # Under-linked non-home pages (<= 1 contextual body inbound link)
    underlinked_pages = []
    for p in ok_pages:
        path = urllib.parse.urlsplit(p["url"]).path.rstrip("/") or "/"
        if path in ("/", "/vi"):
            continue
        cnt = body_inbound[p["norm_url"]]
        if cnt <= 1:
            underlinked_pages.append({
                "url": p["url"],
                "lang": p.get("lang", "en"),
                "body_inbound": cnt,
                "title": p.get("title", ""),
            })
    underlinked_pages.sort(key=lambda x: (x["body_inbound"], x["url"]))
    underlinked_pages = underlinked_pages[:25]

    # Service cluster matching for blog posts & case studies
    clusters = cfg.get("service_clusters", {})
    service_link_opportunities: list[dict[str, str]] = []
    cluster_members: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for p in ok_pages:
        lang = p.get("lang", "en")
        text = _page_match_text(p)
        src_norm = p["norm_url"]
        out_set = body_outbound[src_norm]
        is_src_candidate = _is_article_or_case(p["url"])

        for cluster in clusters.get(lang, []):
            target_url = cluster["url"].rstrip("/") if not cluster["url"].endswith("/") else cluster["url"]
            if not target_url.startswith("http"):
                target_url = f"{site_url}{cluster['url']}"
            target_norm = normalize_url(target_url)
            if target_norm == src_norm:
                continue

            kws = [normalize_text(k) for k in cluster.get("keywords", []) if k.strip()]
            matched_kws = [k for k in kws if k in text]
            if not matched_kws:
                continue

            if is_src_candidate:
                cluster_members[f"{lang}:{cluster['name']}"].append(p)
                if target_norm not in out_set:
                    service_link_opportunities.append({
                        "source": p["url"],
                        "target": target_url,
                        "lang": lang,
                        "suggested_anchor": cluster.get("anchor", cluster["name"]),
                        "reason": f"{cluster['name']} (matched: {', '.join(matched_kws[:2])})",
                    })

        # Blog posts should include a body CTA link to /contact (EN) or /vi/lien-he (VI)
        if _is_blog_post(p["url"]):
            contact_url = f"{site_url}/vi/lien-he" if lang == "vi" else f"{site_url}/contact"
            contact_norm = normalize_url(contact_url)
            if contact_norm not in out_set:
                service_link_opportunities.append({
                    "source": p["url"],
                    "target": contact_url,
                    "lang": lang,
                    "suggested_anchor": "nhận báo giá sự kiện trong 24h" if lang == "vi" else "request a free event proposal",
                    "reason": "Missing contextual CTA link to contact page",
                })

    # Cluster crosslinks for under-linked article/case study pages
    cluster_crosslinks: list[dict[str, str]] = []
    seen_cross: set[tuple[str, str]] = set()
    underlinked_norms = {normalize_url(u["url"]) for u in underlinked_pages}

    for _, members in cluster_members.items():
        if len(members) < 2:
            continue
        # Donors sorted by outbound fewest/oldest title stability
        for target_page in members:
            tgt_norm = target_page["norm_url"]
            if tgt_norm not in underlinked_norms:
                continue
            added = 0
            for donor in members:
                if added >= 2:
                    break
                d_norm = donor["norm_url"]
                if d_norm == tgt_norm:
                    continue
                if tgt_norm in body_outbound[d_norm]:
                    continue
                key = (d_norm, tgt_norm)
                if key in seen_cross:
                    continue
                seen_cross.add(key)
                anchor = (target_page.get("h1") or [target_page.get("title", "")])[0][:80]
                cluster_crosslinks.append({
                    "source": donor["url"],
                    "target": target_page["url"],
                    "lang": target_page.get("lang", "en"),
                    "suggested_anchor": anchor,
                    "reason": f"Cross-link under-linked page (body inbound: {body_inbound[tgt_norm]})",
                })
                added += 1

    avg_body_out = round(sum(len(body_outbound[p["norm_url"]]) for p in ok_pages) / len(ok_pages), 1) if ok_pages else 0.0
    total_body_links = sum(len(body_outbound[p["norm_url"]]) for p in ok_pages)

    return {
        "total_body_links": total_body_links,
        "avg_body_outbound": avg_body_out,
        "money_page_authority": money_page_authority,
        "underlinked_pages": underlinked_pages,
        "underlinked_count": sum(
            1
            for p in ok_pages
            if (urllib.parse.urlsplit(p["url"]).path.rstrip("/") or "/") not in ("/", "/vi")
            and body_inbound[p["norm_url"]] <= 1
        ),
        "service_link_opportunities": service_link_opportunities[:60],
        "service_link_opportunities_total": len(service_link_opportunities),
        "cluster_crosslinks": cluster_crosslinks[:30],
    }
