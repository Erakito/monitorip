"""Lecture des ports PoE : enregistreurs Hikvision / Dahua, et switchs en SNMP."""
import hashlib
import http.client
import re
import secrets
import ssl
import urllib.request
import xml.etree.ElementTree as ET

import netinfo
import snmp
from discovery import is_ip, parse_xml, text_of

MAX_BODY = 4 * 1024 * 1024


class PoeError(Exception):
    pass


# ------------------------------------------------- HTTP avec authentification
class Client:
    """Digest avec UN seul essai : les enregistreurs se verrouillent après quelques échecs."""

    def __init__(self, ip, port, https, user, password):
        self.ip, self.port, self.https = ip, port, https
        self.user, self.password = user, password

    def _send(self, path, auth=None):
        if self.https:  # certificats auto-signés sur ces appareils
            ctx = ssl.create_default_context()
            ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
            conn = http.client.HTTPSConnection(self.ip, self.port, timeout=8, context=ctx)
        else:
            conn = http.client.HTTPConnection(self.ip, self.port, timeout=8)
        try:
            conn.request("GET", path, headers={"Authorization": auth} if auth else {})
            r = conn.getresponse()
            return r.status, r.headers.get_all("WWW-Authenticate") or [], r.read(MAX_BODY)
        except (OSError, http.client.HTTPException) as e:
            raise PoeError(f"{self.ip}:{self.port} ne répond pas ({e})") from None
        finally:
            conn.close()

    def _digest(self, header, path):
        ch = {k.lower(): v for k, v in urllib.request.parse_keqv_list(
            urllib.request.parse_http_list(header.split(None, 1)[1])).items()}
        algo = ch.get("algorithm", "MD5").upper()
        func = {"MD5": hashlib.md5, "SHA-256": hashlib.sha256}.get(algo)
        if func is None:
            return None
        H = lambda s: func(s.encode()).hexdigest()
        ha1 = H(f"{self.user}:{ch.get('realm', '')}:{self.password}")
        ha2, nonce = H(f"GET:{path}"), ch.get("nonce", "")
        out = f'username="{self.user}", realm="{ch.get("realm", "")}", nonce="{nonce}", uri="{path}"'
        if "auth" in re.split(r"[\s,]+", ch.get("qop", "")):
            cnonce = secrets.token_hex(8)
            resp = H(f"{ha1}:{nonce}:00000001:{cnonce}:auth:{ha2}")
            out += f', qop=auth, nc=00000001, cnonce="{cnonce}"'
        else:
            resp = H(f"{ha1}:{nonce}:{ha2}")
        out += f', response="{resp}", algorithm={algo}'
        if "opaque" in ch:
            out += f', opaque="{ch["opaque"]}"'
        return "Digest " + out

    def get(self, path):
        status, challenges, body = self._send(path)
        if status == 401:
            auth = next((a for a in (self._digest(c, path) for c in challenges
                                     if c.lower().startswith("digest ")) if a), None)
            if not auth:
                raise PoeError("L'appareil n'accepte pas l'authentification Digest : "
                               "activez « digest » dans ses paramètres de sécurité web")
            status, _, body = self._send(path, auth)
            if status == 401:
                raise PoeError("Identifiant ou mot de passe refusé. Une seule tentative a été "
                               "faite ; attention, l'appareil se verrouille après plusieurs échecs")
        if status == 403:
            raise PoeError("Accès refusé : ce compte n'a pas les droits nécessaires "
                           "(ou l'appareil est verrouillé)")
        if status != 200:
            raise PoeError(f"Réponse inattendue de l'appareil (HTTP {status})")
        return body


# ---------------------------------------------------------------- enregistreurs
def parse_hik_channels(channels, status=b""):
    online = {}
    if status:
        for el in parse_xml(status).iter("InputProxyChannelStatus"):
            online[text_of(el, "id")] = (text_of(el, "online").lower(),
                                         text_of(el, "chanDetectResult"))
    out = []
    for el in parse_xml(channels).iter("InputProxyChannel"):
        ip, chan = text_of(el, "ipAddress"), (el.findtext("id") or "").strip()
        if not is_ip(ip):
            continue
        on, detail = online.get(chan, ("", ""))
        out.append({"channel": chan, "ip": ip, "name": (el.findtext("name") or "").strip(),
                    "model": text_of(el, "model"), "serial": text_of(el, "serialNumber"),
                    "firmware": text_of(el, "firmwareVersion"), "mac": "",
                    "vendor": netinfo.short_vendor(text_of(el, "proxyProtocol").title()),
                    "status": {"true": "en ligne", "false": "hors ligne"}.get(on, "inconnu"),
                    "remark": detail if detail and detail != "connect" else ""})
    return out


def parse_dahua_channels(body):
    rows = {}
    for line in body.decode("utf-8", "replace").splitlines():
        m = re.match(r"table\.RemoteDevice\.(.+?)\.(\w+)=(.*)$", line.strip())
        if m:
            rows.setdefault(m[1], {})[m[2]] = m[3].strip()
    out = []
    for key, r in rows.items():
        num = re.search(r"(\d+)$", key)
        if r.get("Enable", "true").lower() != "true" or not is_ip(r.get("Address", "")):
            continue
        out.append({"channel": str(int(num[1]) + 1) if num else "", "ip": r["Address"],
                    "name": r.get("Name") or r.get("MachineName") or "",
                    "model": r.get("DeviceType", ""), "serial": r.get("SerialNo", ""),
                    "firmware": r.get("Version") or r.get("SoftwareVersion") or "",
                    "mac": netinfo.norm_mac(r.get("Mac", "")),
                    "vendor": r.get("Vendor") if r.get("Vendor") not in (None, "", "General", "Private")
                    else "Dahua" if r.get("ProtocolType", "").startswith("Dahua") else "",
                    "status": "inconnu", "remark": ""})
    return sorted(out, key=lambda c: int(c["channel"] or 0))


def read_nvr(ip, brand, user, password, port=80, https=False):
    if any(c in user for c in '"\\\r\n'):
        raise PoeError("Identifiant invalide")
    c = Client(ip, port, https, user, password)
    try:
        if brand == "hikvision":
            channels = c.get("/ISAPI/ContentMgmt/InputProxy/channels")
            try:
                status = c.get("/ISAPI/ContentMgmt/InputProxy/channels/status")
            except PoeError:
                status = b""  # l'état est un plus, la liste suffit
            return parse_hik_channels(channels, status)
        if brand == "dahua":
            return parse_dahua_channels(
                c.get("/cgi-bin/configManager.cgi?action=getConfig&name=RemoteDevice"))
    except ET.ParseError:
        raise PoeError("Réponse illisible : est-ce bien la bonne marque ?") from None
    raise PoeError("Marque non prise en charge")


# ---------------------------------------------------------------------- switchs
POE = "1.3.6.1.2.1.105.1.1.1."
DETECTION = {1: "PoE désactivé", 2: "Rien d'alimenté", 3: "Alimente", 4: "Défaut",
             5: "Test", 6: "Défaut"}


def read_switch(ip, community, port=161):
    """Ports PoE d'un switch et adresses MAC apprises derrière chacun."""
    try:
        if not snmp.request(ip, community, "1.3.6.1.2.1.1.1.0", port=port):
            raise PoeError("Le switch répond en SNMP mais refuse la lecture")
        walk = lambda oid: snmp.walk(ip, community, oid, port=port)
        poe, classes = walk(POE + "6"), walk(POE + "10")
        base = walk("1.3.6.1.2.1.17.1.4.1.2")               # port de pont -> ifIndex
        names = walk("1.3.6.1.2.1.31.1.1.1.1") or walk("1.3.6.1.2.1.2.2.1.2")
        link = walk("1.3.6.1.2.1.2.2.1.8")
        fdb = walk("1.3.6.1.2.1.17.7.1.2.2.1.2") or walk("1.3.6.1.2.1.17.4.3.1.2")
    except snmp.SnmpError as e:
        raise PoeError(str(e)) from None

    macs = {}
    for suffix, bridge in fdb.items():
        octets = [int(x) for x in suffix.split(".")[-6:]]
        if len(octets) == 6 and max(octets) < 256 and bridge:
            macs.setdefault(str(bridge), set()).add(":".join(f"{o:02X}" for o in octets))
    groups = {k.split(".")[0] for k in poe}
    # La norme ne relie pas n° PoE et n° de port ; ils coïncident sur un switch non empilé.
    poe_by_port = {k.split(".")[-1]: k for k in poe} if len(groups) == 1 else {}

    rows = []
    for num in sorted(set(base) | set(macs) | set(poe_by_port), key=lambda x: int(x.split(".")[-1])):
        idx = str(base.get(num, num))
        name = names.get(idx, b"")
        key = poe_by_port.get(num)
        cls = classes.get(key) if key else None
        learned = sorted(macs.get(num, ()))
        rows.append({"port": num, "name": name.decode("utf-8", "replace") if isinstance(name, bytes) else "",
                     "link": {1: "actif", 2: "coupé"}.get(link.get(idx), "inconnu"),
                     "poe": DETECTION.get(poe[key], "inconnu") if key else "",
                     "poe_class": f"classe {cls - 1}" if cls and poe[key] == 3 else "",
                     "macs": learned})
    if len(groups) > 1:
        for k in sorted(poe, key=lambda x: [int(p) for p in x.split(".")]):
            rows.append({"port": k.replace(".", "/"), "name": "PoE (switch empilé)", "link": "inconnu",
                         "poe": DETECTION.get(poe[k], "inconnu"), "poe_class": "", "macs": []})
    if not rows:
        raise PoeError("Le switch répond, mais ne publie ni ses ports PoE ni sa table MAC")
    return rows, bool(poe)
