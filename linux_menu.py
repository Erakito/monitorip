"""AppImage : ajoute l'application au menu Linux, avec son logo, et l'y met à jour."""
import filecmp
import os
import shutil
import subprocess

from PySide6.QtWidgets import QMessageBox

BASE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.expanduser("~")
SHARE = os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local/share")
TARGET = os.path.join(HOME, ".local/bin/MonitorIP.AppImage")
ENTRY = os.path.join(SHARE, "applications/monitorip.desktop")
ICONS = {"icon.png": os.path.join(SHARE, "icons/hicolor/256x256/apps/monitorip.png"),
         "icon.svg": os.path.join(SHARE, "icons/hicolor/scalable/apps/monitorip.svg")}
# Fichiers créés par l'application quand elle s'appelait « Scan Chantier ».
OLD = [os.path.join(HOME, ".local/bin/ScanChantier.AppImage"),
       os.path.join(SHARE, "applications/scan-chantier.desktop"),
       os.path.join(SHARE, "icons/hicolor/256x256/apps/scan-chantier.png")]


def entry_text():
    # Chemin complet du logo : un bureau déjà ouvert peut avoir mémorisé l'absence de l'icône « monitorip ».
    return ("[Desktop Entry]\nType=Application\nName=MonitorIP\n"
            "Comment=Inventaire réseau des caméras, enregistreurs et alarmes\n"
            f'Exec="{TARGET}"\nIcon={ICONS["icon.png"]}\nCategories=Network;\n'
            "Keywords=caméra;IP;réseau;scan;PoE;alarme;\nStartupWMClass=monitorip\n")


def refresh_desktop():
    """Prévient le bureau (KDE, GNOME, XFCE…) ; chaque outil est facultatif."""
    for cmd in (["update-desktop-database", os.path.dirname(ENTRY)], ["kbuildsycoca6"], ["kbuildsycoca5"],
                ["dbus-send", "--session", "--type=signal", "/KIconLoader",
                 "org.kde.KIconLoader.iconChanged", "int32:0"]):
        if shutil.which(cmd[0]):
            try:
                subprocess.run(cmd, capture_output=True, timeout=15)
            except (OSError, subprocess.TimeoutExpired):
                pass


def write_entry():
    for path in (ENTRY, *ICONS.values()):
        os.makedirs(os.path.dirname(path), exist_ok=True)
    for name, path in ICONS.items():
        shutil.copyfile(os.path.join(BASE, "static", name), path)
    with open(ENTRY, "w", encoding="utf-8") as f:
        f.write(entry_text())
    refresh_desktop()


def same_file(a, b):
    return os.path.exists(b) and (os.path.realpath(a) == os.path.realpath(b) or filecmp.cmp(a, b, shallow=False))


def install(appimage):
    os.makedirs(os.path.dirname(TARGET), exist_ok=True)
    if not same_file(appimage, TARGET):
        shutil.copyfile(appimage, TARGET + ".tmp")
        os.chmod(TARGET + ".tmp", 0o755)
        os.replace(TARGET + ".tmp", TARGET)
    for old in OLD:
        if os.path.exists(old):
            os.remove(old)
    write_entry()


def entry_is_current():
    try:
        with open(ENTRY, encoding="utf-8") as f:
            return f.read() == entry_text() and all(os.path.exists(p) for p in ICONS.values())
    except OSError:
        return False


def offer(view, name):
    appimage = os.environ["APPIMAGE"]
    if os.environ.get("MONITORIP_CAPTURE"):
        return
    installed = os.path.exists(ENTRY) and os.path.exists(TARGET)
    if installed and same_file(appimage, TARGET):
        if not entry_is_current():
            write_entry()
        return
    box = QMessageBox(QMessageBox.Icon.Question, name, "Remplacer la version installée dans le menu par celle-ci ?"
                      if installed else "Installer MonitorIP dans le menu des applications ?", parent=view)
    box.setInformativeText("Vos chantiers sont conservés." if installed else
                           "Le fichier sera copié dans ~/.local/bin et une icône ajoutée au menu.")
    yes = box.addButton("Mettre à jour" if installed else "Installer", QMessageBox.ButtonRole.AcceptRole)
    box.addButton("Plus tard", QMessageBox.ButtonRole.RejectRole)

    def answer(_):
        if box.clickedButton() is yes:
            try:
                install(appimage)
            except OSError as e:
                QMessageBox.warning(view, name, f"Installation dans le menu impossible : {e}")
    box.finished.connect(answer)
    box.open()
