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
        r1 = list_events(lat=13.0827, lng=80.2707, category="all", mode="all", source="all", q="", sort="nearest", max_distance_km=None, include_online=True, limit=60, offset=0)
        self.assertEqual(r1["nearest_event"]["title"], "Chennai AI Hack 2027")
        self.assertLess(r1["nearest_event"]["distance_km"], 20.0)
        self.assertEqual(r1["total"], 3)

        # From Pune -> Pune Research Paper Symposium must be nearest
        r2 = list_events(lat=18.5204, lng=73.8567, category="all", mode="all", source="all", q="", sort="nearest", max_distance_km=None, include_online=True, limit=60, offset=0)
        self.assertEqual(r2["nearest_event"]["title"], "Pune Research Paper Symposium 2027")
        self.assertAlmostEqual(r2["nearest_event"]["distance_km"], 0.0, places=1)

    def test_category_filter_and_summary_presence(self):
        r = list_events(lat=13.0827, lng=80.2707, category="paper_presentation", mode="all", source="all", q="", sort="nearest", max_distance_km=None, include_online=True, limit=60, offset=0)
        self.assertEqual(r["total"], 1)
        ev = r["events"][0]
        self.assertEqual(ev["category"], "paper_presentation")
        self.assertTrue(len(ev["summary"]) > 20)

    def test_radius_filter(self):
        r = list_events(lat=13.0827, lng=80.2707, category="all", mode="all", source="all", q="", sort="nearest", max_distance_km=50.0, include_online=False, limit=60, offset=0)
        self.assertEqual(r["total"], 1)
        self.assertEqual(r["events"][0]["city"], "Chennai")

    def test_event_detail_and_status(self):
        ev = get_event_detail(1, lat=13.0827, lng=80.2707)
        self.assertEqual(ev["title"], "Chennai AI Hack 2027")

        st = get_status()
        self.assertEqual(st["total_events"], 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
