"""Terapkan rencana alamat & konfigurasi ke project GNS3 "Link_Failure" lewat GNS3 REST API v2.

Yang dilakukan:
  * menulis /etc/network/interfaces tiap node Docker (host, OVS, controller)
  * menyalin configuration/ovs/ovs-setup.sh ke /etc/openvswitch/ tiap OVS

Pemakaian (GNS3 GUI + GNS3 VM harus sedang jalan):
  python configuration/apply_gns3_config.py            # dry-run: tampilkan perbedaan
  python configuration/apply_gns3_config.py --write    # tulis (file lama di-backup ke configuration/backup/)
  python configuration/apply_gns3_config.py --export   # hanya tulis file ke configuration/network/

Kredensial dibaca otomatis dari %APPDATA%/GNS3/2.2/gns3_server.ini.
"""
import argparse
import base64
import configparser
import difflib
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

PROJECT_NAME = "Link_Failure"
HERE = os.path.dirname(os.path.abspath(__file__))

MGMT_NETMASK = "255.255.255.0"
DATA_NETMASK = "255.255.255.0"

# name -> (role, alamat, MAC data-plane atau None)
PLAN = {
    "sdn-host-1": ("host", "10.0.0.1", "00:00:00:00:00:01"),   # Client 1
    "sdn-host-2": ("host", "10.0.0.2", "00:00:00:00:00:02"),   # Client 2
    "sdn-host-3": ("host", "10.0.0.3", "00:00:00:00:00:03"),   # Server 1
    "sdn-host-4": ("host", "10.0.0.4", "00:00:00:00:00:04"),   # Server 2
    "OVS1": ("ovs", "192.168.100.11", None),
    "OVS2": ("ovs", "192.168.100.12", None),
    "OVS3": ("ovs", "192.168.100.13", None),
    "OVS4": ("ovs", "192.168.100.14", None),
    "sdn-ryu-controller": ("controller", "192.168.100.100", None),
}


def interfaces_for(name):
    role, addr, mac = PLAN[name]
    if role == "host":
        return (
            "# Data plane (dibuat oleh apply_gns3_config.py)\n"
            "auto eth0\n"
            "iface eth0 inet static\n"
            f"\taddress {addr}\n"
            f"\tnetmask {DATA_NETMASK}\n"
            f"\thwaddress ether {mac}\n"
        )
    # OVS & controller: eth0 = jaringan management / OpenFlow (S-MGT)
    return (
        "# Management / OpenFlow channel (dibuat oleh apply_gns3_config.py)\n"
        "auto eth0\n"
        "iface eth0 inet static\n"
        f"\taddress {addr}\n"
        f"\tnetmask {MGMT_NETMASK}\n"
    )


class Gns3:
    def __init__(self):
        ini = configparser.ConfigParser(interpolation=None)
        ini.read(os.path.expandvars(r"%APPDATA%\GNS3\2.2\gns3_server.ini"))
        srv = ini["Server"] if ini.has_section("Server") else {}
        host = srv.get("host", "localhost")
        port = srv.get("port", "3080")
        self.base = f"http://{host}:{port}/v2"
        self.headers = {}
        if srv.get("auth", "False").lower() == "true":
            token = base64.b64encode(f"{srv.get('user')}:{srv.get('password')}".encode()).decode()
            self.headers["Authorization"] = "Basic " + token

    def request(self, method, path, body=None, raw=False):
        data = None
        if body is not None:
            data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=self.headers)
        with urllib.request.urlopen(req, timeout=30) as r:
            content = r.read()
        if raw:
            return content.decode(errors="replace")
        return json.loads(content) if content else None

    def read_file(self, pid, nid, path):
        try:
            return self.request("GET", f"/projects/{pid}/nodes/{nid}/files/{urllib.parse.quote(path)}", raw=True)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return ""
            raise

    def write_file(self, pid, nid, path, content):
        self.request("POST", f"/projects/{pid}/nodes/{nid}/files/{urllib.parse.quote(path)}", body=content, raw=True)


def export():
    out = os.path.join(HERE, "network")
    os.makedirs(out, exist_ok=True)
    for name in PLAN:
        with open(os.path.join(out, f"{name}.interfaces"), "w", newline="\n") as f:
            f.write(interfaces_for(name))
    print(f"File interfaces ditulis ke {out}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="benar-benar menulis ke node")
    ap.add_argument("--export", action="store_true", help="hanya ekspor file interfaces ke folder network/")
    args = ap.parse_args()

    if args.export:
        export()
        return

    g = Gns3()
    try:
        projects = g.request("GET", "/projects")
    except urllib.error.URLError as e:
        sys.exit(f"Tidak bisa menghubungi GNS3 server ({g.base}): {e}. Buka GNS3 GUI dulu.")

    project = next((p for p in projects if p["name"] == PROJECT_NAME), None)
    if project is None:
        sys.exit(f"Project '{PROJECT_NAME}' tidak ditemukan.")
    pid = project["project_id"]
    if project["status"] != "opened":
        g.request("POST", f"/projects/{pid}/open", body={})

    nodes = {n["name"]: n for n in g.request("GET", f"/projects/{pid}/nodes")}
    missing = [n for n in PLAN if n not in nodes]
    if missing:
        sys.exit(f"Node tidak ditemukan di project: {missing}")

    with open(os.path.join(HERE, "ovs", "ovs-setup.sh"), encoding="utf-8") as f:
        ovs_script = f.read().replace("\r\n", "\n")

    backup_dir = os.path.join(HERE, "backup")
    for name, (role, _, _) in PLAN.items():
        nid = nodes[name]["node_id"]
        targets = [("etc/network/interfaces", interfaces_for(name))]
        if role == "ovs":
            targets.append(("etc/openvswitch/ovs-setup.sh", ovs_script))

        for path, new in targets:
            old = g.read_file(pid, nid, path)
            if old.replace("\r\n", "\n") == new:
                print(f"[=] {name}:/{path} sudah sesuai")
                continue
            if path.endswith("interfaces"):
                print(f"[~] {name}:/{path}")
                for line in difflib.unified_diff(old.splitlines(), new.splitlines(), "lama", "baru", lineterm=""):
                    print("    " + line)
            else:
                print(f"[~] {name}:/{path} akan disalin ({len(new)} byte)")
            if args.write:
                if old:
                    os.makedirs(backup_dir, exist_ok=True)
                    fn = f"{name}_{path.replace('/', '_')}"
                    with open(os.path.join(backup_dir, fn), "w", newline="\n") as f:
                        f.write(old)
                g.write_file(pid, nid, path, new)
                print("    -> ditulis")

    if not args.write:
        print("\nDry-run. Jalankan lagi dengan --write untuk menerapkan.")
    else:
        print("\nSelesai. Restart semua node (Stop lalu Start) agar /etc/network/interfaces dibaca ulang.")


if __name__ == "__main__":
    main()
