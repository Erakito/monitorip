"""Découverte des équipements : ARP, ports TCP, ONVIF, Hikvision SADP, Dahua, SSDP."""
import concurrent.futures as cf
import ipaddress
import json
import re
import select
import socket
import struct
import time
import uuid
import xml.etree.ElementTree as ET
from urllib.parse import unquote, urlsplit

import netinfo
import snmp

PORTS = [80, 443, 554, 8000, 8080, 8443, 37777, 34567, 9000, 5060, 22, 23]
MAX_HOSTS = 4096


# ---------------------------------------------------------------- utilitaires
def parse_ranges(text):
    """'192.168.1.0/24, 10.0.0.5, 10.0.0.10-10.0.0.50' -> liste d'IP."""
    hosts = {}
    for part in filter(None, re.split(r"[\s,;]+", text or "")):
        try:
            if "-" in part:
                a, b = part.split("-", 1)
                first = ipaddress.IPv4Address(a)
                last = ipaddress.IPv4Address(b if "." in b else a.rsplit(".", 1)[0] + "." + b)
                if last < first:
                    raise ValueError
                size = int(last) - int(first) + 1
                items = (first + i for i in range(size))
            else:
                net = ipaddress.IPv4Network(part, strict=False)
                size, items = net.num_addresses, net.hosts()
        except ValueError:
            raise ValueError(f"Plage IP invalide : {part}") from None
        if len(hosts) + size > MAX_HOSTS + 2:
            raise ValueError(f"Plage trop grande (maximum {MAX_HOSTS} adresses par scan)")
        hosts.update((str(ip), None) for ip in items)
    if not hosts:
        raise ValueError("Indiquez au moins une plage IP")
    return list(hosts)


def parse_xml(data):
    """XML venant d'un appareil : non fiable, donc DTD refusées. Sans namespaces."""
    if isinstance(data, bytes):
        data = data.decode("utf-8", "replace")
    if "<!DOCTYPE" in data or "<!ENTITY" in data:
        raise ET.ParseError("DTD refusée")
    data = re.sub(r"^\s*<\?xml[^>]*\?>", "", data.strip("\x00\ufeff \r\n\t"))
    root = ET.fromstring(data)
    for el in root.iter():
        if isinstance(el.tag, str):
            el.tag = el.tag.rsplit("}", 1)[-1]
    return root


def text_of(el, tag):
    return (el.findtext(".//" + tag) or "").strip()


def is_ip(value):
    try:
        ip = ipaddress.IPv4Address(value)
        return not (ip.is_unspecified or ip.is_multicast)
    except ValueError:
        return False


# ------------------------------------------------- découverte par multicast
ONVIF = ('<?xml version="1.0" encoding="UTF-8"?><e:Envelope '
         'xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
         'xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
         'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
         'xmlns:dn="http://www.onvif.org/ver10/network/wsdl"><e:Header>'
         '<w:MessageID>uuid:{id}</w:MessageID>'
         '<w:To e:mustUnderstand="true">urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>'
         '<w:Action e:mustUnderstand="true">'
         'http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action></e:Header>'
         '<e:Body><d:Probe>{types}</d:Probe></e:Body></e:Envelope>')
DAHUA_BODY = b'{ "method" : "DHDiscover.search", "params" : { "mac" : "", "uni" : 1 } }\n'
DAHUA = (b"\x20\x00\x00\x00DHIP" + b"\x00" * 8 + struct.pack("<I", len(DAHUA_BODY)) + b"\x00" * 4
         + struct.pack("<I", len(DAHUA_BODY)) + b"\x00" * 4 + DAHUA_BODY)
SSDP = (b'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\n'
        b"MX: 2\r\nST: upnp:rootdevice\r\n\r\n")


def parse_onvif(data, sender):
    root = parse_xml(data)
    if root.find(".//ProbeMatch") is None:
        return None
    xaddrs = text_of(root, "XAddrs").split()
    ips = [h for h in (urlsplit(x).hostname for x in xaddrs) if h and is_ip(h)]
    scopes = {}
    for s in text_of(root, "Scopes").split():
        m = re.match(r"onvif://www\.onvif\.org/([^/]+)/(.+)", s, re.I)
        if m:
            scopes.setdefault(m[1].lower(), unquote(m[2]))
    out = {"ip": sender if sender in ips or not ips else ips[0], "sources": {"ONVIF"},
           "model": scopes.get("hardware", ""), "name": scopes.get("name", "")}
    if "NetworkVideoTransmitter" in text_of(root, "Types"):
        out["onvif_video"] = True
    return out


def parse_sadp(data, sender):
    root = parse_xml(data)
    ip = text_of(root, "IPv4Address")
    if root.tag != "ProbeMatch" or not is_ip(ip):
        return None
    active = text_of(root, "Activated").lower()
    return {"ip": ip, "sources": {"Hikvision SADP"}, "vendor": "Hikvision",
            "mac": netinfo.norm_mac(text_of(root, "MAC")),
            "model": text_of(root, "DeviceDescription"), "serial": text_of(root, "DeviceSN"),
            "firmware": text_of(root, "SoftwareVersion"),
            "mask": text_of(root, "IPv4SubnetMask"), "gateway": text_of(root, "IPv4Gateway"),
            "http_port": text_of(root, "HttpPort"),
            "remark": "Non activé (mot de passe jamais défini)" if active == "false" else ""}


def parse_dahua(data, sender):
    start = data.find(b"{")
    if start < 0:
        return None
    msg = json.JSONDecoder().raw_decode(data[start:].decode("utf-8", "replace"))[0]
    info = (msg.get("params") or {}).get("deviceInfo") or {}
    v4 = info.get("IPv4Address") or {}
    if not is_ip(v4.get("IPAddress", "")):
        return None
    get = lambda k: str(info.get(k) or "")
    return {"ip": v4["IPAddress"], "sources": {"Dahua"},
            "vendor": "Dahua" if get("Vendor") in ("", "General", "Private") else get("Vendor"),
            "mac": netinfo.norm_mac(str(msg.get("mac") or "")),
            "model": get("DeviceType"), "serial": get("SerialNo"), "firmware": get("Version"),
            "name": get("MachineName"), "mask": str(v4.get("SubnetMask") or ""),
            "gateway": str(v4.get("DefaultGateway") or ""), "http_port": get("HttpPort"),
            "dev_class": get("DeviceClass")}


def parse_ssdp(data, sender):
    m = re.search(rb"^server:\s*(.+?)\s*$", data, re.I | re.M)
    if not data.startswith(b"HTTP/1.1 200"):
        return None
    return {"ip": sender, "sources": {"SSDP"},
            "banner": m[1].decode("latin-1") if m else ""}


def _open(local_ip, bind_port=0, group=None):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(local_ip))
        s.bind(("" if group else local_ip, bind_port))
        if group:
            s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                         socket.inet_aton(group) + socket.inet_aton(local_ip))
        s.setblocking(False)
        return s
    except OSError:
        s.close()
        return None


def multicast(local_ips, duration=5.0):
    """Interroge tous les protocoles en parallèle ; renvoie les appareils et les avertissements."""
    socks, sends, warnings = {}, [], []

    def add(local, parser, payloads, dest, bind_port=0, group=None):
        s = _open(local, bind_port, group)
        if s is None:
            return False
        socks[s] = parser
        sends.extend((s, p, d) for p in payloads for d in dest)
        return True

    for ip in local_ips:
        add(ip, parse_onvif,
            [ONVIF.format(id=uuid.uuid4(), types=t).encode() for t in
             ("<d:Types>dn:NetworkVideoTransmitter</d:Types>", "")], [("239.255.255.250", 3702)])
        sadp = ('<?xml version="1.0" encoding="utf-8"?><Probe><Uuid>%s</Uuid>'
                "<Types>inquiry</Types></Probe>" % str(uuid.uuid4()).upper()).encode()
        # Les appareils Hikvision répondent au groupe multicast : il faut écouter le port 37020.
        if not add(ip, parse_sadp, [sadp], [("239.255.255.250", 37020)], 37020, "239.255.255.250"):
            add(ip, parse_sadp, [sadp], [("239.255.255.250", 37020)])
            warnings.append(f"Port 37020 occupé sur {ip} (SADP ouvert ?) : "
                            "découverte Hikvision partielle")
        add(ip, parse_dahua, [DAHUA], [("239.255.255.251", 37810), ("255.255.255.255", 37810)])
        add(ip, parse_ssdp, [SSDP], [("239.255.255.250", 1900)])
    if local_ips and not socks:
        warnings.append("Découverte multicast impossible (pare-feu ?)")

    found, start, sent = [], time.monotonic(), 0
    while socks and time.monotonic() - start < duration:
        if sent < 2 and time.monotonic() - start >= sent * 1.5:  # deux envois : UDP peut se perdre
            for s, payload, dest in sends:
                try:
                    s.sendto(payload, dest)
                except OSError:
                    pass
            sent += 1
        for s in select.select(list(socks), [], [], 0.25)[0]:
            try:
                data, addr = s.recvfrom(65535)
            except OSError:
                continue
            try:
                item = socks[s](data, addr[0])
            except (ET.ParseError, ValueError, AttributeError, TypeError):
                continue
            if item:
                found.append(item)
    for s in socks:
        s.close()
    return found, warnings


# ------------------------------------------------------------- ports et HTTP
def probe(ip, port, timeout=1.0):
    """'open', 'closed' (l'hôte existe) ou None (silence)."""
    try:
        with socket.create_connection((ip, port), timeout):
            return "open"
    except ConnectionRefusedError:
        return "closed"
    except OSError:
        return None


def http_banner(ip, port=80):
    try:
        with socket.create_connection((ip, port), 2) as s:
            s.settimeout(2)
            s.sendall(f"GET / HTTP/1.0\r\nHost: {ip}\r\nUser-Agent: monitorip\r\n\r\n".encode())
            data = b""
            end = time.monotonic() + 4
            while len(data) < 16384 and time.monotonic() < end:
                chunk = s.recv(4096)
                if not chunk:
                    break
                data += chunk
    except OSError:
        data = locals().get("data", b"")
    server = re.search(rb"^server:\s*(.+?)\s*$", data, re.I | re.M)
    title = re.search(rb"<title[^>]*>\s*([^<]{1,80}?)\s*</title>", data, re.I)
    return " · ".join(m[1].decode("utf-8", "replace") for m in (title, server) if m)


# ------------------------------------------------------------- classification
KINDS = ["Caméra", "Enregistreur", "Interphone / accès", "Alarme", "Borne Wi-Fi",
         "Switch / routeur", "Autre"]


def classify(d):
    model = (d.get("model") or "").upper()
    text = " ".join(str(d.get(k) or "") for k in
                    ("model", "banner", "name", "dev_class", "snmp")).upper()
    vend = (d.get("vendor") or "").lower()
    ports = set(d.get("ports") or [])
    if re.match(r"I?DS-[789]\d|I?DS-M", model) or re.search(r"\b(NVR|DVR|XVR|HCVR|HVR|EVS)", text):
        return "Enregistreur"
    if re.match(r"DS-K", model) or re.search(r"\b(VTO|VTH|VTS|ASI\d|ASC\d|INTERCOM|DOORBELL)", text) \
            or vend == "2n":
        return "Interphone / accès"
    if re.match(r"DS-P[WH]", model) or vend == "ajax" or re.search(r"\bALARM|\bARC\d", text):
        return "Alarme"
    if re.match(r"DS-3[EWT]", model) or re.search(r"\bSWITCH|\bROUTER|\bGATEWAY|LIVEBOX|FREEBOX", text):
        return "Switch / routeur"
    if re.match(r"I?DS-2", model) or re.search(r"\b(IPC|IP ?CAMERA|NETWORK CAMERA|SD\d|PTZ)", text):
        return "Caméra"
    if re.search(r"\b(UAP|U6|U7|EAP\d|WAP\d|ACCESS POINT|UNIFI AP)", text) \
            or vend in ("ruckus", "aruba"):
        return "Borne Wi-Fi"
    if d.get("onvif_video") or (554 in ports and vend not in ("", "tp-link")):
        return "Caméra"
    if vend in ("mikrotik", "cisco", "netgear", "zyxel", "d-link"):
        return "Switch / routeur"
    return "Autre"


def web_url(d):
    ports = d.get("ports") or []
    custom = str(d.get("http_port") or "")
    if custom.isdigit() and 0 < int(custom) < 65536 and int(custom) != 80:
        return f"http://{d['ip']}:{int(custom)}/"
    for port, scheme in ((80, "http"), (443, "https"), (8080, "http"), (8443, "https")):
        if port in ports:
            return f"{scheme}://{d['ip']}" + ("" if port in (80, 443) else f":{port}") + "/"
    return ""


# ------------------------------------------------------------------- le scan
def merge(target, item):
    for k, v in item.items():
        if k == "sources":
            target.setdefault("sources", set()).update(v)
        elif v and not target.get(k):
            target[k] = v


def scan(ranges, progress=lambda pct, msg: None, ifaces=None, community="public"):
    hosts = parse_ranges(ranges)
    ifaces = netinfo.interfaces() if ifaces is None else ifaces
    nets = [ipaddress.ip_network(i["network"]) for i in ifaces]
    own = {i["ip"] for i in ifaces}
    local = {h for h in hosts if any(ipaddress.ip_address(h) in n for n in nets)}
    found = {}

    def put(item):
        merge(found.setdefault(item["ip"], {"ip": item["ip"]}), item)

    with cf.ThreadPoolExecutor(128) as pool:
        progress(5, "Recherche ONVIF, Hikvision, Dahua…")
        multi = pool.submit(multicast, [i["ip"] for i in ifaces])

        # Un datagramme vers chaque adresse force le système à faire la résolution ARP.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setblocking(False)
            for n, h in enumerate(sorted(local - own)):
                try:
                    s.sendto(b"", (h, 9))
                except OSError:
                    pass
                if n % 32 == 31:
                    time.sleep(0.05)
        items, warnings = multi.result()
        for item in items:
            if item["ip"] not in own:
                put(item)

        progress(35, "Lecture de la table ARP…")
        table = {}
        for _ in range(10):  # les entrées anciennes doivent être revérifiées par le système
            table = netinfo.neighbours() if local else {}
            if not any(table.get(h, ("", ""))[1] in netinfo.PENDING for h in local):
                break
            time.sleep(1)
        for h in local:
            mac, state = table.get(h, ("", ""))
            if mac and state in netinfo.LIVE:
                put({"ip": h, "mac": mac, "sources": {"ARP"}})
        if local and not table:
            warnings.append("Table ARP illisible : adresses MAC indisponibles")

        # Réseau distant (routé) : pas d'ARP, on teste toutes les adresses en TCP.
        # Un appareil annoncé par multicast est aussi testé, même hors de la plage demandée.
        everyone = [h for h in hosts if h not in own and (h not in local or not table)]
        targets = list(dict.fromkeys(list(found) + everyone))
        jobs = {pool.submit(probe, h, p): (h, p) for h in targets for p in PORTS}
        opened, alive = {}, set()
        for n, job in enumerate(cf.as_completed(jobs), 1):
            h, p = jobs[job]
            if job.result():
                alive.add(h)
            if job.result() == "open":
                opened.setdefault(h, []).append(p)
            if n % 100 == 0:
                progress(40 + 45 * n // len(jobs), f"Test des ports… {n}/{len(jobs)}")
        for h in alive:
            put({"ip": h, "sources": {"TCP"}})

        progress(88, "Identification des modèles…")
        web = {h: next((p for p in (80, 8080) if p in ps), None) for h, ps in opened.items()}
        banners = {h: pool.submit(http_banner, h, p) for h, p in web.items() if p}
        descr = {h: pool.submit(snmp.sys_descr, h, community) for h in found}
        for h, d in found.items():
            d["ports"] = sorted(opened.get(h, []))
            if h in banners:
                merge(d, {"banner": banners[h].result()})
            merge(d, {"snmp": descr[h].result()})

    for d in found.values():
        d["vendor"] = netinfo.short_vendor(d.get("vendor")) or netinfo.vendor(d.get("mac"))
        d["model"] = d.get("model") or (d.get("snmp") or "")[:80]
        d["kind"] = classify(d)
        d["web_url"] = web_url(d)
        d["sources"] = sorted(d.get("sources", ()))
        if nets and d["ip"] not in hosts and not any(ipaddress.ip_address(d["ip"]) in n for n in nets):
            d["remark"] = "; ".join(filter(None, [
                d.get("remark"), "IP hors de votre plage : changez l'IP du PC pour y accéder"]))
    progress(100, "Terminé")
    return sorted(found.values(), key=lambda d: ipaddress.ip_address(d["ip"])), hosts, warnings
