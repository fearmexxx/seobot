# VBE Event Agency — Upgrade Path (`v2.0`)

This document lays out the 3-phase roadmap turning `fearmexxx/seobot` from a basic HTML crawler into an automated white-hat SEO, keyword discovery, and organic traffic operating system for **https://www.vbe.com.vn**.

---

## Phase 1 — Built & Active Now *(Zero Secrets Required)*

Runs automatically on GitHub Actions every day (`09:00 Asia/Ho_Chi_Minh`) and every Monday (`09:30 Asia/Ho_Chi_Minh`).

| Capability | What it does | Output |
|---|---|---|
| **Contextual Internal Link Graph** | Strips `<header>`, `<nav>`, and `<footer>` links to measure true editorial link equity and list exact `blog/work → service/contact` links & anchor text to add. | `reports/latest-internal-links.md` |
| **Google Autocomplete Keyword Discovery** | Queries `gl=vn` autocomplete suggestions for 16 EN/VI seeds, filters irrelevant/job terms, tags `commercial` vs `informational` intent, and flags `untapped` gaps. | `reports/latest-keywords.md` |
| **Keyword Cannibalization Detector** | Flags non-hub pages competing in both `<title>` and `<h1>` for the same keyword or sharing ≥78% title overlap. | `reports/latest-keywords.md` |
| **Deep Schema & OG Image Checks** | Validates required fields inside `Article`, `Service`, `ProfessionalService`, `FAQPage`, and `BreadcrumbList` JSON-LD blocks, plus HEAD-checks all unique `og:image` URLs. | `reports/latest-daily.md` |
| **Sitemap Diff & Content Fingerprinting** | Tracks every page's `lastmod` and SHA-256 content fingerprint in SQLite (`sitemap_snapshots`) to detect added, updated, or removed URLs automatically. | `reports/latest-daily.md` |
| **Seasonal Content & Distribution Pack** | Plans 6–8 weeks ahead of Vietnam B2B event peaks, outputs top 3 bilingual article briefs, plus ready-to-post LinkedIn (EN), Facebook (VI), and Google Business Profile drafts with UTM links. | `reports/latest-content-calendar.md` |
| **GitHub Step Summary & Rolling Issues** | Posts a clean summary table to every Actions run, maintains one rolling **Weekly Digest** issue (`seo-digest`), and only opens/updates a **Regression Alert** issue (`seo-alert`) on daily drops. | GitHub Actions & Issues |

---

## Phase 2 — Built & Ready to Flip On *(Plug-and-Play Secrets)*

All integration code is already implemented in `seobot/`. Add any of the GitHub Repository Secrets below under **Settings → Secrets and variables → Actions** and the next run activates it automatically.

### 1. Google PageSpeed Insights (Core Web Vitals) — ~2 min
- Secret: `PAGESPEED_API_KEY`
- How to get it: In Google Cloud Console, enable **PageSpeed Insights API** and create a free API key.
- Result: Weekly Mobile & Desktop Performance, SEO, Accessibility, LCP, CLS, TBT, and top opportunity audits for your 7 money pages (`/`, `/vi`, `/services`, `/vi/dich-vu`, `/contact`, `/vi/lien-he`, `/calculator`).

### 2. Google Search Console API (Real Rankings, Clicks & CTR) — ~3 min
- Secrets:
  - `GSC_SERVICE_ACCOUNT_JSON` (full raw JSON key of a service account)
  - `GSC_SITE_URL` (e.g., `sc-domain:vbe.com.vn` or `https://www.vbe.com.vn/`)
- Setup:
  1. Enable **Google Search Console API** in Google Cloud Console and create a Service Account JSON key.
  2. In Search Console → **Settings → Users and permissions**, add the service account email as **Restricted (Read-only)**.
  3. Paste the JSON contents into `GSC_SERVICE_ACCOUNT_JSON`.
- Result: Real 28-day vs prior 28-day clicks/impressions/CTR/position, **striking-distance queries (pos 4.5–20)**, **low-CTR Page 1 title rewrite queue**, **real query cannibalization**, and **auto-discovered queries** feeding the seasonal content briefs.

### 3. IndexNow Auto-Submission (Instant Bing / Copilot / Yandex Indexing) — ~2 min
- Secret: `INDEXNOW_KEY`
- Setup:
  1. Generate a 32-character hex key (e.g. `openssl rand -hex 16`).
  2. Host that exact key text at `https://www.vbe.com.vn/<key>.txt`.
  3. Save the key in the `INDEXNOW_KEY` GitHub Secret.
- Result: Every daily/weekly run automatically submits **only newly added or updated URLs** to `api.indexnow.org`.

### 4. Instant Telegram / Webhook Alerts — ~1 min
- Secrets:
  - Telegram: `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`
  - Or generic webhook (Slack / Discord / Zapier / n8n / Make): `ALERT_WEBHOOK_URL`
- Result: Pushes weekly digests and instant daily regression alerts straight to your phone/team chat.

---

## Phase 3 — Direct Fixes on `www.vbe.com.vn` Website Repo *(Highest Ranking ROI)*

Once you connect the `vbe.com.vn` Next.js repository, apply these 4 fixes in order:

1. **Fix `<html lang="vi-VN">` across all 61 `/vi/*` pages:** Currently every Vietnamese URL serves `<html lang="en-VN">`. Setting `lang="vi-VN"` on the Vietnamese layout is a clean technical signal for Vietnam SERPs.
2. **Expand short meta descriptions on 26 pages:** Prioritize `/blog`, `/work`, `/services/brand-activation`, `/services/year-end-party`, `/services/product-launch-events`, `/services/livestream-hybrid-events`, and `/vi/dich-vu/to-chuc-gala-dinner` to 130–155 characters with clear value props + CTA.
3. **Add JSON-LD schema & copy to `/calculator` (and expand `/contact`):** Add `WebApplication` + `FAQPage` schema and ~150–200 words of helpful pricing guidance on `/calculator`.
4. **Ship weekly content + contextual internal links:** Work through the top untapped EN/VI briefs in `reports/latest-content-calendar.md`, apply the body links listed in `reports/latest-internal-links.md`, and trim the 47 blog `<title>` tags slightly over 65 characters.
