# gsc-data

Daily Google Search Console data for mathlogicgames.com, pulled by
GitHub Actions so it can be analysed without manual CSV exports.

Before recommending or after posting any backlink, follow
[BACKLINK_CHECKLIST.md](BACKLINK_CHECKLIST.md): check the exact page type
the link will live on, look for new-account gating, and confirm the
public URL with `check-rel.yml`.

## How it works

`.github/workflows/fetch.yml` runs `scripts/fetch_gsc.py` every day at
03:17 UTC (and on demand from the Actions tab). The script signs in with
the service account stored in the `GSC_SERVICE_ACCOUNT_JSON` repository
secret, downloads the Search Console performance report and commits any
changes under `data/`.

- First run: downloads the full 16 months Search Console keeps.
- Later runs: re-download the last 10 days, replacing what was stored.
- Only finalized data is fetched, so the newest 2–3 days show up later.
- Dates follow Search Console (Pacific Time). Search type: web.
- Mondays (and manual runs with **inspect** ticked) also run
  `scripts/inspect_index.py`, which checks every sitemap URL with the
  URL Inspection API (quota: 2,000 URLs a day).

## Data

| File | One row per |
|---|---|
| `data/totals.csv` | day (whole site) |
| `data/pages/YYYY-MM.csv` | day + page |
| `data/queries/YYYY-MM.csv` | day + query + page |
| `data/countries/YYYY-MM.csv` | day + country |
| `data/devices/YYYY-MM.csv` | day + device |
| `data/sitemaps.json` | submitted sitemap |
| `data/index/status.csv` | sitemap URL: index verdict, coverage state, last crawl, canonicals (latest check) |
| `data/index/summary.csv` | check date + page type + coverage state: URL count |
| `data/ga4/totals.csv` | day: users, sessions, engaged sessions, page views, engagement time |
| `data/ga4/pages/YYYY-MM.csv` | day + page path |
| `data/ga4/landing/YYYY-MM.csv` | day + landing page |
| `data/ga4/channels/YYYY-MM.csv` | day + channel group + source |
| `data/ga4/events/YYYY-MM.csv` | day + event name |
| `data/ga4/game_events/YYYY-MM.csv` | day + play event (game_start, game_play_60s, game_play_300s) + page |

Every CSV has `clicks`, `impressions`, `ctr` and `position` columns.
Search Console hides rare (anonymized) queries, so the query table adds
up to less than the page and totals tables.

## Setup

1. Google Cloud: enable the **Google Search Console API**, create a
   service account and a JSON key for it.
2. Search Console → Settings → Users and permissions: add the service
   account's email with **Restricted** permission.
3. This repo → Settings → Secrets and variables → Actions: add the key
   file's contents as the secret `GSC_SERVICE_ACCOUNT_JSON`.
4. GA4 (optional): give the same service account Viewer access in GA4 >
   Admin > Property access management and enable the Google Analytics
   Data API (plus the Admin API, or set the repository variable
   `GA4_PROPERTY` to the numeric property ID).
5. Optional: add the repository variable `GSC_SITE` (for example
   `sc-domain:mathlogicgames.com`) to pick a property explicitly.

## Manual run

Actions → *Fetch Search Console data* → *Run workflow*. Tick **backfill**
to re-download the full history.

## Second site: idlecookie.com

`.github/workflows/fetch-idlecookie.yml` runs the same `scripts/fetch_gsc.py`
daily at 03:37 UTC with `GSC_SITE_HINT=idlecookie.com` and
`GSC_DATA_DIR=data-idlecookie`, so idlecookie.com files live in
`data-idlecookie/` (same layout as `data/`: `totals.csv`, `pages/`,
`queries/`, `countries/`, `devices/`, `sitemaps.json`, and on every
run, `index/status.csv`, `index/summary.csv` and `index/changes.csv` (pages
whose index state changed) from the URL Inspection API). Before the first run,
add the service account's `client_email` as a user (Restricted) on the
idlecookie.com Search Console property. The repository variable
`IDLECOOKIE_GSC_SITE` can name the exact property.

`scripts/fetch_gsc_ai.py` adds `data-idlecookie/ai/`: clicks and impressions
from Google's generative AI features (already included in the overall
figures) per day, page and device, plus `ai/fresh.csv`, the last 10 days
overall vs AI including unfinished days. `ai/hourly.csv` (per hour and
page) and `ai/fresh_queries.csv` cover the same 10 days. The API gives no queries or
position for this scope.

`fetch-idlecookie.yml` also downloads the idlecookie.com GA4 property
(`properties/568849589`, service account needs Viewer access) into
`data-idlecookie/ga4/`, same layout as `data/ga4/` (daily totals with
`userEngagementDuration`, per page, landing pages, channels, events,
`game_*` events per page).
