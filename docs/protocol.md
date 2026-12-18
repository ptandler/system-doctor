# System Doctor native protocol (v1)

## Check result (stdout JSON)

```json
{
  "schema_version": 1,
  "check": {"id": "btrfs", "name": "Btrfs health", "version": "1.0"},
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
      "details": "...",
      "recommendation": "...",
      "metrics": {"unallocated_bytes": {"value": 1258291200, "unit": "bytes"}}
    }
  ]
}
```

Optional `meta` carries old display hints (`ok_summary`, `details`, `gauges`, `info`) for bundled checks during compatibility mapping.

Rules:
- Exit code `0` means the check executed successfully, even when findings are critical.
- Non-zero exit / timeout / invalid JSON is an execution failure. Runner records `execution.status` = `failed|timeout|invalid_output` and keeps `findings` empty.
- `findings` may be empty on healthy success.
- `severity` is health only: `info|warning|critical`.

## Group result file

`/var/lib/system-doctor/results/<group>.json` contains:

```json
{
  "schema_version": 1,
  "group": "storage",
  "runner_version": "2.1.0",
  "started_at": "...",
  "finished_at": "...",
  "duration_ms": 4123,
  "status": "success",
  "checks": [ /* check result objects */ ]
}
```

Files are written atomically (temp + fsync + rename).

## Manifest

`manifest.json` selects checks:

```json
{
  "schema_version": 1,
  "checks": [
    {"id":"space","name":"Disk space","command":["/usr/local/lib/system-doctor/checks/space"],"adapter":"native-json","group":"quick","enabled":true,"timeout":60}
  ]
}
```

Adapters: `native-json`, `nagios`, `json-tool`.
Runner enforces trusted absolute executable paths (root-owned, not group/world-writable) when run as root.

## Legacy compatibility

`system-doctor` / runner also writes legacy `/var/lib/system-doctor/report.json` with `checks[].status` in `ok|warn|fail|info` for old CLI/GUI versions. New UI/CLI prefer `results/*.json`.
