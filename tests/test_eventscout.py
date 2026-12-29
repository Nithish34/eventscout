"""Automated verification suite for EventScout."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Use an isolated temporary DB for unit tests
_tmp_dir = tempfile.TemporaryDirectory()
os.environ["EVENTSCOUT_DB_PATH"] = str(Path(_tmp_dir.name) / "test_events.db")
os.environ["EVENTSCOUT_DISABLE_SCHEDULER"] = "1"

from backend.collector import classify_category  # noqa: E402
from backend.db import get_connection, init_db, upsert_event  # noqa: E402
from backend.geo import haversine_km, resolve_event_coordinates, resolve_user_query  # noqa: E402
from backend.main import get_event_detail, get_status, list_events  # noqa: E402
from backend.summarizer import build_summary, strip_html  # noqa: E402


class TestGeoEngine(unittest.TestCase):
    def test_haversine_accuracy(self):
        # Same point = 0 km
        self.assertAlmostEqual(haversine_km(12.9716, 77.5946, 12.9716, 77.5946), 0.0, places=3)
        # Bengaluru <-> Chennai ~290 km straight-line
        d = haversine_km(12.9716, 77.5946, 13.0827, 80.2707)
        self.assertTrue(280 < d < 305, f"Unexpected Bengaluru-Chennai distance: {d}")

    def test_resolve_india_and_dotted_countries(self):
        lat, lng, prec = resolve_event_coordinates(city="Coimbatore", country="India", mode="offline")
        self.assertEqual(prec, "city")
        self.assertAlmostEqual(lat, 11.0168, places=2)

        lat2, lng2, prec2 = resolve_event_coordinates(
            city="Santa Clara, CA", country="U.S.A.", raw_location="Santa Clara, CA, U.S.A.", mode="offline"
        )
        self.assertEqual(prec2, "city")
        self.assertIsNotNone(lat2)

        res = resolve_user_query("IIT Madras")
        self.assertIsNotNone(res)
        self.assertAlmostEqual(res["latitude"], 12.9915, places=2)


class TestSummarizer(unittest.TestCase):
    def test_strips_html_and_avoids_prohibition_boilerplate(self):
        raw = """
        <p>Prohibited Actions: submitting pre-existing projects, re-skinned past hackathon submissions, or proprietary code.</p>
        <p>HackIndia 2027 is a national 24-hour in-person hackathon bringing together student developers to build AI and cybersecurity prototypes.</p>
        """
        summary = build_summary(
            title="HackIndia 2027",
            category="hackathon",
            mode="offline",
            raw_text=raw,
            location_display="Mumbai, India",
        )
        self.assertNotIn("<", summary)
        self.assertNotIn("Prohibited Actions", summary)
        self.assertIn("24-hour", summary)

    def test_metadata_fallback_when_description_empty(self):
        summary = build_summary(
            title="ICAI 2027",
            category="paper_presentation",
            mode="offline",
            raw_text="",
            organizer="IEEE Chapter",
            location_display="Hyderabad, India",
            date_display="Mar 10–12, 2027",
            themes=["Artificial Intelligence", "NLP"],
        )
        self.assertTrue(len(summary) > 50)
        self.assertIn("ICAI 2027", summary)
        self.assertIn("Hyderabad", summary)

    def test_strip_html_entities(self):
        self.assertEqual(strip_html("<p>AI &amp; ML &mdash; Workshop</p>"), "AI & ML — Workshop")


class TestClassifier(unittest.TestCase):
    def test_categories(self):
        self.assertEqual(classify_category("National Paper Presentation 2027"), "paper_presentation")
        self.assertEqual(classify_category("Prometeo Poster Presentation"), "paper_presentation")
        self.assertEqual(classify_category("Smart Campus Ideathon"), "ideathon")
        self.assertEqual(classify_category("Vertex Innovate 2027 Hackathon"), "hackathon")
        self.assertEqual(classify_category("Hands-on Cloud Security Workshop"), "workshop")
        self.assertEqual(classify_category("GIDS Developer Summit"), "conference")
        self.assertEqual(classify_category("AI Builders Meetup Bengaluru"), "meetup")
        self.assertEqual(classify_category("Founder Demo Day & Networking Night"), "meetup")
        self.assertEqual(classify_category("Nullcon Jeopardy CTF 2027"), "ctf")
        self.assertEqual(classify_category("Capture The Flag Cybersecurity Contest"), "ctf")
        self.assertEqual(classify_category("Product Case Study Challenge 2027"), "case_challenge")
        self.assertEqual(classify_category("National Strategy Case Competition"), "case_challenge")
        self.assertEqual(classify_category("Open Source Research Fellowship 2027"), "fellowship")
        self.assertEqual(classify_category("Women in Tech Scholarship Program"), "fellowship")
        # Ensure word boundary avoids false substring match on 'ctf'
        self.assertEqual(classify_category("Factfinders Coding Contest"), "competition")


class TestDatabaseAndAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        conn = get_connection()
        sample_events = [
            {
                "external_key": "unstop:1",
                "fingerprint": "chennaihack|chennai",
                "source": "unstop",
                "title": "Chennai AI Hack 2027",
                "category": "hackathon",
                "mode": "offline",
                "summary": "A 24-hour in-person AI hackathon hosted in Chennai for student builders.",
                "raw_description": "Full details for Chennai AI Hack 2027.",
                "highlights": ["In-person attendance", "Prize: ₹1,00,000"],
                "organizer": "IIT Madras Club",
                "venue": "IIT Madras",
                "city": "Chennai",
                "state": "Tamil Nadu",
                "country": "India",
                "location_display": "Chennai, Tamil Nadu, India",
                "latitude": 12.9915,
                "longitude": 80.2337,
                "geo_precision": "venue",
                "start_date": "2027-02-10",
                "end_date": "2027-02-11",
                "deadline_date": "2027-02-01",
                "date_display": "Feb 10–11, 2027",
                "prize_text": "₹1,00,000",
                "team_size": "2–4 members",
                "is_paid": False,
                "registrations_count": 210,
                "themes": ["AI", "Web"],
                "url": "https://example.com/chennai-hack",
                "image_url": "",
            },
            {
                "external_key": "wikicfp:2",
                "fingerprint": "punecfppaper|pune",
                "source": "wikicfp",
                "title": "Pune Research Paper Symposium 2027",
                "category": "paper_presentation",
                "mode": "offline",
                "summary": "Call for papers inviting original research manuscripts in machine learning and robotics.",
                "raw_description": "Call for papers inviting original research manuscripts.",
                "highlights": ["Call for Papers"],
                "organizer": "WikiCFP",
                "venue": "Pune, India",
                "city": "Pune",
                "state": "Maharashtra",
                "country": "India",
                "location_display": "Pune, Maharashtra, India",
                "latitude": 18.5204,
                "longitude": 73.8567,
                "geo_precision": "city",
                "start_date": "2027-03-12",
                "end_date": "2027-03-13",
                "deadline_date": "2027-01-20",
                "date_display": "Mar 12–13, 2027",
                "prize_text": "",
                "team_size": "Individual / Co-authors",
                "is_paid": None,
                "registrations_count": None,
                "themes": ["Machine Learning"],
                "url": "https://example.com/pune-cfp",
                "image_url": "",
            },
            {
                "external_key": "devpost:3",
                "fingerprint": "globalonlinehack|online",
                "source": "devpost",
                "title": "Global Web Hack",
                "category": "hackathon",
                "mode": "online",
                "summary": "Open virtual hackathon for web developers worldwide.",
                "raw_description": "Open virtual hackathon.",
                "highlights": ["Online participation"],
                "organizer": "Devpost Org",
                "venue": "",
                "city": "",
                "state": "",
                "country": "",
                "location_display": "Online · Global",
                "latitude": None,
                "longitude": None,
                "geo_precision": "online",
                "start_date": "2027-01-05",
                "end_date": "2027-01-15",
                "deadline_date": "2027-01-15",
                "date_display": "Jan 5–15, 2027",
                "prize_text": "$5,000",
                "team_size": "",
                "is_paid": False,
                "registrations_count": 400,
                "themes": ["Web"],
                "url": "https://example.com/online-hack",
                "image_url": "",
            },
        ]
        for ev in sample_events:
            res = upsert_event(conn, ev)
            assert res == "added"
        # Re-inserting same external key updates instead of duplicating
        dup_res = upsert_event(conn, sample_events[0])
        assert dup_res == "updated"
        conn.commit()
        conn.close()

    def test_nearest_changes_with_location(self):
        # From Chennai -> Chennai AI Hack must be nearest
        r1 = list_events(lat=13.0827, lng=80.2707, category="all", mode="all", source="all", fee="all", team="all", closing_soon=False, q="", sort="nearest", max_distance_km=None, include_online=True, limit=60, offset=0)
        self.assertEqual(r1["nearest_event"]["title"], "Chennai AI Hack 2027")
        self.assertLess(r1["nearest_event"]["distance_km"], 20.0)
        self.assertEqual(r1["total"], 3)

        # From Pune -> Pune Research Paper Symposium must be nearest
        r2 = list_events(lat=18.5204, lng=73.8567, category="all", mode="all", source="all", fee="all", team="all", closing_soon=False, q="", sort="nearest", max_distance_km=None, include_online=True, limit=60, offset=0)
        self.assertEqual(r2["nearest_event"]["title"], "Pune Research Paper Symposium 2027")
        self.assertAlmostEqual(r2["nearest_event"]["distance_km"], 0.0, places=1)

    def test_category_filter_and_summary_presence(self):
        r = list_events(lat=13.0827, lng=80.2707, category="paper_presentation", mode="all", source="all", fee="all", team="all", closing_soon=False, q="", sort="nearest", max_distance_km=None, include_online=True, limit=60, offset=0)
        self.assertEqual(r["total"], 1)
        ev = r["events"][0]
        self.assertEqual(ev["category"], "paper_presentation")
        self.assertTrue(len(ev["summary"]) > 20)

    def test_radius_filter(self):
        r = list_events(lat=13.0827, lng=80.2707, category="all", mode="all", source="all", fee="all", team="all", closing_soon=False, q="", sort="nearest", max_distance_km=50.0, include_online=False, limit=60, offset=0)
        self.assertEqual(r["total"], 1)
        self.assertEqual(r["events"][0]["city"], "Chennai")

    def test_fee_and_team_filters(self):
        r_free = list_events(lat=13.0827, lng=80.2707, category="all", mode="all", source="all", fee="free", team="all", closing_soon=False, q="", sort="nearest", max_distance_km=None, include_online=True, limit=60, offset=0)
        self.assertEqual(r_free["total"], 2)

        r_solo = list_events(lat=13.0827, lng=80.2707, category="all", mode="all", source="all", fee="all", team="solo", closing_soon=False, q="", sort="nearest", max_distance_km=None, include_online=True, limit=60, offset=0)
        self.assertEqual(r_solo["total"], 1)
        self.assertEqual(r_solo["events"][0]["city"], "Pune")

        r_team = list_events(lat=13.0827, lng=80.2707, category="all", mode="all", source="all", fee="all", team="team", closing_soon=False, q="", sort="nearest", max_distance_km=None, include_online=True, limit=60, offset=0)
        self.assertEqual(r_team["total"], 1)
        self.assertEqual(r_team["events"][0]["city"], "Chennai")

    def test_event_detail_and_status(self):
        ev = get_event_detail(1, lat=13.0827, lng=80.2707)
        self.assertEqual(ev["title"], "Chennai AI Hack 2027")

        st = get_status()
        self.assertEqual(st["total_events"], 3)


class TestV2Upgrades(unittest.TestCase):
    def test_devpost_single_day_parser(self):
        from backend.collector import _parse_devpost_period

        self.assertEqual(_parse_devpost_period("Oct 09, 2026"), ("2026-10-09", "2026-10-09"))
        self.assertEqual(_parse_devpost_period("Feb 06, 2027"), ("2027-02-06", "2027-02-06"))
        self.assertEqual(_parse_devpost_period("Dec 22 - 28, 2026"), ("2026-12-22", "2026-12-28"))

    def test_expanded_geocoder_hubs(self):
        for place in ("Haikou, China", "Xi'an, China", "Charlottesville, VA, USA", "Drexel University", "Saylani IT Training"):
            lat, lng, prec = resolve_event_coordinates(raw_location=place, mode="offline")
            self.assertEqual(prec, "city", f"Expected city precision for {place}, got {prec}")
            self.assertIsNotNone(lat)
            self.assertIsNotNone(lng)

    def test_geocode_cache_roundtrip_and_prune(self):
        from backend.db import export_geocode_cache, import_geocode_cache, prune_expired_events, set_cached_geocode

        with tempfile.TemporaryDirectory() as td:
            dbp = Path(td) / "rt.db"
            init_db(dbp)
            conn = get_connection(dbp)
            try:
                set_cached_geocode(conn, "mytesttown", "My Test Town", 11.1, 77.2, "city")
                exported = export_geocode_cache(conn)
                self.assertIn("mytesttown", exported)

                # Seed into fresh DB
                dbp2 = Path(td) / "rt2.db"
                init_db(dbp2)
                conn2 = get_connection(dbp2)
                try:
                    n = import_geocode_cache(conn2, exported)
                    self.assertEqual(n, 1)
                    self.assertIn("mytesttown", export_geocode_cache(conn2))
                finally:
                    conn2.close()

                # Expired pruning test
                upsert_event(
                    conn,
                    {
                        "external_key": "test:old",
                        "fingerprint": "old|city",
                        "source": "devpost",
                        "title": "Old Hack",
                        "category": "hackathon",
                        "mode": "offline",
                        "summary": "Expired event for prune test.",
                        "url": "https://example.com/old",
                        "start_date": "2025-01-01",
                        "end_date": "2025-01-02",
                    },
                )
                conn.commit()
                pruned = prune_expired_events(conn, "2026-12-01")
                self.assertEqual(pruned, 1)
            finally:
                conn.close()


class TestExpandedCollectors(unittest.TestCase):
    def test_mlh_parser_extracts_events(self):
        import json
        from unittest.mock import patch
        from backend.collector import collect_mlh

        fake_page = {
            "props": {
                "upcomingEvents": [
                    {
                        "id": "mlh-1",
                        "slug": "hack-test",
                        "name": "HackTest 2027",
                        "startsAt": "2027-02-15T10:00:00Z",
                        "endsAt": "2027-02-16T18:00:00Z",
                        "location": "Bengaluru, Karnataka, India",
                        "formatType": "physical",
                        "organizationName": "Test Uni",
                        "websiteUrl": "https://hacktest.example",
                    }
                ]
            }
        }
        html = f'<script data-page="app" type="application/json">{json.dumps(fake_page)}</script>'
        with patch("backend.collector._http_get_text", return_value=html):
            out = collect_mlh(conn=None, geocode_budget=[0])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["source"], "mlh")
        self.assertEqual(out[0]["external_key"], "mlh:mlh-1")
        self.assertEqual(out[0]["mode"], "offline")
        self.assertEqual(out[0]["url"], "https://hacktest.example")
        self.assertIsNotNone(out[0]["latitude"])

    def test_luma_filters_non_tech_and_preserves_venue_coords(self):
        from unittest.mock import patch
        from backend.collector import collect_luma

        fake_api = {
            "has_more": False,
            "next_cursor": None,
            "entries": [
                {
                    "api_id": "evt-tech-later",
                    "hosts": [{"name": "BLR AI", "bio_short": "Builders community"}],
                    "ticket_info": {"is_free": True},
                    "guest_count": 90,
                    "event": {
                        "name": "AI Agents Build Jam",
                        "recurrence_id": "rec-jam",
                        "start_at": "2027-02-27T05:00:00Z",
                        "end_at": "2027-02-27T11:00:00Z",
                        "location_type": "offline",
                        "url": "ai-jam-blr-2",
                        "coordinate": {"latitude": 12.9352, "longitude": 77.6245},
                        "geo_address_info": {"city": "Bengaluru", "region": "Karnataka", "country": "India"},
                    },
                },
                {
                    "api_id": "evt-tech",
                    "hosts": [{"name": "BLR AI", "bio_short": "Builders community"}],
                    "ticket_info": {"is_free": True},
                    "guest_count": 120,
                    "event": {
                        "name": "AI Agents Build Jam",
                        "recurrence_id": "rec-jam",
                        "start_at": "2027-02-20T05:00:00Z",
                        "end_at": "2027-02-20T11:00:00Z",
                        "location_type": "offline",
                        "url": "ai-jam-blr",
                        "coordinate": {"latitude": 12.9352, "longitude": 77.6245},
                        "geo_address_info": {"city": "Bengaluru", "region": "Karnataka", "country": "India"},
                    },
                },
                {
                    "api_id": "evt-agi",
                    "hosts": [{"name": "Collinear", "bio_short": ""}],
                    "ticket_info": {"is_free": True},
                    "event": {
                        "name": "The Road to AGI",
                        "start_at": "2027-02-22T05:00:00Z",
                        "location_type": "offline",
                        "url": "road-to-agi",
                        "geo_address_info": {"city": "Bengaluru", "country": "India"},
                    },
                },
                {
                    "api_id": "evt-noise",
                    "hosts": [{"name": "Run Club", "bio_short": "Weekend jogging trail"}],
                    "event": {
                        "name": "Sunday Morning Chai Walk",
                        "start_at": "2027-02-21T02:00:00Z",
                        "location_type": "offline",
                        "url": "chai-walk",
                    },
                },
            ],
        }

        def fake_get_json(url, timeout=12.0):
            if "latitude=12.9716" in url:
                return fake_api
            return {"has_more": False, "entries": []}

        with patch("backend.collector._http_get_json", side_effect=fake_get_json):
            out = collect_luma(conn=None, geocode_budget=[0])
        self.assertEqual(len(out), 2)
        titles = [e["title"] for e in out]
        self.assertIn("AI Agents Build Jam", titles)
        self.assertIn("The Road to AGI", titles)
        self.assertNotIn("Sunday Morning Chai Walk", titles)
        jam = [e for e in out if e["title"] == "AI Agents Build Jam"][0]
        self.assertEqual(jam["external_key"], "luma:evt-tech")
        self.assertEqual(jam["geo_precision"], "venue")
        self.assertAlmostEqual(jam["latitude"], 12.9352, places=3)
        self.assertFalse(jam["is_paid"])

    def test_dev_events_jsonld_education_event(self):
        import json
        from unittest.mock import patch
        from backend.collector import collect_dev_events

        ld = {
            "@type": "EducationEvent",
            "name": "PyConf India 2027",
            "startDate": "2027-03-01",
            "endDate": "2027-03-02",
            "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
            "url": "https://pyconf.example",
            "description": "Python developer conference in Hyderabad.",
            "location": {"name": "HICC", "address": {"addressLocality": "Hyderabad", "addressCountry": "IN"}},
        }
        html = f'<script type="application/ld+json">{json.dumps(ld)}</script>'
        with patch("backend.collector._http_get_text", return_value=html):
            out = collect_dev_events(conn=None, geocode_budget=[0])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["source"], "dev_events")
        self.assertEqual(out[0]["category"], "conference")
        self.assertIsNotNone(out[0]["latitude"])

    def test_hackerearth_bevy_and_codeforces(self):
        from unittest.mock import patch
        from backend.collector import collect_cncf, collect_codeforces, collect_gdg, collect_hackerearth

        he_payload = {
            "response": [
                {
                    "title": "Cloud AI Challenge",
                    "challenge_type": "Hackathon",
                    "status": "UPCOMING",
                    "start_utc_tz": "2027-01-10 00:00:00+00:00",
                    "end_utc_tz": "2027-01-25 00:00:00+00:00",
                    "url": "https://he.example/cloud-ai",
                    "description": "Build cloud-native AI solutions.",
                },
                {
                    "title": "Old Challenge",
                    "status": "PREVIOUS",
                    "url": "https://he.example/old",
                },
            ]
        }
        with patch("backend.collector._http_get_json", return_value=he_payload):
            he_out = collect_hackerearth(conn=None, geocode_budget=[0])
        self.assertEqual(len(he_out), 1)
        self.assertEqual(he_out[0]["source"], "hackerearth")

        bevy_payload = {
            "results": [
                {
                    "id": 43,
                    "title": "GDG Cloud Summit Bengaluru February 2027",
                    "start_date": "2027-02-05T09:00:00Z",
                    "end_date": "2027-02-05T17:00:00Z",
                    "url": "https://gdg.example/43",
                    "is_virtual": False,
                    "description_short": "Developer cloud talks and hands-on labs.",
                    "chapter": {"city": "Bengaluru", "country_name": "India", "title": "GDG Cloud Bengaluru"},
                },
                {
                    "id": 42,
                    "title": "GDG Cloud Summit Bengaluru January 2027",
                    "start_date": "2027-01-05T09:00:00Z",
                    "end_date": "2027-01-05T17:00:00Z",
                    "url": "https://gdg.example/42",
                    "is_virtual": False,
                    "description_short": "Developer cloud talks and hands-on labs.",
                    "chapter": {"city": "Bengaluru", "country_name": "India", "title": "GDG Cloud Bengaluru"},
                },
            ]
        }
        with patch("backend.collector._http_get_json", return_value=bevy_payload):
            gdg_out = collect_gdg(conn=None, geocode_budget=[0])
            cncf_out = collect_cncf(conn=None, geocode_budget=[0])
        self.assertEqual(len(gdg_out), 1)
        self.assertEqual(gdg_out[0]["external_key"], "gdg:42")
        self.assertEqual(gdg_out[0]["source"], "gdg")
        self.assertEqual(cncf_out[0]["source"], "cncf")
        self.assertIsNotNone(gdg_out[0]["latitude"])

        cf_payload = {
            "result": [
                {"id": 9999, "name": "Codeforces Round 999 (Div. 3)", "type": "CF", "phase": "BEFORE", "durationSeconds": 7200, "startTimeSeconds": 1800000000},
                {"id": 1000, "name": "Old Round", "type": "CF", "phase": "FINISHED", "durationSeconds": 7200, "startTimeSeconds": 1600000000},
            ]
        }
        with patch("backend.collector._http_get_json", return_value=cf_payload):
            cf_out = collect_codeforces(conn=None, geocode_budget=[0])
        self.assertEqual(len(cf_out), 1)
        self.assertEqual(cf_out[0]["source"], "codeforces")
        self.assertEqual(cf_out[0]["category"], "competition")
        self.assertEqual(cf_out[0]["team_size"], "Individual")
        self.assertTrue(cf_out[0]["summary"].startswith("Codeforces Round 999 (Div. 3)"))


class TestFreshnessAndCaching(unittest.TestCase):
    def test_sw_v4_and_network_first_policy(self):
        root = Path(__file__).resolve().parent.parent
        sw = (root / "frontend" / "public" / "sw.js").read_text(encoding="utf-8")
        self.assertIn("eventscout-shell-v4", sw)
        self.assertIn("eventscout-data-v4", sw)
        self.assertIn("cache: fetchMode", sw)
        self.assertIn('"reload"', sw)
        self.assertIn('"no-cache"', sw)
        self.assertIn("networkFirst(req, DATA_CACHE)", sw)
        self.assertIn("networkFirst(req, SHELL_CACHE", sw)
        self.assertIn('"/assets/"', sw)

    def test_app_avoids_no_store_on_static_snapshots(self):
        root = Path(__file__).resolve().parent.parent
        api_js = (root / "frontend" / "src" / "services" / "api.js").read_text(encoding="utf-8")
        main_jsx = (root / "frontend" / "src" / "main.jsx").read_text(encoding="utf-8")
        self.assertNotIn('events.json", forceReload ? { cache: "no-store" }', api_js)
        self.assertNotIn('status.json", forceReload ? { cache: "no-store" }', api_js)
        self.assertIn('cache: forceReload ? "reload" : "no-cache"', api_js)
        self.assertIn('updateViaCache: "none"', main_jsx)
        self.assertIn("reg.update()", main_jsx)

    def test_built_headers_revalidate_data_and_bundle(self):
        from unittest.mock import patch
        import scripts.build_pages as bp

        with tempfile.TemporaryDirectory() as td:
            tmp_dist = Path(td) / "dist"
            tmp_data = Path(td) / "static_data"
            with patch.object(bp, "DIST_DIR", tmp_dist), patch.object(bp, "STATIC_DATA_DIR", tmp_data):
                bp.export_static_data(build_frontend=False)
            headers = (tmp_dist / "_headers").read_text(encoding="utf-8")

        for route in ("/static/data/*.json", "/assets/*", "/sw.js", "/index.html"):
            self.assertIn(route, headers)
        self.assertIn("immutable", headers)
        self.assertNotIn("max-age=300", headers)


class TestDataAccuracyGuards(unittest.TestCase):
    def test_reconcile_fee_catches_vertex_and_preserves_free(self):
        from backend.collector import _reconcile_fee_and_text

        vertex_desc = (
            "Prizes and benefits\n\nPrize pool: ₹30,000\n\n"
            "Registration fee\n\nSNMV students: ₹149\n\nStudents from other colleges: ₹199\n\nRegister"
        )
        paid, note = _reconcile_fee_and_text(vertex_desc, False)
        self.assertTrue(paid)
        self.assertEqual(note, "₹149–₹199")

        paid2, note2 = _reconcile_fee_and_text("Entry Fee: ₹200 per team\nPrize Pool: ₹3,000", False)
        self.assertTrue(paid2)
        self.assertEqual(note2, "₹200 per team")

        paid3, note3 = _reconcile_fee_and_text("You must pay the applicable registration fee.", False)
        self.assertTrue(paid3)
        self.assertEqual(note3, "See official page")

        paid4, note4 = _reconcile_fee_and_text("Registration Fee: Free\nPrize Pool: ₹15,000", False)
        self.assertFalse(paid4)
        self.assertEqual(note4, "")

    def test_extract_prize_and_mode_and_dates(self):
        from backend.collector import (
            _extract_prize_from_text,
            _parse_iso_date,
            _reconcile_mode,
            _sanitize_dates,
        )

        self.assertEqual(_extract_prize_from_text("Prize pool: ₹30,000"), "₹30,000")
        self.assertEqual(_extract_prize_from_text("Prize Pool: ₹1,500\n\nMode: Offline"), "₹1,500")
        self.assertEqual(_extract_prize_from_text("PRIZE POOL WORTH ₹16 L"), "₹16 L")
        self.assertEqual(_reconcile_mode("online", "Venue: CC Lab\nMode: Offline"), "offline")
        self.assertEqual(_reconcile_mode("online", "Online Prelims + Offline Final Round"), "hybrid")
        self.assertEqual(_reconcile_mode("offline", "Mode: Online\nDuration: 45 Minutes"), "online")
        self.assertEqual(_parse_iso_date("2027-01-08T00:00:00+05:30"), "2027-01-08")
        self.assertEqual(_sanitize_dates("2026-12-28", "2026-12-29", "2027-01-05"), ("2026-12-28", "2026-12-29", "2026-12-29"))

    def test_summarizer_dotnet_spacing_and_highlights_format(self):
        from backend.summarizer import build_highlights, build_summary

        s = build_summary(
            title=".NET Conf 2026 Amravati",
            category="conference",
            mode="offline",
            raw_text=".NET conference in Amravati, India",
            location_display="Amravati, India",
        )
        self.assertNotIn("..NET", s)

        hl = build_highlights(
            mode="offline",
            deadline_date="2027-01-07",
            prize_text="₹30,000",
            is_paid=True,
            fee_note="₹149–₹199",
        )
        self.assertIn("Fee: ₹149–₹199", hl)
        self.assertIn("Deadline: Jan 07, 2027", hl)
        self.assertIn("Prize: ₹30,000", hl)
        self.assertNotIn("Free registration", hl)


class TestCoveragePagination(unittest.TestCase):
    def test_unstop_pagination_stops_at_last_page(self):
        from unittest.mock import patch
        from backend.collector import collect_unstop

        called_pages = []

        def fake_unstop(url, timeout=14.0):
            if "opportunity=hackathons" in url:
                import urllib.parse
                qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
                pg = int(qs.get("page", ["1"])[0])
                called_pages.append(pg)
                return {
                    "data": {
                        "last_page": 2,
                        "data": [
                            {
                                "id": 100 + pg,
                                "title": f"Test Hackathon Page {pg}",
                                "region": "online",
                                "start_date": "2027-02-10",
                                "end_date": "2027-02-12",
                                "public_url": f"hack-{pg}",
                            }
                        ],
                    }
                }
            return {"data": {"last_page": 1, "data": []}}

        with patch("backend.collector._http_get_json", side_effect=fake_unstop):
            out = collect_unstop(conn=None, geocode_budget=[0])
        self.assertEqual(called_pages, [1, 2])
        self.assertEqual(len(out), 2)

    def test_devpost_early_stops_on_ended_page(self):
        from unittest.mock import patch
        from backend.collector import collect_devpost

        calls = []

        def fake_devpost(url, timeout=14.0):
            if "challenge_type[]=in-person" in url:
                calls.append(url)
                if "page=1" in url:
                    return {
                        "hackathons": [
                            {"id": 1, "title": "Ended 1", "open_state": "ended", "url": "https://d/1", "displayed_location": {"location": "Online"}},
                            {"id": 2, "title": "Ended 2", "open_state": "ended", "url": "https://d/2", "displayed_location": {"location": "Online"}},
                        ]
                    }
                return {"hackathons": [{"id": 3, "title": "Should Not Fetch", "open_state": "open", "url": "https://d/3"}]}
            return {"hackathons": []}

        with patch("backend.collector._http_get_json", side_effect=fake_devpost):
            out = collect_devpost(conn=None, geocode_budget=[0])
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(out), 0)

    def test_devfolio_pagination_stops_on_partial_page(self):
        from unittest.mock import patch
        from backend.collector import collect_devfolio

        calls = []

        def fake_post(url, payload, timeout=14.0):
            if payload.get("type") == "application_open":
                calls.append(payload.get("from"))
                if payload.get("from") == 0:
                    hits = [
                        {
                            "_source": {
                                "uuid": f"u{i}",
                                "slug": f"hack-{i}",
                                "name": f"Devfolio Hack {i}",
                                "is_online": True,
                                "starts_at": "2027-02-10T00:00:00Z",
                                "ends_at": "2027-02-12T00:00:00Z",
                            }
                        }
                        for i in range(40)
                    ]
                    return {"hits": {"hits": hits}}
                return {
                    "hits": {
                        "hits": [
                            {
                                "_source": {
                                    "uuid": "u40",
                                    "slug": "hack-40",
                                    "name": "Devfolio Hack 40",
                                    "is_online": True,
                                    "starts_at": "2027-02-10T00:00:00Z",
                                    "ends_at": "2027-02-12T00:00:00Z",
                                }
                            }
                        ]
                    }
                }
            return {"hits": {"hits": []}}

        with patch("backend.collector._http_post_json", side_effect=fake_post):
            out = collect_devfolio(conn=None, geocode_budget=[0])
        self.assertEqual(calls, [0, 40])
        self.assertEqual(len(out), 41)

    def test_confs_tech_multi_year_no_global_cap(self):
        from unittest.mock import patch
        from backend.collector import collect_confs_tech

        def fake_get_json(url, timeout=10.0):
            if "/2027/python.json" in url:
                return [
                    {
                        "name": f"PyGlobal {i}",
                        "url": f"https://pyglobal-{i}.example",
                        "startDate": "2027-06-01",
                        "endDate": "2027-06-02",
                        "city": "Berlin",
                        "country": "Germany",
                    }
                    for i in range(20)
                ]
            if "/2028/rust.json" in url:
                return [
                    {
                        "name": "RustConf 2028",
                        "url": "https://rustconf-2028.example",
                        "startDate": "2028-09-01",
                        "endDate": "2028-09-03",
                        "city": "London",
                        "country": "UK",
                    }
                ]
            raise FileNotFoundError(url)

        with patch("backend.collector._http_get_json", side_effect=fake_get_json):
            out = collect_confs_tech(conn=None, geocode_budget=[0])
        self.assertEqual(len(out), 21)

    def test_mlh_multi_season_dedup_and_dev_events_multi_region(self):
        import json
        from unittest.mock import patch
        from backend.collector import collect_dev_events, collect_mlh

        def fake_mlh(url, timeout=14.0):
            ev_id = "shared" if "2026" in url else "shared"
            events = [
                {
                    "id": ev_id,
                    "name": "MLH Shared Hack",
                    "startsAt": "2027-03-01T00:00:00Z",
                    "endsAt": "2027-03-02T00:00:00Z",
                    "formatType": "digital",
                    "websiteUrl": "https://mlh-shared.example",
                }
            ]
            if "2026" in url:
                events.append(
                    {
                        "id": "only-2026",
                        "name": "MLH 2026 Finale",
                        "startsAt": "2027-01-15T00:00:00Z",
                        "endsAt": "2027-01-16T00:00:00Z",
                        "formatType": "digital",
                        "websiteUrl": "https://mlh-2026.example",
                    }
                )
            return f'<script data-page="app" type="application/json">{json.dumps({"props": {"upcomingEvents": events}})}</script>'

        with patch("backend.collector._http_get_text", side_effect=fake_mlh):
            mlh_out = collect_mlh(conn=None, geocode_budget=[0])
        self.assertEqual(len(mlh_out), 2)

        def fake_de(url, timeout=12.0):
            if url.endswith("/AS/IN"):
                ld = {"@type": "EducationEvent", "name": "India Conf", "startDate": "2027-03-01", "url": "https://in.example", "eventAttendanceMode": "https://schema.org/OnlineEventAttendanceMode"}
                return f'<script type="application/ld+json">{json.dumps(ld)}</script>'
            if url.endswith("/EU"):
                ld = {"@type": "Event", "name": "EU Conf", "startDate": "2027-04-01", "url": "https://eu.example", "eventAttendanceMode": "https://schema.org/OnlineEventAttendanceMode"}
                return f'<script type="application/ld+json">{json.dumps(ld)}</script>'
            return ""

        with patch("backend.collector._http_get_text", side_effect=fake_de):
            de_out = collect_dev_events(conn=None, geocode_budget=[0])
        self.assertEqual(len(de_out), 2)


class TestV3Upgrades(unittest.TestCase):
    def test_geo_canonicalization_and_backfill(self):
        from backend.geo import canonicalize_city, canonicalize_country

        self.assertEqual(canonicalize_city("Bangalore"), "Bengaluru")
        self.assertEqual(canonicalize_city("Delhi"), "New Delhi")
        self.assertEqual(canonicalize_city("Gurgaon"), "Gurugram")
        self.assertEqual(canonicalize_country("U.S.A."), "United States")
        self.assertEqual(canonicalize_country("United States of America"), "United States")
        self.assertEqual(canonicalize_country("U.K."), "United Kingdom")
        self.assertEqual(canonicalize_country("", state="Tamil Nadu"), "India")
        self.assertEqual(canonicalize_country("", city="Bengaluru"), "India")

    def test_rss_atom_jsonld_and_ccfddl_parsers(self):
        from backend.collectors_extra import (
            parse_ccfddl_yaml,
            parse_jsonld_events,
            parse_rss_or_atom,
        )

        rss = """<rss><channel><item><title>HackQuest CTF</title><link>https://example.com/h</link><description>CTF in Trichy</description><category>CTF</category></item></channel></rss>"""
        parsed_rss = parse_rss_or_atom(rss)
        self.assertEqual(len(parsed_rss), 1)
        self.assertEqual(parsed_rss[0]["title"], "HackQuest CTF")

        atom = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>IndiaFOSS</title><link rel="alternate" href="https://foss.example"/><content>Open source conf</content><author><name>FOSS United</name></author></entry></feed>"""
        parsed_atom = parse_rss_or_atom(atom)
        self.assertEqual(len(parsed_atom), 1)
        self.assertEqual(parsed_atom[0]["author"], "FOSS United")

        html_doc = '<script type="application/ld+json">{"@graph":[{"@type":"Event","name":"AI Meetup","url":"https://m.example"}]}</script>'
        evs = parse_jsonld_events(html_doc)
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "AI Meetup")

        yml = """- title: AAAI
  description: AAAI Conference on AI
  sub: AI
  rank:
    ccf: A
  confs:
  - year: 2027
    id: aaai27
    link: https://aaai.org/2027
    timeline:
    - deadline: '2027-08-15 23:59:59'
    date: February 10-15, 2027
    place: Singapore
"""
        confs = parse_ccfddl_yaml(yml)
        self.assertEqual(len(confs), 1)
        self.assertEqual(confs[0]["ccf"], "A")
        self.assertEqual(confs[0]["confs"][0]["deadlines"], ["2027-08-15 23:59:59"])

    def test_cross_source_dedup_records_also_listed_on(self):
        from backend.db import row_to_event_dict

        with tempfile.TemporaryDirectory() as td:
            dbp = Path(td) / "dedup.db"
            init_db(dbp)
            conn = get_connection(dbp)
            try:
                base = {
                    "external_key": "unstop:1",
                    "fingerprint": "uecbuildfesthackathon2027|pune",
                    "source": "unstop",
                    "title": "UEC BuildFest Hackathon 2027",
                    "category": "hackathon",
                    "mode": "offline",
                    "summary": "Build AI tools in 36 hours.",
                    "raw_description": "Build AI tools in 36 hours in Pune.",
                    "city": "Pune",
                    "state": "Maharashtra",
                    "country": "",
                    "location_display": "Pune, Maharashtra",
                    "url": "https://unstop.com/hackathons/uec?utm_source=test",
                }
                dup = {
                    **base,
                    "external_key": "devfolio:99",
                    "fingerprint": "uecbuildfesthackathon2027|online",
                    "source": "devfolio",
                    "city": "",
                    "url": "https://uec.devfolio.co/",
                }
                self.assertEqual(upsert_event(conn, base), "added")
                self.assertEqual(upsert_event(conn, dup), "updated")
                conn.commit()
                rows = conn.execute("SELECT * FROM events WHERE is_active = 1").fetchall()
                self.assertEqual(len(rows), 1)
                ev = row_to_event_dict(rows[0])
                self.assertEqual(ev["country"], "India")
                self.assertEqual(len(ev["also_listed_on"]), 1)
                self.assertEqual(ev["also_listed_on"][0]["source"], "devfolio")
            finally:
                conn.close()

    def test_summarizer_penalizes_deliverable_boilerplate(self):
        from backend.summarizer import build_summary

        raw = (
            "All simulation files, technical documentation, hardware prototypes and presentation slides must be submitted before the deadline. "
            "Teams must submit their final deliverables before the submission deadline.\n"
            "CHEM-HACK 27 brings chemical engineering students together to design sustainable process prototypes and green catalysis solutions."
        )
        summary = build_summary(
            title="CHEM-HACK '27",
            category="hackathon",
            mode="offline",
            raw_text=raw,
            location_display="Chennai, India",
        )
        self.assertIn("sustainable process", summary.lower())
        self.assertNotIn("final deliverables", summary.lower())

    def test_outbound_rss_and_ics_generation(self):
        import xml.etree.ElementTree as ET
        from backend.feeds import generate_outbound_feeds

        sample = [
            {
                "id": 1,
                "external_key": "ctftime:100",
                "source": "ctftime",
                "title": "Sample CTF 2027",
                "category": "ctf",
                "mode": "online",
                "summary": "Jeopardy cybersecurity CTF.",
                "location_display": "Online",
                "country": "",
                "start_date": "2027-02-01",
                "end_date": "2027-02-02",
                "deadline_date": "2027-02-01",
                "url": "https://ctftime.org/event/100",
                "collected_at": "2026-12-28T05:00:00+00:00",
            }
        ]
        with tempfile.TemporaryDirectory() as td:
            dist = Path(td)
            (dist / "static" / "data").mkdir(parents=True)
            stats = generate_outbound_feeds(sample, dist)
            self.assertEqual(stats["rss_feeds"], 6)
            self.assertEqual(stats["calendars"], 4)
            # Validate RSS parses as well-formed XML
            root = ET.fromstring((dist / "feeds" / "ctf.xml").read_text(encoding="utf-8"))
            self.assertEqual(root.tag, "rss")
            # Validate ICS structure
            ics = (dist / "calendars" / "ctf.ics").read_text(encoding="utf-8")
            self.assertIn("BEGIN:VCALENDAR", ics)
            self.assertIn("BEGIN:VEVENT", ics)
            self.assertIn("Sample CTF 2027", ics)
            # Validate changes.json
            changes = (dist / "static" / "data" / "changes.json").read_text(encoding="utf-8")
            self.assertIn("new_event_ids", changes)


class TestV4MapAndFilters(unittest.TestCase):
    def test_date_window_and_bounds_helpers(self):
        from datetime import date
        from backend.main import _matches_bounds, _matches_date_window

        today = date(2027, 1, 10)
        ev_in_3d = {"deadline_date": "2027-01-13", "mode": "offline", "latitude": 13.08, "longitude": 80.27}
        ev_in_20d = {"start_date": "2027-01-30", "mode": "offline", "latitude": 12.97, "longitude": 77.59}
        ev_online = {"start_date": "2027-01-12", "mode": "online", "latitude": None, "longitude": None}

        self.assertTrue(_matches_date_window(ev_in_3d, "week", "", "", today))
        self.assertFalse(_matches_date_window(ev_in_20d, "week", "", "", today))
        self.assertTrue(_matches_date_window(ev_in_20d, "month", "", "", today))
        self.assertTrue(_matches_date_window(ev_in_20d, "custom", "2027-01-25", "2027-02-05", today))
        self.assertFalse(_matches_date_window(ev_in_3d, "custom", "2027-01-25", "2027-02-05", today))

        chennai_box = (12.8, 80.0, 13.3, 80.5)
        self.assertTrue(_matches_bounds(ev_in_3d, chennai_box))
        self.assertFalse(_matches_bounds(ev_in_20d, chennai_box))
        self.assertFalse(_matches_bounds(ev_online, chennai_box))

    def test_api_country_prize_and_bounds_filters(self):
        from unittest.mock import patch
        from backend import main as api_main

        with tempfile.TemporaryDirectory() as td:
            dbp = Path(td) / "v4.db"
            init_db(dbp)
            conn = get_connection(dbp)
            try:
                upsert_event(
                    conn,
                    {
                        "external_key": "t:in",
                        "fingerprint": "chennaihack|chennai",
                        "source": "unstop",
                        "title": "Chennai Prize Hack",
                        "category": "hackathon",
                        "mode": "offline",
                        "summary": "Build AI tools in Chennai.",
                        "city": "Chennai",
                        "state": "Tamil Nadu",
                        "country": "India",
                        "latitude": 13.08,
                        "longitude": 80.27,
                        "geo_precision": "city",
                        "start_date": "2027-02-15",
                        "prize_text": "₹50,000",
                        "url": "https://example.com/in",
                    },
                )
                upsert_event(
                    conn,
                    {
                        "external_key": "t:us",
                        "fingerprint": "sfconf|sanfrancisco",
                        "source": "confs_tech",
                        "title": "SF Tech Conf",
                        "category": "conference",
                        "mode": "offline",
                        "summary": "Conference in SF.",
                        "city": "San Francisco",
                        "state": "CA",
                        "country": "United States",
                        "latitude": 37.77,
                        "longitude": -122.41,
                        "geo_precision": "city",
                        "start_date": "2027-02-20",
                        "prize_text": "",
                        "url": "https://example.com/us",
                    },
                )
                conn.commit()
            finally:
                conn.close()

            with patch("backend.main.get_connection", side_effect=lambda: get_connection(dbp)):
                res = api_main.list_events(
                    lat=13.08,
                    lng=80.27,
                    category="all",
                    mode="all",
                    source="all",
                    country="India",
                    fee="all",
                    team="all",
                    date_window="all",
                    date_from="",
                    date_to="",
                    bounds="12.5,79.8,13.5,80.6",
                    closing_soon=False,
                    has_prize=True,
                    q="",
                    sort="nearest",
                    max_distance_km=None,
                    include_online=True,
                    limit=50,
                    offset=0,
                )
                self.assertEqual(res["total"], 1)
                self.assertEqual(res["events"][0]["title"], "Chennai Prize Hack")
                self.assertEqual(res["counts_by_country"]["India"], 1)
                self.assertEqual(res["counts_by_country"]["United States"], 1)


class TestTomTomIntegration(unittest.TestCase):
    def test_geocode_tomtom_skipped_without_key(self):
        from unittest.mock import patch
        from backend.geo import geocode_tomtom

        with patch.dict(os.environ, {"TOMTOM_API_KEY": ""}, clear=False):
            self.assertIsNone(geocode_tomtom("Chennai Institute of Technology"))

    def test_geocode_tomtom_parses_poi_and_caches(self):
        import io
        import json
        from unittest.mock import MagicMock, patch
        from backend.geo import geocode_tomtom

        fake_resp = {
            "results": [
                {
                    "type": "POI",
                    "poi": {"name": "IIT Madras Research Park"},
                    "address": {
                        "municipality": "Chennai",
                        "countrySubdivision": "Tamil Nadu",
                        "country": "India",
                    },
                    "position": {"lat": 12.9901, "lon": 80.2432},
                }
            ]
        }

        mock_cm = MagicMock()
        mock_cm.__enter__.return_value = io.BytesIO(json.dumps(fake_resp).encode("utf-8"))
        mock_cm.__exit__.return_value = False

        with tempfile.TemporaryDirectory() as td:
            dbp = Path(td) / "tt_geo.db"
            init_db(dbp)
            conn = get_connection(dbp)
            try:
                with patch.dict(os.environ, {"TOMTOM_API_KEY": "fake-test-key"}, clear=False):
                    with patch("backend.geo.urllib.request.urlopen", return_value=mock_cm) as m_open:
                        res = geocode_tomtom("IIT Madras Research Park", conn=conn)
                        self.assertIsNotNone(res)
                        self.assertEqual(res["precision"], "venue")
                        self.assertAlmostEqual(res["latitude"], 12.9901, places=4)
                        self.assertEqual(res["display_name"], "IIT Madras Research Park, Chennai")
                        self.assertEqual(m_open.call_count, 1)

                        # Second lookup hits SQLite cache without network call
                        cached = geocode_tomtom("IIT Madras Research Park", conn=conn)
                        self.assertEqual(cached["latitude"], res["latitude"])
                        self.assertEqual(m_open.call_count, 1)
            finally:
                conn.close()

    def test_frontend_uses_env_var_and_no_hardcoded_key(self):
        root = Path(__file__).resolve().parent.parent
        tt_js = (root / "frontend" / "src" / "services" / "tomtom.js").read_text(encoding="utf-8")
        self.assertIn("import.meta.env.VITE_TOMTOM_API_KEY", tt_js)
        self.assertIn("api.tomtom.com/routing/1/calculateRoute", tt_js)
        self.assertIn("api.tomtom.com/map/1/tile/basic/", tt_js)
        self.assertIn("api.tomtom.com/traffic/map/4/tile/flow/relative0/", tt_js)
        wf = (root / ".github" / "workflows" / "collect-events.yml").read_text(encoding="utf-8")
        self.assertIn("secrets.TOMTOM_API_KEY", wf)

    def test_sri_eshwar_resolves_to_campus_not_coimbatore_center(self):
        lat, lng, prec = resolve_event_coordinates(
            venue="Sri Eshwar College of Engineering",
            city="Coimbatore",
            state="Tamil Nadu",
            country="India",
            organizer="Sri Eshwar College of Engineering (SECE)",
            mode="hybrid",
        )
        self.assertEqual(prec, "venue")
        self.assertAlmostEqual(lat, 10.827833, places=3)
        self.assertAlmostEqual(lng, 77.060981, places=3)
        # Must NOT return downtown Coimbatore (11.0168, 76.9558)
        self.assertGreater(haversine_km(lat, lng, 11.0168, 76.9558), 18.0)

    def test_strict_poi_matcher_rejects_false_positives(self):
        from backend.geo import _extract_venue_query, _is_confident_poi_match, _is_country_level_hit

        # True match
        self.assertTrue(
            _is_confident_poi_match(
                "Sri Eshwar College of Engineering",
                "Sri Eshwar College of Engineering",
                "Kinathukadavu Kattampatti Road, Kondampatty, Pollachi 641202, Tamil Nadu",
                10.827833,
                77.060981,
                city_coords=(11.0168, 76.9558),
            )
        )
        # False positives caught during audit
        self.assertFalse(
            _is_confident_poi_match(
                "Chandigarh University",
                "Panjab University",
                "Sector 14, Chandigarh, India",
                30.7605,
                76.7685,
                city_coords=(30.7333, 76.7794),
            )
        )
        self.assertFalse(
            _is_confident_poi_match(
                "KPR Institute of Engineering and Technology",
                "Covai Institute Of Engineering and Technology",
                "Coimbatore, Tamil Nadu",
                10.9949,
                76.7721,
                city_coords=(11.0168, 76.9558),
            )
        )
        self.assertFalse(
            _is_confident_poi_match(
                "Ekiti State University",
                "Access Bank Ekiti State University Branch",
                "Ado Ekiti, Nigeria",
                7.62,
                5.22,
            )
        )
        self.assertFalse(
            _is_confident_poi_match(
                "Paavai Engineering College",
                "Paavai B Ed College",
                "Namakkal, Tamil Nadu",
                11.21,
                78.16,
            )
        )
        self.assertFalse(
            _is_confident_poi_match(
                "Federal University of Agriculture",
                "Federal Ministry of Agriculture & Natural Resources",
                "Abeokuta, Nigeria",
                7.15,
                3.35,
            )
        )
        self.assertFalse(
            _is_confident_poi_match(
                "IIT Madras",
                "Chai Waale Iit Madras",
                "Chennai, Tamil Nadu",
                12.9871,
                80.2359,
                city_coords=(13.0827, 80.2707),
            )
        )
        self.assertFalse(
            _is_confident_poi_match(
                "BHIVE Workspace Whitefield",
                "Bhive Workspace",
                "118, 5th Main Road, HSR Layout, Bengaluru",
                12.9150,
                77.6322,
                city_coords=(12.9716, 77.5946),
            )
        )
        # Pure city/state strings skipped from POI search
        self.assertEqual(_extract_venue_query(venue="Chennai, Tamil Nadu, India", city="Chennai", state="Tamil Nadu", country="India"), "")
        self.assertEqual(_extract_venue_query(venue="Miami, FL", city="", state="", country="United States"), "")
        # Country centroids detected properly
        self.assertTrue(_is_country_level_hit("India", 22.3511, 78.6677))


if __name__ == "__main__":
    unittest.main(verbosity=2)
