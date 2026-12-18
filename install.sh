#!/bin/bash
# Installs System Doctor. Run from the project folder with: sudo bash install.sh
set -euo pipefail
SRC=$(cd "$(dirname "$0")" && pwd)
PREFIX=/usr/local
LIBDIR="$PREFIX/lib/system-doctor"

[ "$(id -u)" -eq 0 ] || { echo "Please run with sudo: sudo bash install.sh"; exit 1; }
command -v pacman >/dev/null || { echo "System Doctor needs an Arch-based system (pacman)."; exit 1; }

declare -A NEED=(
    [python3]=python [smartctl]=smartmontools [sensors]=lm_sensors [checkupdates]=pacman-contrib
    [dmidecode]=dmidecode [notify-send]=libnotify [lspci]=pciutils
)
missing=()
for tool in "${!NEED[@]}"; do
    command -v "$tool" >/dev/null || missing+=("${NEED[$tool]}")
done
python3 -c 'import PyQt6.QtWidgets' 2>/dev/null || missing+=(python-pyqt6)
if [ ${#missing[@]} -gt 0 ]; then
    echo "Missing packages: ${missing[*]}"
    read -rp "Install them now with pacman? [Y/n] " answer
    case ${answer:-y} in
        [Yy]*) pacman -S --needed "${missing[@]}" ;;
        *) echo "Aborted. Install them with: sudo pacman -S --needed ${missing[*]}"; exit 1 ;;
    esac
fi

install -d "$LIBDIR/systemdoctor" "$LIBDIR/checks" "$PREFIX/share/system-doctor"
install -Dm755 "$SRC/src/system-doctor"         "$PREFIX/bin/system-doctor"
install -Dm755 "$SRC/src/system-doctor-runner"  "$PREFIX/bin/system-doctor-runner"
install -Dm755 "$SRC/src/system-doctor-gui"     "$PREFIX/bin/system-doctor-gui"
install -Dm755 "$SRC/src/system-doctor-tray"    "$PREFIX/bin/system-doctor-tray"
install -Dm755 "$SRC/src/doctor"                "$PREFIX/bin/doctor"

install -Dm644 "$SRC/src/systemdoctor/__init__.py" "$LIBDIR/systemdoctor/__init__.py"
install -Dm644 "$SRC/src/systemdoctor/protocol.py" "$LIBDIR/systemdoctor/protocol.py"
install -Dm644 "$SRC/src/systemdoctor/runner.py"   "$LIBDIR/systemdoctor/runner.py"
install -Dm644 "$SRC/src/systemdoctor/checks.py"   "$LIBDIR/systemdoctor/checks.py"
install -Dm644 "$SRC/src/systemdoctor/btrfs.py"    "$LIBDIR/systemdoctor/btrfs.py"
install -Dm644 "$SRC/src/systemdoctor/check.py"    "$LIBDIR/systemdoctor/check.py"
install -Dm644 "$SRC/src/systemdoctor/reportview.py" "$LIBDIR/systemdoctor/reportview.py"
install -Dm644 "$SRC/src/systemdoctor/tray.py"    "$LIBDIR/systemdoctor/tray.py"
install -Dm644 "$SRC/src/systemdoctor/maintenance.py" "$LIBDIR/systemdoctor/maintenance.py"

for f in "$SRC"/src/checks/*; do
    [ -f "$f" ] || continue
    install -Dm755 "$f" "$LIBDIR/checks/$(basename "$f")"
done

install -Dm644 "$SRC/data/manifest.json" "$PREFIX/share/system-doctor/manifest.json"

install -Dm644 "$SRC/data/system-doctor.service"         /etc/systemd/system/system-doctor.service
install -Dm644 "$SRC/data/system-doctor.timer"           /etc/systemd/system/system-doctor.timer
install -Dm644 "$SRC/data/system-doctor-quick.service"   /etc/systemd/system/system-doctor-quick.service
install -Dm644 "$SRC/data/system-doctor-quick.timer"     /etc/systemd/system/system-doctor-quick.timer
install -Dm644 "$SRC/data/system-doctor-storage.service" /etc/systemd/system/system-doctor-storage.service
install -Dm644 "$SRC/data/system-doctor-storage.timer"   /etc/systemd/system/system-doctor-storage.timer
install -Dm644 "$SRC/data/system-doctor-daily.service"   /etc/systemd/system/system-doctor-daily.service
install -Dm644 "$SRC/data/system-doctor-daily.timer"     /etc/systemd/system/system-doctor-daily.timer
install -Dm644 "$SRC/data/50-system-doctor.rules"        /etc/polkit-1/rules.d/50-system-doctor.rules
install -Dm644 "$SRC/data/system-doctor.desktop" "$PREFIX/share/applications/system-doctor.desktop"
install -Dm644 "$SRC/data/system-doctor-tray.desktop" /etc/xdg/autostart/system-doctor-tray.desktop
install -Dm644 "$SRC/data/system-doctor.svg"     "$PREFIX/share/icons/hicolor/scalable/apps/system-doctor.svg"
gtk-update-icon-cache -q -t "$PREFIX/share/icons/hicolor" 2>/dev/null || true

systemctl daemon-reload
# Old single timer is replaced by group timers; keep system-doctor.service for manual "doctor now".
systemctl disable --now system-doctor.timer 2>/dev/null || true
systemctl enable --now system-doctor-quick.timer system-doctor-storage.timer system-doctor-daily.timer

echo "Running the first check..."
systemctl start system-doctor.service
echo
echo "Done. Tray icon starts at next login; open \"System Doctor\" from the app menu or type: doctor"
