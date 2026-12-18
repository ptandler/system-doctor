import fcntl
import os
import subprocess
import sys
import tempfile
from datetime import datetime

from .reportview import DEFAULT_RESULTS_DIR, load_report_model

VERSION = "2.1.0"
REPORT = "/var/lib/system-doctor/report.json"
GUI = "/usr/local/bin/system-doctor-gui"
ICON_FILE = "/usr/local/share/icons/hicolor/scalable/apps/system-doctor.svg"

RANK = {"ok": 0, "info": 0, "warn": 1, "fail": 2}
LABELS = {"ok": "OK", "warn": "Warnings", "fail": "Problems"}
THEME_ICONS = {"ok": "system-doctor", "warn": "dialog-warning", "fail": "dialog-error"}


def summarize(model):
    checks = (model or {}).get("checks") or []
    if not isinstance(checks, list):
        checks = []
    status = "ok"
    findings = []
    for check in checks:
        if not isinstance(check, dict):
            continue
        state = check.get("status")
        if state not in RANK:
            state = "ok"
        if RANK[state] > RANK[status]:
            status = state
        if state in {"warn", "fail"}:
            title = check.get("title") or check.get("id") or "Check"
            summary = str(check.get("summary") or "").strip()
            findings.append(f"{title}: {summary}" if summary else str(title))
    return {"status": status, "findings": findings}


def last_check(model):
    value = (model or {}).get("time")
    if not isinstance(value, (int, float)) or value <= 0:
        return "unknown"
    return datetime.fromtimestamp(value).strftime("%Y-%m-%d %H:%M")


def icon_name(status):
    return THEME_ICONS.get(status, THEME_ICONS["ok"])


def tooltip(model, info=None):
    info = info or summarize(model)
    lines = [
        f"System Doctor: {LABELS[info['status']]}",
        f"Last check: {last_check(model)}",
    ]
    findings = info["findings"]
    lines.extend(findings[:5])
    if len(findings) > 5:
        lines.append(f"+{len(findings) - 5} more in System Doctor")
    return "\n".join(lines)


def launch_gui(gui_path=GUI, opener=None):
    opener = opener or subprocess.Popen
    return opener(
        [gui_path],
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def runtime_dir():
    path = os.environ.get("XDG_RUNTIME_DIR")
    if path and os.path.isdir(path):
        return path
    return os.path.join(tempfile.gettempdir(), f"system-doctor-{os.getuid()}")


def acquire_lock(path=None):
    path = path or os.path.join(runtime_dir(), "system-doctor-tray.lock")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None
    os.ftruncate(fd, 0)
    os.write(fd, str(os.getpid()).encode("ascii"))
    return fd


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    lock_fd = acquire_lock()
    if lock_fd is None:
        return 0

    try:
        from PyQt6.QtCore import QTimer
        from PyQt6.QtGui import QIcon
        from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon
    except ImportError as e:
        print(f"System Doctor tray needs PyQt6: {e}", file=sys.stderr)
        return 1

    app = QApplication(argv)
    app.setQuitOnLastWindowClosed(False)
    if not QSystemTrayIcon.isSystemTrayAvailable():
        print("No system tray is available on this desktop session.", file=sys.stderr)
        return 1

    tray = QSystemTrayIcon(parent=app)
    menu = QMenu()
    menu.addAction("Open System Doctor").triggered.connect(launch_gui)
    menu.addAction("Refresh").triggered.connect(lambda: refresh())
    menu.addAction("Quit").triggered.connect(app.quit)
    findings_menu = menu.addMenu("Findings")
    tray.setContextMenu(menu)

    def activated(reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            launch_gui()

    def refresh():
        model = load_report_model(REPORT, DEFAULT_RESULTS_DIR)
        info = summarize(model)
        tray.setIcon(QIcon.fromTheme(icon_name(info["status"]), QIcon(ICON_FILE)))
        tray.setToolTip(tooltip(model, info))
        findings_menu.clear()
        if info["findings"]:
            for line in info["findings"][:8]:
                findings_menu.addAction(line)
        else:
            findings_menu.addAction("No findings").setEnabled(False)

    tray.activated.connect(activated)
    timer = QTimer(app)
    timer.timeout.connect(refresh)
    timer.start(5000)
    refresh()
    tray.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
