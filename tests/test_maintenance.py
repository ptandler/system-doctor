import json
import unittest
from pathlib import Path

from systemdoctor import maintenance

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def fixture(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


def fake_run(*args, **kwargs):
    if args[:2] == ("systemctl", "list-unit-files"):
        return 0, fixture("systemctl-unit-files.txt"), ""
    if args[:2] == ("systemctl", "list-timers"):
        return 0, fixture("systemd-timers.txt"), ""
    return 0, "", ""


def fake_which(name):
    if name in {"btrfs-headroom", "btrfs", "btrfsd", "btrfsmaintenance-refresh"}:
        return f"/usr/bin/{name}"
    return None


class MaintenanceTests(unittest.TestCase):
    def test_parse_unit_files(self):
        units = maintenance.parse_unit_files(fixture("systemctl-unit-files.txt"))
        self.assertEqual(units["btrfsd.timer"], "enabled")
        self.assertEqual(units["fstrim.timer"], "disabled")
        self.assertEqual(units["btrfs-headroom.timer"], "static")

    def test_parse_timers(self):
        timers = maintenance.parse_timers(fixture("systemd-timers.txt"))
        self.assertEqual(len(timers), 4)
        self.assertEqual(timers[0]["unit"], "btrfs-scrub@mnt-data.timer")
        self.assertEqual(timers[0]["next_run"], "2026-12-18T12:30:00")
        self.assertIn("btrfs-scrub@mnt-data.timer", timers[0]["schedule"])

    def test_btrfs_discovery(self):
        tasks = maintenance.BtrfsProvider().discover(run=fake_run, which=fake_which)
        by_id = {task.id: task for task in tasks}
        self.assertEqual(len(tasks), 5)
        self.assertTrue(by_id["btrfsd"].enabled)
        self.assertFalse(by_id["fstrim"].enabled)
        self.assertIn("btrfs-scrub@mnt-data.timer", by_id["btrfs-scrub"].schedule)
        self.assertEqual(by_id["fstrim"].state, "disabled")
        self.assertEqual(by_id["btrfsmaintenance-refresh"].tool, "/usr/bin/btrfsmaintenance-refresh")

    def test_conflicts(self):
        model = maintenance.collect(run=fake_run, which=fake_which)
        ids = {conflict["id"] for conflict in model["conflicts"]}
        self.assertIn("multiple-scrub", ids)
        self.assertIn("overlap-btrfs-scrub-btrfsd", ids)
        self.assertIn("multiple-btrfs-managers", ids)

    def test_execution_plan(self):
        task = maintenance.BtrfsProvider().discover(run=fake_run, which=fake_which)[0]
        self.assertEqual(maintenance.execution_plan(task, "inspect")["status"], "available")
        self.assertEqual(maintenance.execution_plan(task, "execute")["status"], "deferred")
        self.assertFalse(maintenance.execution_plan(task, "cancel")["progress"]["cancelable"])
        self.assertEqual(maintenance.execution_plan(task, "delete")["status"], "unsupported")

    def test_render_and_serialize(self):
        model = maintenance.collect(run=fake_run, which=fake_which)
        text = maintenance.render(model)
        self.assertIn("Btrfs scrub", text)
        self.assertIn("Conflicts:", text)
        self.assertIn("Execution: inspect only", text)
        payload = maintenance.serialize(model)
        self.assertEqual(len(payload["tasks"]), 5)
        self.assertTrue(json.loads(json.dumps(payload))["conflicts"])


if __name__ == "__main__":
    unittest.main()
