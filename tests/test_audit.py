import unittest
from audit import summarize


class AuditTests(unittest.TestCase):
    def test_gap_and_empty_month(self):
        rows = [
            {"timestamp": "2026-03-01T00:00:00Z", "user": "b", "action": "create", "collection": "article"},
            {"timestamp": "2026-01-01T00:00:00Z", "user": "a", "action": "login", "collection": "directus_users"},
        ]
        report = summarize(rows)
        self.assertEqual(report["months_utc"], {"2026-01": 1, "2026-02": 0, "2026-03": 1})
        self.assertEqual(report["longest_gaps"][0]["days"], 59)
        self.assertEqual(report["events"], 2)

    def test_empty(self):
        self.assertEqual(summarize([])["longest_gaps"], [])
