# VBE Event Agency — Automated SEO Bot

White-hat, zero-dependency Python SEO monitoring & optimization toolkit for **https://www.vbe.com.vn**, running automatically via **GitHub Actions**.

## Latest Reports
- [Latest Daily Audit](reports/latest-daily.md)
- [Latest Weekly Growth Plan](reports/latest-weekly.md)
- [Latest Raw Audit JSON](reports/latest-audit.json)

## Automated Schedule (GitHub Actions)
- **Daily Audit:** `09:00 Asia/Ho_Chi_Minh` (`02:00 UTC`) — commits updated reports & `data/seo_history.db` for trend tracking.
- **Weekly Growth Plan:** Every Monday `09:30 Asia/Ho_Chi_Minh` (`02:30 UTC`) — generates prioritized technical fixes and bilingual keyword content briefs.
- **On-Demand:** Go to **Actions → VBE SEO Daily & Weekly Audit → Run workflow** to trigger anytime.

## What it checks
- Every URL in `https://www.vbe.com.vn/sitemap.xml` (HTTP status, TTFB, HTML size).
- `<title>`, meta description, `<h1>`–`<h3>` hierarchy, canonical tags, `<html lang>` mismatches, reciprocal `hreflang` links.
- OpenGraph/Twitter tags, JSON-LD structured data, image `alt` coverage, word count, duplicate titles/descriptions, orphan pages, and broken extra internal links.
- Bilingual (EN/VI) target keyword coverage and content-gap briefs.
- Historical score & TTFB deltas saved in `data/seo_history.db`.

## What it intentionally does NOT do
No fake traffic bots, click farms, automated spam backlinks, or scraping/bypassing search-engine protections—those violate Google Search Spam Policies and can trigger ranking penalties or deindexing.

## Local Usage
```bash
python3 seo_bot.py daily     # Daily technical & keyword audit
python3 seo_bot.py weekly    # Weekly deep report & content brief queue
python3 seo_bot.py indexnow  # Optional IndexNow submission (disabled until configured)
```

## Optional Next Integrations
- **IndexNow:** Generate a random hex key, host it at `https://www.vbe.com.vn/<key>.txt`, and set `indexnow.enabled = true` + `indexnow.key` in `config.json`.
- **Google Search Console:** Add read-only GSC API credentials as GitHub Secrets to pull real impressions, CTR, clicks, and average positions into the weekly report.
