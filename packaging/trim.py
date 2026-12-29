"""Ne garde de PySide6 que ce dont l'application a besoin (fermeture des dépendances)."""
import os
import re
import shutil
import subprocess
import sys

site, windows = sys.argv[1], sys.argv[2] == "windows"
root = os.path.join(site, "PySide6")
qt = root if windows else os.path.join(root, "Qt")
libs = root if windows else os.path.join(qt, "lib")
MODULES = ["QtCore", "QtGui", "QtWidgets", "QtNetwork", "QtWebChannel", "QtPrintSupport",
           "QtWebEngineCore", "QtWebEngineWidgets"]
PLUGINS = {"platforms", "iconengines", "styles", "imageformats", "xcbglintegrations", "platforminputcontexts",
           "wayland-shell-integration", "wayland-graphics-integration-client", "wayland-decoration-client"}
objdump = "x86_64-w64-mingw32-objdump" if windows else "objdump"


def needed(path):
    out = subprocess.run([objdump, "-p", path], capture_output=True, text=True).stdout
    return re.findall(r"DLL Name: (\S+)" if windows else r"NEEDED\s+(\S+)", out)


def rm(path):
    shutil.rmtree(path) if os.path.isdir(path) and not os.path.islink(path) else os.remove(path)


for d in os.listdir(os.path.join(qt, "plugins")):
    if d not in PLUGINS:
        rm(os.path.join(qt, "plugins", d))
for base, _, files in os.walk(os.path.join(qt, "plugins")):
    for f in files:
        if re.search(r"virtualkeyboard|qpdf|gtk3|eglfs|linuxfb|vnc|vkkhr|minimalegl", f):
            os.remove(os.path.join(base, f))

roots = []
for f in os.listdir(root):
    p = os.path.join(root, f)
    m = re.match(r"(Qt\w+?)\.(abi3\.so|pyd|pyi)$", f)
    if m and m[1] in MODULES and not f.endswith(".pyi"):
        roots.append(p)
    elif m or f.endswith((".pyi", ".lib")) or (f.endswith(".exe") and f != "QtWebEngineProcess.exe"):
        rm(p)
    elif f in ("qml", "include", "typesystems", "glue", "doc", "scripts", "metatypes", "support", "examples") \
            or f in ("designer", "linguist", "assistant", "lupdate", "lrelease", "qmlls", "qmlformat", "qmllint", "svgtoqml", "balsam", "balsamui", "qsb"):
        if f != "support":
            rm(p)
    elif os.path.isfile(p) and f.startswith(("libpyside", "pyside")) and "qml" not in f:
        roots.append(p)
for d in ("qml", "metatypes"):
    if not windows and os.path.exists(os.path.join(qt, d)):
        rm(os.path.join(qt, d))
for base, _, files in os.walk(os.path.join(qt, "plugins")):
    roots += [os.path.join(base, f) for f in files]
roots.append(os.path.join(root, "QtWebEngineProcess.exe") if windows else os.path.join(qt, "libexec", "QtWebEngineProcess"))
if not windows:
    for f in os.listdir(os.path.join(qt, "libexec")):
        if f != "QtWebEngineProcess":
            rm(os.path.join(qt, "libexec", f))

index, keep, todo = {f.lower(): f for f in os.listdir(libs)}, set(), roots
while todo:
    for n in needed(todo.pop()):
        f = index.get(n.lower())
        if f and f not in keep:
            keep.add(f)
            todo.append(os.path.join(libs, f))
for f in os.listdir(libs):
    p = os.path.join(libs, f)
    is_qt = f.lower().startswith("qt6") and f.endswith(".dll") or re.match(r"(av|sw)\w+-\d+\.dll$", f) if windows \
        else os.path.isfile(p)
    if is_qt and f not in keep:
        rm(p)
    elif "pyside6qml" in f.lower() and f not in keep:
        rm(p)

for f in os.listdir(os.path.join(qt, "translations")):
    if f not in ("qtbase_fr.qm", "qtwebengine_fr.qm", "qtwebengine_locales"):
        rm(os.path.join(qt, "translations", f))
loc = os.path.join(qt, "translations", "qtwebengine_locales")
for f in os.listdir(loc):
    if f not in ("fr.pak", "en-US.pak"):
        rm(os.path.join(loc, f))
for f in os.listdir(os.path.join(qt, "resources")):
    if "devtools" in f or "debug" in f:
        rm(os.path.join(qt, "resources", f))
print("bibliothèques gardées :", len(keep))
