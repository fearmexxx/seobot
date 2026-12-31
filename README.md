# VBE Event Agency — Automated SEO Bot (`v2.0`)

White-hat, zero-dependency Python 3.12 SEO monitoring, keyword intelligence, internal linking, and seasonal traffic planning toolkit for **https://www.vbe.com.vn**, running automatically via **GitHub Actions**.

See **[UPGRADE_PATH.md](UPGRADE_PATH.md)** for the full 3-phase roadmap and plug-and-play secret setup guides.

## Live Reports
- [Latest Daily Audit](reports/latest-daily.md)
- [Latest Weekly Growth Plan](reports/latest-weekly.md)
- [Keyword Intelligence & Autocomplete Discovery](reports/latest-keywords.md)
- [Contextual Internal Link Audit](reports/latest-internal-links.md)
- [Seasonal Content & Distribution Pack](reports/latest-content-calendar.md)
- [Raw Audit JSON](reports/latest-audit.json)

## Automated Schedule (GitHub Actions)
- **Daily Audit:** `09:00 Asia/Ho_Chi_Minh` (`02:00 UTC`) — technical/schema/OG-image crawl, sitemap diff, contextual link graph, auto-IndexNow for changed URLs, Step Summary, and regression-only GitHub Alert issue (`seo-alert`).
- **Weekly Growth Plan:** Monday `09:30 Asia/Ho_Chi_Minh` (`02:30 UTC`) — everything in daily plus Google Autocomplete keyword discovery (`gl=vn`), PageSpeed CWV & GSC Search Analytics (if secrets set), seasonal bilingual briefs + LinkedIn/FB/GBP drafts, and rolling **Weekly Digest** issue (`seo-digest`).
- **On-Demand:** **Actions → VBE SEO Daily & Weekly Audit → Run workflow** (`daily`, `weekly`, `discover`, `cwv`, `gsc`, `indexnow`).

## Local CLI Usage
```bash
python3 seo_bot.py daily                    # Full daily technical & link-graph audit
python3 seo_bot.py weekly                   # Weekly growth plan + discovery + seasonal briefs
python3 seo_bot.py discover                 # Google Autocomplete VN/EN long-tail discovery
python3 seo_bot.py cwv                      # Core Web Vitals via PSI v5 (requires PAGESPEED_API_KEY)
python3 seo_bot.py gsc                      # Google Search Console 28d report (requires GSC secret)
python3 seo_bot.py indexnow --changed-only  # Submit new/updated URLs to IndexNow
```

## Optional GitHub Secrets
| Secret | Purpose |
|---|---|
| `PAGESPEED_API_KEY` | Enables weekly Mobile/Desktop Core Web Vitals via PageSpeed Insights v5 |
| `GSC_SERVICE_ACCOUNT_JSON` | Enables real Search Console clicks, impressions, CTR, striking-distance & cannibalization |
| `GSC_SITE_URL` | Search Console property (default: `sc-domain:vbe.com.vn`) |
| `INDEXNOW_KEY` | Auto-submits new/updated URLs to IndexNow (`https://www.vbe.com.vn/<key>.txt`) |
| `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID` | Weekly digests & instant regression alerts via Telegram |
| `ALERT_WEBHOOK_URL` | Generic JSON webhook (Slack / Discord / n8n / Make / Zapier) |

## What it intentionally does NOT do
No fake traffic bots, click farms, SERP scraping, or spam backlinks — those violate Google Search Spam Policies and risk penalties or deindexing.

## Running Tests
```bash
python3 -m unittest discover -s tests -v
```
