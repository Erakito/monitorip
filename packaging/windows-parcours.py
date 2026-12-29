"""Parcours complet contre l'application Windows (sous Wine), avec un faux enregistreur Hikvision."""
import io, json, re, sys, time, urllib.request, zipfile
sys.path[:0] = ["/src", "/src/tests"]
import simulateurs as sim

sim.serve_http("127.0.0.2", {"/ISAPI/ContentMgmt/InputProxy/channels": sim.HIK,
                             "/ISAPI/ContentMgmt/InputProxy/channels/status": sim.HIK_STATUS}, "secret", "NVR", 80)
U = "http://127.0.0.1:8765"
for _ in range(60):
    try:
        page = urllib.request.urlopen(U + "/", timeout=2).read().decode()
        break
    except OSError:
        time.sleep(0.5)
token = re.search(r'TOKEN="([^"]+)"', page)[1]


def call(path, body=None):
    r = urllib.request.Request(U + path, json.dumps(body).encode() if body else None, {"X-Token": token})
    return json.loads(urllib.request.urlopen(r, timeout=20).read())


site = call("/api/site", {"name": "Dépôt"})["id"]
call("/api/scan", {"site_id": site, "ranges": "127.0.0.2"})
while (job := call("/api/job"))["running"]:
    time.sleep(0.3)
dev = call(f"/api/site/{site}")["devices"][0]
print("  scan :", job, "->", dev["ip"], dev["ports"], dev["kind"])
r = call("/api/nvr", {"id": dev["id"], "brand": "hikvision", "user": "admin", "password": "secret"})
print("  ports PoE :", r)
x = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(f"{U}/api/site/{site}/export.xlsx").read()))
assert "192.168.254.2" in x.read("xl/worksheets/sheet1.xml").decode() and r == {"found": 3, "inner": 2}
print("  export Excel : ok")
