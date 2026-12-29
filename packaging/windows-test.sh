#!/bin/bash
# Essai de l'installateur sous Wine, dans le conteneur Windows : /src = projet, /shots = captures
set -uo pipefail
export WINEDEBUG=-all WINEPREFIX=/tmp/wine WINEDLLOVERRIDES="mscoree,mshtml=" QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu"
fail=0; check() { if [ "$1" = 0 ]; then echo "OK     $2"; else echo "ECHEC  $2"; fail=1; fi; }
Xvfb :9 -screen 0 1366x900x24 >/dev/null 2>&1 & export DISPLAY=:9
timeout 90 wineboot -i >/dev/null 2>&1; wineserver -w; wine --version
D="$WINEPREFIX/drive_c/Program Files/MonitorIP"
timeout 200 wine /src/dist/MonitorIP-*-Windows-Installation.exe /S; check $? "installation silencieuse"
test -f "$D/MonitorIP.exe" -a -f "$D/python/pythonw.exe" -a -f "$D/app/desktop.py"; check $? "fichiers installés ($(du -sh "$D" | cut -f1))"
find "$WINEPREFIX/drive_c" -name 'MonitorIP.lnk' | grep -q .; check $? "raccourcis"
wine reg query 'HKLM\Software\Microsoft\Windows\CurrentVersion\Uninstall\MonitorIP' /reg:64 2>/dev/null | grep -q DisplayVersion; check $? "entrée de désinstallation"
cd "$D" || { echo "Installation absente : arrêt"; exit 1; }
timeout 60 wine python/python.exe -I -B 'Z:\src\tests\test_app.py' Units.test_ranges Units.test_classify Units.test_hostile_replies Units.test_oid Units.test_history 2>&1 | tail -4; check ${PIPESTATUS[0]} "tests unitaires avec le Python embarqué"
# Qt WebEngine se bloque sous Wine (même le Qt officiel avec une page vide) : la fenêtre se vérifie sur un vrai Windows.
# Ici : fenêtre Qt simple, puis tout le programme (scan, ports PoE, export) avec le Python Windows installé.
echo 'from PySide6.QtWidgets import QApplication,QLabel;a=QApplication([]);l=QLabel("x");l.show();print("QT",a.platformName(),l.isVisible())' > "$WINEPREFIX/drive_c/q.py"
timeout 30 wine python/python.exe -I 'C:\q.py' 2>/dev/null | grep -q "QT windows True"; check $? "Qt ouvre une fenêtre"
export MONITORIP_DATA='C:\essai'
timeout 40 wine python/python.exe -B app/app.py --no-browser >/tmp/app.log 2>&1 &
python3 -B /src/packaging/windows-parcours.py; check $? "scan, ports PoE et export avec le Python Windows"
wineserver -k; sleep 1
timeout 15 wine MonitorIP.exe 2>/dev/null; check $? "MonitorIP.exe se lance"
for _ in $(seq 10); do test -f "$WINEPREFIX/drive_c/essai/application.lock" && break; sleep 1; done
test -f "$WINEPREFIX/drive_c/essai/application.lock"; check $? "MonitorIP.exe démarre bien le programme"
wineserver -k; sleep 1
timeout 60 wine Desinstaller.exe /S 2>/dev/null  # se recopie ailleurs et continue en arrière-plan
for _ in $(seq 30); do [ -e "$D/python" ] || [ -e "$D/app" ] || break; sleep 1; done; test ! -e "$D"; check $? "désinstallation complète"
test -f "$WINEPREFIX/drive_c/essai/chantiers.db"; check $? "données conservées après désinstallation"
exit $fail
