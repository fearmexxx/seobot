"""Unit tests for seobot v2.0 modules."""

from __future__ import annotations

import base64
import datetime as dt
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from seobot.alerts import detect_regressions
from seobot.crawler import SEOHTMLParser, validate_json_ld
from seobot.gsc import _sign_rs256_jwt
from seobot.indexnow import compute_sitemap_diff
from seobot.keywords import detect_cannibalization
from seobot.link_graph import analyze_internal_links
from seobot.seasonal import build_seasonal_plan
from seobot.storage import (
    get_latest_sitemap_snapshot,
    init_db,
    save_sitemap_snapshot,
)
from seobot.utils import slugify


class TestSEOHTMLParser(unittest.TestCase):
    def test_separates_chrome_and_body_links(self) -> None:
        html_doc = """
        <html lang="vi-VN">
          <head><title>Test</title></head>
          <body>
            <header><a href="/header-link">Header</a></header>
            <nav><a href="/nav-link">Nav</a></nav>
            <main>
              <article>
                <h1>Main Title</h1>
                <p>Read <a href="/services/year-end-party">Year End Party</a> guide.</p>
              </article>
            </main>
            <footer><a href="/footer-link">Footer</a></footer>
          </body>
        </html>
        """
        p = SEOHTMLParser("https://www.vbe.com.vn/blog/test")
        p.feed(html_doc)
        in_body = [l for l in p.links if l["in_body"]]
        in_chrome = [l for l in p.links if not l["in_body"]]

        self.assertEqual(len(in_body), 1)
        self.assertEqual(in_body[0]["href"], "https://www.vbe.com.vn/services/year-end-party")
        self.assertEqual(in_body[0]["text"], "Year End Party")
        self.assertEqual(len(in_chrome), 3)


class TestJSONLDValidation(unittest.TestCase):
    def test_catches_incomplete_article_and_passes_complete(self) -> None:
        incomplete = json.dumps({"@context": "https://schema.org", "@type": "Article", "headline": "Only Headline"})
        types, errs, warnings = validate_json_ld([incomplete])
        self.assertEqual(types, ["Article"])
        self.assertEqual(errs, [])
        self.assertEqual(len(warnings), 1)
        self.assertIn("datePublished", warnings[0])
        self.assertIn("author", warnings[0])
        self.assertIn("image", warnings[0])

        complete = json.dumps({
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": "Article",
                    "headline": "Guide",
                    "datePublished": "2026-09-01",
                    "author": {"@type": "Organization", "name": "VBE"},
                    "image": "https://www.vbe.com.vn/og.png",
                },
                {
                    "@type": "BreadcrumbList",
                    "itemListElement": [{"@type": "ListItem", "position": 1, "name": "Home"}],
                },
            ],
        })
        types2, errs2, warnings2 = validate_json_ld([complete])
        self.assertEqual(errs2, [])
        self.assertEqual(warnings2, [])
        self.assertIn("Article", types2)
        self.assertIn("BreadcrumbList", types2)


class TestLinkGraph(unittest.TestCase):
    def test_recommends_missing_service_and_contact_links(self) -> None:
        cfg = {
            "site_url": "https://www.vbe.com.vn",
            "service_clusters": {
                "en": [
                    {
                        "name": "Year-End Parties",
                        "url": "/services/year-end-party",
                        "anchor": "year-end party production",
                        "keywords": ["year end party"],
                    },
                    {
                        "name": "Brand Activation",
                        "url": "/services/brand-activation",
                        "anchor": "brand activation services",
                        "keywords": ["brand activation"],
                    },
                ],
                "vi": [],
            },
        }
        pages = [
            {
                "url": "https://www.vbe.com.vn/blog/year-end-party-guide",
                "norm_url": "https://www.vbe.com.vn/blog/year-end-party-guide",
                "status": 200,
                "lang": "en",
                "title": "Year End Party and Brand Activation Guide",
                "h1": ["Year End Party Guide"],
                "meta_desc": "Tips",
                "body_internal_links": [
                    {"url": "https://www.vbe.com.vn/services/year-end-party", "anchor": "YEP"},
                ],
            },
            {
                "url": "https://www.vbe.com.vn/services/year-end-party",
                "norm_url": "https://www.vbe.com.vn/services/year-end-party",
                "status": 200,
                "lang": "en",
                "title": "Year-End Party",
                "h1": ["Year-End Party"],
                "meta_desc": "",
                "body_internal_links": [],
            },
            {
                "url": "https://www.vbe.com.vn/services/brand-activation",
                "norm_url": "https://www.vbe.com.vn/services/brand-activation",
                "status": 200,
                "lang": "en",
                "title": "Brand Activation",
                "h1": ["Brand Activation"],
                "meta_desc": "",
                "body_internal_links": [],
            },
        ]
        res = analyze_internal_links(pages, cfg)
        targets = {o["target"] for o in res["service_link_opportunities"]}
        self.assertNotIn("https://www.vbe.com.vn/services/year-end-party", targets)
        self.assertIn("https://www.vbe.com.vn/services/brand-activation", targets)
        self.assertIn("https://www.vbe.com.vn/contact", targets)


class TestCannibalization(unittest.TestCase):
    def test_detects_competing_non_hub_pages(self) -> None:
        pages = [
            {
                "url": "https://www.vbe.com.vn/blog/year-end-party-cost",
                "lang": "en",
                "status": 200,
                "title": "Year End Party Cost in HCMC",
            },
            {
                "url": "https://www.vbe.com.vn/blog/year-end-party-budget",
                "lang": "en",
                "status": 200,
                "title": "Year End Party Cost Guide HCMC",
            },
        ]
        kw_results = {
            "en": [
                {
                    "keyword": "year end party hcmc",
                    "in_title": [p["url"] for p in pages],
                    "in_h1": [p["url"] for p in pages],
                }
            ],
            "vi": [],
        }
        conflicts = detect_cannibalization(pages, kw_results)
        self.assertTrue(any(c["type"] == "exact_title_h1_overlap" for c in conflicts))


class TestSitemapDiffAndStorage(unittest.TestCase):
    def test_detects_added_updated_removed(self) -> None:
        prev = {
            "https://www.vbe.com.vn/a": {"url": "https://www.vbe.com.vn/a", "lastmod": "2026-01-01", "content_hash": "aaa"},
            "https://www.vbe.com.vn/b": {"url": "https://www.vbe.com.vn/b", "lastmod": "2026-01-01", "content_hash": "bbb"},
            "https://www.vbe.com.vn/removed": {"url": "https://www.vbe.com.vn/removed", "lastmod": "2026-01-01", "content_hash": "rrr"},
        }
        cur = [
            {"url": "https://www.vbe.com.vn/a", "lastmod": "2026-01-01", "content_hash": "aaa"},
            {"url": "https://www.vbe.com.vn/b", "lastmod": "2026-01-01", "content_hash": "bbb-changed"},
            {"url": "https://www.vbe.com.vn/new", "lastmod": "2026-01-02", "content_hash": "nnn"},
        ]
        diff = compute_sitemap_diff(cur, prev)
        self.assertFalse(diff["is_baseline"])
        self.assertEqual(diff["added"], ["https://www.vbe.com.vn/new"])
        self.assertEqual(diff["updated"], ["https://www.vbe.com.vn/b"])
        self.assertEqual(diff["removed"], ["https://www.vbe.com.vn/removed"])

    def test_snapshot_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "test.db"
            conn = init_db(db_path)
            save_sitemap_snapshot(conn, "2026-12-30T00:00:00+00:00", [
                {"url": "https://www.vbe.com.vn/vi", "lastmod": "2026-11-01", "content_hash": "1234"}
            ])
            snap = get_latest_sitemap_snapshot(conn)
            conn.close()
            self.assertIn("https://www.vbe.com.vn/vi", snap)
            self.assertEqual(snap["https://www.vbe.com.vn/vi"]["content_hash"], "1234")


class TestGSCJWT(unittest.TestCase):
    def test_signs_rs256_jwt_and_cleans_temp_file(self) -> None:
        key_proc = subprocess.run(
            ["openssl", "genrsa", "2048"],
            capture_output=True,
            check=True,
            timeout=15,
        )
        pem = key_proc.stdout.decode("utf-8")
        hdr = base64.urlsafe_b64encode(b'{"alg":"RS256","typ":"JWT"}').rstrip(b"=").decode("ascii")
        pld = base64.urlsafe_b64encode(b'{"iss":"test@example.com"}').rstrip(b"=").decode("ascii")

        created_paths: list[str] = []
        orig_ntf = tempfile.NamedTemporaryFile

        def tracking_ntf(*args, **kwargs):
            f = orig_ntf(*args, **kwargs)
            created_paths.append(f.name)
            return f

        with mock.patch("seobot.gsc.tempfile.NamedTemporaryFile", side_effect=tracking_ntf):
            sig = _sign_rs256_jwt(hdr, pld, pem)

        self.assertTrue(len(sig) > 50)
        self.assertEqual(len(created_paths), 1)
        self.assertFalse(os.path.exists(created_paths[0]))


class TestRegressions(unittest.TestCase):
    def test_healthy_vs_regressed(self) -> None:
        cfg = {"alerts": {"score_drop_threshold": 2.0}}
        healthy_report = {
            "summary": {"avg_score": 95.3, "urls_total": 10, "urls_ok": 10, "issues_high": 0, "broken_links": 0},
            "og_images": {"broken": []},
            "hreflang_warnings": [],
            "sitemap_diff": {"removed": []},
        }
        prev = {"avg_score": 95.3}
        self.assertEqual(detect_regressions(healthy_report, prev, cfg), [])

        bad_report = {
            "summary": {"avg_score": 90.0, "urls_total": 10, "urls_ok": 9, "issues_high": 1, "broken_links": 2},
            "og_images": {"broken": [{"url": "https://x/img.png"}]},
            "hreflang_warnings": [{"source": "a"}],
            "sitemap_diff": {"removed": ["https://x/old"]},
        }
        regs = detect_regressions(bad_report, prev, cfg)
        codes = {r["code"] for r in regs}
        self.assertIn("SCORE_DROP", codes)
        self.assertIn("NON_200_PAGES", codes)
        self.assertIn("BROKEN_LINKS", codes)
        self.assertIn("BROKEN_OG_IMAGES", codes)
        self.assertIn("SITEMAP_REMOVED", codes)


class TestSeasonalPlan(unittest.TestCase):
    def test_generates_briefs_and_utm_posts_for_all_months(self) -> None:
        cfg = {"site_url": "https://www.vbe.com.vn"}
        pages = [
            {"url": "https://www.vbe.com.vn/services/year-end-party", "lang": "en", "status": 200, "title": "Year End Party"},
            {"url": "https://www.vbe.com.vn/vi/dich-vu/to-chuc-year-end-party-tphcm", "lang": "vi", "status": 200, "title": "Year End Party"},
        ]
        kws = {
            "en": [{"keyword": "corporate event production hcmc", "coverage": "missing"}],
            "vi": [{"keyword": "tổ chức tiệc tất niên công ty", "coverage": "partial"}],
        }
        for month in range(1, 13):
            plan = build_seasonal_plan(pages, kws, None, None, cfg, today=dt.date(2026, month, 15))
            self.assertEqual(plan["month"], month)
            self.assertTrue(len(plan["briefs"]) >= 1)
            for _, item in plan["distribution"].items():
                self.assertIn("utm_source=", item["target_url"])
        self.assertEqual(slugify("tổ chức đại hội"), "to-chuc-dai-hoi")


if __name__ == "__main__":
    unittest.main()
