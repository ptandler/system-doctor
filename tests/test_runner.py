import json
import os
import stat
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

from systemdoctor.runner import load_manifest, run_group, run_manifest


def write_exe(path, body):
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


class RunnerTests(unittest.TestCase):
    def test_runner_isolates_failures_and_writes_group_file(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            ok = td / "ok.sh"
            bad = td / "bad.sh"
            slow = td / "slow.sh"
            write_exe(ok, '#!/bin/sh\necho "{\\"schema_version\\":1,\\"check\\":{\\"id\\":\\"ok\\",\\"name\\":\\"OK\\"},\\"execution\\":{\\"status\\":\\"success\\",\\"exit_code\\":0},\\"findings\\":[]}"\n')
            write_exe(bad, '#!/bin/sh\necho boom >&2\nexit 2\n')
            write_exe(slow, '#!/bin/sh\nsleep 2\n')
            manifest = td / "manifest.json"
            manifest.write_text(json.dumps({
                "schema_version": 1,
                "checks": [
                    {"id": "ok", "name": "OK", "command": [str(ok)], "adapter": "native-json", "group": "quick", "timeout": 5},
                    {"id": "bad", "name": "Bad", "command": [str(bad)], "adapter": "native-json", "group": "quick", "timeout": 5},
                    {"id": "slow", "name": "Slow", "command": [str(slow)], "adapter": "native-json", "group": "quick", "timeout": 1},
                ],
            }))
            out = td / "results"
            written = run_manifest(str(manifest), results_dir=str(out), group="quick", allow_untrusted=True)
            self.assertEqual(len(written), 1)
            data = json.loads((out / "quick.json").read_text())
            self.assertEqual(data["group"], "quick")
            self.assertEqual([c["check"]["id"] for c in data["checks"]], ["ok", "bad", "slow"])
            self.assertEqual(data["checks"][0]["execution"]["status"], "success")
            self.assertEqual(data["checks"][1]["execution"]["status"], "failed")
            self.assertEqual(data["checks"][2]["execution"]["status"], "timeout")

    def test_nagios_and_json_tool_via_runner(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            nag = td / "nag.sh"
            tool = td / "tool.sh"
            write_exe(nag, '#!/bin/sh\necho "WARN - hot | temp=90;80;95"\nexit 1\n')
            write_exe(tool, '#!/bin/sh\necho "{\\"findings\\":[{\\"id\\":\\"f\\",\\"severity\\":\\"critical\\",\\"title\\":\\"broken\\"}]}"\n')
            manifest = {
                "schema_version": 1,
                "checks": [
                    {"id": "nag", "name": "Nag", "command": [str(nag)], "adapter": "nagios", "group": "g", "timeout": 5},
                    {"id": "tool", "name": "Tool", "command": [str(tool)], "adapter": "json-tool", "group": "g", "timeout": 5},
                ],
            }
            result = run_group(manifest, group="g", allow_untrusted=True)
            self.assertEqual(result["checks"][0]["findings"][0]["severity"], "warning")
            self.assertEqual(result["checks"][1]["findings"][0]["severity"], "critical")


class CLITests(unittest.TestCase):
    def test_runner_cli_writes_legacy_report(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            ok = td / "ok.sh"
            write_exe(ok, '#!/bin/sh\necho "{\\"schema_version\\":1,\\"check\\":{\\"id\\":\\"ok\\",\\"name\\":\\"OK\\"},\\"execution\\":{\\"status\\":\\"success\\",\\"exit_code\\":0},\\"findings\\":[]}"\n')
            manifest = td / "manifest.json"
            manifest.write_text(json.dumps({"schema_version":1,"checks":[{"id":"ok","name":"OK","command":[str(ok)],"adapter":"native-json","group":"quick","timeout":5}]}))
            results = td / "results"
            legacy = td / "report.json"
            env = os.environ.copy()
            env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
            proc = subprocess.run([str(Path(__file__).resolve().parents[1] / "src/system-doctor-runner"), "--manifest", str(manifest), "--results-dir", str(results), "--legacy-report", str(legacy), "--allow-untrusted", "--group", "quick"], capture_output=True, text=True, env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            self.assertTrue((results / "quick.json").exists())
            report = json.loads(legacy.read_text())
            self.assertEqual(report["checks"][0]["id"], "ok")
            self.assertEqual(report["checks"][0]["status"], "ok")


if __name__ == "__main__":
    unittest.main()
