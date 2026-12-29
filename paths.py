"""Emplacement des données : hors du programme, pour survivre aux mises à jour."""
import os
import sqlite3
import sys

BASE = os.path.dirname(os.path.abspath(__file__))


def _old_databases():
    """Bases de l'application quand elle s'appelait « Scan Chantier », puis version sans installation."""
    if sys.platform == "win32":
        first = os.path.join(os.environ.get("LOCALAPPDATA") or "", "ScanChantier")
    else:
        first = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"),
                             "scan-chantier")
    return [os.path.join(first, "chantiers.db"), os.path.join(BASE, "chantiers.db")]


def data_dir():
    custom = os.environ.get("MONITORIP_DATA")
    if custom:
        path = custom
    elif sys.platform == "win32":
        path = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "MonitorIP")
    else:
        path = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"),
                            "monitorip")
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def database(olds=None):
    """Chemin de la base ; reprend une seule fois celle de l'ancienne version, sans y toucher."""
    path = os.path.join(data_dir(), "chantiers.db")
    olds = _old_databases() if olds is None else olds
    old = next((o for o in olds if os.path.exists(o)), None)
    if old and not os.path.exists(path):
        tmp = path + ".import"
        src, dst = sqlite3.connect(old), sqlite3.connect(tmp)
        try:
            src.backup(dst)
        finally:
            src.close()
            dst.close()
        os.replace(tmp, path)
    return path
