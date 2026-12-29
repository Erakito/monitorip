"""Base SQLite : chantiers, équipements, ports de switch, historique des changements."""
import json
import os
import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS sites(id INTEGER PRIMARY KEY, name TEXT NOT NULL, address TEXT DEFAULT '',
  notes TEXT DEFAULT '', ranges TEXT DEFAULT '', last_scan TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS devices(id INTEGER PRIMARY KEY,
  site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
  parent_id INTEGER REFERENCES devices(id) ON DELETE CASCADE,
  channel TEXT DEFAULT '', ip TEXT, mac TEXT DEFAULT '', vendor TEXT DEFAULT '', model TEXT DEFAULT '',
  serial TEXT DEFAULT '', firmware TEXT DEFAULT '', kind TEXT DEFAULT 'Autre', kind_user TEXT DEFAULT '',
  name TEXT DEFAULT '', label TEXT DEFAULT '', location TEXT DEFAULT '', notes TEXT DEFAULT '',
  ports TEXT DEFAULT '[]', sources TEXT DEFAULT '[]', web_url TEXT DEFAULT '', remark TEXT DEFAULT '',
  link TEXT DEFAULT '', status TEXT DEFAULT 'en ligne', first_seen TEXT, last_seen TEXT);
CREATE TABLE IF NOT EXISTS switch_ports(device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
  pos INTEGER, data TEXT, read_at TEXT);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,
  site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE, at TEXT, text TEXT);
"""
FIELDS = ("ip", "mac", "vendor", "model", "serial", "firmware", "name", "web_url")


def now():
    return time.strftime("%Y-%m-%d %H:%M")


class Store:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        if path != ":memory:":
            os.chmod(path, 0o600)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)

    def rows(self, sql, *args):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args)]

    def run(self, sql, *args):
        with self.lock, self.db:
            return self.db.execute(sql, args).lastrowid

    def site(self, site_id):
        rows = self.rows("SELECT * FROM sites WHERE id=?", site_id)
        return rows[0] if rows else None

    def device(self, dev_id):
        rows = self.rows("SELECT * FROM devices WHERE id=?", dev_id)
        return rows[0] if rows else None

    def devices(self, site_id):
        out = self.rows("SELECT * FROM devices WHERE site_id=?", site_id)
        for d in out:
            d["ports"], d["sources"] = json.loads(d["ports"]), json.loads(d["sources"])
            d["kind"] = d["kind_user"] or d["kind"]
        ip_key = lambda d: [int(x) for x in d["ip"].split(".")]
        tops = sorted((d for d in out if not d["parent_id"]), key=ip_key)
        kids = sorted((d for d in out if d["parent_id"]),
                      key=lambda d: int(d["channel"]) if d["channel"].isdigit() else 0)
        return [x for t in tops for x in [t] + [k for k in kids if k["parent_id"] == t["id"]]]

    def switch_ports(self, site_id):
        out = {}
        for r in self.rows("SELECT p.* FROM switch_ports p JOIN devices d ON d.id=p.device_id "
                           "WHERE d.site_id=? ORDER BY p.device_id, p.pos", site_id):
            out.setdefault(r["device_id"], {"read_at": r["read_at"], "ports": []})[
                "ports"].append(json.loads(r["data"]))
        return out

    def event(self, site_id, text):
        self.run("INSERT INTO events(site_id,at,text) VALUES(?,?,?)", site_id, now(), text)

    # ------------------------------------------------------------- écritures
    @staticmethod
    def _match(known, item):
        """MAC d'abord, puis n° de série, puis IP si rien ne les contredit."""
        for key in ("mac", "serial"):
            if item.get(key):
                hit = next((d for d in known if d[key] == item[key]), None)
                if hit:
                    return hit
        return next((d for d in known if d["ip"] == item["ip"] and not any(
            d[k] and item.get(k) and d[k] != item[k] for k in ("mac", "serial"))), None)

    def _write(self, site_id, old, item, **extra):
        vals = {k: item[k] for k in FIELDS if item.get(k)}
        vals.update(extra, last_seen=now(), remark=item.get("remark") or "")
        if old:
            self.run(f"UPDATE devices SET {','.join(k + '=?' for k in vals)} WHERE id=?",
                     *vals.values(), old["id"])
            return old["id"]
        vals.update(site_id=site_id, first_seen=now())
        return self.run(f"INSERT INTO devices({','.join(vals)}) VALUES({','.join('?' * len(vals))})",
                        *vals.values())

    def save_scan(self, site_id, items, scanned, ranges):
        with self.lock:
            known = self.rows("SELECT * FROM devices WHERE site_id=? AND parent_id IS NULL", site_id)
            first, seen, changes = not known, set(), []
            title = lambda d: " ".join(filter(None, [d.get("label") or d.get("model")
                                                     or d.get("vendor") or "Équipement"]))
            for it in items:
                old = self._match([d for d in known if d["id"] not in seen], it)
                extra = {"status": "en ligne", "ports": json.dumps(it["ports"]),
                         "sources": json.dumps(it["sources"])}
                if not old or it["kind"] != "Autre":
                    extra["kind"] = it["kind"]
                seen.add(self._write(site_id, old, it, **extra))
                if not old and not first:
                    changes.append(f"Nouveau : {title(it)} ({it['ip']})")
                elif old and old["ip"] != it["ip"]:
                    changes.append(f"IP changée : {title(old)} {old['ip']} → {it['ip']}")
                elif old and old["status"] == "hors ligne":
                    changes.append(f"De retour : {title(old)} ({it['ip']})")
            scanned = set(scanned)
            for d in known:
                if d["id"] not in seen and d["ip"] in scanned and d["status"] != "hors ligne":
                    self.run("UPDATE devices SET status='hors ligne' WHERE id=?", d["id"])
                    changes.append(f"Hors ligne : {title(d)} ({d['ip']})")
            for c in changes:
                self.event(site_id, c)
            self.run("UPDATE sites SET last_scan=?, ranges=? WHERE id=?", now(), ranges, site_id)
            return changes

    def save_nvr(self, nvr, channels):
        """Rattache les caméras à l'enregistreur ; renvoie le nombre de caméras du réseau PoE interne."""
        with self.lock:
            site, inner, kept = nvr["site_id"], 0, set()
            tops = self.rows("SELECT * FROM devices WHERE site_id=? AND parent_id IS NULL AND id<>?",
                             site, nvr["id"])
            kids = self.rows("SELECT * FROM devices WHERE parent_id=?", nvr["id"])
            for c in channels:
                where = f"{nvr['label'] or nvr['model'] or 'Enregistreur'} {nvr['ip']} · canal {c['channel']}"
                # Déjà vue sur le réseau du chantier : caméra IP ordinaire, pas sur un port PoE du NVR.
                top = self._match(tops, c)
                if top:
                    self.run("UPDATE devices SET link=?, name=CASE WHEN name='' THEN ? ELSE name END "
                             "WHERE id=?", where, c["name"], top["id"])
                    continue
                old = next((k for k in kids if k["channel"] == c["channel"]), None)
                if old and any(old[k] and c[k] and old[k] != c[k] for k in ("serial", "mac")):
                    self.event(site, f"Caméra remplacée : {where}")
                same_net = c["ip"].rsplit(".", 1)[0] == nvr["ip"].rsplit(".", 1)[0]
                inner += not same_net
                kept.add(self._write(site, old, c, parent_id=nvr["id"], channel=c["channel"],
                                     kind="Caméra", status=c["status"], link=where,
                                     sources=json.dumps(["Enregistreur"])))
            for k in kids:
                if k["id"] not in kept:
                    self.run("UPDATE devices SET status='hors ligne' WHERE id=?", k["id"])
            self.run("UPDATE devices SET kind='Enregistreur' WHERE id=?", nvr["id"])
            return inner

    def save_switch(self, sw, ports):
        with self.lock:
            self.run("DELETE FROM switch_ports WHERE device_id=?", sw["id"])
            by_mac = {d["mac"]: d for d in self.rows(
                "SELECT * FROM devices WHERE site_id=? AND mac<>''", sw["site_id"])}
            linked = 0
            for pos, p in enumerate(ports):
                self.run("INSERT INTO switch_ports VALUES(?,?,?,?)", sw["id"], pos, json.dumps(p), now())
                if len(p["macs"]) > 3:
                    continue  # beaucoup de MAC : liaison vers un autre switch
                for mac in p["macs"]:
                    if mac in by_mac and by_mac[mac]["id"] != sw["id"]:
                        linked += 1
                        self.run("UPDATE devices SET link=? WHERE id=?",
                                 f"{sw['label'] or sw['model'][:30] or 'Switch'} {sw['ip']} · port {p['port']}"
                                 + (" (PoE)" if p["poe"] == "Alimente" else ""), by_mac[mac]["id"])
            self.run("UPDATE devices SET kind='Switch / routeur' WHERE id=?", sw["id"])
            return linked
