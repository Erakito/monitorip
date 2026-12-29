#!/usr/bin/env python3
"""MonitorIP : lance l'application locale et ouvre le navigateur."""
import argparse
import http.server
import json
import os
import re
import secrets
import sys
import threading
import traceback
import webbrowser

if sys.version_info < (3, 12):
    sys.exit("Python 3.12 ou plus récent est nécessaire.")

import discovery
import netinfo
import paths
import poe
import xlsx
from store import Store

BASE = os.path.dirname(os.path.abspath(__file__))
TOKEN = secrets.token_urlsafe(24)  # empêche un autre site web de piloter l'application


class UserError(Exception):
    pass


class App:
    def __init__(self, db, ifaces=None):
        self.store, self.ifaces = Store(db), ifaces
        self.job, self.job_lock = {"running": False}, threading.Lock()

    def need_site(self, site_id):
        return self.store.site(site_id) or self._missing("Chantier")

    def need_device(self, dev_id):
        return self.store.device(dev_id) or self._missing("Équipement")

    @staticmethod
    def _missing(what):
        raise UserError(f"{what} introuvable")

    # --------------------------------------------------------------- lecture
    def state(self):
        return {"sites": self.store.rows("SELECT * FROM sites ORDER BY name COLLATE NOCASE"),
                "networks": netinfo.interfaces() if self.ifaces is None else self.ifaces,
                "kinds": discovery.KINDS, "job": self.job}

    def site(self, site_id):
        return {"site": self.need_site(site_id), "devices": self.store.devices(site_id),
                "switches": self.store.switch_ports(site_id),
                "events": self.store.rows("SELECT at,text FROM events WHERE site_id=? "
                                          "ORDER BY id DESC LIMIT 50", site_id)}

    def export(self, site_id):
        s = self.site(site_id)
        devs = s["devices"]
        rows = [["Type", "Repère", "Emplacement", "IP", "MAC", "Marque", "Modèle", "N° de série", "Firmware",
                 "Raccordement", "État", "Vu le", "Accès web", "Remarque", "Notes"]]
        rows += [[d["kind"], d["label"] or d["name"], d["location"], d["ip"], d["mac"], d["vendor"], d["model"],
                  d["serial"], d["firmware"], d["link"], d["status"], d["last_seen"], d["web_url"],
                  d["remark"], d["notes"]] for d in devs]
        sheets = [("Équipements", rows)]
        ports = [["Switch", "Port", "Nom", "Lien", "PoE", "Classe", "Adresses MAC", "Équipement"]]
        names = {d["mac"]: f"{d['label'] or d['name'] or d['model'] or d['vendor']} ({d['ip']})"
                 for d in devs if d["mac"]}
        ips = {d["id"]: d["ip"] for d in devs}
        for dev_id, sw in s["switches"].items():
            ports += [[ips.get(dev_id, ""), p["port"], p["name"], p["link"], p["poe"], p["poe_class"],
                       ", ".join(p["macs"]), ", ".join(names[m] for m in p["macs"] if m in names)]
                      for p in sw["ports"]]
        if len(ports) > 1:
            sheets.append(("Ports de switch", ports))
        return s["site"]["name"], xlsx.workbook(sheets)

    # -------------------------------------------------------------- écriture
    def save_site(self, b):
        name = b.get("name", "").strip()
        if not name:
            raise UserError("Donnez un nom au chantier")
        vals = name, b.get("address", "").strip(), b.get("notes", "").strip()
        if b.get("id"):
            self.need_site(b["id"])
            self.store.run("UPDATE sites SET name=?,address=?,notes=? WHERE id=?", *vals, b["id"])
            return {"id": b["id"]}
        return {"id": self.store.run("INSERT INTO sites(name,address,notes) VALUES(?,?,?)", *vals)}

    def delete_site(self, b):
        self.store.run("DELETE FROM sites WHERE id=?", self.need_site(b["id"])["id"])
        return {}

    def save_device(self, b):
        self.need_device(b["id"])
        kind = b.get("kind_user", "")
        if kind and kind not in discovery.KINDS:
            raise UserError("Type inconnu")
        self.store.run("UPDATE devices SET label=?,location=?,notes=?,kind_user=? WHERE id=?",
                       *(b.get(k, "").strip() for k in ("label", "location", "notes")), kind, b["id"])
        return {}

    def delete_device(self, b):
        self.store.run("DELETE FROM devices WHERE id=?", self.need_device(b["id"])["id"])
        return {}

    def scan(self, b):
        site, ranges = self.need_site(b["site_id"]), b.get("ranges", "").strip()
        discovery.parse_ranges(ranges)
        with self.job_lock:
            if self.job["running"]:
                raise UserError("Un scan est déjà en cours")
            self.job = {"running": True, "site_id": site["id"], "pct": 0, "msg": "Démarrage…"}

        def progress(pct, msg):
            self.job.update(pct=pct, msg=msg)

        def work():
            try:
                items, hosts, warnings = discovery.scan(ranges, progress, self.ifaces)
                changes = self.store.save_scan(site["id"], items, hosts, ranges)
                self.job = {"running": False, "site_id": site["id"], "found": len(items),
                            "changes": changes, "warnings": warnings}
            except Exception as e:
                traceback.print_exc()
                self.job = {"running": False, "site_id": site["id"], "error": f"Échec du scan : {e}"}

        threading.Thread(target=work, daemon=True).start()
        return {}

    def nvr(self, b):
        d = self.need_device(b["id"])
        if d["parent_id"]:
            raise UserError("Choisissez l'enregistreur, pas une caméra")
        port = int(b.get("port") or (443 if b.get("https") else 80))
        if not 0 < port < 65536:
            raise UserError("Port invalide")
        chans = poe.read_nvr(d["ip"], b.get("brand"), b.get("user", ""), b.get("password", ""),
                             port, bool(b.get("https")))
        return {"found": len(chans), "inner": self.store.save_nvr(d, chans)}

    def switch(self, b):
        d = self.need_device(b["id"])
        ports, has_poe = poe.read_switch(d["ip"], b.get("community") or "public", int(b.get("port") or 161))
        return {"ports": len(ports), "poe": has_poe, "linked": self.store.save_switch(d, ports)}


class Handler(http.server.BaseHTTPRequestHandler):
    app = None
    POST = {"/api/site": "save_site", "/api/site/delete": "delete_site", "/api/device": "save_device",
            "/api/device/delete": "delete_device", "/api/scan": "scan", "/api/nvr": "nvr",
            "/api/switch": "switch"}

    def log_message(self, *a):
        pass

    def reply(self, body, ctype="application/json", status=200, **headers):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        self.wfile.write(body)

    def guard(self, func):
        port = self.server.server_address[1]
        if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return self.reply({"error": "Hôte refusé"}, status=403)
        try:
            func()
        except (UserError, poe.PoeError, ValueError) as e:
            self.reply({"error": str(e)}, status=400)
        except (KeyError, TypeError, AttributeError):
            self.reply({"error": "Requête invalide"}, status=400)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            traceback.print_exc()
            self.reply({"error": f"Erreur interne : {e}"}, status=500)

    def do_GET(self):
        self.guard(self._get)

    def _get(self):
        if self.path == "/":
            with open(os.path.join(BASE, "static", "index.html"), encoding="utf-8") as f:
                return self.reply(f.read().replace("__TOKEN__", TOKEN).encode(), "text/html; charset=utf-8")
        if self.path == "/icon.png":
            with open(os.path.join(BASE, "static", "icon.png"), "rb") as f:
                return self.reply(f.read(), "image/png")
        if self.path == "/api/state":
            return self.reply(self.app.state())
        if self.path == "/api/job":
            return self.reply(self.app.job)
        if m := re.fullmatch(r"/api/site/(\d+)", self.path):
            return self.reply(self.app.site(int(m[1])))
        if m := re.fullmatch(r"/api/site/(\d+)/export\.xlsx", self.path):
            name, data = self.app.export(int(m[1]))
            safe = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_") or "chantier"
            return self.reply(data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                              Content_Disposition=f'attachment; filename="{safe}.xlsx"')
        self.reply({"error": "Page inconnue"}, status=404)

    def do_POST(self):
        self.guard(self._post)

    def _post(self):
        if not secrets.compare_digest(self.headers.get("X-Token", ""), TOKEN):
            return self.reply({"error": "Session expirée : rechargez la page"}, status=403)
        name = self.POST.get(self.path)
        if not name:
            return self.reply({"error": "Action inconnue"}, status=404)
        size = int(self.headers.get("Content-Length") or 0)
        if not 0 < size <= 1_000_000:
            raise UserError("Requête invalide")
        self.reply(getattr(self.app, name)(json.loads(self.rfile.read(size))))


def make_server(db, port, ifaces=None):
    handler = type("H", (Handler,), {"app": App(db, ifaces)})
    return http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)


def main():
    p = argparse.ArgumentParser(description="MonitorIP")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--db", help="base de données (par défaut : dossier de données de l'utilisateur)")
    p.add_argument("--no-browser", action="store_true")
    a = p.parse_args()
    try:
        server = make_server(a.db or paths.database(), a.port)
    except OSError as e:
        sys.exit(f"Port {a.port} indisponible ({e}). L'application est peut-être déjà ouverte ; "
                 "sinon utilisez --port.")
    url = f"http://127.0.0.1:{a.port}/"
    print(f"MonitorIP : {url}  (Ctrl+C pour quitter)")
    if not a.no_browser:
        threading.Timer(0.5, webbrowser.open, [url]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
