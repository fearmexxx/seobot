"""Vietnam B2B event seasonal content planner & weekly traffic distribution drafts."""

from __future__ import annotations

import datetime as dt
import urllib.parse
from typing import Any

from .utils import normalize_text, slugify

SEASON_CALENDAR: dict[int, dict[str, Any]] = {
    12: {
        "season_name": "Last-Minute Year-End Party Rescue + Q1 Kick-off & Corporate Anniversaries",
        "focus_terms_vi": ["year end party", "tất niên", "kick off", "kỷ niệm thành lập", "tổ chức sự kiện"],
        "focus_terms_en": ["year end party", "kick off", "anniversary", "corporate event", "conference"],
        "angles": {
            "vi": "Chốt lịch Year End Party gấp đầu năm & lập kế hoạch Kick-off / Townhall Q1",
            "en": "Lock Q1 Corporate Kick-Off, Townhall & Milestone Anniversaries in Ho Chi Minh City",
        },
    },
    1: {
        "season_name": "Q1 Kick-off / Townhall & Q2 Product Launch Planning",
        "focus_terms_vi": ["kick off", "ra mắt sản phẩm", "hội nghị khách hàng", "gala dinner"],
        "focus_terms_en": ["kick off", "product launch", "conference", "gala dinner"],
        "angles": {
            "vi": "Lên kế hoạch Kick-off đầu năm và lễ ra mắt sản phẩm quý 2",
            "en": "Q1 Kick-Off Execution & Q2 Product Launch Roadmaps in Vietnam",
        },
    },
    2: {
        "season_name": "Q2 Product Launch & Spring Brand Activation",
        "focus_terms_vi": ["ra mắt sản phẩm", "brand activation", "hội nghị khách hàng", "livestream"],
        "focus_terms_en": ["product launch", "brand activation", "livestream", "corporate event"],
        "angles": {
            "vi": "Chuẩn bị chiến dịch Brand Activation và lễ ra mắt sản phẩm sau Tết",
            "en": "Post-Tết Brand Activation & Hybrid Product Launches Across Vietnam",
        },
    },
    3: {
        "season_name": "Mid-Year Conferences, Dealer Summits & Brand Activations",
        "focus_terms_vi": ["hội nghị khách hàng", "brand activation", "gala dinner", "kỷ niệm thành lập"],
        "focus_terms_en": ["conference", "brand activation", "gala dinner", "anniversary"],
        "angles": {
            "vi": "Hội nghị đại lý/khách hàng và lễ kỷ niệm thành lập giữa năm",
            "en": "Mid-Year Dealer Conferences & Corporate Anniversary Planning in HCMC",
        },
    },
    4: {
        "season_name": "Mid-Year Townhall, Dealer Conferences & Retail Roadshows",
        "focus_terms_vi": ["hội nghị khách hàng", "brand activation", "livestream", "ra mắt sản phẩm"],
        "focus_terms_en": ["conference", "brand activation", "livestream", "product launch"],
        "angles": {
            "vi": "Roadshow điểm bán và sự kiện tri ân khách hàng nửa đầu năm",
            "en": "Retail Roadshows & Mid-Year Corporate Conferences in Vietnam",
        },
    },
    5: {
        "season_name": "Summer University Campus Activations & Esports/Gaming Prep",
        "focus_terms_vi": ["activation trường đại học", "esports", "livestream", "brand activation"],
        "focus_terms_en": ["campus activation", "esports", "livestream", "brand activation"],
        "angles": {
            "vi": "Triển khai activation trường đại học và giải đấu eSports trước mùa tựu trường",
            "en": "Planning University Campus Tours & Esports Productions for Back-to-School",
        },
    },
    6: {
        "season_name": "University Campus Tours & Esports / Tech Festivals",
        "focus_terms_vi": ["activation trường đại học", "esports", "livestream", "ra mắt sản phẩm"],
        "focus_terms_en": ["campus activation", "esports", "livestream", "event production"],
        "angles": {
            "vi": "Chuỗi sự kiện sinh viên, tech festival và talk show gaming",
            "en": "Executing High-Impact Campus & Tech Festival Activations in HCMC",
        },
    },
    7: {
        "season_name": "Back-to-School Campus Campaigns & Early Q4 YEP Venue Holds",
        "focus_terms_vi": ["activation trường đại học", "year end party", "esports", "tổ chức sự kiện"],
        "focus_terms_en": ["campus activation", "year end party", "esports", "event agency"],
        "angles": {
            "vi": "Giữ venue Year End Party sớm & tối ưu chiến dịch Back-to-School",
            "en": "Back-to-School Campus Tours & Early Q4 Year-End Party Venue Strategy",
        },
    },
    8: {
        "season_name": "Q4 Year-End Party Booking Window & Gala Dinner RFP Season",
        "focus_terms_vi": ["year end party", "tiệc tất niên", "gala dinner", "báo giá tổ chức sự kiện"],
        "focus_terms_en": ["year end party", "gala dinner", "event agency", "corporate event"],
        "angles": {
            "vi": "Khung báo giá Year End Party & checklist giữ địa điểm trước mùa cao điểm",
            "en": "Q4 Year-End Party RFP & Budgeting Guide for Regional Teams in HCMC",
        },
    },
    9: {
        "season_name": "Peak Year-End Party, Gala Dinner & Pre-Tết Launches",
        "focus_terms_vi": ["year end party", "tiệc tất niên", "gala dinner", "ra mắt sản phẩm"],
        "focus_terms_en": ["year end party", "gala dinner", "product launch", "event production"],
        "angles": {
            "vi": "Chốt concept Year End Party, Gala Dinner và kế hoạch ra mắt trước Tết",
            "en": "Finalizing Year-End Party Production & Pre-Tết Launch Timelines",
        },
    },
    10: {
        "season_name": "Year-End Party Execution, Customer Appreciation & Pre-Tết Campaigns",
        "focus_terms_vi": ["year end party", "hội nghị khách hàng", "tiệc tất niên", "brand activation"],
        "focus_terms_en": ["year end party", "conference", "brand activation", "gala dinner"],
        "angles": {
            "vi": "Kịch bản tiệc tất niên, đêm tri ân khách hàng & activation cuối năm",
            "en": "Run-of-Show Execution for Year-End Parties & Customer Appreciation Nights",
        },
    },
    11: {
        "season_name": "Peak Show-Day Season & Last-Minute YEP / Q1 Kick-off Planning",
        "focus_terms_vi": ["year end party", "tiệc tất niên", "livestream", "kick off"],
        "focus_terms_en": ["year end party", "livestream", "event production", "corporate event"],
        "angles": {
            "vi": "Vận hành show day an toàn mùa cao điểm & chuẩn bị Kick-off quý 1",
            "en": "Peak Season Risk Management & Early Q1 Kick-Off Planning in Vietnam",
        },
    },
}


def _add_utm(url: str, source: str, medium: str, campaign: str) -> str:
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}utm_source={source}&utm_medium={medium}&utm_campaign={campaign}"


def _truncate_words(text: str, max_len: int) -> str:
    t = " ".join(text.split()).strip()
    if len(t) <= max_len:
        return t
    cut = t[:max_len].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return cut if cut else t[:max_len]


def _pick_real_url(pages: list[dict[str, Any]], lang: str, fallback: str, keywords: list[str]) -> str:
    service_pages = [
        p for p in pages
        if p.get("lang") == lang and p.get("status") == 200
        and ("/services/" in p["url"] or "/vi/dich-vu/" in p["url"])
    ]
    blog_pages = [
        p for p in pages
        if p.get("lang") == lang and p.get("status") == 200
        and ("/blog/" in p["url"] or "/vi/kien-thuc/" in p["url"])
    ]
    for pool in (service_pages, blog_pages):
        for kw in keywords:
            kl = normalize_text(kw)
            for p in pool:
                if kl in normalize_text(p.get("title") or "") or kl in normalize_text(p["url"].replace("-", " ")):
                    return p["url"]
    if service_pages:
        return service_pages[0]["url"]
    return blog_pages[0]["url"] if blog_pages else fallback


def _build_brief(kw: str, lang: str, season: dict[str, Any], site_url: str, pages: list[dict[str, Any]]) -> dict[str, Any]:
    slug = slugify(kw)
    prefix = "/vi/kien-thuc/" if lang == "vi" else "/blog/"
    if lang == "vi":
        title = _truncate_words(f"{kw.title()}: Quy trình & báo giá mới nhất", 62)
        meta_desc = _truncate_words(
            f"Hướng dẫn {kw} chuyên nghiệp tại TP.HCM: checklist hạng mục, timeline, "
            "cách tối ưu ngân sách và mẫu brief từ VBE Agency.",
            155,
        )
        h2_outline = [
            f"Khi nào doanh nghiệp cần {kw}?",
            "Checklist hạng mục sản xuất & vận hành cốt lõi",
            "Khung chi phí định hướng & cách tránh phát sinh",
            "Case study thực tế và quy trình 4 bước của VBE Agency",
            "Câu hỏi thường gặp (FAQ) & cách nhận báo giá trong 24h",
        ]
        cta_service = _pick_real_url(pages, "vi", f"{site_url}/vi/dich-vu", season["focus_terms_vi"])
        contact_url = f"{site_url}/vi/lien-he"
    else:
        title = _truncate_words(f"{kw.title()}: Vietnam Planning Guide", 62)
        meta_desc = _truncate_words(
            f"Practical guide to {kw} for corporate and regional teams: scope checklist, "
            "timeline, budgeting tips, and proposal template by VBE.",
            155,
        )
        h2_outline = [
            f"What makes {kw} successful for corporate teams?",
            "End-to-end scope & technical production checklist",
            "Timeline, approvals, and budget control benchmarks",
            "How VBE delivers complex events across Ho Chi Minh City & Vietnam",
            "FAQs & how to request a tailored proposal in 24 hours",
        ]
        cta_service = _pick_real_url(pages, "en", f"{site_url}/services", season["focus_terms_en"])
        contact_url = f"{site_url}/contact"

    return {
        "keyword": kw,
        "lang": lang,
        "suggested_url": f"{prefix}{slug}",
        "seo_title": title,
        "meta_description": meta_desc,
        "h2_outline": h2_outline,
        "internal_links": [cta_service, contact_url],
    }


def build_seasonal_plan(
    pages: list[dict[str, Any]],
    keywords_report: dict[str, list[dict[str, Any]]],
    discovery_report: dict[str, Any] | None,
    gsc_report: dict[str, Any] | None,
    cfg: dict[str, Any],
    today: dt.date | None = None,
) -> dict[str, Any]:
    ref_date = today or dt.datetime.now(dt.timezone.utc).date()
    season = SEASON_CALENDAR[ref_date.month]
    site_url = cfg["site_url"].rstrip("/")
    campaign = f"vbe-seo-{ref_date.strftime('%Y-%m')}"

    # Candidate keyword pool prioritizing GSC striking distance -> untapped commercial autocomplete -> missing/partial tracked
    selected: list[tuple[str, str, str]] = []
    seen: set[str] = set()

    def add_cand(kw: str, lang: str, source: str) -> None:
        key = kw.strip().lower()
        if not key or key in seen or len(selected) >= 3:
            return
        seen.add(key)
        selected.append((kw.strip(), lang, source))

    if gsc_report and gsc_report.get("enabled"):
        for item in gsc_report.get("striking_distance", [])[:5]:
            q = item["query"]
            # Guess lang from ASCII vs Vietnamese diacritics
            lang = "en" if all(ord(ch) < 128 for ch in q) and not any(tok in q.lower() for tok in ("to chuc", "tphcm", "su kien", "bao gia", "dich vu")) else "vi"
            add_cand(q, lang, f"GSC striking distance (pos {item['position']}, {item['impressions']} impr)")

    if discovery_report:
        for lang in ("vi", "en"):
            for item in discovery_report.get(lang, []):
                if item.get("coverage") == "untapped" and item.get("intent") == "commercial":
                    add_cand(item["suggestion"], lang, f"Autocomplete untapped commercial (seed: {item['seed']})")
                    break

    for lang in ("en", "vi"):
        for kw_item in keywords_report.get(lang, []):
            if kw_item.get("coverage") != "strong":
                add_cand(kw_item["keyword"], lang, f"Target keyword gap ({kw_item['coverage']})")

    briefs = []
    for kw, lang, source in selected[:3]:
        b = _build_brief(kw, lang, season, site_url, pages)
        b["source_signal"] = source
        briefs.append(b)

    # Traffic distribution pack with real crawled URLs and UTM tracking
    en_promo_url = _pick_real_url(pages, "en", f"{site_url}/services", season["focus_terms_en"])
    vi_promo_url = _pick_real_url(pages, "vi", f"{site_url}/vi/dich-vu", season["focus_terms_vi"])
    vi_contact_url = f"{site_url}/vi/lien-he"

    distribution = {
        "linkedin_en": {
            "channel": "LinkedIn (English — Regional & MNC Teams)",
            "target_url": _add_utm(en_promo_url, "linkedin", "social", campaign),
            "draft": (
                f"Planning ahead for Vietnam's next event window ({season['season_name']})?\n\n"
                "Most delays happen when concept, technical AV, and venue compliance live in separate vendor threads. "
                "At VBE Agency in Ho Chi Minh City, one integrated team manages creative, staging, livestreaming, and show-day execution — "
                "trusted by Intel, Lexar, ViewSonic, and GearVN.\n\n"
                f"Read our planning guide & checklist:\n{_add_utm(en_promo_url, 'linkedin', 'social', campaign)}\n\n"
                "#EventProductionVietnam #HoChiMinhCity #CorporateEvents #VBEAgency"
            ),
        },
        "facebook_vi": {
            "channel": "Facebook (Vietnamese — Local HR & Marketing)",
            "target_url": _add_utm(vi_promo_url, "facebook", "social", campaign),
            "draft": (
                f"Mùa sự kiện tiếp theo đã đến gần — {season['angles']['vi']}!\n\n"
                "Đừng để đến sát ngày mới lo venue và kỹ thuật. Gửi số lượng khách và ngày dự kiến, "
                "VBE Agency đề xuất concept, địa điểm và khung ngân sách rõ ràng chỉ trong 24 giờ làm việc.\n\n"
                f"Xem chi tiết hạng mục & checklist chuẩn bị tại:\n{_add_utm(vi_promo_url, 'facebook', 'social', campaign)}\n\n"
                "Hotline/Zalo: 0786 893 719 | 772 EFG Sư Vạn Hạnh, TP.HCM\n"
                "#ToChucSuKienTPHCM #VBEAgency #EventAgencyVietnam"
            ),
        },
        "gbp_vi": {
            "channel": "Google Business Profile Post (772 EFG Sư Vạn Hạnh, TP.HCM)",
            "target_url": _add_utm(vi_contact_url, "google_business", "organic_local", campaign),
            "draft": (
                f"Tư vấn & báo giá sự kiện trọn gói tại TP.HCM trong 24 giờ ({ref_date.strftime('%m/%Y')}). "
                f"Trọng tâm mùa này: {season['angles']['vi']}. "
                "Đội ngũ VBE phụ trách xuyên suốt từ ý tưởng, sân khấu LED, âm thanh ánh sáng đến vận hành show day. "
                f"Nhận báo giá nhanh: {_add_utm(vi_contact_url, 'google_business', 'organic_local', campaign)} | 0786 893 719"
            ),
        },
    }

    return {
        "month": ref_date.month,
        "season_name": season["season_name"],
        "briefs": briefs,
        "distribution": distribution,
    }
