import os
import tempfile
import time
import unittest

from systemdoctor import tray


class TrayTests(unittest.TestCase):
    def test_summarize_worst_status_and_findings(self):
        model = {
            "checks": [
                {"id": "a", "title": "A", "status": "ok", "summary": "OK"},
                {"id": "b", "title": "B", "status": "warn", "summary": "warm"},
                {"id": "c", "title": "C", "status": "fail", "summary": "down"},
                {"id": "d", "title": "D", "status": "info", "summary": "note"},
            ]
        }
        info = tray.summarize(model)
        self.assertEqual(info["status"], "fail")
        self.assertEqual(info["findings"], ["B: warm", "C: down"])

    def test_summarize_empty(self):
        info = tray.summarize({})
        self.assertEqual(info, {"status": "ok", "findings": []})

    def test_icon_name(self):
        self.assertEqual(tray.icon_name("ok"), "system-doctor")
        self.assertEqual(tray.icon_name("warn"), "dialog-warning")
        self.assertEqual(tray.icon_name("fail"), "dialog-error")
        self.assertEqual(tray.icon_name("unknown"), "system-doctor")

    def test_tooltip(self):
        stamp = int(time.mktime((2026, 12, 18, 10, 0, 0, 0, 0, 0)))
        text = tray.tooltip({"time": stamp}, {"status": "warn", "findings": ["Drives: warm", "Logs: errors"]})
        self.assertIn("System Doctor: Warnings", text)
        self.assertIn("Last check: 2026-12-18 10:00", text)
        self.assertIn("Drives: warm", text)
        self.assertIn("Logs: errors", text)

    def test_launch_gui(self):
        calls = []

        def opener(*args, **kwargs):
            calls.append((args, kwargs))
            return "started"

        self.assertEqual(tray.launch_gui("/tmp/system-doctor-gui", opener), "started")
        self.assertEqual(calls[0][0], (["/tmp/system-doctor-gui"],))
        self.assertTrue(calls[0][1]["start_new_session"])

    def test_single_instance_lock(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "tray.lock")
            fd = tray.acquire_lock(path)
            self.assertIsNotNone(fd)
            try:
                with open(path, encoding="ascii") as f:
                    self.assertEqual(f.read(), str(os.getpid()))
                self.assertIsNone(tray.acquire_lock(path))
            finally:
                os.close(fd)


if __name__ == "__main__":
    unittest.main()
