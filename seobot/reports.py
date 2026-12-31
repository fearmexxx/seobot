"""Markdown report renderers for daily, weekly, keywords, internal links, and seasonal content."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from .utils import short_path, slugify


def render_daily_markdown(
    report: dict[str, Any],
    prev: dict[str, Any] | None,
    regressions: list[dict[str, str]] | None = None,
) -> str:
    s = report["summary"]
    site = report["site_url"]
    diff = report.get("sitemap_diff") or {}
    og = report.get("og_images") or {"checked": 0, "broken": []}
    lg = report.get("link_graph") or {}
    idx = report.get("indexnow") or {}

    lines = [
        f"# VBE SEO Daily Audit — {report['run_date']}",
        "",
        f"- **Site:** {site}",
        f"- **Generated (UTC):** {report['run_at']}",
        f"- **Overall Health Score:** **{s['avg_score']}/100**",
        f"- **Sitemap URLs Audited:** {s['urls_ok']}/{s['urls_total']} HTTP 200",
        f"- **Avg Response Time (TTFB):** {s['avg_ttfb_ms']} ms",
        f"- **Issues:** {s['issues_high']} High · {s['issues_medium']} Medium · {s['issues_low']} Low",
        f"- **Broken Extra Internal Links:** {s['broken_links']}",
        f"- **OG Images Checked / Broken:** {og.get('checked', 0)} / {len(og.get('broken', []))}",
        f"- **Missing Hreflang Reciprocity:** {len(report['hreflang_warnings'])}",
        f"- **Target Keyword Strong Coverage:** EN {s['keyword_strong_en']}/{s['keyword_total_en']} · VI {s['keyword_strong_vi']}/{s['keyword_total_vi']}",
        f"- **Contextual Body Internal Links:** {lg.get('total_body_links', 0)} total (avg {lg.get('avg_body_outbound', 0)}/page · {lg.get('service_link_opportunities_total', 0)} missing opportunities)",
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

    if regressions:
        lines.extend(["", "## Regression Alerts", ""])
        for r in regressions:
            lines.append(f"- **[{r['severity'].upper()}] `{r['code']}`**: {r['message']}")

    lines.extend(["", "## Sitemap Diff & IndexNow", ""])
    if diff.get("is_baseline"):
        lines.append(f"- Baseline sitemap snapshot recorded ({s['urls_total']} URLs). Future runs will diff added/updated/removed pages.")
    else:
        lines.append(
            f"- Added: **{len(diff.get('added', []))}** · Updated: **{len(diff.get('updated', []))}** · Removed: **{len(diff.get('removed', []))}**"
        )
        for u in diff.get("added", [])[:10]:
            lines.append(f"  - `+` `{short_path(u, site)}`")
        for u in diff.get("updated", [])[:10]:
            lines.append(f"  - `~` `{short_path(u, site)}`")
        for u in diff.get("removed", [])[:10]:
            lines.append(f"  - `-` `{short_path(u, site)}`")
    lines.append(f"- IndexNow: {idx.get('message', 'Disabled')}")

    lines.extend(["", "## Site-Level Checks", ""])
    lines.append(f"- `robots.txt`: HTTP {report['robots']['status']} (mentions sitemap: {report['robots']['has_sitemap']})")
    lines.append(f"- `sitemap.xml`: {s['urls_total']} URLs parsed")
    lines.append(f"- Duplicate titles: {len(report['duplicates']['duplicate_titles'])}")
    lines.append(f"- Duplicate meta descriptions: {len(report['duplicates']['duplicate_descriptions'])}")
    lines.append(f"- Orphan sitemap pages (0 inbound internal links from sitemap pages): {len(report['orphan_pages'])}")
    lines.append(f"- Schema completeness warnings: {sum(len(p.get('schema_warnings') or []) for p in report['pages'])}")

    if report["orphan_pages"]:
        lines.append("  - " + ", ".join(report["orphan_pages"][:10]))

    if og.get("broken"):
        lines.extend(["", "## Broken OG Images", ""])
        for b in og["broken"][:20]:
            lines.append(f"- `{b['url']}` → HTTP {b['status']} (on: {', '.join(short_path(u, site) for u in b['pages'])})")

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
        sp = short_path(p["url"], site)
        schema_str = ", ".join(p["schema_types"][:3]) if p["schema_types"] else "—"
        top_issues = "; ".join(i["code"] for i in p["issues"][:3]) or "OK"
        lines.append(f"| {p['score']} | {p['status']} | {p['ttfb_ms']}ms | {p['word_count']} | {schema_str} | `{sp}` | {top_issues} |")

    lines.extend(["", "## Keyword Coverage Summary", ""])
    for lang, label in (("en", "English"), ("vi", "Vietnamese")):
        lines.append(f"### {label}")
        lines.append("| Keyword | Status | In Title | In H1 | Best Candidate |")
        lines.append("|---|---|---|---|---|")
        for kw in report["keywords"][lang]:
            cand = short_path(kw["best_candidate_url"], site)
            lines.append(
                f"| {kw['keyword']} | **{kw['coverage']}** | {len(kw['in_title'])} | {len(kw['in_h1'])} | `{cand}` ({int(kw['best_token_match_ratio']*100)}%) |"
            )
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def render_weekly_markdown(
    report: dict[str, Any],
    prev_week: dict[str, Any] | None,
    regressions: list[dict[str, str]] | None = None,
) -> str:
    s = report["summary"]
    site = report["site_url"]
    cwv = report.get("pagespeed") or {}
    gsc = report.get("gsc") or {}
    disc = report.get("discovery") or {}
    cann = report.get("cannibalization") or []
    lg = report.get("link_graph") or {}
    seasonal = report.get("seasonal_plan") or {}

    lines = [
        f"# VBE SEO Weekly Growth & Optimization Plan — {report['run_date']}",
        "",
        f"Target: **{site}** (VBE Event Agency, Ho Chi Minh City)",
        "",
        "## Executive Snapshot",
        f"- **Health Score:** {s['avg_score']}/100 ({s['urls_ok']}/{s['urls_total']} sitemap URLs healthy)",
        f"- **High / Medium / Low Issues:** {s['issues_high']} / {s['issues_medium']} / {s['issues_low']}",
        f"- **Strong Keyword Coverage:** EN {s['keyword_strong_en']}/{s['keyword_total_en']} · VI {s['keyword_strong_vi']}/{s['keyword_total_vi']}",
        f"- **Contextual Internal Link Opportunities:** {lg.get('service_link_opportunities_total', 0)} (see [latest-internal-links.md](latest-internal-links.md))",
        f"- **Discovered Long-Tail Keywords:** EN {len(disc.get('en', []))} · VI {len(disc.get('vi', []))} (see [latest-keywords.md](latest-keywords.md))",
    ]
    if prev_week:
        delta = round(s["avg_score"] - prev_week["avg_score"], 1)
        lines.append(f"- **7-Day Score Delta:** {'+' if delta >= 0 else ''}{delta} (vs {prev_week['run_at'][:10]})")

    if regressions:
        lines.extend(["", "## Active Regression Alerts"])
        for r in regressions:
            lines.append(f"- **[{r['severity'].upper()}] `{r['code']}`**: {r['message']}")

    lines.extend(["", "## Top Priority Technical Fixes", ""])
    issue_counts: Counter[str] = Counter()
    issue_examples: dict[str, list[str]] = defaultdict(list)
    for p in report["pages"]:
        for i in p["issues"]:
            key = f"{i['severity'].upper()}: {i['code']}"
            issue_counts[key] += 1
            if len(issue_examples[key]) < 4:
                issue_examples[key].append(short_path(p["url"], site))

    if not issue_counts:
        lines.append("- No technical issues detected this week.")
    else:
        for key, cnt in issue_counts.most_common(12):
            exs = ", ".join(f"`{u}`" for u in issue_examples[key])
            lines.append(f"- **{key}** ({cnt} pages): e.g. {exs}")

    # Core Web Vitals section
    lines.extend(["", "## Core Web Vitals (PageSpeed Insights)", ""])
    if not cwv.get("enabled"):
        lines.append(f"- *Disabled:* {cwv.get('reason', 'Add `PAGESPEED_API_KEY` GitHub Secret to enable weekly Mobile/Desktop LCP, CLS, TBT audits — see UPGRADE_PATH.md.')}")
    else:
        lines.append("| Strategy | Perf | SEO | A11y | LCP | CLS | TBT | URL |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|---|")
        for r in cwv.get("results", []):
            lcp = f"{r['lcp_ms']}ms" if r.get("lcp_ms") is not None else "—"
            tbt = f"{r['tbt_ms']}ms" if r.get("tbt_ms") is not None else "—"
            cls = f"{r['cls']}" if r.get("cls") is not None else "—"
            lines.append(
                f"| {r['strategy']} | {r.get('performance', '—')} | {r.get('seo', '—')} | {r.get('accessibility', '—')} | "
                f"{lcp} | {cls} | {tbt} | `{short_path(r['url'], site)}` |"
            )

    # Google Search Console section
    lines.extend(["", "## Google Search Console (Real Traffic & Rankings)", ""])
    if not gsc.get("enabled"):
        lines.append(f"- *Disabled:* {gsc.get('reason', 'Add `GSC_SERVICE_ACCOUNT_JSON` & `GSC_SITE_URL` secrets — see UPGRADE_PATH.md.')}")
    else:
        gs = gsc.get("summary", {})
        w = gsc.get("window", {})
        lines.append(
            f"- **28-Day Window ({w.get('start')} → {w.get('end')}):** "
            f"**{gs.get('clicks', 0)}** clicks ({gs.get('delta_clicks', 0):+d}) · "
            f"**{gs.get('impressions', 0)}** impressions ({gs.get('delta_impressions', 0):+d}) · "
            f"CTR **{gs.get('ctr', 0)*100:.2f}%** · Avg Pos **{gs.get('position', 0)}**"
        )
        sd = gsc.get("striking_distance") or []
        if sd:
            lines.extend(["", "### Top Striking-Distance Queries (Positions 4.5–20)", "| Query | Pos | Impr | Clicks | CTR |", "|---|---:|---:|---:|---:|"])
            for q in sd[:10]:
                lines.append(f"| `{q['query']}` | {q['position']} | {q['impressions']} | {q['clicks']} | {q['ctr']*100:.1f}% |")
        lc = gsc.get("low_ctr_opportunities") or []
        if lc:
            lines.extend(["", "### Low-CTR Page 1 Opportunities (Title/Meta Rewrite Queue)", "| Query | Page | Pos | Impr | CTR |", "|---|---|---:|---:|---:|"])
            for q in lc[:10]:
                lines.append(f"| `{q['query']}` | `{short_path(q['page'], site)}` | {q['position']} | {q['impressions']} | {q['ctr']*100:.1f}% |")

    # Keyword Cannibalization
    lines.extend(["", "## Keyword Cannibalization Check", ""])
    if not cann:
        lines.append("- No significant title/H1 cannibalization detected across non-hub pages.")
    else:
        for c in cann[:8]:
            urls = ", ".join(f"`{short_path(u, site)}`" for u in c["urls"][:3])
            lines.append(f"- **[{c['lang'].upper()}] `{c['keyword']}`** — {urls}. {c['recommendation']}")

    # Missing / Weak Keyword Opportunities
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
                    f"- **`{g['keyword']}`** (`{g['coverage']}`) — suggested URL slug: "
                    f"`/{'vi/kien-thuc/' if lang == 'vi' else 'blog/'}{slug_hint}`"
                )
        lines.append("")

    # Top Untapped Discovered Keywords
    if disc.get("vi") or disc.get("en"):
        lines.extend(["## Top Untapped Google Autocomplete Keywords", ""])
        for lang, label in (("vi", "Vietnamese"), ("en", "English")):
            untapped = [x for x in disc.get(lang, []) if x.get("coverage") == "untapped"][:6]
            if untapped:
                lines.append(f"### {label}")
                for u in untapped:
                    lines.append(f"- **`{u['suggestion']}`** (`{u['intent']}` · seed: `{u['seed']}`)")
                lines.append("")

    # Top Contextual Internal Link Wins
    opps = lg.get("service_link_opportunities") or []
    lines.extend(["## Top Contextual Internal Link Wins", ""])
    if not opps:
        lines.append("- All matching articles and case studies already include contextual body links to target services & contact pages.")
    else:
        for o in opps[:8]:
            lines.append(
                f"- `{short_path(o['source'], site)}` → `{short_path(o['target'], site)}` "
                f"(anchor: *\"{o['suggested_anchor']}\"* — {o['reason']})"
            )

    # Seasonal Content & Distribution Snapshot
    if seasonal:
        lines.extend([
            "",
            f"## Seasonal Focus — {seasonal.get('season_name', '')}",
            f"- Full bilingual outlines + LinkedIn/Facebook/GBP drafts with UTM links: [latest-content-calendar.md](latest-content-calendar.md)",
        ])
        for b in seasonal.get("briefs", []):
            lines.append(f"- **[{b['lang'].upper()}] `{b['keyword']}`** → `{b['suggested_url']}` ({b['source_signal']})")

    lines.extend([
        "",
        "## Weekly Off-Page & Indexing Checklist",
        "- [ ] Check Google Search Console → Performance (queries with high impressions, CTR < 3%, positions 8–20).",
        "- [ ] Submit newly published `/blog/*` or `/vi/kien-thuc/*` URLs via GSC URL Inspection (or enable `INDEXNOW_KEY`).",
        "- [ ] Publish 1 bilingual guide from [latest-content-calendar.md](latest-content-calendar.md) targeting an untapped keyword.",
        "- [ ] Post the ready-made LinkedIn, Facebook, and Google Business Profile drafts (772 EFG Sư Vạn Hạnh, TP.HCM).",
        "- [ ] Earn 1–2 genuine local/partner mentions (press release, university partner recap, Lexar/Intel/GearVN client credits).",
        "",
    ])
    return "\n".join(lines).strip() + "\n"


def render_keywords_markdown(report: dict[str, Any]) -> str:
    site = report["site_url"]
    disc = report.get("discovery") or {"en": [], "vi": [], "queries_made": 0, "warnings": []}
    cann = report.get("cannibalization") or []

    lines = [
        f"# VBE Keyword Intelligence & Discovery — {report['run_date']}",
        "",
        f"- **Site:** {site}",
        f"- **Autocomplete Seeds Queried:** {disc.get('queries_made', 0)}",
        f"- **New Suggestions Found:** EN {len(disc.get('en', []))} · VI {len(disc.get('vi', []))}",
        f"- **Cannibalization Conflicts:** {len(cann)}",
        "",
        "## 1. Tracked Target Keywords",
        "",
    ]
    for lang, label in (("vi", "Vietnamese"), ("en", "English")):
        lines.append(f"### {label}")
        lines.append("| Keyword | Status | Title | H1 | Desc | Body | Best Match |")
        lines.append("|---|---|---:|---:|---:|---:|---|")
        for kw in report.get("keywords", {}).get(lang, []):
            cand = short_path(kw["best_candidate_url"], site)
            lines.append(
                f"| {kw['keyword']} | **{kw['coverage']}** | {len(kw['in_title'])} | {len(kw['in_h1'])} | "
                f"{len(kw['in_desc'])} | {len(kw['in_body'])} | `{cand}` ({int(kw['best_token_match_ratio']*100)}%) |"
            )
        lines.append("")

    lines.extend(["## 2. Keyword Cannibalization Check", ""])
    if not cann:
        lines.append("- None detected.")
    else:
        for c in cann:
            urls = ", ".join(f"`{short_path(u, site)}`" for u in c["urls"])
            lines.append(f"- **[{c['lang'].upper()}] `{c['keyword']}`** ({c['type']}): {urls}")
            lines.append(f"  - *Action:* {c['recommendation']}")

    lines.extend(["", "## 3. Google Autocomplete Discovered Keywords (gl=vn)", ""])
    if disc.get("warnings"):
        lines.append("> Note: Some autocomplete requests failed: " + "; ".join(disc["warnings"][:3]))
        lines.append("")
    for lang, label in (("vi", "Vietnamese (hl=vi, gl=vn)"), ("en", "English (hl=en, gl=vn)")):
        items = disc.get(lang, [])
        lines.append(f"### {label}")
        if not items:
            lines.append("- No suggestions returned.")
        else:
            lines.append("| Suggestion | Intent | Coverage | Seed | Closest Page |")
            lines.append("|---|---|---|---|---|")
            for it in items[:40]:
                cand = short_path(it["best_candidate_url"], site) if it.get("best_candidate_url") else "—"
                lines.append(
                    f"| {it['suggestion']} | `{it['intent']}` | **{it['coverage']}** | `{it['seed']}` | `{cand}` ({int(it.get('best_token_match_ratio', 0)*100)}%) |"
                )
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def render_internal_links_markdown(report: dict[str, Any]) -> str:
    site = report["site_url"]
    lg = report.get("link_graph") or {}
    lines = [
        f"# VBE Contextual Internal Link Audit — {report['run_date']}",
        "",
        "Links inside `<header>`, `<nav>`, and `<footer>` are **excluded** so you see true in-content editorial authority.",
        "",
        f"- **Total Unique Contextual Body Links:** {lg.get('total_body_links', 0)}",
        f"- **Avg Contextual Outbound / Page:** {lg.get('avg_body_outbound', 0)}",
        f"- **Under-Linked Pages (<= 1 body inbound):** {lg.get('underlinked_count', 0)}",
        f"- **Missing Service / CTA Link Opportunities:** {lg.get('service_link_opportunities_total', 0)}",
        "",
        "## 1. Money Page Authority (Body-Only Links)",
        "",
        "| Lang | Body Inbound | Body Outbound | URL |",
        "|---|---:|---:|---|",
    ]
    for m in lg.get("money_page_authority", []):
        lines.append(f"| {m['lang'].upper()} | {m['body_inbound']} | {m['body_outbound']} | `{short_path(m['url'], site)}` |")

    lines.extend(["", "## 2. Recommended Blog / Case Study → Service & CTA Links", ""])
    opps = lg.get("service_link_opportunities", [])
    if not opps:
        lines.append("- Great job — no missing contextual service/CTA links found.")
    else:
        lines.append("| Source Page | Add Link To | Suggested Anchor | Reason |")
        lines.append("|---|---|---|---|")
        for o in opps[:50]:
            lines.append(
                f"| `{short_path(o['source'], site)}` | `{short_path(o['target'], site)}` | "
                f"{o['suggested_anchor']} | {o['reason']} |"
            )

    lines.extend(["", "## 3. Under-Linked Pages (<= 1 Contextual Inbound Link)", ""])
    ul = lg.get("underlinked_pages", [])
    if not ul:
        lines.append("- No under-linked pages found.")
    else:
        lines.append("| Body Inbound | Lang | URL | Title |")
        lines.append("|---:|---|---|---|")
        for u in ul:
            lines.append(f"| {u['body_inbound']} | {u['lang'].upper()} | `{short_path(u['url'], site)}` | {u['title'][:70]} |")

    cross = lg.get("cluster_crosslinks", [])
    if cross:
        lines.extend(["", "## 4. Suggested Topic-Cluster Cross-Links", ""])
        lines.append("| Donor Page | Link To Under-Linked Page | Suggested Anchor |")
        lines.append("|---|---|---|")
        for c in cross[:25]:
            lines.append(
                f"| `{short_path(c['source'], site)}` | `{short_path(c['target'], site)}` | {c['suggested_anchor']} |"
            )

    return "\n".join(lines).strip() + "\n"


def render_content_calendar_markdown(report: dict[str, Any]) -> str:
    plan = report.get("seasonal_plan") or {}
    lines = [
        f"# VBE Seasonal Content & Traffic Distribution Pack — {report['run_date']}",
        "",
        f"- **Current Planning Window (Month {plan.get('month', '')}):** **{plan.get('season_name', '')}**",
        "- **Rule:** Publish guides 6–8 weeks ahead of peak Vietnam corporate event demand.",
        "",
        "## 1. Priority Content Briefs (Publish This Week)",
        "",
    ]
    for idx, b in enumerate(plan.get("briefs", []), 1):
        lines.extend([
            f"### Brief {idx}: `{b['keyword']}` ({b['lang'].upper()})",
            f"- **Signal:** {b['source_signal']}",
            f"- **Suggested URL:** `{b['suggested_url']}`",
            f"- **SEO Title ({len(b['seo_title'])} chars):** {b['seo_title']}",
            f"- **Meta Description ({len(b['meta_description'])} chars):** {b['meta_description']}",
            "- **Outline:**",
        ])
        for h2 in b.get("h2_outline", []):
            lines.append(f"  - H2: {h2}")
        lines.append("- **Required Internal Links:** " + ", ".join(f"`{u}`" for u in b.get("internal_links", [])))
        lines.append("")

    lines.extend(["## 2. Ready-to-Post Traffic Distribution Drafts (UTM Tagged)", ""])
    dist = plan.get("distribution") or {}
    for _, item in dist.items():
        lines.extend([
            f"### {item['channel']}",
            f"- **Target URL:** {item['target_url']}",
            "",
            "```text",
            item["draft"],
            "```",
            "",
        ])

    return "\n".join(lines).strip() + "\n"
