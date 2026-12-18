import json
import os
from datetime import datetime

from .protocol import native_to_legacy

DEFAULT_RESULTS_DIR = "/var/lib/system-doctor/results"


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, type(default)) else default
    except (OSError, ValueError):
        return default


def report_time(group):
    finished = group.get("finished_at")
    if isinstance(finished, str):
        try:
            return int(datetime.fromisoformat(finished.replace("Z", "+00:00")).timestamp())
        except ValueError:
            pass
    return 0


def load_group_reports(results_dir=DEFAULT_RESULTS_DIR):
    checks = []
    seen = set()
    latest = 0
    if not os.path.isdir(results_dir):
        return None
    names = sorted(n for n in os.listdir(results_dir) if n.endswith(".json"))
    if not names:
        return None
    for name in names:
        path = os.path.join(results_dir, name)
        group = load_json(path, {})
        if not isinstance(group, dict) or not isinstance(group.get("checks"), list):
            continue
        latest = max(latest, report_time(group), int(os.path.getmtime(path)))
        for native in group["checks"]:
            if not isinstance(native, dict):
                continue
            item = native_to_legacy(native)
            cid = item.get("id")
            if cid in seen:
                checks = [c for c in checks if c.get("id") != cid]
            seen.add(cid)
            checks.append(item)
    if not checks:
        return None
    return {"version": "", "time": latest, "overall": "ok", "checks": checks}


def load_report_model(report_path, results_dir=DEFAULT_RESULTS_DIR):
    group_report = load_group_reports(results_dir)
    if group_report and group_report.get("checks"):
        return group_report
    return load_json(report_path, {})
