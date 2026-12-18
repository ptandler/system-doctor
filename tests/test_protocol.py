import os
import tempfile
import unittest

from systemdoctor.protocol import (execution_failure_result, json_tool_to_native, legacy_status_from_native,
                                   nagios_to_native, native_result_from_legacy, native_to_legacy,
                                   normalize_check_result, validate_manifest)


class ProtocolTests(unittest.TestCase):
    def test_validate_manifest(self):
        m = validate_manifest({
            "schema_version": 1,
            "checks": [{"id": "x", "name": "X", "command": ["/bin/true"], "adapter": "native-json", "group": "quick"}],
        })
        self.assertEqual(m["checks"][0]["timeout"], 60)
        with self.assertRaises(ValueError):
            validate_manifest({"schema_version": 1, "checks": []})

    def test_native_normalize_and_legacy_mapping(self):
        native = normalize_check_result({
            "schema_version": 1,
            "check": {"id": "space", "name": "Disk space", "version": "1"},
            "execution": {"status": "success", "exit_code": 0},
            "findings": [{"id": "low", "severity": "warning", "title": "Low space", "details": "/ is 91%"}],
        })
        self.assertEqual(legacy_status_from_native(native), "warn")
        legacy = native_to_legacy(native)
        self.assertEqual(legacy["status"], "warn")
        self.assertEqual(legacy["id"], "space")
        self.assertTrue(legacy["events"])

    def test_legacy_summary_and_gauges_round_trip(self):
        native = native_result_from_legacy({
            "id": "resources", "title": "Usage", "status": "ok",
            "summary": "RAM 1 / 4 (25%), CPU 2%", "details": ["RAM: 1 of 4 used"],
            "gauges": [{"label": "RAM", "value": 25, "warn": 90, "fail": 95}], "info": False,
        })
        legacy = native_to_legacy(native)
        self.assertEqual(legacy["summary"], "RAM 1 / 4 (25%), CPU 2%")
        self.assertEqual(legacy["details"], ["RAM: 1 of 4 used"])
        self.assertEqual(legacy["gauges"][0]["warn"], 90)

    def test_execution_failure_not_ok(self):
        native = execution_failure_result(check_id="drives", check_name="Drives", status="timeout", error="boom")
        legacy = native_to_legacy(native)
        self.assertEqual(legacy["status"], "fail")
        self.assertIn("execution", legacy["summary"].lower())

    def test_nagios_adapter(self):
        ok = nagios_to_native(check_id="disk", check_name="Disk", stdout="DISK OK - 10% used | used=10%;80;90", exit_code=0,
                              started_at="t", finished_at="t", duration_ms=1)
        self.assertEqual(ok["execution"]["status"], "success")
        self.assertEqual(ok["findings"], [])
        warn = nagios_to_native(check_id="disk", check_name="Disk", stdout="DISK WARN - 85% used | used=85%;80;90", exit_code=1,
                                started_at="t", finished_at="t", duration_ms=1)
        self.assertEqual(warn["findings"][0]["severity"], "warning")
        self.assertEqual(warn["findings"][0]["metrics"]["used"]["unit"], "percent")
        unk = nagios_to_native(check_id="disk", check_name="Disk", stdout="UNKNOWN", exit_code=3,
                               started_at="t", finished_at="t", duration_ms=1)
        self.assertEqual(unk["execution"]["status"], "failed")

    def test_json_tool_adapter(self):
        native = json_tool_to_native(check_id="b", check_name="Btrfs", stdout='{"findings":[{"id":"x","severity":"critical","title":"bad"}]}',
                                     exit_code=0, started_at="t", finished_at="t", duration_ms=1)
        self.assertEqual(native["findings"][0]["severity"], "critical")
        bad = json_tool_to_native(check_id="b", check_name="Btrfs", stdout='{', exit_code=0,
                                  started_at="t", finished_at="t", duration_ms=1)
        self.assertEqual(bad["execution"]["status"], "invalid_output")


if __name__ == "__main__":
    unittest.main()
