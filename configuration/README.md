# Configuration

Konfigurasi node GNS3, Open vSwitch, bottleneck, dan image Docker yang dipakai pada eksperimen.

| Path | Isi | Dijalankan di |
|---|---|---|
| `apply_gns3_config.py` | Menerapkan rencana alamat (file `network/*.interfaces`) ke node project GNS3 `Link_Failure` lewat GNS3 REST API v2. Juga dipakai `controller/deploy.py` sebagai modul | Windows (GNS3 terbuka) |
| `network/OVS1–4.interfaces` | IP management/OpenFlow `eth0` tiap OVS (192.168.100.11–14) | node OVS |
| `network/sdn-host-1–4.interfaces` | IP dan MAC statis data plane tiap host (10.0.0.1–4, `00:00:00:00:00:0N`) | node host |
| `network/sdn-ryu-controller.interfaces` | IP controller 192.168.100.100 (OpenFlow di port 6653) | node controller |
| `ovs/ovs-setup.sh` | Membuat bridge `br0`, mengatur DPID, OpenFlow 1.3, nomor port = nomor `ethN`, dan alamat controller | console tiap OVS, sekali |
| `gns3vm/bottleneck.sh` | Memasang/menghapus batas bandwidth (`tc tbf`) antar-OVS: link 100 Mbit/s, OVS1–OVS2 20 Mbit/s (bottleneck) | shell GNS3 VM (`sudo`) |
| `gns3vm/demo_fail.sh` | Demo manual link failure: memutus link OVS1–OVS3 di kedua ujung, menunggu, lalu memulihkannya | shell GNS3 VM (`sudo`) |
| `docker/sdn-host/Dockerfile` | Image host eksperimen `sdn-host:latest` (Ubuntu 24.04 + iperf3, ping, dan tool ukur lain) | build di GNS3 VM |
| `docker/sdn-ryu-lab/Dockerfile` | Image controller `sdn-ryu-controller:lab` (Ryu + skrip di bawah) | build di GNS3 VM |
| `docker/sdn-ryu-lab/run.sh` | Proses utama container: menjalankan app yang tertulis di `apps/ACTIVE` dan menjalankannya ulang setelah app diganti | di dalam container |
| `docker/sdn-ryu-lab/switch-app` | Mengganti app Ryu aktif (`baseline`/`proposed`) tanpa restart container | aux console controller |

## Urutan pemakaian

```powershell
python configuration\apply_gns3_config.py           # dry-run: tampilkan perbedaan
python configuration\apply_gns3_config.py --write   # terapkan (konfigurasi lama di-backup ke configuration/backup/)
```

```sh
# console tiap OVS (contoh OVS1)
sh /etc/openvswitch/ovs-setup.sh 1 4 eth3=100000 eth4=20000
# shell GNS3 VM, setiap kali node OVS di-start
sudo bash /home/gns3/configuration/gns3vm/bottleneck.sh apply
```

Langkah lengkap (build image, wiring, verifikasi) ada di `../gns3-project/README.md`.
