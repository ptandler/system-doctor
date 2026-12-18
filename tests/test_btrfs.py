import json
import unittest
from pathlib import Path
from unittest.mock import patch

from systemdoctor import btrfs as btrfs_mod
from systemdoctor import checks

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def fixture(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


def base_run(*args, **kwargs):
    if args[0] == "findmnt":
        return 0, fixture("findmnt-btrfs.json"), ""
    if args[0] == "btrfs-headroom":
        return 0, fixture("btrfs-headroom.json"), ""
    if args[0] == "btrfs" and args[1] == "device":
        return 0, fixture("device-stats.txt"), ""
    if args[0] == "btrfs" and args[1] == "filesystem":
        return 0, fixture("btrfs-usage.txt"), ""
    if args[0] == "systemctl":
        return 0, "btrfs-headroom.timer enabled\nbtrfs-scrub@.timer disabled\nfstrim.timer enabled\n", ""
    return 0, "", ""


class BtrfsTests(unittest.TestCase):
    def test_parse_bytes(self):
        self.assertEqual(btrfs_mod.parse_bytes("93282369536"), 93282369536.0)
        self.assertEqual(btrfs_mod.parse_bytes("1.5GiB"), 1.5 * 1024 ** 3)
        self.assertEqual(btrfs_mod.parse_bytes("0.00B"), 0.0)

    def test_discover_deduplicates_subvolumes(self):
        found = btrfs_mod.discover(base_run)
        self.assertEqual([item["uuid"] for item in found], ["test-fsid", "other-fsid"])
        self.assertEqual(found[0]["mount"], "/")

    def test_headroom_analysis(self):
        data = json.loads(fixture("btrfs-headroom.json"))
        analysis = btrfs_mod.analyze_headroom(data, mount="/")
        self.assertEqual(analysis["status"], "fail")
        self.assertTrue(any("METADATA_PRESSURE" in line for line in analysis["details"]))
        self.assertTrue(any("Missing devices" in line for line in analysis["details"]))
        gauges = {item["label"]: item["value"] for item in analysis["gauges"]}
        self.assertEqual(gauges["META_USED"], 95.0)
        self.assertEqual(gauges["DATA_USED"], 95.0)

    def test_usage_fallback_analysis(self):
        analysis = btrfs_mod.analyze_usage(fixture("btrfs-usage.txt"))
        self.assertEqual(analysis["status"], "warn")
        self.assertTrue(any("Metadata allocation: 85.0%" in line for line in analysis["details"]))
        gauges = {item["label"]: item["value"] for item in analysis["gauges"]}
        self.assertEqual(gauges["META_USED"], 85.0)
        self.assertEqual(gauges["RAW_ALLOC"], 90.0)

    def test_device_stats_analysis(self):
        analysis = btrfs_mod.analyze_device_stats(fixture("device-stats.txt"))
        self.assertEqual(analysis["status"], "fail")
        self.assertIn("corruption_errs 1", analysis["details"][0])

    def test_maintenance_report(self):
        report = btrfs_mod.maintenance_report(
            base_run,
            which=lambda name: name in {"btrfs-headroom", "fstrim"},
        )
        self.assertEqual(report["tools"], ["btrfs-headroom", "fstrim"])
        self.assertEqual(report["units"]["btrfs-headroom.timer"], "enabled")
        self.assertTrue(any("Maintenance timers" in line for line in report["details"]))

    def test_check_btrfs_uses_headroom(self):
        with patch.object(checks, "run", base_run):
            result = checks.check_btrfs()
        self.assertEqual(result["status"], "fail")
        self.assertTrue(any("METADATA_PRESSURE" in line for line in result["details"]))
        self.assertTrue(any("Device errors" in line for line in result["details"]))
        self.assertTrue(any("btrfs-headroom.timer enabled" in line for line in result["details"]))
        gauges = {item["label"]: item["value"] for item in result["gauges"]}
        self.assertEqual(gauges["META_USED"], 95.0)

    def test_check_btrfs_falls_back_to_usage(self):
        def run(*args, **kwargs):
            if args[0] == "btrfs-headroom":
                return 1, "", "not installed"
            if args[0] == "btrfs" and args[1] == "device":
                return 0, "[/dev/sdb].write_io_errs 0\n", ""
            return base_run(*args, **kwargs)

        with patch.object(checks, "run", run):
            result = checks.check_btrfs()
        self.assertEqual(result["status"], "warn")
        self.assertTrue(any("Metadata allocation: 85.0%" in line for line in result["details"]))
        self.assertTrue(any("Device stats: no errors" in line for line in result["details"]))
        gauges = {item["label"]: item["value"] for item in result["gauges"]}
        self.assertEqual(gauges["RAW_ALLOC"], 90.0)


if __name__ == "__main__":
    unittest.main()
