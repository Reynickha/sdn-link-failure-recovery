# Controller (Ryu, OpenFlow 1.3)

| File | Isi |
|---|---|
| `apps/sdn_common.py` | Bagian bersama: model topologi (`LINKS`, `HOSTS`), proxy ARP (tanpa flooding), reset switch saat connect, deteksi link down/up dari PortStatus, dan log metrik |
| `apps/baseline.py` | **Baseline**, reactive forwarding: jalur terpendek dipasang saat Packet-In. Saat link down, flow ke port mati dihapus dan paket berikutnya memicu Packet-In untuk menghitung jalur baru |
| `apps/proposed.py` | **Usulan**, proaktif + Fast-Failover Group: jalur utama dan cadangan dipasang sejak awal, lalu ditambah aturan *bounce* dan *crankback* (`IN_PORT`). Failover terjadi di switch, lalu controller melakukan reoptimasi global |
| `apps/fast_recovery.py` | Versi awal (arsip), tidak dipakai di eksperimen |
| `deploy.py` | Unggah app dan ganti app aktif lewat aux console node controller. Memakai `configuration/apply_gns3_config.py` sebagai modul |

## Pemakaian (dari root repositori, GNS3 terbuka)

```powershell
python controller\deploy.py upload            # kirim apps/*.py, diverifikasi md5
python controller\deploy.py switch proposed   # atau: baseline
python controller\deploy.py log 30
python controller\deploy.py run "switch-app"  # app aktif + daftar app
```

## Format log metrik

Setiap event dicatat sebagai `METRIC <event> t=<epoch> key=value ...`:

| Event | Arti |
|---|---|
| `switch_connected` | switch tersambung (tabel di-reset) |
| `port_down` / `port_up` | PortStatus link antar-switch |
| `path_install` | (baseline) jalur dipasang karena Packet-In |
| `ff_state` | (usulan) next hop `mac:utama/cadangan` per switch |
| `ff_install` | (usulan) jumlah perubahan aturan dan waktu komputasi |
| `install_done` | barrier reply: waktu dari event sampai switch selesai memasang aturan |
| `overhead` | counter kumulatif tiap 5 detik: packet_in, packet_in_arp, packet_out, flow_mod, group_mod, port_status |

## Asumsi

- Topologi dan alamat host statis, sesuai `gns3-project/README.md`.
- Bobot jalur = 1000 / kapasitas, sehingga jalur A (100 Mbit/s) lebih disukai daripada jalur B (20 Mbit/s, bottleneck).
- Failure diuji dengan mematikan **kedua** ujung link. Group FF hanya bereaksi pada port lokal yang down. Kegagalan satu sisi (carrier tetap up) memerlukan BFD, dan ini dicatat sebagai keterbatasan.
