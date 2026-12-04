# GNS3 Project — Link_Failure

| File | Isi |
|---|---|
| `Link_Failure.gns3project` | Portable project hasil *File → Export portable project* (tanpa base image). Buka lewat *File → Import portable project* |
| `Link_Failure.gns3` | File topologi project (JSON), salinan dari folder project GNS3 lokal |

Compute yang dipakai: GNS3 VM di VMware Workstation. Image Docker untuk node dibangun dari `../configuration/docker/`.

## Topologi

```
                       sdn-ryu-controller (192.168.100.100)
                                   |
                        S-MGT (management / OpenFlow, 192.168.100.0/24)
              .11 /          .12 |           .13 |           \ .14
                 /               |               |            \
 H1 ──eth1┐                                                      ┌eth1── H3
          OVS1 ──eth4══[BOTTLENECK 20M]══eth1── OVS2 ──eth2──eth4── OVS4
 H2 ──eth2┘  \                                                 / └eth2── H4
              eth3 ────eth1── OVS3 ──eth2──────────────── eth3
                  (link failure)
```

| Jalur | Hop | Kapasitas | Peran |
|---|---|---|---|
| **A** | OVS1 → OVS3 → OVS4 | 100 Mbit/s | jalur utama |
| **B** | OVS1 → OVS2 → OVS4 | **20 Mbit/s** (bottleneck OVS1–OVS2) | jalur cadangan |

Link yang diputus pada skenario failure: **OVS1 eth3 ↔ OVS3 eth1**.

## Rencana alamat

| Node | Peran | Interface | Alamat | MAC |
|---|---|---|---|---|
| sdn-host-1 (H1) | Client 1 | eth0 | 10.0.0.1/24 | 00:00:00:00:00:01 |
| sdn-host-2 (H2) | Client 2 | eth0 | 10.0.0.2/24 | 00:00:00:00:00:02 |
| sdn-host-3 (H3) | Server 1 | eth0 | 10.0.0.3/24 | 00:00:00:00:00:03 |
| sdn-host-4 (H4) | Server 2 | eth0 | 10.0.0.4/24 | 00:00:00:00:00:04 |
| OVS1–OVS4 | switch | eth0 (mgmt) | 192.168.100.11–14/24 | – |
| sdn-ryu-controller | controller | eth0 | 192.168.100.100/24, port 6653 | – |

## Peta port OpenFlow

`ethN` di dalam container = OpenFlow port `N` (di-set lewat `ofport_request`). eth0 selalu management dan tidak masuk bridge.

| Switch | DPID | port 1 | port 2 | port 3 | port 4 |
|---|---|---|---|---|---|
| OVS1 | 1 | H1 | H2 | OVS3 (p1) | OVS2 (p1) |
| OVS2 | 2 | OVS1 (p4) | OVS4 (p4) | – | – |
| OVS3 | 3 | OVS1 (p3) | OVS4 (p3) | – | – |
| OVS4 | 4 | H3 | H4 | OVS3 (p2) | OVS2 (p2) |

## Langkah setup

### 1. Image host dengan tool pengukuran

Image `gns3/ubuntu` tidak berisi iperf3 atau tcpdump, dan paket yang di-install manual akan hilang saat container dibuat ulang. Karena itu buat image sendiri di GNS3 VM:

1. Salin `configuration/docker/sdn-host/Dockerfile` ke GNS3 VM (mis. lewat `scp` ke `gns3@<ip-gns3-vm>`, atau buat ulang dengan `nano`).
2. Di shell GNS3 VM: `docker build -t sdn-host:latest .`
3. Di GNS3: *Edit → Preferences → Docker containers → New* → image `sdn-host:latest`, nama **SDN Host**, adapters 1, console telnet. Tambahkan `/root/results` di *Additional persistent directories*.
4. Ganti H1–H4 dengan template SDN Host, beri nama `sdn-host-1` s.d. `sdn-host-4` (dipakai oleh script): sdn-host-1→OVS1 eth1, sdn-host-2→OVS1 eth2, sdn-host-3→OVS4 eth1, sdn-host-4→OVS4 eth2.

### 2. Terapkan konfigurasi jaringan (dari Windows)

Buka GNS3 dan project `Link_Failure`, lalu jalankan:

```powershell
python configuration\apply_gns3_config.py           # dry-run, tampilkan diff
python configuration\apply_gns3_config.py --write   # terapkan
```

Script ini menulis `/etc/network/interfaces` semua node. Isinya sama dengan file di `configuration/network/`. Script juga menyalin `ovs-setup.sh` ke `/etc/openvswitch/` tiap OVS, dan file lama di-backup ke `configuration/backup/`. Setelah itu, Stop lalu Start semua node.

> Jika API menolak menulis file, isi interfaces bisa ditempel manual: klik kanan node → *Edit config*, salin dari `configuration/network/<node>.interfaces`.

### 3. Konfigurasi tiap OVS (sekali saja, tersimpan permanen)

Buka console tiap OVS dan jalankan:

```sh
# OVS1
sh /etc/openvswitch/ovs-setup.sh 1 4 eth3=100000 eth4=20000
# OVS2
sh /etc/openvswitch/ovs-setup.sh 2 2 eth1=20000 eth2=100000
# OVS3
sh /etc/openvswitch/ovs-setup.sh 3 2 eth1=100000 eth2=100000
# OVS4
sh /etc/openvswitch/ovs-setup.sh 4 4 eth3=100000 eth4=100000
```

Jika file tidak ada (karena API tidak bisa menyalin ke `/etc/openvswitch`), tempel isi `configuration/ovs/ovs-setup.sh` ke `/etc/openvswitch/ovs-setup.sh` dengan `vi`.

Hasil dari setup ini:

- DPID tetap 1–4
- OpenFlow 1.3, controller `tcp:192.168.100.100:6653`
- `fail-mode secure`: tanpa controller, switch tidak melakukan flooding. Ini penting karena topologi berbentuk loop.
- in-band dan STP dimatikan
Pesan `'tc' tidak ada` dari script ini normal, karena image `gns3/openvswitch` memang tidak membawa `tc`. Bottleneck dipasang dari GNS3 VM (langkah 3b).

### 3b. Bottleneck link (dari shell GNS3 VM)

Script `configuration/gns3vm/bottleneck.sh` menjalankan `tc tbf` di dalam network namespace container OVS dengan `nsenter`, di kedua ujung link:

| Link | Batas |
|---|---|
| OVS1–OVS3, OVS3–OVS4, OVS2–OVS4 | 100 Mbit/s |
| **OVS1–OVS2** | **20 Mbit/s** (bottleneck) |

```bash
cd /home/gns3/configuration/gns3vm
sudo bash bottleneck.sh apply    # setiap kali node OVS di-start ulang
sudo bash bottleneck.sh show
sudo bash bottleneck.sh clear    # hapus batas
```

Aturan `tc` hilang saat container di-restart, jadi `apply` perlu dijalankan ulang setelah OVS di-start.

### 3c. Controller (image `sdn-ryu-controller:lab`)

Image `configuration/docker/sdn-ryu-lab` adalah turunan dari `sdn-ryu-controller:stage03-candidate`:

- `run.sh` menjadi PID 1. Script ini menjalankan `apps/<ACTIVE>.py` dalam loop dan menangani SIGTERM, sehingga Stop dari GNS3 tidak menggantung.
- `/opt/sdn-controller/apps` dan `/opt/sdn-controller/logs` adalah persistent directory. Kode controller bisa diunggah lewat GNS3 API tanpa rebuild image.
- Untuk mengganti app tanpa restart container, buka aux console (klik kanan node → *Auxiliary console*), lalu jalankan `switch-app <nama>`. Tanpa argumen, perintah ini menampilkan app yang aktif.
- Log tiap sesi tersimpan di `logs/<waktu>_<app>.log`.

```bash
# build di GNS3 VM
cd /home/gns3/configuration/docker/sdn-ryu-lab
docker build -t sdn-ryu-controller:lab .
```

### 4. Verifikasi

```sh
# di OVS: harus "is_connected: true" setelah Ryu jalan
ovs-vsctl show
ovs-ofctl -O OpenFlow13 show br0        # port 1..N sesuai tabel di atas
sudo bash bottleneck.sh show            # di GNS3 VM: OVS1 eth4 tbf rate 20Mbit

# di controller
ping -c 3 192.168.100.11                # sampai .14
ryu-manager --observe-links fast_recovery.py

# di H1
ping -c 3 10.0.0.3
iperf3 -s                               # di H3, lalu di H1: iperf3 -c 10.0.0.3 -t 10
```

Saat link failure diuji, iperf3 yang dialihkan ke jalur B seharusnya turun ke ±20 Mbit/s.

### 5. Simpan untuk repositori

*File → Export portable project* → simpan ke `gns3-project/Link_Failure.gns3project`, dengan opsi *include base images* tidak dicentang. Cara ini ikut menyertakan konfigurasi node yang tersimpan di GNS3 VM.
