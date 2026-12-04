# Eksperimen

## Desain

| Skenario | Trafik (20 detik) | Kondisi |
|---|---|---|
| **normal** | UDP 10 Mbit/s H1→H3 + ping 10 ms H1→H3 | trafik rendah |
| **congestion** | TCP 4 stream H1→H3 **dan** H2→H4 + ping H1→H3 | jalur A (100 Mbit/s) penuh |
| **failure** | UDP 10 Mbit/s H1→H3 + ping 10 ms H1→H3 dan H4→H2 | link OVS1–OVS3 diputus pada detik ke-5 selama 7 detik, kedua ujung serentak (`nsenter`) |

- Setiap skenario dijalankan untuk **baseline** dan **proposed**, minimal **5 kali**. Urutan metode diselang-seling di tiap pengulangan.
- Setiap run diawali `switch-app`, sehingga Ryu di-restart, tabel OVS di-reset, dan counter overhead mulai dari 0.
- UDP 10 Mbit/s dipilih di bawah bottleneck jalur B (20 Mbit/s). Dengan begitu, paket yang hilang selama failure murni disebabkan proses pemulihan, bukan kapasitas jalur cadangan.

## Metrik

| Metrik | Cara ukur | Satuan |
|---|---|---|
| Throughput | iperf3 (UDP: bit/s × (1 − loss); TCP: `sum_received`) | Mbit/s |
| Delay | RTT rata-rata ping | ms |
| Jitter | iperf3 UDP `jitter_ms` (TCP: `mdev` ping) | ms |
| Packet loss | iperf3 UDP `lost_percent` (TCP: loss ping) | % |
| **Convergence time** | celah terpanjang antar balasan ping 10 ms (H1→H3 dan H4→H2) dalam jendela [link down − 0,2 s, link down + 2 s], dikurangi interval ping | ms |
| Gangguan failback | sama seperti di atas, dalam jendela [link up − 0,2 s, link up + 3 s] | ms |
| Outage UDP | paket UDP hilang × interval antar paket (0,8 ms) | ms |
| Controller overhead | total pesan OpenFlow per run (counter `METRIC overhead` terakhir) | pesan |
| Waktu reaksi controller | `PortStatus` diterima sampai barrier reply (`install_done`) | ms |
| CPU controller | rata-rata `docker stats` | % |

## Validitas run

GNS3 VM (2 vCPU) sesekali tersendat 1–3 detik, dan saat itu seluruh VM berhenti, termasuk OVS, host, dan controller. Kejadian ini terlihat juga di skenario normal. Untuk mendeteksinya, `heartbeat.txt` mencatat timestamp tiap 20 ms selama run. Jeda ini muncul secara berkala, sekitar setiap 62 detik, sehingga penyebabnya berada di luar eksperimen (host/VMware). Run dengan jeda heartbeat > 300 ms **diulang otomatis** oleh `run_experiment.sh` (maksimal `MAX_TRIES=4` kali). Data run yang gagal disimpan sebagai `run<N>.invalid<k>`, dan `analyze.py` melaporkannya serta mengeluarkannya dari statistik.

CPU controller dibaca dari counter cgroup. `docker stats` tidak dipakai karena terlalu berat dan ikut memicu VM tersendat.

## Menjalankan

1. Salin folder `experiment/` ke `/home/gns3/experiment/` di GNS3 VM. Folder `configuration/` sudah ada di `/home/gns3/configuration/`.
2. Pastikan semua node GNS3 sudah di-Start.
3. Di shell GNS3 VM:

```bash
cd /home/gns3/experiment
sudo bash run_experiment.sh 1 failure     # uji cepat (2 run, sekitar 1 menit)
sudo bash run_experiment.sh 5             # eksperimen penuh: 3 skenario × 2 metode × 5 (sekitar 20 menit)
```

4. Unduh `/home/gns3/experiment/results/<waktu>/` ke `dataset\<waktu>\` di repositori ini (pakai FileZilla).
5. Di Windows: `py experiment\analyze.py dataset\<waktu>`. Hasilnya `results/summary_runs.csv`, `results/summary_stats.csv`, dan `figures/*.png`.

## Isi folder tiap run

`results/<waktu>/<skenario>/<metode>/run<N>/`

| File | Isi |
|---|---|
| `meta.txt` | parameter run |
| `iperf_*.json` | keluaran iperf3 (JSON) |
| `ping_*.txt` | ping dengan timestamp (`-D`) |
| `events.txt` | waktu link down/up (epoch, clock yang sama dengan container) |
| `controller.log` | log Ryu run ini (baris `METRIC`) |
| `controller_cpu.csv` | CPU/memori controller per detik |
| `tables_during_failure.txt`, `tables_end.txt` | `dump-groups` + `dump-flows` semua OVS |
| `tc.txt` | status bottleneck (memastikan `tc` masih aktif) |
