#!/bin/bash
# Exécuté dans le conteneur Windows : /src = projet (lecture seule), /out = résultat
set -euo pipefail
W=/tmp/win; mkdir -p $W/app; cp -a /opt/stage/python $W/python; P=$W/python
rm -rf $P/Lib/{test,idlelib,tkinter,turtledemo,ensurepip,lib2to3} $P/Lib/site-packages/{pip*,bin} $P/{tcl,include,libs,Scripts} $P/DLLs/{tcl*,tk*,_tkinter*}
cp /src/*.py $W/app/; rm $W/app/linux_menu.py; cp -r /src/static /src/data $W/app/; cp /src/packaging/LICENCES.txt $W/
for s in 16 32 48; do rsvg-convert -w $s /src/logo/icone-petite.svg -o /tmp/i$s.png; done; rsvg-convert -w 256 /src/logo/icone.svg -o /tmp/i256.png
python3 - <<'E'
import struct
imgs=[(s,open(f"/tmp/i{s}.png","rb").read()) for s in (16,32,48,256)]
pos=6+16*len(imgs); head=struct.pack("<HHH",0,1,len(imgs))
for s,d in imgs: head+=struct.pack("<BBBBHHII",s%256,s%256,0,0,1,32,len(d),pos); pos+=len(d)
open("/tmp/icon.ico","wb").write(head+b"".join(d for _,d in imgs))
E
cd /tmp
printf '1 ICON "icon.ico"\n1 VERSIONINFO FILEVERSION %s PRODUCTVERSION %s BEGIN BLOCK "StringFileInfo" BEGIN BLOCK "040c04b0" BEGIN VALUE "FileDescription","MonitorIP" VALUE "ProductName","MonitorIP" VALUE "ProductVersion","%s" END END BLOCK "VarFileInfo" BEGIN VALUE "Translation",0x40c,1200 END END\n' "${VERSION//./,},0" "${VERSION//./,},0" "$VERSION" > r.rc
x86_64-w64-mingw32-windres r.rc r.o
x86_64-w64-mingw32-gcc -Os -s -municode -mwindows -static -o $W/MonitorIP.exe /src/packaging/launcher.c r.o
makensis -V2 -INPUTCHARSET UTF8 -DVERSION=$VERSION -DSRC=$W -DICON=/tmp/icon.ico -DOUT=/tmp/setup.exe /src/packaging/installer.nsi
O=/out/MonitorIP-$VERSION-Windows-Installation.exe; cp /tmp/setup.exe $O.tmp; chown "$OWNER" $O.tmp; mv $O.tmp $O; ls -la $O
