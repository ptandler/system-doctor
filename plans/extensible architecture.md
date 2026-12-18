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
                   JSON result files
                          |
                    D-Bus signals
                          |
                          v
                 System Doctor UI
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
3. **Result store:** Independent JSON result files, one per execution service.
4. **Desktop application:** An unprivileged process that aggregates results, displays status and handles notifications.

Maintenance tasks are a separate subsystem with their own execution and permission model.

---

## 3. Check execution model

### 3.1 Independent check executables

Each check is an independent executable. It may be implemented in Python, Rust, Go, shell or another suitable language.

Checks should not need to know about the System Doctor GUI, systemd or other checks.

They communicate through a common execution interface. New checks should use the native System Doctor JSON protocol; existing checks can use supported compatibility adapters.

### 3.2 Native System Doctor JSON protocol

The native protocol is the preferred interface for newly developed checks.

**Input:** JSON configuration via stdin.

**Output:** JSON result via stdout.

**Diagnostics:** stderr.

**Exit code:** Indicates execution success or failure, not system health.

Example:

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
    "duration_ms": 143,
    "status": "success"
  },
  "findings": [
    {
      "id": "metadata-headroom",
      "resource": "/",
      "severity": "warning",
      "title": "Low metadata allocation headroom",
      "summary": "Insufficient unallocated device space.",
      "details": "Additional metadata allocation might fail.",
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

Exit code semantics:

- `0`: Check executed successfully, regardless of health status.
- Non-zero: Check execution failed.

For example, a check that successfully detects a critical disk condition should still exit with code `0`.

Important concepts:

- `check.id` identifies the check implementation.
- `finding.id` identifies a particular kind of problem.
- `resource` identifies the affected filesystem, device or service.
- `severity` describes the health condition.
- `execution.status` describes whether the check itself succeeded.

A successful check with no findings means everything checked is healthy. A failed check must be represented separately from a health finding.

The protocol should be versioned and documented. It should support multiple findings and structured metrics, without requiring every check to implement every optional field.

### 3.3 Compatibility with existing monitoring checks

System Doctor should not require existing monitoring tools to adopt its native protocol.

Instead, introduce adapters that translate their existing output into native System Doctor findings.

#### Nagios Monitoring Plugin API

Support existing Nagios-compatible plugins:

- Exit codes: OK (0), WARNING (1), CRITICAL (2), UNKNOWN (3).
- Human-readable status output.
- Optional performance data after the `|` separator.

Translate exit codes and output into System Doctor findings. Where possible, extract performance metrics.

This provides access to a large collection of existing monitoring plugins.

#### Checkmk local checks

Consider supporting Checkmk local checks:

- Arbitrary executable languages.
- One or more service results per execution.
- Standard status codes.
- Optional performance data.

A Checkmk adapter can translate these results into the native finding model.

#### External tools with structured output

Some tools already provide JSON output. Rather than wrapping them in another monitoring protocol, consume their JSON directly through dedicated adapters.

Examples:

- `btrfs-headroom`
- `btrfs-progs` commands supporting JSON output
- Other system monitoring utilities

The adapters should translate tool-specific information into the common finding model.

#### Prometheus / OpenMetrics

Consider Prometheus/OpenMetrics as an optional metrics integration.

These formats are designed for numerical metrics and time-series data, not primarily for health findings.

Potential applications:

- Importing metrics from existing exporters.
- Exposing System Doctor measurements to external monitoring systems.

They should not be the primary native check protocol.

### 3.4 Protocol selection

| Check type | Interface |
|---|---|
| New System Doctor checks | Native JSON protocol |
| Existing Nagios plugins | Nagios adapter |
| Checkmk local checks | Checkmk adapter |
| Tools with JSON output | Tool-specific JSON adapter |
| Prometheus exporters | Optional metrics adapter |

Keep adapters independent from the check runner. The runner should work with normalized results regardless of the original protocol.

### 3.5 Check metadata

Each check should have metadata describing:

- Stable check ID and display name.
- Executable location.
- Protocol or adapter type.
- Schedule or execution group.
- Required and optional dependencies.
- Required privileges.
- Timeout.
- Resource requirements.
- Whether it is enabled by default.

The initial implementation can use static configuration or a simple manifest format. Avoid introducing a sophisticated dynamic plugin framework prematurely.

Check definitions and executables must be trusted, system-installed files. Do not allow arbitrary user-supplied executables to run with root privileges.

---

## 4. Execution services and scheduling

Use a small number of systemd timers and corresponding oneshot services.

Checks are grouped by their execution requirements and frequency, not by their implementation language.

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
- A configuration listing the checks to execute.
- A dedicated result file.

The service executes the configured checks sequentially initially. A failure or timeout in one check must not prevent subsequent checks from running.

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

The report store should have controlled ownership and permissions. Do not make potentially sensitive system information world-readable.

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

Write results atomically using a temporary file in the same directory followed by an atomic rename.

Each report should contain:

- Schema version.
- Execution group ID.
- Execution timestamp.
- Overall execution status.
- Individual check results.
- Check execution durations.
- Error information.

A failed check should not erase the previous successful result without recording that the latest execution failed.

### 6.2 D-Bus notifications

After successfully writing its result file, a service emits a D-Bus signal indicating that new data is available.

Example:

```text
org.systemdoctor.ResultsChanged
    group_id: "storage"
    timestamp: "2026-12-18T08:30:00Z"
```

The desktop application subscribes to this signal and reloads the relevant result file.

Important design considerations:

- D-Bus is a notification mechanism, not the source of truth.
- Result files remain authoritative.
- The UI must load existing results on startup.
- If the UI is not running when a check finishes, nothing is lost.
- The UI should also periodically refresh as a fallback.
- The D-Bus interface should remain small and stable.

The exact bus choice (system bus, session bus, or a small unprivileged bridge) should be decided with the security and desktop integration requirements in mind.

---

## 7. Health-check architecture

All checks produce the same normalized result format, independently of their implementation or original protocol.

A result can contain multiple findings.

Each finding should have:

- Stable ID.
- Severity (`info`, `warning`, `critical`).
- Title.
- Summary.
- Optional detailed explanation.
- Optional recommendation or remediation hint.
- Optional structured metrics.

Keep execution errors separate from health findings.

A check that cannot execute is not equivalent to a check that found a healthy system.

### Initial checks

Extract existing checks from System Doctor into independent executables:

- System information.
- Drives and device health.
- Disk space.
- Temperatures.
- Failed services.
- Logs and crashes.
- Package updates.

Preserve the current check functionality and existing report semantics where practical.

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
- Report missing optional tools as unavailable capabilities.
- Detect allocation and metadata pressure, not just filesystem free space.
- Distinguish device errors from allocation problems.

Health checks must not initiate balance, scrub, defragmentation or other maintenance operations.

---

## 9. Notifications and system tray

Introduce a central notification component in the unprivileged desktop application.

Responsibilities:

- Aggregate findings from all result files.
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

### PR 1 — Common check protocol and architecture

- Define native JSON input/output protocol.
- Define common finding and metric schema.
- Define protocol/adapter abstraction.
- Extract existing checks into independent modules/executables.
- Introduce check metadata and registration.
- Implement Nagios Plugin output adapter.
- Add a proof-of-concept native check and a proof-of-concept Nagios-compatible check.
- Demonstrate integration of an existing JSON-producing tool.
- Preserve existing GUI compatibility where possible.
- Add tests and protocol documentation.

**Goal:** Establish the extension mechanism and demonstrate interoperability without changing the user-visible functionality.

### PR 2 — Independent execution and systemd integration

- Introduce execution groups.
- Add systemd timers and oneshot services.
- Support different schedules and enabled checks.
- Introduce independent result files.
- Implement atomic report updates.
- Add D-Bus result-change notifications.
- Add execution timeouts and failure isolation.
- Separate privileged and unprivileged groups.
- Apply systemd sandboxing.

**Goal:** Make checks independently schedulable, isolated and secure.

### PR 3 — Enhanced Btrfs health checks

- Add Btrfs filesystem discovery.
- Integrate `btrfs-headroom`.
- Report allocation and metadata pressure.
- Improve device error reporting.
- Detect available maintenance tools and schedules.
- Add representative test fixtures.

**Goal:** Demonstrate the architecture with a useful new check and reuse existing tools.

### PR 4 — Notification component and desktop tray

- Introduce central result aggregation.
- Implement D-Bus signal consumption.
- Extract notification logic.
- Add persistent tray icon.
- Display overall health and individual findings.
- Add acknowledgement and notification policies.
- Support manual check execution.

**Goal:** Make System Doctor useful without keeping its main window open.

### PR 5 — Maintenance provider foundation

- Define maintenance task and provider interfaces.
- Discover existing Btrfs maintenance tools.
- Display schedules and task status.
- Detect conflicting maintenance schedules.
- Design execution, progress and cancellation handling.

**Goal:** Establish a foundation for future maintenance integration without prematurely building a maintenance daemon.

### Possible later PRs

- Checkmk local-check adapter.
- Prometheus/OpenMetrics metrics integration.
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
7. **Results are authoritative:** D-Bus only signals that data has changed.
8. **Failure isolation:** One broken check must not stop others.
9. **Read-only monitoring:** Health checks never perform maintenance.
10. **Reuse existing tools:** Integrate rather than reimplement.
11. **Incremental complexity:** Start simple and add history, dynamic discovery and more advanced orchestration only when needed.

---

## 13. Open questions for discussion

- Should check metadata be configured through TOML, JSON, or systemd unit configuration?
- Should each execution group have its own result file, or should each check have one?
- Should D-Bus be a system bus interface, a session bus interface, or both?
- Which checks genuinely require root, and can some be split into privileged and unprivileged parts?
- Should checks be installed as individual packages or bundled with System Doctor?
- Should the first version support user-defined custom checks, or only trusted system-installed checks?
- Which compatibility adapters should be implemented first beyond Nagios?
- How should protocol and result schema versions evolve while preserving compatibility?

**Proposed initial direction:** Use independent check executables, grouped systemd execution, a native JSON protocol for new checks, adapters for existing monitoring protocols, per-group atomic JSON reports and D-Bus change signals. This provides a robust and interoperable foundation without introducing a permanent daemon, database or dynamic plugin framework.
