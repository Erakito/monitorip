import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]

import app
import discovery
import paths
import poe
import simulateurs as sim
import snmp
from store import Store

WEB, SNMP = 18080, 11610
CAM = "AC:CC:8E:00:00:04"


def item(ip, mac="", **k):
    return {"ip": ip, "mac": mac, "kind": "Caméra", "ports": [80], "sources": ["ARP"], **k}


class Units(unittest.TestCase):
    def test_ranges(self):
        self.assertEqual(len(discovery.parse_ranges("192.168.1.0/24")), 254)
        self.assertEqual(discovery.parse_ranges("10.0.0.5, 10.0.0.7-9"),
                         ["10.0.0.5", "10.0.0.7", "10.0.0.8", "10.0.0.9"])
        for bad in ("", "10.0.0.0/8", "abc", "10.0.0.9-2", "300.1.1.1"):
            with self.assertRaises(ValueError):
                discovery.parse_ranges(bad)

    def test_classify(self):
        for d, kind in [({"model": "DS-7608NI-K2/8P"}, "Enregistreur"), ({"model": "DS-2CD2143G2-I"}, "Caméra"),
                        ({"model": "DHI-NVR4108-8P"}, "Enregistreur"), ({"model": "IPC-HDW2431T"}, "Caméra"),
                        ({"model": "DS-KV6113"}, "Interphone / accès"), ({"vendor": "Ajax"}, "Alarme"),
                        ({"model": "DS-3E0310P"}, "Switch / routeur"), ({"model": "UAP-AC-PRO"}, "Borne Wi-Fi"),
                        ({"ports": [80]}, "Autre")]:
            self.assertEqual(discovery.classify(d), kind, d)

    def test_hostile_replies(self):
        with self.assertRaises(discovery.ET.ParseError):
            discovery.parse_xml('<!DOCTYPE a [<!ENTITY b "c">]><a>&b;</a>')
        for raw in (b"", b"\x30", b"\x30\x84\xff\xff\xff\xff", b"\x30\x82"):
            with self.assertRaises(snmp.SnmpError):
                snmp._read(raw, 0)

    def test_oid(self):
        for o in ("1.3.6.1.2.1.105.1.1.1.6", "1.3.6.1.4.1.39165.255.128.0"):
            self.assertEqual(snmp.dec_oid(snmp._read(snmp.enc_oid(o), 0)[1]), o)

    def test_import_ancienne_base(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, MONITORIP_DATA=os.path.join(d, "new")):
            old = os.path.join(d, "chantiers.db")
            s = Store(old)
            s.run("INSERT INTO sites(name) VALUES('Ancien')")
            new = Store(paths.database([old]))
            self.assertEqual(new.rows("SELECT name FROM sites"), [{"name": "Ancien"}])
            new.run("UPDATE sites SET name='Nouveau'")  # la reprise ne se fait qu'une fois
            self.assertEqual(Store(paths.database([old])).rows("SELECT name FROM sites"), [{"name": "Nouveau"}])
            self.assertEqual(s.rows("SELECT name FROM sites"), [{"name": "Ancien"}])

    def test_history(self):
        s = Store(":memory:")
        site = s.run("INSERT INTO sites(name) VALUES('A')")
        hosts = [f"10.0.0.{i}" for i in range(1, 20)]
        a, b = item("10.0.0.1", "AA:00:00:00:00:01"), item("10.0.0.2", "AA:00:00:00:00:02")
        self.assertEqual(s.save_scan(site, [a, b], hosts, ""), [])
        s.run("UPDATE devices SET notes='garder', label='CAM-01' WHERE ip='10.0.0.1'")
        moved = item("10.0.0.2", a["mac"])  # a prend l'IP de b, b disparaît
        ch = s.save_scan(site, [moved, item("10.0.0.9")], hosts, "")
        self.assertIn("IP changée : CAM-01 10.0.0.1 → 10.0.0.2", ch)
        self.assertTrue(any(c.startswith("Nouveau") for c in ch))
        self.assertTrue(any(c.startswith("Hors ligne") for c in ch))
        self.assertEqual([d["notes"] for d in s.devices(site) if d["mac"] == a["mac"]], ["garder"])
        # Une plage qui ne couvre pas un appareil ne le déclare pas hors ligne.
        self.assertEqual(s.save_scan(site, [], ["10.0.9.1"], ""), [])


class Simulated(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.hik = sim.serve_http("127.0.0.2", {"/ISAPI/ContentMgmt/InputProxy/channels": sim.HIK,
                                                  "/ISAPI/ContentMgmt/InputProxy/channels/status": sim.HIK_STATUS},
                                    "secret", "NVR", WEB)
        sim.serve_http("127.0.0.3", {"/cgi-bin/configManager.cgi?action=getConfig&name=RemoteDevice": sim.DAHUA},
                       "secret", "WEB SERVICE", WEB)
        sim.serve_http("127.0.0.4", {}, None, "AXIS P3245-V", WEB)
        sim.serve_snmp("127.0.0.5", sim.switch_table(CAM), SNMP)
        sim.serve_multicast("239.255.255.250", 3702, sim.ONVIF_ANSWER)
        sim.serve_multicast("239.255.255.250", 37020, sim.SADP_ANSWER)
        sim.serve_multicast("239.255.255.251", 37810, sim.DAHUA_ANSWER)
        cls.server = app.make_server(":memory:", 0, [{"name": "lo", "ip": "127.0.0.1", "network": "127.0.0.0/24"}])
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    def call(self, path, body=None, token=app.TOKEN, host=None, raw=False):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}",
                                     json.dumps(body).encode() if body is not None else None,
                                     {"X-Token": token, **({"Host": host} if host else {})})
        try:
            with urllib.request.urlopen(req) as r:
                data = r.read()
                return r.status, data if raw else json.loads(data)
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_protection(self):
        self.assertEqual(self.call("/api/state", host="pirate.example")[0], 403)
        self.assertEqual(self.call("/api/site", {"name": "x"}, token="faux")[0], 403)
        self.assertEqual(self.call("/../app.py")[0], 404)

    def test_wrong_password_tried_once(self):
        before = self.hik.fails
        with self.assertRaises(poe.PoeError):
            poe.read_nvr("127.0.0.2", "hikvision", "admin", "faux", WEB)
        self.assertEqual(self.hik.fails - before, 1)

    def test_dahua(self):
        c = poe.read_nvr("127.0.0.3", "dahua", "admin", "secret", WEB)
        self.assertEqual([(x["channel"], x["ip"]) for x in c], [("1", "10.1.1.65"), ("11", "10.1.1.75")])
        self.assertNotIn("******", json.dumps(c))

    def test_snmp_wrong_community(self):
        with self.assertRaises(poe.PoeError):
            poe.read_switch("127.0.0.5", "faux", SNMP)

    def test_full_flow(self):
        _, r = self.call("/api/site", {"name": "Dépôt <b>Nord</b>"})
        site = r["id"]
        with mock.patch.object(discovery, "PORTS", [WEB]), mock.patch.object(discovery.netinfo, "neighbours", dict):
            self.assertEqual(self.call("/api/scan", {"site_id": site, "ranges": "127.0.0.2-5"})[0], 200)
            for _ in range(200):
                job = self.call("/api/state")[1]["job"]
                if not job["running"]:
                    break
                threading.Event().wait(0.1)
        self.assertNotIn("error", job)
        devs = {d["ip"]: d for d in self.call(f"/api/site/{site}")[1]["devices"]}
        self.assertEqual((devs["127.0.0.2"]["kind"], devs["127.0.0.2"]["mac"]), ("Enregistreur", "C0:56:E3:00:00:01"))
        self.assertEqual((devs["127.0.0.3"]["vendor"], devs["127.0.0.3"]["kind"]), ("Dahua", "Enregistreur"))
        self.assertEqual((devs["127.0.0.4"]["name"], devs["127.0.0.4"]["kind"]), ("Cam Quai", "Caméra"))

        st, r = self.call("/api/nvr", {"id": devs["127.0.0.2"]["id"], "brand": "hikvision", "user": "admin",
                                       "password": "secret", "port": WEB})
        self.assertEqual((st, r), (200, {"found": 3, "inner": 2}))
        all_ = self.call(f"/api/site/{site}")[1]["devices"]
        kids = [d for d in all_ if d["parent_id"]]
        self.assertEqual([(k["ip"], k["status"]) for k in kids],
                         [("192.168.254.2", "en ligne"), ("192.168.254.3", "hors ligne")])
        self.assertIn("canal 3", next(d for d in all_ if d["ip"] == "127.0.0.4")["link"])

        db = self.server.RequestHandlerClass.app.store
        db.run("UPDATE devices SET mac=? WHERE ip='127.0.0.4'", CAM)
        st, r = self.call("/api/switch", {"id": devs["127.0.0.5"]["id"], "port": SNMP}) if "127.0.0.5" in devs else (0, 0)
        if not st:  # le faux switch n'a que SNMP : on l'ajoute à la main
            sw = db.run("INSERT INTO devices(site_id,ip) VALUES(?, '127.0.0.5')", site)
            st, r = self.call("/api/switch", {"id": sw, "port": SNMP})
        self.assertEqual((st, r), (200, {"ports": 8, "poe": True, "linked": 1}))
        full = self.call(f"/api/site/{site}")[1]
        self.assertIn("port 3 (PoE)", next(d for d in full["devices"] if d["ip"] == "127.0.0.4")["link"])
        ports = list(full["switches"].values())[0]["ports"]
        self.assertEqual((ports[2]["poe"], ports[4]["poe"], len(ports[7]["macs"])), ("Alimente", "Défaut", 6))

        st, data = self.call(f"/api/site/{site}/export.xlsx", raw=True)
        z = zipfile.ZipFile(io.BytesIO(data))
        for n in z.namelist():
            discovery.ET.fromstring(z.read(n))
        self.assertIn("192.168.254.2", z.read("xl/worksheets/sheet1.xml").decode())
        self.assertIn("Alimente", z.read("xl/worksheets/sheet2.xml").decode())
        self.assertNotIn("secret", "\n".join(db.db.iterdump()))


if __name__ == "__main__":
    unittest.main()
