import json
import os
import pwd
import stat
import time
from datetime import datetime, timezone

from . import SCHEMA_VERSION, VERSION

SEVERITY_RANK = {"info": 0, "warning": 1, "critical": 2}
STATUS_RANK = {"ok": 0, "warn": 1, "fail": 2}


def utc_now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def worst_status(*states):
    states = [s for s in states if s]
    return max(states, key=lambda s: STATUS_RANK.get(s, 0)) if states else "ok"


def severity_to_status(severity):
    return {"info": "info", "warning": "warn", "critical": "fail"}.get(severity, "warn")


def normalize_metrics(metrics):
    if not isinstance(metrics, dict):
        return None
    out = {}
    for key, value in metrics.items():
        if not isinstance(key, str) or not key:
            continue
        if isinstance(value, dict):
            if "value" not in value:
                continue
            item = {"value": value["value"]}
            if "unit" in value:
                item["unit"] = value["unit"]
            out[key] = item
        elif isinstance(value, (int, float, str, bool)) or value is None:
            out[key] = {"value": value}
    return out or None


def normalize_finding(finding, index=0):
    if not isinstance(finding, dict):
        raise ValueError(f"finding {index} is not an object")
    severity = finding.get("severity", "warning")
    if severity not in SEVERITY_RANK:
        raise ValueError(f"finding {index} has invalid severity")
    title = finding.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ValueError(f"finding {index} missing title")
    fid = finding.get("id") or f"finding-{index + 1}"
    if not isinstance(fid, str) or not fid:
        raise ValueError(f"finding {index} has invalid id")
    out = {"id": fid, "severity": severity, "title": title.strip()}
    resource = finding.get("resource")
    if isinstance(resource, str) and resource:
        out["resource"] = resource
    details = finding.get("details")
    if isinstance(details, str) and details.strip():
        out["details"] = details
    recommendation = finding.get("recommendation")
    if isinstance(recommendation, str) and recommendation.strip():
        out["recommendation"] = recommendation
    metrics = normalize_metrics(finding.get("metrics"))
    if metrics:
        out["metrics"] = metrics
    return out


def normalize_execution(execution=None):
    execution = execution or {}
    status = execution.get("status", "success")
    if status not in {"success", "failed", "timeout", "invalid_output"}:
        status = "failed"
    out = {
        "status": status,
        "exit_code": execution.get("exit_code"),
        "error": execution.get("error"),
    }
    for key in ("started_at", "finished_at", "duration_ms"):
        if key in execution and execution[key] is not None:
            out[key] = execution[key]
    if out["error"] is not None and not isinstance(out["error"], str):
        out["error"] = str(out["error"])
    return out


def normalize_check_result(data, *, fallback_id=None, fallback_name=None):
    if not isinstance(data, dict):
        raise ValueError("check result must be a JSON object")
    check = data.get("check") or {}
    if not isinstance(check, dict):
        raise ValueError("check must be an object")
    cid = check.get("id") or fallback_id
    name = check.get("name") or fallback_name or cid
    if not isinstance(cid, str) or not cid:
        raise ValueError("check.id missing")
    if not isinstance(name, str) or not name:
        raise ValueError("check.name missing")
    findings_in = data.get("findings") or []
    if not isinstance(findings_in, list):
        raise ValueError("findings must be a list")
    findings = [normalize_finding(f, i) for i, f in enumerate(findings_in)]
    out = {
        "schema_version": int(data.get("schema_version", SCHEMA_VERSION)),
        "check": {"id": cid, "name": name, "version": str(check.get("version", VERSION))},
        "execution": normalize_execution(data.get("execution")),
        "findings": findings,
    }
    meta = data.get("meta")
    if isinstance(meta, dict) and meta:
        out["meta"] = meta
    return out


def execution_failure_result(*, check_id, check_name, status, error, started_at=None, finished_at=None,
                             duration_ms=None, exit_code=None, check_version=VERSION):
    started_at = started_at or utc_now()
    finished_at = finished_at or utc_now()
    if duration_ms is None:
        duration_ms = 0
    return {
        "schema_version": SCHEMA_VERSION,
        "check": {"id": check_id, "name": check_name, "version": str(check_version)},
        "execution": {
            "started_at": started_at,
            "finished_at": finished_at,
            "duration_ms": int(duration_ms),
            "status": status,
            "exit_code": exit_code,
            "error": str(error) if error else status,
        },
        "findings": [],
    }


def native_result_from_legacy(legacy, *, started_at=None, finished_at=None, duration_ms=0):
    findings = []
    legacy_status = legacy.get("status", "ok")
    details = legacy.get("details") or []
    if legacy.get("events"):
        for event in legacy["events"]:
            sev = "warning" if legacy_status == "warn" else "critical" if legacy_status == "fail" else "info"
            findings.append({
                "id": str(event.get("key") or event.get("label") or "event"),
                "resource": legacy.get("id"),
                "severity": sev,
                "title": str(event.get("label") or legacy.get("summary") or legacy.get("title") or "Event"),
                "details": "\n".join(details) if details else None,
            })
    elif legacy_status in {"warn", "fail"}:
        sev = "warning" if legacy_status == "warn" else "critical"
        findings.append({
            "id": f"{legacy.get('id', 'check')}-status",
            "resource": legacy.get("id"),
            "severity": sev,
            "title": str(legacy.get("summary") or legacy.get("title") or "Issue"),
            "details": "\n".join(details) if details else None,
        })
    metrics = {}
    for gauge in legacy.get("gauges") or []:
        label = gauge.get("label")
        value = gauge.get("value")
        if isinstance(label, str) and isinstance(value, (int, float)):
            metrics[label.lower().replace(" ", "_").replace("/", "_")] = {
                "value": value,
                "unit": "percent",
            }
    if metrics and findings:
        findings[0]["metrics"] = metrics
    meta = {}
    if isinstance(legacy.get("summary"), str) and legacy["summary"].strip():
        meta["ok_summary"] = legacy["summary"].strip()
    if details:
        meta["details"] = details
    if legacy.get("info"):
        meta["info"] = True
    gauges = legacy.get("gauges") or []
    if gauges:
        meta["gauges"] = gauges
    started_at = started_at or utc_now()
    finished_at = finished_at or started_at
    return normalize_check_result({
        "schema_version": SCHEMA_VERSION,
        "check": {"id": legacy.get("id"), "name": legacy.get("title"), "version": VERSION},
        "execution": {
            "started_at": started_at,
            "finished_at": finished_at,
            "duration_ms": int(duration_ms),
            "status": "success",
            "exit_code": 0,
            "error": None,
        },
        "findings": findings,
        "meta": meta,
    })


def legacy_status_from_native(native):
    execution = native.get("execution") or {}
    if execution.get("status") != "success":
        return "fail"
    findings = native.get("findings") or []
    if not findings:
        return "ok"
    worst = "info"
    for finding in findings:
        sev = finding.get("severity", "warning")
        if SEVERITY_RANK.get(sev, 1) > SEVERITY_RANK.get(worst, 0):
            worst = sev
    return severity_to_status(worst)


def native_to_legacy(native, *, meta=None):
    native = normalize_check_result(native)
    meta = dict(meta or {})
    for key in ("ok_summary", "details", "gauges", "info"):
        if key in native.get("meta", {}):
            meta.setdefault(key, native["meta"][key])
    check = native["check"]
    execution = native["execution"]
    findings = native["findings"]
    status = legacy_status_from_native(native)
    details = []
    events = []
    summary = ""
    if execution["status"] != "success":
        status = "fail"
        summary = f"Check execution {execution['status']}"
        if execution.get("error"):
            details.append(str(execution["error"]))
    elif findings:
        titles = [f["title"] for f in findings if f.get("title")]
        summary = titles[0] if len(titles) == 1 else f"{len(findings)} finding(s): " + ", ".join(titles[:3])
        if len(titles) > 3:
            summary += " ..."
        for finding in findings:
            if finding.get("details"):
                for line in str(finding["details"]).splitlines():
                    if line:
                        details.append(line)
            elif finding.get("title") and len(findings) > 1:
                details.append(f"[{finding.get('severity', 'warning')}] {finding['title']}")
            if finding.get("recommendation"):
                details.append(f"Recommendation: {finding['recommendation']}")
        for finding in findings:
            key = "|".join([check["id"], finding.get("id", "finding"), finding.get("resource", "")])
            label = finding.get("title") or finding.get("id") or check["name"]
            events.append({"key": key, "label": label})
    else:
        summary = meta.get("ok_summary") or "OK"

    gauges = []
    for finding in findings:
        for name, metric in (finding.get("metrics") or {}).items():
            value = (metric or {}).get("value")
            unit = (metric or {}).get("unit")
            if unit == "percent" and isinstance(value, (int, float)):
                gauges.append({"label": name.replace("_", " ").upper()[:12], "value": max(0.0, min(100.0, float(value)))})
    seen = []
    uniq_gauges = []
    for gauge in gauges:
        if gauge["label"] in seen:
            continue
        seen.append(gauge["label"])
        uniq_gauges.append(gauge)

    if not findings and execution["status"] == "success" and meta.get("details"):
        details = [str(line) for line in meta["details"]]
    out = {
        "id": check["id"],
        "title": check["name"],
        "status": "info" if status == "info" else status,
        "summary": meta.get("ok_summary") if not findings and execution["status"] == "success" else summary,
        "details": details,
    }
    if not isinstance(out["summary"], str):
        out["summary"] = summary or "OK"
    if meta.get("gauges"):
        out["gauges"] = meta["gauges"]
    elif uniq_gauges:
        out["gauges"] = uniq_gauges
    if events:
        out["events"] = events
        out["keys"] = [e["key"] for e in events]
    if status == "info" or meta.get("info") or (not findings and execution["status"] == "success" and meta.get("info")):
        out["info"] = True
        if out["status"] == "info":
            out["status"] = "ok"
    if execution["status"] != "success":
        out["execution_error"] = {
            "status": execution["status"],
            "error": execution.get("error"),
            "exit_code": execution.get("exit_code"),
        }
    return out


def parse_nagios_output(stdout, exit_code):
    text = (stdout or "").replace("\r\n", "\n").replace("\r", "\n")
    first, _, rest = text.partition("\n")
    main, sep, perf = first.partition("|")
    long_text = rest
    if sep:
        # If perfdata continues on later lines, keep them as details, not metrics.
        pass
    details = [line for line in long_text.split("\n") if line.strip()]
    perf_text = perf.strip()
    if sep and rest:
        # Nagios allows additional perfdata lines after '|'
        for line in rest.splitlines():
            if line.strip() and "=" in line and " " not in line.split("=", 1)[0]:
                perf_text = (perf_text + " " + line.strip()).strip()
            elif line.strip():
                details.append(line)
    return main.strip(), details, perf_text


def parse_nagios_perfdata(perf_text):
    metrics = {}
    if not perf_text:
        return metrics
    for token in perf_text.split():
        if "=" not in token:
            continue
        label, value_part = token.split("=", 1)
        label = label.strip("'\"")
        value_part = value_part.split(";", 1)[0]
        unit = ""
        num = value_part
        while num and not (num[-1].isdigit() or num[-1] in ".-"):
            unit = num[-1] + unit
            num = num[:-1]
        try:
            value = float(num)
        except ValueError:
            continue
        metrics[label] = {"value": value}
        if unit:
            metrics[label]["unit"] = {"%": "percent", "s": "seconds", "ms": "milliseconds", "B": "bytes"}.get(unit, unit)
    return metrics


def nagios_to_native(*, check_id, check_name, stdout, exit_code, started_at, finished_at, duration_ms, stderr=None,
                     command_timed_out=False):
    title, details, perf = parse_nagios_output(stdout, exit_code)
    details_text = "\n".join(details) if details else None
    metrics = parse_nagios_perfdata(perf)
    if command_timed_out:
        return execution_failure_result(check_id=check_id, check_name=check_name, status="timeout",
                                        error=(stderr or title or "Command timed out"), started_at=started_at,
                                        finished_at=finished_at, duration_ms=duration_ms, exit_code=exit_code)
    if exit_code == 0:
        findings = []
    elif exit_code in (1, 2):
        findings = [{
            "id": "nagios-status",
            "resource": check_id,
            "severity": "warning" if exit_code == 1 else "critical",
            "title": title or check_name,
            "details": details_text,
            "metrics": metrics or None,
        }]
    else:
        return execution_failure_result(check_id=check_id, check_name=check_name, status="failed",
                                        error=(stderr or title or f"Nagios plugin exited with {exit_code}"),
                                        started_at=started_at, finished_at=finished_at, duration_ms=duration_ms,
                                        exit_code=exit_code)
    return normalize_check_result({
        "schema_version": SCHEMA_VERSION,
        "check": {"id": check_id, "name": check_name, "version": VERSION},
        "execution": {
            "started_at": started_at,
            "finished_at": finished_at,
            "duration_ms": int(duration_ms),
            "status": "success",
            "exit_code": exit_code,
            "error": None,
        },
        "findings": findings,
    })


def json_tool_to_native(*, check_id, check_name, stdout, exit_code, started_at, finished_at, duration_ms, stderr=None,
                        command_timed_out=False):
    if command_timed_out:
        return execution_failure_result(check_id=check_id, check_name=check_name, status="timeout",
                                        error=(stderr or "Command timed out"), started_at=started_at,
                                        finished_at=finished_at, duration_ms=duration_ms, exit_code=exit_code)
    try:
        data = json.loads(stdout) if stdout.strip() else {}
    except ValueError as e:
        return execution_failure_result(check_id=check_id, check_name=check_name, status="invalid_output",
                                        error=f"Invalid JSON output: {e}", started_at=started_at,
                                        finished_at=finished_at, duration_ms=duration_ms, exit_code=exit_code)
    if exit_code != 0:
        return execution_failure_result(check_id=check_id, check_name=check_name, status="failed",
                                        error=(stderr or f"Tool exited with {exit_code}"), started_at=started_at,
                                        finished_at=finished_at, duration_ms=duration_ms, exit_code=exit_code)
    try:
        if isinstance(data, dict) and "check" in data and "execution" in data:
            return normalize_check_result(data, fallback_id=check_id, fallback_name=check_name)
        if isinstance(data, dict) and "findings" in data:
            return normalize_check_result({
                "schema_version": SCHEMA_VERSION,
                "check": {"id": check_id, "name": check_name, "version": VERSION},
                "execution": {
                    "started_at": started_at, "finished_at": finished_at, "duration_ms": int(duration_ms),
                    "status": "success", "exit_code": exit_code, "error": None,
                },
                "findings": data.get("findings") or [],
            }, fallback_id=check_id, fallback_name=check_name)
        if isinstance(data, list):
            return normalize_check_result({
                "schema_version": SCHEMA_VERSION,
                "check": {"id": check_id, "name": check_name, "version": VERSION},
                "execution": {
                    "started_at": started_at, "finished_at": finished_at, "duration_ms": int(duration_ms),
                    "status": "success", "exit_code": exit_code, "error": None,
                },
                "findings": data,
            }, fallback_id=check_id, fallback_name=check_name)
    except ValueError as e:
        return execution_failure_result(check_id=check_id, check_name=check_name, status="invalid_output",
                                        error=str(e), started_at=started_at, finished_at=finished_at,
                                        duration_ms=duration_ms, exit_code=exit_code)
    return execution_failure_result(check_id=check_id, check_name=check_name, status="invalid_output",
                                    error="JSON tool output must be a native result, {findings:[...]}, or a findings list",
                                    started_at=started_at, finished_at=finished_at, duration_ms=duration_ms,
                                    exit_code=exit_code)


def validate_manifest(data):
    if not isinstance(data, dict):
        raise ValueError("manifest must be a JSON object")
    version = data.get("schema_version", SCHEMA_VERSION)
    if version != SCHEMA_VERSION:
        raise ValueError(f"unsupported manifest schema_version: {version}")
    checks = data.get("checks")
    if not isinstance(checks, list) or not checks:
        raise ValueError("manifest.checks must be a non-empty list")
    seen = set()
    normalized = []
    for i, item in enumerate(checks):
        if not isinstance(item, dict):
            raise ValueError(f"manifest check {i} must be object")
        cid = item.get("id")
        name = item.get("name") or cid
        command = item.get("command")
        adapter = item.get("adapter", "native-json")
        group = item.get("group", "daily")
        if not isinstance(cid, str) or not cid:
            raise ValueError(f"manifest check {i} missing id")
        if cid in seen:
            raise ValueError(f"duplicate check id: {cid}")
        seen.add(cid)
        if not isinstance(name, str) or not name:
            raise ValueError(f"check {cid} missing name")
        if not isinstance(command, list) or not command or not all(isinstance(x, str) and x for x in command):
            raise ValueError(f"check {cid} command must be non-empty string list")
        if adapter not in {"native-json", "nagios", "json-tool"}:
            raise ValueError(f"check {cid} has unsupported adapter {adapter}")
        if not isinstance(group, str) or not group:
            raise ValueError(f"check {cid} missing group")
        timeout = item.get("timeout", 60)
        if not isinstance(timeout, (int, float)) or timeout <= 0:
            raise ValueError(f"check {cid} has invalid timeout")
        entry = {
            "id": cid,
            "name": name,
            "command": command,
            "adapter": adapter,
            "group": group,
            "enabled": bool(item.get("enabled", True)),
            "timeout": int(timeout),
        }
        if "privilege" in item:
            entry["privilege"] = item["privilege"]
        normalized.append(entry)
    return {"schema_version": version, "checks": normalized}


def trust_check_command(command, *, allow_untrusted=False):
    exe = command[0]
    if not os.path.isabs(exe):
        raise ValueError(f"command must use absolute path: {exe}")
    st = os.stat(exe)
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"command is not a regular file: {exe}")
    if not os.access(exe, os.X_OK):
        raise ValueError(f"command is not executable: {exe}")
    if allow_untrusted or os.geteuid() != 0:
        return
    if st.st_uid != 0:
        owner = pwd.getpwuid(st.st_uid).pw_name if st.st_uid else str(st.st_uid)
        raise ValueError(f"command not trusted (owner {owner}): {exe}")
    if st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise ValueError(f"command not trusted (group/world writable): {exe}")
    parent = os.path.dirname(exe)
    pst = os.stat(parent)
    if pst.st_uid != 0 or (pst.st_mode & (stat.S_IWGRP | stat.S_IWOTH)):
        raise ValueError(f"command directory not trusted: {parent}")


def atomic_write_json(path, data, mode=0o644):
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        dfd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
