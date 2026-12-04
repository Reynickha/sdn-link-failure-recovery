# Dataset

Log mentah eksperimen final, dikumpulkan oleh `../experiment/run_experiment.sh` di GNS3 VM.

## `20261130-214800/`

3 skenario × 2 metode × 5 run valid. Total 49 run dijalankan; 19 di antaranya diulang karena GNS3 VM tersendat dan folder lamanya diberi nama `run<N>.invalid<k>` (tetap disimpan untuk transparansi, tidak dipakai di analisis).

```
20261130-214800/
├── bottleneck_apply.txt          status tc saat eksperimen dimulai
└── <normal|congestion|failure>/
    └── <baseline|proposed>/
        └── run<N>/
```

| File di tiap `run<N>/` | Isi |
|---|---|
| `meta.txt` | parameter run (skenario, metode, waktu mulai) |
| `iperf_h1_h3.json` | keluaran iperf3 (JSON); `iperf_h2_h4.json` hanya ada di skenario `congestion` |
| `ping_h1_h3.txt` | ping 10 ms dengan timestamp (`-D`); arah balik `ping_h4_h2.txt` hanya ada di skenario `failure` |
| `events.txt` | waktu link down/up (epoch); hanya skenario `failure` |
| `controller.log` | log Ryu selama run (baris `METRIC`, lihat `../controller/README.md`) |
| `controller_cpu.csv` | CPU/memori controller per detik |
| `heartbeat.txt` | heartbeat GNS3 VM untuk mendeteksi VM tersendat |
| `tables_end.txt` | `dump-groups` + `dump-flows` semua OVS di akhir run; `tables_during_failure.txt` (saat link putus) hanya di skenario `failure` |
| `tc.txt` | status bottleneck, untuk memastikan `tc` masih aktif |

## `Wireshark/`

| File | Isi |
|---|---|
| `Ryu Manager.pcapng` | capture kanal OpenFlow antara OVS (192.168.100.11–14) dan controller (192.168.100.100) |
| `Ryu Manager.csv` | ekspor CSV dari capture yang sama (No., Time, Source, Destination, Protocol, Length, Info) |

Ringkasan statistik hasil olahan `../experiment/analyze.py` ada di `../results/`.
