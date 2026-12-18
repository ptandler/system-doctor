# Changelog

All notable changes to this project are documented here.

## [Unreleased]

### Added

- Native System Doctor JSON protocol and documented schema.
- Shared check library, independent check executables, and JSON check manifest.
- Runner with native JSON, Nagios, and JSON-tool adapters.
- Systemd execution groups: quick, storage, daily.
- Atomic per-group JSON result files under `/var/lib/system-doctor/results/`.
- CLI/GUI support for reading and merging group result files, with legacy report fallback.
- Enhanced Btrfs check with filesystem discovery, optional `btrfs-headroom` integration, allocation/headroom gauges, device error reporting, and maintenance tool/timer detection.
- Separate lightweight Python tray executable with status icon, tooltip, findings menu, last-check time, click-to-open GUI, and single-instance lock.
- XDG autostart entry for the tray icon.
- Maintenance provider foundation with Btrfs tool/timer discovery, schedule display, conflict detection, and a deferred execution/progress/cancellation contract.
- `doctor maintenance` and `doctor maintenance-json` commands.
- Tests for protocol mapping, adapters, runner failure isolation, report views, Btrfs parsing/discovery, tray state helpers, and maintenance discovery/conflicts.

### Changed

- Existing checks now run through the new runner/manifest.
- Btrfs checks now deduplicate subvolume mounts and fall back to `btrfs filesystem usage` when `btrfs-headroom` is unavailable.
- Qt is imported only when the tray starts; the tray avoids loading main GUI modules until the user opens the window.
- Install/uninstall scripts now install and remove the new library, checks, manifest, runner, units, timers, tray autostart entry, and maintenance provider module.
- Version bumped to 2.1.0.

### Notes

- D-Bus and Prometheus integrations remain deferred.
- Tray notification popups, acknowledgement policies, and manual check execution remain deferred.
- Maintenance execution, progress streaming, cancellation, GUI integration, and user confirmation remain deferred.
- `btrfs-headroom` is optional and not auto-installed.
- Privilege separation, legacy-report removal timing, and result-file permission hardening remain open items.
