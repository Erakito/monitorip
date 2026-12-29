"""Interfaces réseau, table ARP et fabricant (Linux et Windows, sans droits admin)."""
import functools
import gzip
import ipaddress
import json
import os
import re
import subprocess
import sys

WINDOWS = sys.platform == "win32"
BASE = os.path.dirname(os.path.abspath(__file__))
LIVE = {"REACHABLE", "PERMANENT", "NOARP"}
# Réseaux internes de Docker, des machines virtuelles et de WSL : aucun équipement de chantier.
VIRTUAL = re.compile(r"docker\d|br-[0-9a-f]{12}$|veth|virbr|vEthernet \((WSL|Default Switch)")
PENDING = {"STALE", "DELAY", "PROBE", "INCOMPLETE"}


def _run(cmd):
    extra = {"creationflags": 0x08000000} if WINDOWS else {}  # pas de fenêtre console
    try:
        return subprocess.run(cmd, capture_output=True, encoding="utf-8", timeout=20,
                              errors="replace", **extra).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _json(text):
    try:
        data = json.loads(text)
    except ValueError:
        return []
    return data if isinstance(data, list) else [data]


def _powershell(script):
    return _json(_run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                       "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + script + " | ConvertTo-Json -Compress"]))


def interfaces():
    """[{name, ip, network}] pour chaque réseau IPv4 local utilisable."""
    found = []
    if WINDOWS:
        for r in _powershell("Get-NetIPAddress -AddressFamily IPv4 | "
                             "Select-Object IPAddress,PrefixLength,InterfaceAlias"):
            found.append((r.get("InterfaceAlias"), r.get("IPAddress"), r.get("PrefixLength")))
    else:
        for link in _json(_run(["ip", "-j", "-4", "addr", "show", "up"])):
            if link.get("operstate") == "DOWN":
                continue
            for a in link.get("addr_info", []):
                found.append((link.get("ifname"), a.get("local"), a.get("prefixlen")))
    result = []
    for name, ip, prefix in found:
        try:
            net = ipaddress.ip_network(f"{ip}/{prefix}", strict=False)
        except ValueError:
            continue
        if net.is_loopback or net.prefixlen > 30 or VIRTUAL.match(name or ""):
            continue
        result.append({"name": name, "ip": ip, "network": str(net)})
    return result


def norm_mac(value):
    digits = re.sub(r"[^0-9a-fA-F]", "", value or "").upper()
    if len(digits) != 12 or digits in ("0" * 12, "F" * 12):
        return ""
    return ":".join(digits[i:i + 2] for i in range(0, 12, 2))


def neighbours():
    """{ip: (mac, état)} d'après la table ARP du système."""
    table = {}
    if WINDOWS:
        for r in _powershell("Get-NetNeighbor -AddressFamily IPv4 | Select-Object IPAddress,"
                             "LinkLayerAddress,@{n='S';e={[string]$_.State}}"):
            table[r.get("IPAddress")] = (norm_mac(r.get("LinkLayerAddress")),
                                         (r.get("S") or "").upper())
    else:
        for r in _json(_run(["ip", "-j", "-4", "neigh", "show"])):
            state = (r.get("state") or ["NONE"])[0]
            table[r.get("dst")] = (norm_mac(r.get("lladdr")), state)
    return table


@functools.lru_cache(maxsize=1)
def _oui():
    with gzip.open(os.path.join(BASE, "data", "oui.txt.gz"), "rt", encoding="utf-8") as f:
        return dict(line.rstrip("\n").split("\t", 1) for line in f)


SHORT = [("hikvision", "Hikvision"), ("dahua", "Dahua"), ("ajax systems", "Ajax"),
         ("axis communications", "Axis"), ("ubiquiti", "Ubiquiti"), ("ezviz", "EZVIZ"),
         ("hanwha", "Hanwha"), ("uniview", "Uniview"), ("reolink", "Reolink"),
         ("tp-link", "TP-Link"), ("ruckus", "Ruckus"), ("aruba", "Aruba"),
         ("mikrotik", "MikroTik"), ("routerboard", "MikroTik"), ("vivotek", "Vivotek"),
         ("mobotix", "Mobotix"), ("2n telekomunikace", "2N"), ("netgear", "Netgear"),
         ("cisco", "Cisco"), ("zyxel", "Zyxel"), ("d-link", "D-Link")]


def short_vendor(name):
    low = (name or "").lower()
    return next((short for key, short in SHORT if key in low), name or "")


def vendor(mac):
    mac = norm_mac(mac)
    if not mac:
        return ""
    if int(mac[:2], 16) & 2:
        return "MAC aléatoire (téléphone, PC…)"
    return short_vendor(_oui().get(mac.replace(":", "")[:6], ""))
