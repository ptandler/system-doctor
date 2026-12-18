import json
import re
import shutil

OK, WARN, FAIL = "ok", "warn", "fail"
RANK = {OK: 0, WARN: 1, FAIL: 2}

UNIT_NAMES = (
    "btrfs-headroom.timer",
    "btrfs-scrub@.timer",
    "btrfsd.timer",
    "fstrim.timer",
    "btrfsmaintenance-refresh.timer",
)
TOOL_NAMES = (
    "btrfs-headroom",
    "btrfs",
    "btrfsd",
    "fstrim",
    "btrfsmaintenance-refresh",
)

GAUGE_LIMITS = {
    "DATA_USED": (90, 95),
    "META_USED": (80, 90),
    "RAW_ALLOC": (95, 98),
    "GLOBAL_RSVR": (80, 90),
}


def worst(*states):
    states = [s for s in states if s]
    return max(states, key=lambda s: RANK.get(s, 0)) if states else OK


def parse_bytes(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    match = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)\s*([KMGTPE]?i?B|B)?\s*", str(value), re.I)
    if not match:
        return None
    number = float(match.group(1))
    unit = (match.group(2) or "B").upper()
    multipliers = {
        "B": 1,
        "KB": 1000,
        "MB": 1000 ** 2,
        "GB": 1000 ** 3,
        "TB": 1000 ** 4,
        "PB": 1000 ** 5,
        "EB": 1000 ** 6,
        "KIB": 1024,
        "MIB": 1024 ** 2,
        "GIB": 1024 ** 3,
        "TIB": 1024 ** 4,
        "PIB": 1024 ** 5,
        "EIB": 1024 ** 6,
    }
    return number * multipliers.get(unit, 1)


def format_bytes(value):
    number = parse_bytes(value)
    if number is None:
        return str(value)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB", "PiB"):
        if abs(number) < 1024 or unit == "PiB":
            return f"{number:.0f} {unit}" if unit == "B" else f"{number:.1f} {unit}"
        number /= 1024
    return f"{number:.1f} PiB"


def percent(used, total):
    used = parse_bytes(used)
    total = parse_bytes(total)
    if used is None or total is None or total <= 0:
        return None
    return round(100.0 * used / total, 1)


def gauge(label, value):
    item = {"label": label, "value": max(0.0, min(100.0, round(float(value), 1)))}
    if label in GAUGE_LIMITS:
        warn, fail = GAUGE_LIMITS[label]
        item["warn"] = warn
        item["fail"] = fail
    return item


def merge_gauges(gauges):
    merged = {}
    for item in gauges:
        label = item.get("label")
        if not label:
            continue
        current = merged.get(label)
        if current is None or item.get("value", 0) > current.get("value", 0):
            merged[label] = item
    return [merged[k] for k in sorted(merged)]


def discover(run):
    rc, out, _ = run("findmnt", "-J", "-l", "-o", "TARGET,SOURCE,FSTYPE,UUID", "-t", "btrfs", timeout=60)
    if rc != 0 or not out.strip():
        return []
    try:
        filesystems = json.loads(out).get("filesystems") or []
    except (ValueError, AttributeError):
        return []
    found = []
    seen = set()
    for entry in filesystems:
        if not isinstance(entry, dict) or entry.get("fstype") != "btrfs":
            continue
        mount = entry.get("target")
        if not isinstance(mount, str) or not mount:
            continue
        key = entry.get("uuid") or re.sub(r"\[.*\]$", "", str(entry.get("source") or ""))
        if key in seen:
            continue
        seen.add(key)
        found.append({"mount": mount, "source": entry.get("source") or "", "uuid": key})
    return found


def headroom(run, mount):
    rc, out, _ = run("btrfs-headroom", "scan", "--format", "json", mount, timeout=60)
    if rc != 0 or not out.strip():
        return None
    try:
        data = json.loads(out)
    except ValueError:
        return None
    if not isinstance(data, dict) or not data.get("reports"):
        return None
    return data


def _choose_report(data, mount):
    reports = data.get("reports") or []
    if mount:
        for report in reports:
            observation = report.get("observation") or {}
            filesystem = observation.get("filesystem") or {}
            if mount in (filesystem.get("mountpoints") or []):
                return report
    return reports[0] if reports else {}


def analyze_headroom(data, *, mount=None):
    report = _choose_report(data, mount)
    observation = report.get("observation") or {}
    health = report.get("health") or {}
    severity = str(health.get("severity") or "").lower()
    status = {"ok": OK, "info": OK, "warning": WARN, "critical": FAIL}.get(severity, WARN)
    details = []
    gauges = []

    for reason in health.get("reasons") or []:
        code = str(reason.get("code") or "REASON")
        summary = str(reason.get("summary") or "").strip()
        details.append(f"{code}: {summary}" if summary else code)
    if status != OK and not details:
        details.append(f"headroom severity: {severity or 'unknown'}")
    if severity not in {"ok", "info", "warning", "critical"}:
        details.append(f"headroom severity unknown: {severity or 'missing'}")

    for info in observation.get("space_infos") or []:
        kind = str(info.get("kind") or "").lower()
        if kind not in {"data", "metadata", "system"}:
            continue
        used = percent(info.get("logical_used"), info.get("logical_total"))
        if used is None:
            continue
        label = {"data": "DATA_USED", "metadata": "META_USED", "system": "SYSTEM_USED"}[kind]
        details.append(f"{kind.capitalize()} allocation: {used:.1f}% used")
        if label in GAUGE_LIMITS:
            gauges.append(gauge(label, used))

    devices = observation.get("devices") or []
    size = sum(parse_bytes(d.get("size")) or 0 for d in devices)
    unallocated = sum(parse_bytes(d.get("unallocated")) or 0 for d in devices)
    raw_alloc = percent(size - unallocated, size)
    if raw_alloc is not None:
        details.append(f"Raw device allocated: {raw_alloc:.1f}% ({format_bytes(size - unallocated)} of {format_bytes(size)})")
        gauges.append(gauge("RAW_ALLOC", raw_alloc))
    missing = [d.get("path") or str(d.get("devid")) for d in devices if d.get("missing")]
    unwritable = [d.get("path") or str(d.get("devid")) for d in devices if d.get("writable") is False]
    if missing:
        details.append("Missing devices: " + ", ".join(missing))
        status = worst(status, FAIL if severity == "critical" else WARN)
    if unwritable:
        details.append("Unwritable devices: " + ", ".join(unwritable))
        status = worst(status, WARN)

    reserve = observation.get("global_reserve") or {}
    reserve_used = percent(reserve.get("consumed"), reserve.get("size"))
    if reserve_used is not None:
        details.append(f"Global reserve used: {reserve_used:.1f}%")
        gauges.append(gauge("GLOBAL_RSVR", reserve_used))

    statfs = observation.get("statfs") or {}
    available = parse_bytes(statfs.get("available"))
    if available is not None and not details:
        details.append(f"statfs available: {format_bytes(available)}")

    completeness = (observation.get("collection") or {}).get("completeness")
    if completeness and completeness != "complete":
        details.append(f"Collection completeness: {completeness}")
        status = worst(status, WARN)

    return {"status": status, "details": details, "gauges": merge_gauges(gauges)}


def analyze_usage(text):
    details = []
    gauges = []
    status = OK
    overall = {}
    for line in (text or "").splitlines():
        match = re.match(r"\s*([^:]+):\s+([0-9]+(?:\.[0-9]+)?\s*[KMGTPE]?i?B)\b", line, re.I)
        if match:
            overall[match.group(1).strip()] = match.group(2)

    device_size = parse_bytes(overall.get("Device size"))
    device_allocated = parse_bytes(overall.get("Device allocated"))
    raw_alloc = percent(device_allocated, device_size)
    if raw_alloc is not None:
        details.append(f"Raw device allocated: {raw_alloc:.1f}%")
        gauges.append(gauge("RAW_ALLOC", raw_alloc))
        if raw_alloc >= 98:
            status = worst(status, FAIL)
        elif raw_alloc >= 95:
            status = worst(status, WARN)

    for line in (text or "").splitlines():
        match = re.match(r"\s*(Data|Metadata|System),[^:]*:\s*Size:(\S+),\s*Used:(\S+)(?:\s+\(([\d.]+)%\))?", line, re.I)
        if not match:
            continue
        kind = match.group(1).lower()
        used = percent(match.group(3), match.group(2))
        if used is None:
            continue
        label = {"data": "DATA_USED", "metadata": "META_USED", "system": "SYSTEM_USED"}[kind]
        details.append(f"{kind.capitalize()} allocation: {used:.1f}% used")
        if label in GAUGE_LIMITS:
            gauges.append(gauge(label, used))
        if kind == "metadata":
            if used >= 90:
                status = worst(status, FAIL)
            elif used >= 80:
                status = worst(status, WARN)
        elif kind == "data" and used >= 95:
            status = worst(status, WARN)

    reserve_match = re.search(r"Global reserve:\s+(\S+)\s+\(used:\s*(\S+)\)", text or "", re.I)
    if reserve_match:
        reserve_used = percent(reserve_match.group(2), reserve_match.group(1))
        if reserve_used is not None:
            details.append(f"Global reserve used: {reserve_used:.1f}%")
            gauges.append(gauge("GLOBAL_RSVR", reserve_used))

    if not details:
        details.append("btrfs filesystem usage output not readable")
        status = WARN
    return {"status": status, "details": details, "gauges": merge_gauges(gauges)}


def analyze_device_stats(text):
    errors = {}
    for line in (text or "").splitlines():
        match = re.match(r"\[(.+)\]\.(\w+)\s+(\d+)", line)
        if match and int(match.group(3)) > 0:
            errors[match.group(2)] = int(match.group(3))
    if not errors:
        return {"status": OK, "details": ["Device stats: no errors"]}
    critical = {"corruption_errs", "read_io_errs", "write_io_errs"}
    status = FAIL if critical.intersection(errors) else WARN
    details = ["Device errors: " + ", ".join(f"{key} {value}" for key, value in sorted(errors.items()))]
    return {"status": status, "details": details}


def maintenance_report(run, which=None):
    which = which or shutil.which
    tools = sorted(name for name in TOOL_NAMES if which(name))
    units = {}
    rc, out, _ = run("systemctl", "list-unit-files", "--no-legend", "--plain", timeout=60)
    if rc == 0:
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0] in UNIT_NAMES:
                units[parts[0]] = parts[1]
    details = [
        "Maintenance tools: " + (", ".join(tools) if tools else "none detected"),
        "Maintenance timers: " + (", ".join(f"{name} {state}" for name, state in sorted(units.items())) if units else "none detected"),
    ]
    return {"tools": tools, "units": units, "details": details}
