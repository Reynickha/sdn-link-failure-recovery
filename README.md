# Fast Link Failure Recovery in OpenFlow-Based SDN

## Anggota

| Nama | NPM |
|---|---|
| Ryan Reynickha Fathullah | 26066020017 |
| Sabda Sankalla | 26066020009 |
| Muhammad Adhar | 26066020008 | 

Kajian literatur dan perancangan sistem dikerjakan bersama oleh ketiga anggota. Rincian pembagian kerja ada di laporan (`proposal/`, Tabel 13 dan 14).

##

Final Project (ETS) Eksperimen Software-Defined Networking menggunakan GNS3, Topik 2: Pemulihan Jaringan Akibat Link Failure.

Proyek ini membandingkan dua aplikasi controller Ryu (OpenFlow 1.3) di topologi GNS3 dengan 4 Open vSwitch, 4 host, 2 jalur alternatif, dan 1 link bottleneck:

| Aplikasi | Mekanisme |
|---|---|
| **baseline** | Controller reactive forwarding: jalur dipasang saat Packet-In. Saat link putus, flow ke port mati dihapus lalu jalur dihitung ulang |
| **proposed** | Proaktif: OpenFlow Fast-Failover Group dengan jalur utama dan cadangan, ditambah aturan *bounce* dan *crankback* (`IN_PORT`). Failover terjadi di switch tanpa menunggu controller, lalu controller mengoptimalkan ulang jalur dengan perubahan minimal |

**Hasil utama** pada skenario link failure (rata-rata ± std, n = 5):

| Metrik | Baseline | Proposed | Peningkatan |
|---|---|---|---|
| Waktu pemulihan saat link putus | 96,9 ± 67,1 ms | 24,1 ± 8,2 ms | 75,1 % |
| Gangguan saat link pulih (failback) | 66,3 ± 24,2 ms | 13,7 ± 5,0 ms | 79,3 % |
| Packet loss UDP | 0,093 % | 0,047 % | 49,1 % |
| Pesan controller | 446 | 182 | 59,2 % |
| CPU controller | 0,53 % | 0,15 % | 71,4 % |

Tanpa failure (skenario normal dan congestion), performa kedua metode setara. Detail lengkap ada di `results/` dan `paper/`.

**Repositori:** https://github.com/Reynickha/proactive-sdn-link-failure-recovery

## Struktur repositori

```
sdn-final-project/
├── proposal/        proposal penelitian (Laporan_Analisis_SDN_Link_Failure.docx)
├── controller/      aplikasi Ryu (apps/) + deploy.py
├── gns3-project/    file proyek GNS3 (.gns3project, .gns3), topologi, alamat, peta port
├── configuration/   konfigurasi node, script OVS & bottleneck, Dockerfile image
├── experiment/      run_experiment.sh (otomasi) + analyze.py (statistik & grafik)
├── dataset/         log mentah eksperimen final (49 run, 30 valid) + capture Wireshark
├── results/         summary_runs.csv, summary_stats.csv
├── figures/         grafik hasil dan diagram (en/ = versi bahasa Inggris)
├── paper/           paper IEEE (.docx, LaTeX) + script pembuat dokumen
└── README.md
```

Folder `proposal/`, `paper/`, `presentation/`, dan video demo dikumpulkan terpisah dan tidak disertakan di repositori GitHub.

## Kebutuhan

| Komponen | Versi yang dipakai |
|---|---|
| GNS3 GUI + GNS3 VM | 2.2.61, VMware Workstation Pro |
| Image Docker di GNS3 VM | `gns3/openvswitch`, `sdn-host:latest`, `sdn-ryu-controller:lab` |
| Controller | Ryu, Python 3.10, OpenFlow 1.3 |
| Analisis (Windows/Linux) | Python 3.9+ dengan `matplotlib` (dan `python-docx` untuk laporan) |

## Instalasi

### 1. Image Docker (di shell GNS3 VM)

Salin folder `configuration/` ke `/home/gns3/configuration/` dan `experiment/` ke `/home/gns3/experiment/`, misalnya dengan FileZilla atau scp.

```bash
cd /home/gns3/configuration/docker/sdn-host     && docker build -t sdn-host:latest .
cd /home/gns3/configuration/docker/sdn-ryu-lab  && docker build -t sdn-ryu-controller:lab .
```

Image `sdn-ryu-lab` dibangun di atas `sdn-ryu-controller:stage03-candidate` (image Ryu dasar kelompok: `python:3.10-slim` + Ryu + patch WSGI). Image dasar ini harus sudah ada di GNS3 VM.

### 2. Proyek GNS3

- **Paling mudah:** *File → Import portable project* → `gns3-project/Link_Failure.gns3project`.
- **Manual:** buat topologi sesuai `gns3-project/README.md`. Nama node harus sama karena dipakai oleh script: `OVS1`–`OVS4`, `sdn-host-1`–`sdn-host-4`, `sdn-ryu-controller`, `S-MGT`.

Kemudian tulis konfigurasi IP ke semua node. GNS3 harus terbuka, dan perintah dijalankan dari root repositori di Windows:

```powershell
python configuration\apply_gns3_config.py           # dry-run
python configuration\apply_gns3_config.py --write
```

Start semua node, lalu jalankan sekali di console masing-masing OVS:

```sh
sh /etc/openvswitch/ovs-setup.sh 1 4    # OVS1
sh /etc/openvswitch/ovs-setup.sh 2 2    # OVS2
sh /etc/openvswitch/ovs-setup.sh 3 2    # OVS3
sh /etc/openvswitch/ovs-setup.sh 4 4    # OVS4
```

### 3. Controller

```powershell
python controller\deploy.py upload            # kirim apps/*.py ke controller (verifikasi md5)
python controller\deploy.py switch proposed   # atau baseline
python controller\deploy.py log 20
```

Dari aux console controller (klik kanan node → *Auxiliary console*), perintahnya `switch-app baseline` atau `switch-app proposed`.

## Pengujian

### Uji cepat (manual)

```bash
# GNS3 VM: pasang bottleneck (ulangi setiap node OVS di-start)
sudo bash /home/gns3/configuration/gns3vm/bottleneck.sh apply
```
```sh
# sdn-host-1
ping -c 4 10.0.0.3
# OVS1
ovs-ofctl -O OpenFlow13 dump-groups br0
```

### Eksperimen lengkap (3 skenario × 2 metode × 5 run)

```bash
cd /home/gns3/experiment
sudo bash run_experiment.sh 5           # sekitar 30 menit; run yang terganggu VM tersendat diulang otomatis
```

Unduh `results/<waktu>/` ke `dataset/<waktu>/`, lalu:

```powershell
py experiment\analyze.py dataset\20261130-214800
```

Hasilnya `results/summary_*.csv` dan `figures/*.png`. Desain skenario, definisi metrik, dan isi file per run dijelaskan di `experiment/README.md`.

### Membuat ulang laporan

Script ini ada di folder `paper/`, yang dikumpulkan terpisah (tidak ada di repositori GitHub).

```powershell
py paper\make_diagrams.py
py paper\build_report.py        # paper/Laporan_Analisis_SDN_Link_Failure.docx
```

## Keterbatasan

- Fast-Failover hanya bereaksi pada port lokal yang down. Kegagalan satu arah membutuhkan BFD, dan ini belum diuji.
- GNS3 VM tersendat secara berkala, sekitar setiap 62 detik. Run yang terdampak dideteksi dengan heartbeat lalu diulang.
- Topologi kecil dengan host statis, dan hanya kegagalan satu link yang diuji.


