import json
import os
import shutil
import subprocess
from abc import ABC, abstractmethod
from dataclasses import dataclass, fields
from datetime import datetime, timedelta
from itertools import combinations

MONITORING_ROLES = {"headroom", "refresh"}
MAINTENANCE_ROLES = {"scrub", "trim"}
OVERLAP_WINDOW = timedelta(hours=2)


def system_run(*args, timeout=60):
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, proc.stdout, proc.stderr
    except (OSError, subprocess.SubprocessError) as e:
        return 255, "", str(e)


@dataclass(frozen=True)
class MaintenanceTask:
    id: str
    title: str
    provider: str
    role: str
    state: str
    installed: bool
    enabled: bool
    tool: str = ""
    unit: str = ""
    schedule: str = ""
    next_run: str = ""
    details: tuple = ()
    capabilities: tuple = ("inspect",)

    def as_dict(self):
        out = {}
        for item in fields(self):
            value = getattr(self, item.name)
            out[item.name] = list(value) if isinstance(value, tuple) else value
        return out


class MaintenanceProvider(ABC):
    id = ""
    title = ""

    @abstractmethod
    def discover(self, run=None, which=None):
        raise NotImplementedError


def parse_unit_files(text):
    units = {}
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) < 2 or not parts[0].endswith(".timer"):
            continue
        units[parts[0]] = parts[1]
    return units


def parse_timers(text):
    timers = []
    for line in (text or "").splitlines():
        if "timers listed" in line:
            continue
        parts = line.split()
        if len(parts) < 5:
            continue
        index = None
        for i, part in enumerate(parts):
            if part.endswith(".timer"):
                index = i
                break
        if index is None:
            continue
        fields = parts[:index]
        unit = parts[index]
        activates = parts[index + 1] if index + 1 < len(parts) else ""
        schedule = " ".join(fields + [unit] + ([activates] if activates else []))
        next_run = ""
        if len(fields) >= 3:
            try:
                stamp = datetime.strptime(" ".join(fields[:3]), "%a %Y-%m-%d %H:%M:%S")
                next_run = stamp.isoformat()
            except ValueError:
                next_run = ""
        timers.append({
            "unit": unit,
            "activates": activates,
            "schedule": schedule,
            "next_run": next_run,
        })
    return timers


def _match_timer(unit, timer_unit, pattern):
    if pattern.endswith("@.timer"):
        return timer_unit.startswith(pattern[:-6])
    return timer_unit == unit


class BtrfsProvider(MaintenanceProvider):
    id = "btrfs"
    title = "Btrfs maintenance"
    ITEMS = (
        {"id": "btrfs-headroom", "title": "Btrfs headroom scan", "role": "headroom", "tool": "btrfs-headroom", "unit": "btrfs-headroom.timer"},
        {"id": "btrfs-scrub", "title": "Btrfs scrub", "role": "scrub", "tool": "btrfs", "unit": "btrfs-scrub@.timer"},
        {"id": "btrfsd", "title": "Btrfsd maintenance", "role": "scrub", "tool": "btrfsd", "unit": "btrfsd.timer"},
        {"id": "btrfsmaintenance-refresh", "title": "Btrfs maintenance config refresh", "role": "refresh", "tool": "btrfsmaintenance-refresh", "unit": "btrfsmaintenance-refresh.timer"},
        {"id": "fstrim", "title": "Filesystem TRIM", "role": "trim", "tool": "fstrim", "unit": "fstrim.timer"},
    )

    def discover(self, run=None, which=None):
        run = run or system_run
        which = which or shutil.which
        rc, out, _ = run("systemctl", "list-unit-files", "--no-legend", "--plain", timeout=60)
        unit_states = parse_unit_files(out if rc == 0 else "")
        rc, out, _ = run("systemctl", "list-timers", "--all", "--no-pager", "--plain", timeout=60)
        timers = parse_timers(out if rc == 0 else "")

        tasks = []
        for item in self.ITEMS:
            tool = which(item["tool"])
            state = ""
            for unit, unit_state in unit_states.items():
                if _match_timer(item["unit"], unit, item["unit"]):
                    state = unit_state
                    break
            matching = [timer for timer in timers if _match_timer(item["unit"], timer["unit"], item["unit"])]
            details = []
            if tool:
                details.append(f"tool: {tool}")
            else:
                details.append("tool: not installed")
            if matching:
                details.append("timers: " + ", ".join(timer["unit"] for timer in matching[:5]))
            else:
                details.append("timers: none scheduled")
            if state:
                details.append(f"unit state: {state}")
            else:
                details.append("unit state: not found")
            enabled = state in {"enabled", "static"}
            tasks.append(MaintenanceTask(
                id=item["id"],
                title=item["title"],
                provider=self.id,
                role=item["role"],
                state=state or ("available" if tool else "missing"),
                installed=bool(tool or state),
                enabled=enabled,
                tool=tool or "",
                unit=item["unit"],
                schedule=matching[0]["schedule"] if matching else "",
                next_run=matching[0]["next_run"] if matching else "",
                details=tuple(details),
            ))
        return tasks


PROVIDERS = (BtrfsProvider(),)


def _parse_next(task):
    if not task.next_run:
        return None
    try:
        return datetime.fromisoformat(task.next_run)
    except ValueError:
        return None


def detect_conflicts(tasks):
    conflicts = []
    active = [task for task in tasks if task.enabled and task.role in MAINTENANCE_ROLES]
    by_role = {}
    for task in active:
        by_role.setdefault(task.role, []).append(task)
    for role, group in sorted(by_role.items()):
        if len(group) > 1:
            conflicts.append({
                "id": f"multiple-{role}",
                "severity": "warning",
                "title": f"Multiple {role} schedules are active",
                "details": ", ".join(task.title for task in group),
                "tasks": [task.id for task in group],
            })
    for first, second in combinations(active, 2):
        start, end = _parse_next(first), _parse_next(second)
        if start and end and abs(start - end) <= OVERLAP_WINDOW:
            conflicts.append({
                "id": f"overlap-{first.id}-{second.id}",
                "severity": "warning",
                "title": "Maintenance schedules are close together",
                "details": f"{first.title} and {second.title} are scheduled within two hours",
                "tasks": [first.id, second.id],
            })
    managers = [task for task in tasks if task.enabled and task.id in {"btrfsd", "btrfsmaintenance-refresh"}]
    if len(managers) > 1:
        conflicts.append({
            "id": "multiple-btrfs-managers",
            "severity": "warning",
            "title": "Multiple Btrfs maintenance managers are active",
            "details": "Btrfsd and btrfsmaintenance-refresh may manage the same filesystem",
            "tasks": [task.id for task in managers],
        })
    return conflicts


def collect(run=None, which=None):
    run = run or system_run
    which = which or shutil.which
    tasks = []
    for provider in PROVIDERS:
        tasks.extend(provider.discover(run=run, which=which))
    return {"tasks": tasks, "conflicts": detect_conflicts(tasks)}


def serialize(model):
    return {
        "tasks": [task.as_dict() for task in model["tasks"]],
        "conflicts": list(model["conflicts"]),
    }


def execution_plan(task, action):
    if action == "inspect":
        return {
            "task": task.id,
            "action": action,
            "status": "available",
            "capabilities": list(task.capabilities),
            "progress": {"mode": "none", "cancelable": False},
            "message": "Inspection is read-only and available now",
        }
    if action in {"execute", "dry-run", "cancel", "progress"}:
        return {
            "task": task.id,
            "action": action,
            "status": "deferred",
            "capabilities": list(task.capabilities),
            "progress": {"mode": "stream-deferred", "cancelable": False},
            "message": f"{action} handling is designed but not implemented yet",
        }
    return {
        "task": task.id,
        "action": action,
        "status": "unsupported",
        "capabilities": list(task.capabilities),
        "progress": {"mode": "none", "cancelable": False},
        "message": f"Unsupported maintenance action: {action}",
    }


def render(model):
    tasks = model["tasks"]
    conflicts = model["conflicts"]
    lines = ["System Doctor maintenance", ""]
    if not tasks:
        lines.append("No maintenance providers found.")
    for task in tasks:
        lines.append(f"  * {task.title:<38} {task.state:<9} role={task.role}")
        if task.schedule:
            lines.append(f"      next: {task.schedule}")
        for detail in task.details:
            lines.append(f"      {detail}")
    lines.append("")
    if conflicts:
        lines.append("Conflicts:")
        for conflict in conflicts:
            lines.append(f"  ! {conflict['title']}: {conflict['details']}")
    else:
        lines.append("Conflicts: none detected")
    lines.append("Execution: inspect only; execute/progress/cancel handling is designed but deferred.")
    return "\n".join(lines)


def main(argv=None):
    argv = list(argv if argv is not None else [])
    model = collect()
    if "--json" in argv:
        print(json.dumps(serialize(model), indent=2, ensure_ascii=False))
    else:
        print(render(model))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
