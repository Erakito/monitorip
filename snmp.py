"""Client SNMP v2c minimal, en lecture seule (GET / GETBULK)."""
import random
import socket


class SnmpError(Exception):
    pass


def _tlv(tag, body):
    n = len(body)
    if n < 128:
        return bytes([tag, n]) + body
    size = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([tag, 0x80 | len(size)]) + size + body


def _int(v):
    return _tlv(2, v.to_bytes(v.bit_length() // 8 + 1, "big", signed=True))


def enc_oid(oid):
    parts = [int(x) for x in oid.split(".")]
    out = bytearray()
    for v in [parts[0] * 40 + parts[1]] + parts[2:]:
        chunk = [v & 0x7F]
        while v := v >> 7:
            chunk.append(0x80 | v & 0x7F)
        out += bytes(reversed(chunk))
    return _tlv(6, bytes(out))


def _read(data, pos):
    try:
        tag, n = data[pos], data[pos + 1]
        pos += 2
        if n & 0x80:
            k = n & 0x7F
            n = int.from_bytes(data[pos:pos + k], "big")
            pos += k
        if pos + n > len(data):
            raise IndexError
    except IndexError:
        raise SnmpError("Réponse SNMP tronquée") from None
    return tag, data[pos:pos + n], pos + n


def _children(data):
    pos, out = 0, []
    while pos < len(data):
        tag, body, pos = _read(data, pos)
        out.append((tag, body))
    return out


def dec_oid(b):
    vals, v = [], 0
    for x in b:
        v = v << 7 | x & 0x7F
        if not x & 0x80:
            vals.append(v)
            v = 0
    if not vals:
        return ""
    first = min(vals[0] // 40, 2)
    return ".".join(map(str, [first, vals[0] - 40 * first] + vals[1:]))


def _value(tag, body):
    if tag == 2:
        return int.from_bytes(body, "big", signed=True)
    if tag in (0x41, 0x42, 0x43, 0x46):
        return int.from_bytes(body, "big")
    if tag == 6:
        return dec_oid(body)
    if tag in (0x80, 0x81, 0x82):
        return None  # noSuchObject, noSuchInstance, endOfMib
    return body


def request(ip, community, oid, bulk=0, timeout=1.5, retries=1, port=161):
    rid = random.randrange(1, 2**31 - 1)
    varbind = _tlv(0x30, _tlv(0x30, enc_oid(oid) + _tlv(5, b"")))
    pdu = _tlv(0xA5 if bulk else 0xA0, _int(rid) + _int(0) + _int(bulk) + varbind)
    msg = _tlv(0x30, _int(1) + _tlv(4, community.encode()) + pdu)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        s.connect((ip, port))
        for _ in range(retries + 1):
            try:
                s.send(msg)
                while True:
                    data = s.recv(65535)
                    parts = _children(_read(data, 0)[1])
                    if len(parts) < 3:
                        raise SnmpError("Réponse SNMP invalide")
                    body = _children(parts[2][1])
                    if len(body) < 4 or _value(*body[0]) != rid:
                        continue  # réponse tardive à une ancienne requête
                    if _value(*body[1]):
                        return []
                    out = []
                    for _, vb in _children(body[3][1]):
                        pair = _children(vb)
                        if len(pair) == 2:
                            out.append((dec_oid(pair[0][1]), _value(*pair[1])))
                    return out
            except OSError:
                continue
    raise SnmpError("Pas de réponse SNMP (SNMP désactivé ou communauté incorrecte)")


def walk(ip, community, base, port=161, limit=20000):
    """{suffixe d'OID: valeur} pour toute une table."""
    out, oid = {}, base
    while len(out) < limit:
        rows = request(ip, community, oid, bulk=25, port=port)
        if not rows:
            break
        for name, value in rows:
            if not name.startswith(base + ".") or value is None or name[len(base) + 1:] in out:
                return out
            out[name[len(base) + 1:]] = value
            oid = name
    return out


def sys_descr(ip, community="public", port=161):
    try:
        rows = request(ip, community, "1.3.6.1.2.1.1.1.0", timeout=1, retries=0, port=port)
    except SnmpError:
        return ""
    value = rows[0][1] if rows else None
    return value.decode("utf-8", "replace").strip() if isinstance(value, bytes) else ""
