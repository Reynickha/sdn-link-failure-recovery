# Results

Hasil olahan `../experiment/analyze.py` dari log mentah `../dataset/20261130-214800/`. Grafiknya ada di `../figures/`.

```powershell
py experiment\analyze.py dataset\20261130-214800   # membuat ulang kedua file ini dan figures/*.png
```

## `summary_runs.csv` — satu baris per run (49 baris)

| Kolom | Arti | Satuan |
|---|---|---|
| `scenario`, `method`, `rep` | skenario (`normal`/`congestion`/`failure`), metode (`baseline`/`proposed`), nomor run | – |
| `valid` | 1 = run dipakai; 0 = diulang karena GNS3 VM tersendat | – |
| `vm_stall_ms` | jeda heartbeat VM terpanjang (run dibuang jika > 300 ms) | ms |
| `throughput_mbps` | throughput iperf3 | Mbit/s |
| `rtt_avg_ms` | RTT rata-rata ping (delay) | ms |
| `jitter_ms` | jitter iperf3 UDP | ms |
| `loss_pct` | packet loss | % |
| `recovery_ms` | waktu pemulihan setelah link putus (convergence time) | ms |
| `failback_ms` | gangguan saat link pulih | ms |
| `udp_outage_ms` | datagram UDP hilang × 0,8 ms | ms |
| `ctrl_msgs` | total pesan OpenFlow switch–controller | pesan |
| `reaction_ms` | PortStatus sampai switch selesai memasang aturan (barrier reply) | ms |
| `cpu_avg_pct` | rata-rata CPU container controller | % |

Kolom `recovery_ms`, `failback_ms`, `udp_outage_ms`, dan `reaction_ms` hanya terisi pada skenario `failure`.

## `summary_stats.csv` — statistik per skenario × metrik

Hanya dari run valid (n = 5 per metode): `baseline_mean`, `baseline_std`, `proposed_mean`, `proposed_std`, dan `improvement_pct`. Nilai `improvement_pct` positif berarti metode usulan lebih baik; untuk throughput "lebih besar lebih baik", untuk metrik lain "lebih kecil lebih baik".

Definisi lengkap tiap metrik ada di `../experiment/README.md`.
