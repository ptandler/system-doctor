#!/bin/bash
# Removes System Doctor. Run from the project folder with: sudo bash uninstall.sh
set -euo pipefail
PREFIX=/usr/local

[ "$(id -u)" -eq 0 ] || { echo "Please run with sudo: sudo bash uninstall.sh"; exit 1; }

systemctl disable --now system-doctor.timer 2>/dev/null || true
systemctl disable --now system-doctor-quick.timer system-doctor-storage.timer system-doctor-daily.timer 2>/dev/null || true
rm -f /etc/systemd/system/system-doctor.service /etc/systemd/system/system-doctor.timer \
      /etc/systemd/system/system-doctor-quick.service /etc/systemd/system/system-doctor-quick.timer \
      /etc/systemd/system/system-doctor-storage.service /etc/systemd/system/system-doctor-storage.timer \
      /etc/systemd/system/system-doctor-daily.service /etc/systemd/system/system-doctor-daily.timer \
      /etc/polkit-1/rules.d/50-system-doctor.rules \
      "$PREFIX/bin/system-doctor" "$PREFIX/bin/system-doctor-runner" "$PREFIX/bin/system-doctor-gui" "$PREFIX/bin/system-doctor-tray" "$PREFIX/bin/doctor" \
      "$PREFIX/share/applications/system-doctor.desktop" \
      /etc/xdg/autostart/system-doctor-tray.desktop \
      "$PREFIX/share/icons/hicolor/scalable/apps/system-doctor.svg"
rm -rf "$PREFIX/lib/system-doctor" "$PREFIX/share/system-doctor" /var/lib/system-doctor
systemctl daemon-reload
echo "System Doctor has been removed."
