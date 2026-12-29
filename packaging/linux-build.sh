#!/bin/bash
# Exécuté dans le conteneur Linux : /src = projet (lecture seule), /out = résultat
set -euo pipefail
A=/tmp/AppDir; mkdir -p $A/app; cp -a /opt/stage/python $A/python
P=$A/python/lib/python3.13; S=$P/site-packages; L=$S/PySide6/Qt/lib
rm -rf $P/{test,idlelib,tkinter,turtledemo,ensurepip,lib2to3} $S/pip* $S/PySide6_Addons*/RECORD $A/python/{include,share} $A/python/lib/{tcl*,tk*,itcl*,thread*,libtcl*,libtk*}
cp /src/*.py $A/app/; cp -r /src/static /src/data $A/app/; cp /src/packaging/LICENCES.txt $A/

# Bibliothèques absentes de certaines distributions : copiées ; celles liées au système : jamais.
SKIP='^(ld-linux.*|lib(c|m|dl|pthread|rt|resolv|util|stdc\+\+|gcc_s|GL|EGL|GLX|GLdispatch|OpenGL|drm|gbm|X11|X11-xcb|xcb|asound|fontconfig|freetype|expat|z|wayland-client|wayland-server|glib-2\.0|gobject-2\.0|gio-2\.0|gmodule-2\.0|gthread-2\.0|dbus-1|udev|systemd|ffi|mount|blkid|selinux|pcre.*|com_err)\.so.*)$'
find $S -type f \( -name '*.so*' -o -name QtWebEngineProcess \) -print0 | xargs -0 ldd 2>/dev/null | grep -F 'not found' | sort -u > /tmp/missing || true
if [ -s /tmp/missing ]; then echo "Bibliothèques manquantes :"; cat /tmp/missing; exit 1; fi
find $S -type f \( -name '*.so*' -o -name QtWebEngineProcess \) -print0 | xargs -0 ldd 2>/dev/null \
  | awk '$3 ~ "^/(usr/)?lib/" {print $1, $3}' | sort -u | while read -r n p; do
  [[ $n =~ $SKIP ]] || { cp -L "$p" "$L/$n"; patchelf --set-rpath '$ORIGIN' "$L/$n"; echo "  + $n"; }; done
for f in /usr/lib/x86_64-linux-gnu/nss/*.so; do cp -L "$f" "$L/"; patchelf --set-rpath '$ORIGIN' "$L/$(basename "$f")"; done

cp /src/static/icon.png $A/monitorip.png; cp /src/static/icon.png $A/.DirIcon
cat > $A/monitorip.desktop <<'E'
[Desktop Entry]
Type=Application
Name=MonitorIP
Comment=Inventaire réseau des caméras, enregistreurs et alarmes
Exec=AppRun
Icon=monitorip
Categories=Network;
E
desktop-file-validate $A/monitorip.desktop
printf '#!/bin/sh\nHERE="$(dirname "$(readlink -f "$0")")"\nexec "$HERE/python/bin/python3" -I "$HERE/app/desktop.py" "$@"\n' > $A/AppRun; chmod 755 $A/AppRun
$A/python/bin/python3 -m compileall -q -j0 --invalidation-mode unchecked-hash $P $A/app || true
mksquashfs $A /tmp/fs -root-owned -noappend -quiet -no-progress -comp zstd -Xcompression-level 19 -b 512K -processors "${JOBS:-4}"
O=/out/MonitorIP-$VERSION-Linux-x86_64.AppImage
# Remplacement en une fois : une version en cours d'exécution garde l'ancien fichier.
cat /opt/runtime /tmp/fs > $O.tmp; chmod 755 $O.tmp; chown "$OWNER" $O.tmp; mv $O.tmp $O; ls -la $O
