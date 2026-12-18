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
- Tests for protocol mapping, adapters, runner failure isolation, report views, and Btrfs parsing/discovery.

### Changed

- Existing checks now run through the new runner/manifest.
- Btrfs checks now deduplicate subvolume mounts and fall back to `btrfs filesystem usage` when `btrfs-headroom` is unavailable.
- Install/uninstall scripts now install and remove the new library, checks, manifest, runner, units, and timers.
- Version bumped to 2.1.0.

### Notes

- D-Bus and Prometheus integrations remain deferred.
- `btrfs-headroom` is optional and not auto-installed; maintenance conflict detection is deferred to the maintenance provider work.
- Privilege separation, legacy-report removal timing, and result-file permission hardening remain open items.
