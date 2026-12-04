"""Unggah app Ryu ke node sdn-ryu-controller dan pilih app yang aktif.

  python controller/deploy.py upload              # salin controller/apps/*.py ke /opt/sdn-controller/apps
  python controller/deploy.py switch baseline     # aktifkan app (tanpa restart container)
  python controller/deploy.py run "<perintah>"    # jalankan perintah di aux console controller
  python controller/deploy.py log [n]             # n baris terakhir log app aktif

GNS3 API menolak menulis file ke /opt (HTTP 403), jadi semua dilakukan lewat
aux console (busybox sh) node controller.
"""
import base64
import glob
import hashlib
import os
import re
import socket
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "configuration"))
from apply_gns3_config import PROJECT_NAME, Gns3  # noqa: E402

NODE = "sdn-ryu-controller"
APPS_DIR = "/opt/sdn-controller/apps"
CHUNK = 600  # line editor busybox membatasi panjang satu baris perintah


class AuxShell:
    """Sesi telnet ke aux console node Docker GNS3."""

    def __init__(self, host, port):
        self.sock = socket.create_connection((host, port), timeout=5)
        self.sock.settimeout(1)
        self.seq = 0
        time.sleep(0.5)
        self._drain()

    def _drain(self):
        try:
            while self.sock.recv(65536):
                pass
        except socket.timeout:
            pass

    def run(self, command, timeout=60):
        self.seq += 1
        tag = "Q%dX%d" % (os.getpid(), self.seq)
        # $((6*7)) dievaluasi shell, jadi penanda di output ("..._42") tidak pernah
        # muncul di gema perintah meskipun baris perintah terbungkus terminal.
        self.sock.sendall(("echo %sB$((6*7)); %s; echo %sE$((6*7))\n" % (tag, command, tag)).encode())
        begin, end = (tag + "B42").encode(), (tag + "E42").encode()
        buf, deadline = b"", time.time() + timeout
        while end not in buf and time.time() < deadline:
            try:
                chunk = self.sock.recv(65536)
            except socket.timeout:
                continue
            if not chunk:
                break
            buf += chunk
        buf = re.sub(rb"\xff[\xfb-\xfe].|\xff\xfa.*?\xff\xf0", b"", buf, flags=re.S)
        text = buf.decode(errors="replace").replace("\r", "")
        text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text)
        b, e = text.find(begin.decode()), text.find(end.decode())
        if b < 0 or e < 0:
            raise RuntimeError("output aux console tidak lengkap:\n" + text[-500:])
        return text[b + len(begin):e].strip("\n")

    def close(self):
        self.sock.close()


def open_aux():
    g = Gns3()
    pid = next(p["project_id"] for p in g.request("GET", "/projects") if p["name"] == PROJECT_NAME)
    node = next(n for n in g.request("GET", f"/projects/{pid}/nodes") if n["name"] == NODE)
    return AuxShell(node["console_host"], node["properties"]["aux"])


def upload(sh):
    for path in sorted(glob.glob(os.path.join(HERE, "apps", "*.py"))):
        name = os.path.basename(path)
        with open(path, "rb") as f:
            data = f.read().replace(b"\r\n", b"\n")
        b64 = base64.b64encode(data).decode()
        tmp = "/tmp/%s.b64" % name
        sh.run(": > %s" % tmp)
        for i in range(0, len(b64), CHUNK):
            sh.run("printf %%s '%s' >> %s" % (b64[i:i + CHUNK], tmp))
        remote = sh.run("base64 -d %s > %s/%s && rm %s && md5sum %s/%s" % (tmp, APPS_DIR, name, tmp, APPS_DIR, name))
        ok = hashlib.md5(data).hexdigest() in remote
        print("[up]" if ok else "[GAGAL]", name, "" if ok else remote)


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("upload", "switch", "run", "log"):
        sys.exit(__doc__)
    sh = open_aux()
    try:
        cmd = sys.argv[1]
        if cmd == "upload":
            upload(sh)
        elif cmd == "switch":
            print(sh.run("switch-app %s" % sys.argv[2]))
        elif cmd == "run":
            print(sh.run(sys.argv[2]))
        elif cmd == "log":
            n = sys.argv[2] if len(sys.argv) > 2 else "30"
            print(sh.run("tail -n %s $(ls -t /opt/sdn-controller/logs/*.log | head -1)" % n))
    finally:
        sh.close()


if __name__ == "__main__":
    main()
