#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p reports data
{
  echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] Running weekly SEO audit and growth plan..."
  python3 seo_bot.py weekly
} >> reports/cron.log 2>&1
