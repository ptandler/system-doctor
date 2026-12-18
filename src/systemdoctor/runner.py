import json
import os
import subprocess
import time
from datetime import datetime, timezone

from . import SCHEMA_VERSION, VERSION
from .protocol import (atomic_write_json, execution_failure_result, json_tool_to_native, nagios_to_native,
                       normalize_check_result, trust_check_command, utc_now, validate_manifest)
from .reportview import load_report_model


def _ms_since(start):
    return int((time.monotonic() - start) * 1000)


def load_manifest(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return validate_manifest(data)


def select_checks(manifest, *, group=None, check_ids=None, only_enabled=True):
    checks = manifest["checks"]
    if group:
        checks = [c for c in checks if c.get("group") == group]
    if check_ids:
        wanted = set(check_ids)
        checks = [c for c in checks if c["id"] in wanted]
    if only_enabled:
        checks = [c for c in checks if c.get("enabled", True)]
    return checks


def run_command(command, *, timeout, input_text=None):
    start = time.monotonic()
    started_at = utc_now()
    timed_out = False
    try:
        proc = subprocess.run(command, input=input_text, capture_output=True, text=True, timeout=timeout)
        rc, out, err = proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired as e:
        timed_out = True
        rc = 124
        out = e.stdout or ""
        err = e.stderr or str(e)
        if isinstance(out, bytes):
            out = out.decode("utf-8", errors="replace")
        if isinstance(err, bytes):
            err = err.decode("utf-8", errors="replace")
    except OSError as e:
        rc, out, err = 127, "", str(e)
    finished_at = utc_now()
    return {
        "started_at": started_at,
        "finished_at": finished_at,
        "duration_ms": _ms_since(start),
        "exit_code": rc,
        "stdout": out,
        "stderr": err,
        "timed_out": timed_out,
    }


def run_check(entry, *, allow_untrusted=False):
    started_at = utc_now()
    start = time.monotonic()
    try:
        trust_check_command(entry["command"], allow_untrusted=allow_untrusted)
    except Exception as e:
        finished_at = utc_now()
        return execution_failure_result(check_id=entry["id"], check_name=entry.get("name", entry["id"]),
                                        status="failed", error=str(e), started_at=started_at,
                                        finished_at=finished_at, duration_ms=_ms_since(start), exit_code=126)

    proc = run_command(entry["command"], timeout=entry.get("timeout", 60))
    adapter = entry.get("adapter", "native-json")
    common = dict(check_id=entry["id"], check_name=entry.get("name", entry["id"]),
                  started_at=proc["started_at"], finished_at=proc["finished_at"], duration_ms=proc["duration_ms"],
                  exit_code=proc["exit_code"])
    if adapter == "nagios":
        return nagios_to_native(stdout=proc["stdout"], stderr=proc["stderr"], command_timed_out=proc["timed_out"], **common)
    if adapter == "json-tool":
        return json_tool_to_native(stdout=proc["stdout"], stderr=proc["stderr"], command_timed_out=proc["timed_out"], **common)

    # native-json
    if proc["timed_out"]:
        return execution_failure_result(status="timeout", error=(proc["stderr"] or "Command timed out"), **common)
    if proc["exit_code"] != 0:
        return execution_failure_result(status="failed", error=(proc["stderr"] or f"Command exited with {proc['exit_code']}"),
                                        **common)
    try:
        data = json.loads(proc["stdout"] or "{}")
        result = normalize_check_result(data, fallback_id=entry["id"], fallback_name=entry.get("name"))
        # trust runner timing/ids over child when missing
        result["check"]["id"] = entry["id"]
        result["check"]["name"] = entry.get("name", result["check"]["name"])
        result.setdefault("execution", {})
        result["execution"].setdefault("started_at", proc["started_at"])
        result["execution"].setdefault("finished_at", proc["finished_at"])
        result["execution"].setdefault("duration_ms", proc["duration_ms"])
        result["execution"].setdefault("exit_code", proc["exit_code"])
        result["execution"].setdefault("status", "success")
        result["execution"].setdefault("error", None)
        return normalize_check_result(result)
    except Exception as e:
        return execution_failure_result(status="invalid_output", error=f"Invalid native JSON output: {e}", **common)


def run_group(manifest, *, group, allow_untrusted=False, only_enabled=True, check_ids=None):
    checks = select_checks(manifest, group=group, check_ids=check_ids, only_enabled=only_enabled)
    started_at = utc_now()
    start = time.monotonic()
    results = []
    for entry in checks:
        results.append(run_check(entry, allow_untrusted=allow_untrusted))
    finished_at = utc_now()
    return {
        "schema_version": SCHEMA_VERSION,
        "group": group,
        "runner_version": VERSION,
        "started_at": started_at,
        "finished_at": finished_at,
        "duration_ms": _ms_since(start),
        "status": "success",
        "checks": results,
    }


def write_group_result(result, results_dir, *, mode=0o644):
    path = os.path.join(results_dir, f"{result['group']}.json")
    atomic_write_json(path, result, mode=mode)
    return path


def run_manifest(manifest_path, *, results_dir, group=None, allow_untrusted=False, only_enabled=True, check_ids=None):
    manifest = load_manifest(manifest_path)
    groups = [group] if group else []
    if not groups:
        seen = set()
        for item in manifest["checks"]:
            g = item.get("group", "daily")
            if g not in seen:
                seen.add(g)
                groups.append(g)
    written = []
    for g in groups:
        result = run_group(manifest, group=g, allow_untrusted=allow_untrusted, only_enabled=only_enabled,
                           check_ids=check_ids)
        written.append(write_group_result(result, results_dir))
    return written
