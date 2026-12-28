# EventScout

**EventScout** is an autonomous web application that continuously collects upcoming **hackathons, paper presentations, conferences, workshops, ideathons, and technical competitions** from 12 public event sources, highlights the **nearest event to your current location**, and presents a clean, grounded **summary of every event directly on the page**.

- **Live site:** [eventscout.nithishramesh634.workers.dev](https://eventscout.nithishramesh634.workers.dev)
- **Auto-refresh:** [GitHub Actions — Autonomous Event Collection](https://github.com/Nithish34/eventscout/actions/workflows/collect-events.yml) (runs every 6 hours)

## Key Features

- **Autonomous Multi-Source Collection** ([`backend/collector.py`](backend/collector.py)):
  - Polls **Unstop** (multi-page hackathons, workshops, conferences, CFPs, ideathons, coding & robotics), **Devfolio** (100% open + upcoming), **Devpost** (India + early-stopped open-only pagination), **MLH** (2027 season), **HackerEarth**, **Luma** (`api2.luma.com` paginated discover across 10 India geo hubs + `ai`/`tech`/`crypto`/`new-delhi` feeds, optional `EVENTSCOUT_LUMA_CALENDARS`, recurrence dedup & venue coordinates), **Dev.events** (India JSON-LD), **GDG** (up to 60 deduped chapters from latest 200), **CNCF**, **Codeforces** (all upcoming contests), **WikiCFP** (15/feed, up to 52 academic CFP detail pages fetched concurrently with 6 workers), and **Confs.tech** (all India + up to 15 global per topic).
  - Parses both date ranges and single-day Devpost events, prunes expired listings automatically, filters non-technical spam, and deduplicates across sources in SQLite.
- **Nearest-Event Location Engine** ([`backend/geo.py`](backend/geo.py)):
  - Uses browser GPS, manual city/campus search (160+ built-in Indian & global hubs + cached OpenStreetMap Nominatim lookup), or optional approximate IP lookup.
  - Persists `data/geocode_cache.json` across GitHub Actions runs via `actions/cache@v4`.
- **Grounded Extractive Summaries** ([`backend/summarizer.py`](backend/summarizer.py)):
  - Strips HTML and Markdown (`###`, `**`, links), penalizes rule/boilerplate text, and writes concise summaries plus structured highlights and `eligibility` tags.
- **Rich Discovery UI & Offline PWA** ([`frontend/`](frontend/) — **React 19 + Vite 8 + Vanilla CSS**):
  - **Nearest Event Spotlight Hero** with compact interactive Leaflet map.
  - **Full-Screen Clustered Map View** (`List` / `Map` toggle using Leaflet MarkerCluster).
  - **Urgency Countdown Badges** (`Today`, `1d left`, `3d left`, etc.) + **Closing Soon**, **Free / Paid**, **Solo / Team**, category, mode, radius, source, and saved bookmark filters.
  - **Shareable Deep Links:** Location, filters, view mode, and open brief drawer sync to URL query params (`?city=...&cat=...&fee=free&view=map&event=...`).
  - **Fast Initial Load:** Splits full `raw_description` text into lazy-loaded `static/data/descriptions.json` (nearly halving `events.json` download size), paginates cards (`24` local / `12` online + **Show more**), and serves immutable content-hashed Vite `/assets/*` bundles.
  - **Installable PWA:** Includes `manifest.json` and offline-capable service worker (`sw.js` v4).
  - **Mobile-first polish:** Verified down to `360×740` and `390×844` with `40–44px` touch targets and `16px` zoom-safe inputs.

## Quick Start (Local Development)

```bash
# 1. Build the React frontend & start FastAPI backend
npm --prefix frontend run build
./start.sh

# Optional: run Vite dev server with hot reload (proxies /api & /static/data to :8000)
npm --prefix frontend run dev
```

### Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `PORT` | `8000` | HTTP server port |
| `COLLECT_INTERVAL_MINUTES` | `60` | Autonomous background sync interval (min `15`) |
| `EVENTSCOUT_DB_PATH` | `data/events.db` | Path to SQLite database |

## Cloudflare Workers Static Assets Deployment

EventScout ships with a dual-mode React frontend ([`frontend/src/services/api.js`](frontend/src/services/api.js)) that runs against FastAPI locally and serves pure static edge snapshots on Cloudflare Workers Static Assets ([`wrangler.toml`](wrangler.toml) with `[assets] directory = "./dist"`).

- **Build command:** `python3 scripts/build_pages.py` (builds `frontend/` via Vite and combines with `static/data/` into `dist/`)
- **Data-only CI command:** `python3 scripts/build_pages.py --collect` (runs in GitHub Actions without Node setup)
- **Deploy command:** `npx wrangler deploy`
- **Snapshot layout (`static/data/`):**
  - `events.json` — slim event listings + summaries + coordinates + `eligibility` (no `raw_description`)
  - `descriptions.json` — full source descriptions lazy-loaded on **Brief** click
  - `cities.json` — preset cities & coordinate lookup index
  - `status.json` — latest collector run telemetry, source counts, and workflow link

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```
