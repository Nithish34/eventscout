# EventScout

**EventScout** is an autonomous web application that continuously collects upcoming **hackathons, paper presentations, conferences, workshops, meetups, CTFs, ideathons, case challenges, fellowships, and competitions** from **22 public event sources** in parallel, highlights the **nearest event to your current location**, and presents a clean, grounded **summary of every event directly on the page**.

- **Live site:** [eventscout.nithishramesh634.workers.dev](https://eventscout.nithishramesh634.workers.dev)
- **Auto-refresh:** [GitHub Actions — Autonomous Event Collection](https://github.com/Nithish34/eventscout/actions/workflows/collect-events.yml) (runs every 6 hours)
- **Subscriptions:** [RSS Feed (`/feeds/all.xml`)](https://eventscout.nithishramesh634.workers.dev/feeds/all.xml) · [Calendar (`/calendars/all.ics`)](https://eventscout.nithishramesh634.workers.dev/calendars/all.ics) · [India Calendar (`/calendars/india.ics`)](https://eventscout.nithishramesh634.workers.dev/calendars/india.ics)

## Key Features

- **Parallel 22-Source Collection** ([`backend/collector.py`](backend/collector.py) + [`backend/collectors_extra.py`](backend/collectors_extra.py)):
  - **Hackathons & Builders:** Unstop, Devfolio, Devpost, MLH, HackerEarth, Hack Club (exact coordinates).
  - **Meetups & Communities:** Luma (`api2.luma.com` paginated hubs), GDG, CNCF, Dev.events, FOSS United (Atom RSS), Meetup (India tech hubs JSON-LD).
  - **Paper Presentations & Academic CFPs:** CCF-Deadlines (`allconf.yml` YAML), EasyChair Smart CFP (HTML table), WikiCFP, KnowAFest (India college symposiums & CFPs RSS).
  - **Conferences, CTFs & Competitive Programming:** Confs.tech (`30` topic feeds), CTFtime (JSON API), Codeforces, CodeChef, LeetCode (GraphQL), AtCoder.
  - Runs concurrently (`ThreadPoolExecutor`), canonicalizes country & metro aliases, merges cross-source duplicates into `also_listed_on`, and prunes expired listings automatically.
- **Nearest-Event Location Engine** ([`backend/geo.py`](backend/geo.py)):
  - Uses browser GPS, manual city/campus search (160+ built-in Indian & global hubs + cached OpenStreetMap Nominatim lookup), or optional approximate IP lookup.
  - Persists `data/geocode_cache.json` across GitHub Actions runs via `actions/cache@v4`.
- **Grounded Extractive Summaries & Outbound Feeds** ([`backend/summarizer.py`](backend/summarizer.py) + [`backend/feeds.py`](backend/feeds.py)):
  - Strips HTML/Markdown, penalizes deliverable/rule boilerplate, and emits concise summaries, structured highlights, `6` static RSS 2.0 XML feeds (`/feeds/*.xml`), `4` iCalendar subscriptions (`/calendars/*.ics`), and `static/data/changes.json`.
- **Rich Discovery UI & Offline PWA** ([`frontend/`](frontend/) — **React 19 + Vite 8 + Vanilla CSS**):
  - **Nearest Event Spotlight Hero** with compact interactive Leaflet map.
  - **Full-Screen Clustered Map View** (`List` / `Map` toggle using Leaflet MarkerCluster).
  - **11 Event Categories**, **Urgency Countdown Badges**, **Closing Soon / Free / Paid / Solo / Team / Source / Radius** filters, and `Also Listed` cross-source links inside the `Brief` drawer.
  - **Shareable Deep Links:** Location, filters, view mode, and open brief drawer sync to URL query params (`?city=...&cat=...&fee=free&view=map&event=...`).
  - **Fast Initial Load:** Splits full `raw_description` text into lazy-loaded `static/data/descriptions.json`, paginates cards (`24` local / `12` online + **Show more**), and serves immutable content-hashed Vite `/assets/*` bundles.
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
