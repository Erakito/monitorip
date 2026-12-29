#!/bin/bash
# Essai de l'AppImage sur une distribution vierge (bibliothèques de base d'un bureau seulement)
P="libgl1 libegl1 libgbm1 libx11-xcb1 libfontconfig1 libglib2.0-0 libdbus-1-3 fonts-dejavu-core xvfb iproute2"
if command -v apt-get >/dev/null; then
  apt-get update -qq >/dev/null; DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends $P >/dev/null 2>&1
  apt-get install -y -qq --no-install-recommends libasound2 >/dev/null 2>&1 || apt-get install -y -qq --no-install-recommends libasound2t64 >/dev/null 2>&1
else
  dnf install -y -q --setopt=install_weak_deps=False mesa-libGL mesa-libEGL mesa-libgbm libX11-xcb fontconfig glib2 dbus-libs alsa-lib dejavu-sans-fonts xorg-x11-server-Xvfb iproute >/dev/null 2>&1
fi
. /etc/os-release
Xvfb :9 -screen 0 1366x900x24 >/dev/null 2>&1 & export DISPLAY=:9; sleep 1
export MONITORIP_DATA=/tmp/essai MONITORIP_CAPTURE=/tmp/capture.png QT_QPA_PLATFORM=xcb
timeout 60 /src/dist/MonitorIP-*-Linux-x86_64.AppImage --appimage-extract-and-run; code=$?
grep CHARGEMENT /tmp/essai/journal.txt || tail -15 /tmp/essai/journal.txt
[ -d /shots ] && cp /tmp/capture.png /shots/$ID.png && chown "$OWNER" /shots/$ID.png
if [ $code = 0 ] && [ -s /tmp/capture.png ]; then echo "OK     $PRETTY_NAME"; else echo "ECHEC  $PRETTY_NAME (code $code)"; exit 1; fi
