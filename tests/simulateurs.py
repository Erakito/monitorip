"""Faux équipements sur 127.0.0.x, pour tester sans matériel."""
import hashlib
import http.server
import json
import re
import socket
import struct
import threading

import snmp

HIK = """<?xml version="1.0" encoding="UTF-8"?><InputProxyChannelList version="1.0" xmlns="http://www.hikvision.com/ver20/XMLSchema">
<InputProxyChannel><id>1</id><name>Entrée</name><sourceInputPortDescriptor><proxyProtocol>HIKVISION</proxyProtocol><ipAddress>192.168.254.2</ipAddress><managePortNo>8000</managePortNo><srcInputPort>1</srcInputPort><model>DS-2CD2143G2-I</model><serialNumber>CAM0001</serialNumber></sourceInputPortDescriptor></InputProxyChannel>
<InputProxyChannel><id>2</id><name>Parking</name><sourceInputPortDescriptor><proxyProtocol>HIKVISION</proxyProtocol><ipAddress>192.168.254.3</ipAddress><model>DS-2CD2143G2-I</model><serialNumber>CAM0002</serialNumber></sourceInputPortDescriptor></InputProxyChannel>
<InputProxyChannel><id>3</id><name>Quai</name><sourceInputPortDescriptor><proxyProtocol>ONVIF</proxyProtocol><ipAddress>127.0.0.4</ipAddress></sourceInputPortDescriptor></InputProxyChannel>
</InputProxyChannelList>"""
HIK_STATUS = """<InputProxyChannelStatusList xmlns="http://www.hikvision.com/ver20/XMLSchema"><InputProxyChannelStatus><id>1</id><online>true</online><chanDetectResult>connect</chanDetectResult></InputProxyChannelStatus>
<InputProxyChannelStatus><id>2</id><online>false</online><chanDetectResult>netUnreachable</chanDetectResult></InputProxyChannelStatus></InputProxyChannelStatusList>"""
P = "table.RemoteDevice.uuid:System_CONFIG_NETCAMERA_INFO_"
DAHUA = "\r\n".join([P + "0.Address=10.1.1.65", P + "0.Enable=true", P + "0.DeviceType=IPC-HDW2431T", P + "0.SerialNo=DH0001",
                     P + "0.Password=******", P + "0.ProtocolType=Dahua3", P + "1.Address=192.168.0.0", P + "1.Enable=false",
                     P + "10.Address=10.1.1.75", P + "10.Enable=true", P + "10.Vendor=General"])


def serve_http(ip, pages, password=None, title="", port=80):
    """Serveur HTTP ; Digest SHA-256 ou MD5 si un mot de passe est donné. Compte les échecs."""
    class H(http.server.BaseHTTPRequestHandler):
        fails = 0

        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path == "/":
                return self.out(200, f"<html><title>{title}</title></html>")
            if password:
                auth = self.headers.get("Authorization", "")
                f = dict(re.findall(r'(\w+)="?([^",]+)"?', auth))
                md5 = lambda s: hashlib.md5(s.encode()).hexdigest()
                ok = auth and f["response"] == md5(":".join([md5(f"admin:NVR:{password}"), f["nonce"], f["nc"],
                                                             f["cnonce"], "auth", md5("GET:" + self.path)]))
                if not ok:
                    H.fails += bool(auth)
                    return self.out(401, "", 'Digest realm="NVR", qop="auth", nonce="abc123", algorithm=MD5')
            self.out(200, pages[self.path]) if self.path in pages else self.out(404, "")

        def out(self, code, text, chal=None):
            self.send_response(code)
            if chal:
                self.send_header("WWW-Authenticate", chal)
            self.end_headers()
            self.wfile.write(text.encode())

    s = http.server.ThreadingHTTPServer((ip, port), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, H


def serve_snmp(ip, table, port):
    """Agent SNMP v2c : table = {oid: int | bytes}."""
    key = lambda o: [int(x) for x in o.split(".")]
    oids = sorted(table, key=key)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind((ip, port))

    def enc(v):
        return snmp._int(v) if isinstance(v, int) else snmp._tlv(4, v)

    def loop():
        while True:
            data, addr = s.recvfrom(65535)
            _, com, (tag, pdu) = snmp._children(snmp._read(data, 0)[1])
            if com[1] != b"public":
                continue
            rid, _, bulk, vbs = snmp._children(pdu)
            oid = snmp.dec_oid(snmp._children(snmp._children(vbs[1])[0][1])[0][1])
            if tag == 0xA0:
                rows = [(oid, enc(table[oid]) if oid in table else b"\x81\x00")]
            else:
                nxt = [o for o in oids if key(o) > key(oid)][:snmp._value(*bulk)]
                rows = [(o, enc(table[o])) for o in nxt] or [(oid, b"\x82\x00")]
            body = b"".join(snmp._tlv(0x30, snmp.enc_oid(o) + v) for o, v in rows)
            pdu = snmp._tlv(0xA2, snmp._tlv(*rid) + snmp._int(0) + snmp._int(0) + snmp._tlv(0x30, body))
            s.sendto(snmp._tlv(0x30, snmp._int(1) + snmp._tlv(4, com[1]) + pdu), addr)

    threading.Thread(target=loop, daemon=True).start()
    return s


def switch_table(cam_mac):
    t = {"1.3.6.1.2.1.1.1.0": b"PoE Switch 8 ports"}
    for p in range(1, 9):
        t[f"1.3.6.1.2.1.17.1.4.1.2.{p}"] = 100 + p
        t[f"1.3.6.1.2.1.31.1.1.1.1.{100 + p}"] = b"GE%d" % p
        t[f"1.3.6.1.2.1.2.2.1.8.{100 + p}"] = 1 if p in (3, 8) else 2
        t[f"1.3.6.1.2.1.105.1.1.1.6.1.{p}"] = {3: 3, 5: 4}.get(p, 2)
        t[f"1.3.6.1.2.1.105.1.1.1.10.1.{p}"] = 4
    fdb = "1.3.6.1.2.1.17.7.1.2.2.1.2.1."
    t[fdb + ".".join(str(int(x, 16)) for x in cam_mac.split(":"))] = 3
    for i in range(6):
        t[fdb + f"2.0.0.0.0.{i}"] = 8
    return t


def serve_multicast(group, port, answer):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind((group, port))
    s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(group) + socket.inet_aton("127.0.0.1"))

    def loop():
        while True:
            data, addr = s.recvfrom(65535)
            if b"ProbeMatch" not in data:
                s.sendto(answer, addr)

    threading.Thread(target=loop, daemon=True).start()
    return s


ONVIF_ANSWER = ("""<?xml version="1.0"?><s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery"><s:Body><d:ProbeMatches><d:ProbeMatch>
<d:Types>dn:NetworkVideoTransmitter</d:Types><d:Scopes>onvif://www.onvif.org/name/Cam%20Quai onvif://www.onvif.org/hardware/P3245-V</d:Scopes><d:XAddrs>http://127.0.0.4/onvif/device_service</d:XAddrs></d:ProbeMatch></d:ProbeMatches></s:Body></s:Envelope>""").encode()
SADP_ANSWER = b"""<?xml version="1.0" encoding="UTF-8"?><ProbeMatch><Uuid>X</Uuid><Types>inquiry</Types><DeviceDescription>DS-7608NI-K2/8P</DeviceDescription><DeviceSN>NVR123</DeviceSN><HttpPort>80</HttpPort><MAC>c0-56-e3-00-00-01</MAC><IPv4Address>127.0.0.2</IPv4Address><IPv4SubnetMask>255.255.255.0</IPv4SubnetMask><SoftwareVersion>V4.31</SoftwareVersion><Activated>true</Activated></ProbeMatch>"""
_body = json.dumps({"mac": "3c:ef:8c:00:00:09", "method": "client.notifyDevInfo", "params": {"deviceInfo": {
    "DeviceType": "DHI-NVR4108-8P", "SerialNo": "DHNVR1", "Vendor": "General", "HttpPort": 80, "Version": "4.0",
    "IPv4Address": {"IPAddress": "127.0.0.3", "SubnetMask": "255.255.255.0", "DefaultGateway": "127.0.0.1"}}}}).encode()
DAHUA_ANSWER = b"\x20\x00\x00\x00DHIP" + bytes(8) + struct.pack("<IIII", len(_body), 0, len(_body), 0) + _body
