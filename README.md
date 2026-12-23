# EventScout

**EventScout** is an autonomous web application that continuously collects upcoming **hackathons, paper presentations, conferences, workshops, ideathons, and competitions** from five public event sources, highlights the **nearest event to your current location**, and presents a clean, grounded **summary of every event directly on the page**.

## Key Features

- **Autonomous Multi-Source Collection** (`backend/collector.py`):
  - Periodically polls five live public APIs/feeds in the background (default: every `60` minutes, configurable via `COLLECT_INTERVAL_MINUTES`), plus on-demand refresh via **Collect Events Now**.
  - Sources: **Unstop**, **Devfolio**, **Devpost**, **WikiCFP** (academic Calls for Papers & paper presentations), and **Confs.tech**.
  - Deduplicates cross-source and repeat listings inside SQLite (`data/events.db`).
- **Nearest-Event Location Engine** (`backend/geo.py`):
  - Uses browser GPS (`navigator.geolocation`), manual city/campus search (with cached OpenStreetMap Nominatim lookup + 140+ built-in Indian & global hub coordinates), or optional approximate IP detection.
  - Calculates great-circle distance (Haversine formula) and prominently spotlights the closest in-person/hybrid event on the hero banner and interactive **Leaflet** map.
  - Separates online/global events cleanly beneath nearby in-person listings.
- **Grounded Event Summaries** (`backend/summarizer.py`):
  - Strips HTML markup, filters out rule/boilerplate noise, and extracts a concise 2–3 sentence summary plus key detail pills for **every single event**.
- **Interactive UI** (`static/`):
  - Search, category tabs with live counts, attendance mode, radius (`≤ 50 km` to `≤ 1,500 km`), sort (`Nearest`, `Deadline`, `Popular`, `Recent`), source filter, local bookmarks, full brief slide-over drawer, Google Maps directions link, `.ics` calendar export, and an autonomous collector status drawer.

## Quick Start

```bash
cd /home/antigravity/eventscout
chmod +x start.sh
./start.sh
```

Then open `http://localhost:8000` in your browser.

### Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `PORT` | `8000` | HTTP server port |
| `COLLECT_INTERVAL_MINUTES` | `60` | Autonomous background sync interval (min `15`) |
| `EVENTSCOUT_DB_PATH` | `data/events.db` | Path to SQLite database |

## API Endpoints

- `GET /api/events?lat=&lng=&category=&mode=&source=&q=&sort=&max_distance_km=` — returns `nearest_event`, filtered/sorted `events` with `distance_km` and `summary`, and category/mode/source counts.
- `GET /api/events/{id}` — full event brief with distance and highlights.
- `GET /api/geocode?q=...` — resolve any city or campus name to coordinates.
- `GET /api/cities` — preset city coordinates for quick switching.
- `GET /api/detect-location` — optional approximate IP location lookup.
- `GET /api/status` — autonomous collector status, next scheduled sync, per-source health, and recent runs.
- `POST /api/collect` — trigger an immediate background autonomous collection run.

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```

## Deploying to Cloudflare Pages

EventScout ships with a dual-mode frontend (`static/app.js`) that works both against the local FastAPI backend and as a zero-server static site on **Cloudflare Pages**, powered by a scheduled **GitHub Actions** workflow ([`.github/workflows/collect-events.yml`](.github/workflows/collect-events.yml)) that autonomously refreshes `static/data/*.json` every 6 hours.

- **Option 1 — Git integration (recommended, auto-deploys on every refresh):**
  1. In the Cloudflare Dashboard, go to **Workers & Pages → Create → Pages → Connect to Git** and select `Nithish34/eventscout`.
  2. Set **Framework preset** to `None`, **Build command** to `python3 scripts/build_pages.py`, and **Build output directory** to `dist`.
  3. Click **Save and Deploy**. Every 6 hours, GitHub Actions updates `static/data/*.json` on `main` and Cloudflare Pages redeploys automatically.
- **Option 2 — Wrangler CLI:**
  ```bash
  python3 scripts/build_pages.py
  npx wrangler pages deploy dist --project-name=eventscout
  ```

