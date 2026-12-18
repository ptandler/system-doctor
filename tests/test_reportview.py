import os
import tempfile
import unittest

from systemdoctor import SCHEMA_VERSION
from systemdoctor.reportview import load_report_model

GROUP = {
    "schema_version": SCHEMA_VERSION,
    "group": "quick",
    "started_at": "2026-12-18T08:30:00Z",
    "finished_at": "2026-12-18T08:30:04Z",
    "duration_ms": 4000,
    "status": "success",
    "checks": [{
        "schema_version": SCHEMA_VERSION,
        "check": {"id": "space", "name": "Disk space", "version": "1"},
        "execution": {"status": "success", "exit_code": 0},
        "findings": [{"id": "low", "severity": "warning", "title": "Low space", "resource": "/"}],
    }],
}


class ReportViewTests(unittest.TestCase):
    def test_loads_group_results(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "quick.json"), "w", encoding="utf-8") as f:
                json.dump(GROUP, f)
            report = load_report_model("/nonexistent/report.json", tmp)
            self.assertEqual(report["checks"][0]["id"], "space")
            self.assertEqual(report["checks"][0]["status"], "warn")
            self.assertGreater(report["time"], 0)

    def test_legacy_fallback(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            legacy = {"time": 1, "checks": [{"id": "old", "title": "Old", "status": "ok", "summary": "OK"}]}
            path = os.path.join(tmp, "report.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(legacy, f)
            report = load_report_model(path, os.path.join(tmp, "results"))
            self.assertEqual(report["checks"][0]["id"], "old")


if __name__ == "__main__":
    unittest.main()
