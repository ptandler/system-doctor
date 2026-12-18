# System Doctor – Architecture and Development Plan

## 1. Goals

Evolve System Doctor into a lightweight, extensible system health-monitoring application.

The architecture should provide:

- Independent health checks with individual schedules and enablement.
- A common, language-independent interface for native checks.
- Compatibility with existing monitoring checks and tools.
- Separation of privileged and unprivileged checks.
- Minimal resource consumption and no interference with normal system usage.
- Reliable execution and failure isolation.
- A common result format and aggregation mechanism.
- Desktop notifications and a persistent system tray indicator.
- A foundation for integrating existing maintenance tools without duplicating their functionality.

**Core architectural principle:**

Independent check executables, scheduled by a small number of systemd services, communicating through common protocols and producing standardized results.

No permanent root daemon should be required for periodic health checks.

---

## 2. Target architecture

```text
                       systemd
                          |
             +------------+------------+
             |            |            |
           quick        storage       daily
           timer         timer        timer
             |            |            |
          service       service      service
             |            |            |
         +--------+   +--------+   +--------+
         | checks |   | checks |   | checks |
         +--------+   +--------+   +--------+
             |            |            |
             +------------+------------+
                          |
               JSON result files (one per group)
                  /var/lib/system-doctor/results/
                          |
                          v
                 System Doctor UI (unprivileged)
                    reads & merges files
                          |
              +-----------+-----------+
              |                       |
           Dashboard              System tray
              |
         Notifications
```

The architecture has four main components:

1. **Check executables:** Independent programs implementing individual checks.
2. **Execution services:** A small number of systemd services that execute selected checks.
3. **Result store:** Independent JSON result files, one per execution group (atomic writes).
4. **Desktop application:** An unprivileged process that reads/aggregates result files, displays status and handles notifications.

Maintenance tasks are a separate subsystem with their own execution and permission model.

D-Bus change signals are deferred; v1 UI polls/watches result files on startup and periodically (and may use file mtime/inotify). Result files are the source of truth.

---

## 3. Check execution model

### 3.1 Independent check executables

Each check is an independent executable. It may be implemented in Python, Rust, Go, shell or another suitable language.

Checks should not need to know about the System Doctor GUI, systemd or other checks.

They communicate through a common execution interface. New checks should use the native System Doctor JSON protocol; existing checks can use supported compatibility adapters.

### 3.2 Native System Doctor JSON protocol

The native protocol is the preferred interface for newly developed checks.

**Input:** JSON configuration via stdin (may be `{}` / minimal for v1).

**Output:** JSON result via stdout.

**Diagnostics:** stderr (captured for execution errors/logging; not parsed as result).

**Exit code:** Indicates execution success or failure, not system health.

#### Check result (native)

```json
{
  "schema_version": 1,
  "check": {
    "id": "btrfs",
    "name": "Btrfs health",
    "version": "1.0"
  },
  "execution": {
    "started_at": "2026-12-18T08:30:00Z",
    "finished_at": "2026-12-18T08:30:00Z",
    "duration_ms": 143,
    "status": "success",
    "exit_code": 0,
    "error": null
  },
  "findings": [
    {
      "id": "metadata-headroom",
      "resource": "/",
      "severity": "warning",
      "title": "Low metadata allocation headroom",
      "details": "Btrfs metadata allocation may fail even when df shows free space. Unallocated device space is low.",
      "recommendation": "Inspect Btrfs allocation and consider balancing.",
      "metrics": {
        "unallocated_bytes": {
          "value": 1258291200,
          "unit": "bytes"
        }
      }
    }
  ]
}
```

#### Semantics

- `execution.status`: `success | failed | timeout | invalid_output`.
- `exit_code`: process exit code (or synthetic value for timeout/launch failure).
- `error`: short machine/human-readable error message when execution did not succeed.
- `findings`: health findings produced by the check. May be empty on healthy `success`.

Exit code semantics:

- `0`: Check executed successfully, regardless of health status.
- Non-zero: Check execution failed (runner records execution failure).

For example, a check that successfully detects a critical disk condition must still exit with code `0` and report a `critical` finding.

A successful check with no findings means everything checked is healthy.

An execution failure is **not** a health finding. The runner must produce a result entry with `execution.status != success`, `findings: []`, and `error` populated. It must not be rendered as "OK". It must not silently erase the fact that the latest execution failed.

#### Findings

- `check.id` identifies the check implementation (stable).
- `finding.id` identifies the kind of problem (stable).
- `resource` identifies the affected filesystem, device, service, etc. (stable where possible).
- `severity` describes health: `info | warning | critical`.
- `title` is the short human label (required). No separate `summary` field (avoid redundancy).
- `details` is optional longer explanation.
- `recommendation` is optional.
- `metrics` is optional structured data.

A check may return multiple findings. The protocol should be versioned and documented. Optional fields may be omitted.

#### Group result file (runner output)

Each execution group writes one JSON file:

```json
{
  "schema_version": 1,
  "group": "storage",
  "started_at": "2026-12-18T08:30:00Z",
  "finished_at": "2026-12-18T08:30:04Z",
  "duration_ms": 4123,
  "status": "success",
  "checks": [ /* check result objects as above */ ]
}
```

- `group.status` reflects runner-level execution (`success` even if some checks reported health warnings; `failed`/`partial` may be used if runner itself had issues — v1: `success` when run completed, individual check execution statuses carry failures).
- UI aggregates by reading all group files.

### 3.3 Compatibility with existing monitoring checks

System Doctor should not require existing monitoring tools to adopt its native protocol.

Instead, introduce adapters that translate existing output into native System Doctor check results/findings.

#### Nagios Monitoring Plugin API (v1)

Support existing Nagios-compatible plugins:

- Exit codes: OK (0), WARNING (1), CRITICAL (2), UNKNOWN (3).
- Human-readable status output (first line = `title`).
- Optional performance data after the `|` separator.

Mapping:

- Exit 0/1/2 => `execution.status=success`, finding severity `info`/`warning`/`critical` (or no finding for OK, depending on check; default: OK => no finding, WARN/CRIT => one finding).
- Exit 3 or timeout/invalid output => `execution.status=failed`/`timeout`/`invalid_output` (execution problem), not a health-critical finding unless explicitly configured.
- Perfdata parsed into `metrics` when feasible.

This provides access to a large ecosystem (`check_disk`, `check_load`, `check_procs`, `check_swap`, `check_sensors`/lm-sensors wrappers, contrib `check_smart`, systemd/update checks, etc.).

#### External tools with structured JSON output (v1)

Consume JSON directly through small tool-specific adapters.

Examples:

- `btrfs-headroom`
- `btrfs`/`btrfs-progs` JSON-capable commands
- Other system utilities with stable JSON

Adapters translate tool-specific data into the common finding model.

#### Checkmk local checks (later)

Consider after v1. Simple line-based multi-service output; maps well to multiple findings.

#### Prometheus / OpenMetrics (later, optional)

Metrics-oriented, not primary for health findings. Defer. If added later, use only as optional metrics import/export, not the native check protocol.

### 3.4 Protocol selection

| Check type | Interface | Phase |
|---|---|---|
| New System Doctor checks | Native JSON protocol | v1 |
| Existing Nagios plugins | Nagios adapter | v1 |
| Tools with JSON output | Tool-specific JSON adapter | v1 |
| Checkmk local checks | Checkmk adapter | later |
| Prometheus exporters | Optional metrics adapter | later / not planned for v1 |

Keep adapters independent from the check runner. The runner works with normalized results regardless of the original protocol.

### 3.5 Check metadata

Each check is declared in a JSON manifest (system-installed, root-owned). The runner only executes configured checks.

Metadata fields:

- Stable `id` and display `name`.
- `command` (absolute path) and optional `args` (array; no shell interpolation).
- `adapter`/protocol type (`native-json`, `nagios`, `json-tool`, ...).
- `group` / execution group.
- `enabled` (default).
- Required/optional dependencies (commands, files, capabilities).
- Required privilege (`user`/`root`/dedicated group).
- `timeout_seconds`.
- Resource hints (optional).
- Environment restrictions (optional).

Rules:

- No arbitrary user-supplied executables with elevated privileges.
- Custom checks are allowed only via explicit manifest/config entry pointing to a trusted installed executable.
- Manifest/schema is JSON (project already uses JSON; no new config format dependency).

---

## 4. Execution services and scheduling

Use a small number of systemd timers and corresponding oneshot services.

Checks are grouped by execution requirements and frequency, not by implementation language.

Possible initial groups:

| Group | Typical interval | Example checks |
|---|---:|---|
| Quick | 1–2 hours | Temperatures, services, disk space |
| Storage | 4–6 hours | Btrfs, SMART, device errors |
| Daily | 24 hours | Logs, package updates, longer checks |

These are initial suggestions, not fixed schedules.

Each group has:

- A systemd timer.
- A oneshot service.
- A JSON config/manifest selection listing checks to execute.
- A dedicated result file: `/var/lib/system-doctor/results/<group>.json`.

The service executes configured checks sequentially initially. A failure or timeout in one check must not prevent subsequent checks from running.

### Execution behavior

- Per-check timeout enforced by runner; timeout => `execution.status=timeout`.
- Runner captures stdout/stderr; invalid/empty JSON for native checks => `invalid_output`.
- Partial output is not trusted as success.
- Overall service timeout also set in systemd.
- No overlapping executions of the same group (`systemd` oneshot + timer defaults; avoid concurrency).

### Resource policies

- Low CPU scheduling priority (`Nice`).
- Idle I/O scheduling priority.
- Per-check execution timeout.
- Overall service timeout.
- No overlapping executions of the same group.
- Optional battery-aware scheduling for expensive checks.
- Avoid expensive checks while the system is under heavy load, where practical.

Start with sequential execution. Introduce bounded parallelism only if measurements demonstrate a need.

---

## 5. Privilege separation and security

Checks should run with the least privileges necessary.

Examples:

| Check | Suggested privilege |
|---|---|
| Temperatures | Unprivileged |
| Disk space | Unprivileged |
| Service status | Unprivileged where possible |
| Package update availability | Unprivileged |
| Btrfs allocator information | Depends on selected tools and access requirements |
| Device statistics | Depends on device and ioctl permissions |
| SMART information | Often requires elevated privileges |

Use separate systemd services for privileged and unprivileged execution groups where appropriate.

Apply systemd sandboxing:

- `NoNewPrivileges=yes`
- `ProtectSystem=strict`
- `ProtectHome=yes`
- `PrivateTmp=yes`
- Restricted filesystem access.
- Restricted device access.
- Appropriate capability restrictions.
- Resource limits where useful.

The UI and notification components should always run unprivileged.

Result store security:

- `/var/lib/system-doctor/results/` root-owned.
- Result files written atomically by runner service.
- Files readable by UI but not world-writable; default to root:root 0644 unless testing shows sensitive data requiring a dedicated group (decide during implementation).
- Do not expose secrets/tokens in results.

---

## 6. Result storage and communication

### 6.1 Independent result files

Each execution service writes exactly one result file.

Example:

```text
/var/lib/system-doctor/results/
    quick.json
    storage.json
    daily.json
```

Advantages:

- No concurrent writes between services.
- Simple implementation.
- Atomic updates.
- Easy debugging.
- Easy manual inspection.
- No database dependency initially.

Write results atomically using a temporary file in the same directory, fsync, then atomic rename.

Each group report contains:

- Schema version.
- Execution group ID.
- Execution timestamps / duration.
- Runner/group status.
- Individual check results (including execution status and findings).
- Per-check durations.
- Error information.

A failed check execution is recorded in that check's result entry (`execution.status=failed|timeout|invalid_output`, `error` set). It must not look like a healthy check. v1 may replace the prior check entry in the group file; UI should display execution failure prominently.

### 6.2 UI refresh (v1, no D-Bus)

- Result files are the authoritative state.
- UI loads all `results/*.json` on startup and merges them.
- UI refreshes periodically and/or on file change (mtime/inotify) as a lightweight fallback.
- If UI is not running when checks finish, nothing is lost.
- Migration/compat: UI can also read legacy `/var/lib/system-doctor/report.json` during transition if present, mapping it into the same internal model.

D-Bus change signals are deferred (possible later optimization; would still not be source of truth).

---

## 7. Health-check architecture

All checks produce the same normalized result format, independently of their implementation or original protocol.

A check result can contain multiple findings.

Each finding should have:

- Stable `id`.
- `severity` (`info`, `warning`, `critical`).
- `title`.
- Optional `details`.
- Optional `recommendation`.
- Optional structured `metrics`.
- Optional `resource`.

Keep execution errors separate from health findings.

A check that cannot execute is not equivalent to a check that found a healthy system.

Aggregation rules (UI):

- Overall state considers worst health severity among successful checks and also surfaces execution failures.
- Acknowledgement/dedupe key: `group + check.id + finding.id + resource` (stable IDs, not display text).
- Unchanged findings should not re-notify.

### Initial checks

Extract existing checks from System Doctor into independent executables/modules:

- System information.
- Drives and device health.
- Disk space.
- Temperatures.
- Failed services.
- Logs and crashes.
- Package updates.

Preserve current check functionality and existing report semantics where practical.

---

## 8. Btrfs health checks

Add a dedicated Btrfs check using existing tools wherever possible.

Potential information sources:

| Information | Source |
|---|---|
| Device error counters | `btrfs device stats` |
| Allocation headroom | `btrfs-headroom` |
| Data and metadata usage | `btrfs filesystem usage` / `btrfs-headroom` |
| Scrub status | Existing Btrfs/systemd facilities |
| Maintenance schedules | `btrfsd` / `btrfsmaintenance` |

In particular, integrate `btrfs-headroom` rather than reimplementing its allocator analysis.

The check should:

- Discover Btrfs filesystems.
- Detect available tools and capabilities.
- Collect read-only information.
- Translate tool-specific output into common findings.
- Report missing optional tools as unavailable capabilities (info/finding or execution note, not crash).
- Detect allocation and metadata pressure, not just filesystem free space.
- Distinguish device errors from allocation problems.

Health checks must not initiate balance, scrub, defragmentation or other maintenance operations.

---

## 9. Notifications and system tray

Introduce a central notification component in the unprivileged desktop application.

Responsibilities:

- Read and aggregate findings from all result files.
- Determine overall system health.
- Detect newly appearing or worsening findings.
- Avoid repeatedly notifying about unchanged problems.
- Allow users to acknowledge findings.
- Deliver desktop notifications.

The tray application should:

- Show the overall health state.
- Indicate when new findings are available.
- Provide access to warnings and errors.
- Open the dashboard.
- Allow manual execution of checks.
- Show the last successful execution time.

Keep notification decisions separate from individual checks. Checks report facts; the UI decides what deserves the user's attention.

---

## 10. Maintenance subsystem

Maintenance tasks are separate from health checks.

They can use a similar provider/executable model but need a different protocol because they may:

- Change system state.
- Run for extended periods.
- Need progress reporting.
- Support cancellation.
- Require explicit user approval.
- Need to coordinate with other maintenance tools.

Initially, System Doctor should discover and report existing maintenance tools and schedules rather than replacing them.

Potential integrations:

- `btrfsd`
- `btrfsmaintenance`
- `fstrim`
- Package-cache cleanup tools

Avoid scheduling duplicate or conflicting maintenance operations.

A unified maintenance interface can be introduced in a later development stage.

---

## 11. Proposed stacked PRs

### PR 1 — Common protocol, runner, and independent execution

- Define native JSON input/output protocol (no redundant `summary`; execution vs health separated).
- Define common finding/metric schema and group result-file schema (`schema_version` in bundle).
- Define protocol/adapter abstraction.
- Extract existing checks into independent modules/executables.
- Introduce JSON check manifest/metadata and configured check selection.
- Implement Nagios plugin adapter and JSON-tool adapter.
- Add proof-of-concept native check and Nagios-compatible check.
- Introduce execution groups with systemd timers/oneshot services.
- Write one atomic JSON result file per group.
- Add per-check timeouts, failure isolation, and execution-failure reporting.
- Separate privileged and unprivileged groups where needed.
- Apply systemd sandboxing.
- UI/CLI reads and merges group result files (legacy report compat during transition).
- Add tests and protocol documentation.

**Goal:** Establish interoperable, schedulable, isolated checks without changing core user-visible functionality.

**Status:** Implemented locally (uncommitted). Added native protocol/docs, shared library, independent check executables, JSON manifest, runner with native/Nagios/JSON-tool adapters, quick/storage/daily systemd groups, atomic per-group result files, CLI/GUI group merging with legacy fallback, install/uninstall updates, and tests. Verification: 11 unit tests pass; Python compile, shell syntax, and `git diff --check` clean.

**Remaining gaps in PR 1:** privileged/unprivileged execution split is not yet implemented; Nagios/JSON-tool adapters are covered by tests but no installed plugin is configured by default; result-file permission policy still uses 0644; legacy `report.json` compatibility remains until UI/CLI migration is verified.

### PR 2 — Enhanced Btrfs health checks

- Add Btrfs filesystem discovery.
- Integrate `btrfs-headroom`.
- Report allocation and metadata pressure.
- Improve device error reporting.
- Detect available maintenance tools and schedules.
- Add representative test fixtures.

**Goal:** Demonstrate the architecture with a useful new check and reuse existing tools.

**Status:** Implemented locally (uncommitted). Discovery deduplicates Btrfs subvolume mounts by filesystem UUID; optional `btrfs-headroom scan --format json` integration reports health reasons, data/metadata/system allocation, raw device allocation, global-reserve usage, and missing/unwritable devices; fallback parses `btrfs filesystem usage` text; device error reporting and maintenance tool/timer detection are included. Added fixtures and tests for headroom JSON, usage fallback, discovery, device stats, and maintenance detection.

**Remaining gaps in PR 2:** `btrfs-headroom` stays optional and is not auto-installed; fallback thresholds are heuristic; conflicting maintenance schedules are deferred to PR 4; no history/trend analysis yet.

### PR 3 — Notification component and desktop tray

- Introduce central result aggregation over group files.
- Extract notification logic.
- Add persistent tray icon.
- Display overall health and individual findings.
- Add acknowledgement and notification policies.
- Support manual check execution.
- Show last successful execution time.

**Goal:** Make System Doctor useful without keeping its main window open.

**Status:** Implemented locally (uncommitted) for the approved tray subset. Added a separate Python `system-doctor-tray` executable with lazy Qt imports, group-file polling, status icon/tooltip/findings menu, last-check time, click-to-open main GUI, single-instance lock, XDG autostart entry, packaging, and tests. The tray does not import the main GUI modules until the main window is launched.

**Remaining gaps in PR 3:** notification popups/policies, acknowledgement handling, manual check execution from the tray, and desktop-specific system-tray compatibility testing are deferred.

### PR 4 — Maintenance provider foundation

- Define maintenance task and provider interfaces.
- Discover existing Btrfs maintenance tools.
- Display schedules and task status.
- Detect conflicting maintenance schedules.
- Design execution, progress and cancellation handling.

**Goal:** Establish a foundation for future maintenance integration without prematurely building a maintenance daemon.

**Status:** Implemented locally (uncommitted). Added `MaintenanceTask` and `MaintenanceProvider` interfaces, a Btrfs provider that discovers tools/timers and systemd schedules, conflict detection for duplicate scrub managers and near-overlapping maintenance schedules, `doctor maintenance` / `doctor maintenance-json` display, and an `execution_plan` contract that marks execute/dry-run/progress/cancel as deferred. Added fixtures and tests.

**Remaining gaps in PR 4:** no maintenance task is executable yet; GUI integration, user confirmation, progress streaming, cancellation, and acknowledgement policies remain deferred; the existing health check's brief maintenance summary is retained for compatibility.

### Possible later PRs

- Checkmk local-check adapter.
- D-Bus result-change signals (optional optimization; files remain source of truth).
- Prometheus/OpenMetrics metrics integration (optional).
- SQLite history and trend analysis.
- User-configurable check schedules.
- Additional health-check providers.
- Unified maintenance task execution.

---

## 12. Design principles

1. **Checks are independent:** They should not depend on other checks or the UI.
2. **Language-neutral:** JSON is the native integration contract.
3. **Interoperability:** Support existing monitoring protocols through adapters.
4. **Least privilege:** Unprivileged execution wherever possible.
5. **systemd does scheduling:** No permanent root daemon for periodic checks.
6. **Small number of execution groups:** Avoid excessive systemd unit proliferation.
7. **Result files are authoritative:** UI reads/merges group files; no D-Bus required in v1.
8. **Failure isolation:** One broken check must not stop others.
9. **Execution != health:** Timeouts/crashes/invalid output are execution failures, not "OK".
10. **Read-only monitoring:** Health checks never perform maintenance.
11. **Reuse existing tools:** Integrate rather than reimplement.
12. **Incremental complexity:** Start simple and add history, dynamic discovery and more advanced orchestration only when needed.

---

## 13. Decisions (resolved) and remaining questions

### Resolved

- **Metadata config:** JSON manifest (matches existing JSON usage).
- **Result storage:** One atomic JSON result file per execution group; UI merges group files.
- **D-Bus:** Deferred for v1. Result files are authoritative; UI polls/watches files.
- **Prometheus:** Deferred/later (metrics-oriented, not primary).
- **Packaging/bundling:** All built-in checks bundled initially.
- **Custom checks:** Supported only when explicitly configured; must be trusted installed executables (absolute path, root-owned/not user-writable).
- **Adapter priority:** Native JSON + Nagios + JSON-tool adapters first; Checkmk later.
- **Schema versions:** `schema_version` in the bundle; evolves together for now.

### Remaining

- Which checks genuinely require root, and can some be split into privileged and unprivileged parts? (confirm during implementation)
- Exact result-file permissions/group (0644 root:root vs dedicated readable group) based on sensitivity.
- When to introduce compat removal for legacy `report.json`.
- Whether execution failures should retain last successful findings in v1 or v2.
