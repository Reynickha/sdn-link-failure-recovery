"""Olah hasil run_experiment.sh menjadi tabel statistik dan grafik.

  py experiment\\analyze.py dataset\\<waktu> [dataset\\<waktu2> ...]   # boleh beberapa folder

Run dengan heartbeat GNS3 VM yang macet > STALL_LIMIT_MS ditandai tidak valid dan
tidak dihitung dalam statistik (tetap tercatat di summary_runs.csv).

Keluaran:
  results/summary_runs.csv    satu baris per run
  results/summary_stats.csv   mean, std, n per skenario x metode x metrik + persentase peningkatan
  figures/*.png               grafik perbandingan (mean +- std) dan timeline failure
"""
import csv
import json
import math
import os
import re
import statistics
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
METHODS = ["baseline", "proposed"]
SCENARIOS = ["normal", "congestion", "failure"]
COLORS = {"baseline": "#2a78d6", "proposed": "#eb6834"}  # palet tervalidasi (CVD ok)
LABELS = {"baseline": "Baseline (reactive)", "proposed": "Proposed (fast-failover)"}
INK, INK2, GRID = "#0b0b0b", "#52514e", "#e4e3df"

# metrik: (label grafik, satuan, lebih_kecil_lebih_baik)
METRICS = {
    "throughput_mbps": ("Throughput", "Mbit/s", False),
    "rtt_avg_ms": ("Delay (RTT rata-rata)", "ms", True),
    "jitter_ms": ("Jitter", "ms", True),
    "loss_pct": ("Packet loss", "%", True),
    "recovery_ms": ("Waktu pemulihan (convergence)", "ms", True),
    "failback_ms": ("Gangguan saat link pulih (failback)", "ms", True),
    "udp_outage_ms": ("Outage UDP (paket hilang x interval)", "ms", True),
    "ctrl_msgs": ("Controller overhead", "pesan", True),
    "reaction_ms": ("Waktu reaksi controller (PortStatus -> aturan terpasang)", "ms", True),
    "cpu_avg_pct": ("CPU controller", "%", True),
}

# Judul grafik berbahasa Inggris untuk paper (opsi --lang en -> figures/en/)
METRICS_EN = {
    "throughput_mbps": ("Throughput", "Mbit/s"),
    "rtt_avg_ms": ("Delay (mean RTT)", "ms"),
    "jitter_ms": ("Jitter", "ms"),
    "loss_pct": ("Packet loss", "%"),
    "recovery_ms": ("Failover disruption", "ms"),
    "failback_ms": ("Failback disruption", "ms"),
    "udp_outage_ms": ("UDP outage (lost packets x interval)", "ms"),
    "ctrl_msgs": ("Controller overhead", "messages"),
    "reaction_ms": ("Rule installation time (PortStatus -> barrier)", "ms"),
    "cpu_avg_pct": ("Controller CPU", "%"),
}
TEXT = {
    "id": {"xlabel": "waktu relatif terhadap link down (ms)",
           "timeline": "Timeline RTT ping H1 -> H3 saat link OVS1-OVS3 putus"},
    "en": {"xlabel": "time relative to link down (ms)",
           "timeline": "RTT of ping H1 -> H3 around the OVS1-OVS3 link failure"},
}
LANG = "id"


# --------------------------------------------------------------- parser
def read_meta(d):
    meta = {}
    with open(os.path.join(d, "meta.txt")) as f:
        for line in f:
            if "=" in line:
                k, v = line.strip().split("=", 1)
                meta[k] = v
    return meta


def read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def iperf_stats(path):
    """(throughput Mbit/s diterima, jitter ms, loss %, paket hilang) dari JSON iperf3."""
    j = read_json(path)
    if not j or "end" not in j:
        return None
    end = j["end"]
    s = end.get("sum", {})
    if "jitter_ms" not in s:  # TCP
        return end["sum_received"]["bits_per_second"] / 1e6, None, None, None
    loss = s.get("lost_percent", 0.0)
    return s["bits_per_second"] * (1 - loss / 100) / 1e6, s.get("jitter_ms"), loss, s.get("lost_packets", 0)


PING_LINE = re.compile(r"^\[(\d+\.\d+)\] .*icmp_seq=(\d+).*time=([\d.]+) ms")


def ping_stats(path):
    """dict: rtt avg/mdev, loss %, celah terpanjang antar balasan (ms), daftar (t, rtt)."""
    if not os.path.exists(path):
        return None
    times, series, out = [], [], {}
    with open(path) as f:
        for line in f:
            m = PING_LINE.match(line)
            if m:
                t = float(m.group(1))
                times.append(t)
                series.append((t, float(m.group(3))))
            elif "packet loss" in line:
                out["loss_pct"] = float(re.search(r"([\d.]+)% packet loss", line).group(1))
            elif line.startswith("rtt"):
                vals = line.split("=")[1].split()[0].split("/")
                out["rtt_avg_ms"], out["rtt_mdev_ms"] = float(vals[1]), float(vals[3])
    gaps = [(b - a) * 1000 for a, b in zip(times, times[1:])]
    out["max_gap_ms"] = max(gaps) if gaps else None
    out["series"] = series
    return out


def read_events(d):
    with open(os.path.join(d, "events.txt")) as f:
        return {line.split()[0]: float(line.split()[1]) for line in f if line.strip()}


def window_gap(series_list, t0, t1):
    """Celah terpanjang (ms) antar balasan ping yang menyentuh jendela [t0, t1]."""
    best = 0.0
    for series in series_list:
        times = [t for t, _ in series]
        for a, b in zip(times, times[1:]):
            if b >= t0 and a <= t1:
                best = max(best, (b - a) * 1000)
    return best


def controller_stats(path):
    """total pesan OpenFlow (counter terakhir) dan waktu reaksi setelah port_down."""
    last, reaction = None, []
    if not os.path.exists(path):
        return None, None
    with open(path, errors="replace") as f:
        for line in f:
            if "METRIC overhead" in line:
                last = dict(kv.split("=") for kv in line.split()[3:])
            elif "METRIC install_done" in line and ("tag=reroute" in line or "tag=flush_dead_port" in line):
                reaction.append(float(re.search(r"ms=([\d.]+)", line).group(1)))
    total = sum(int(v) for k, v in last.items() if k != "t") if last else None
    return total, (max(reaction) if reaction else None)


def cpu_avg(path):
    """CPU rata-rata controller (% satu core). Format baru: t,cpu_usec (counter cgroup);
    format lama: t,cpu%,mem (docker stats)."""
    if not os.path.exists(path):
        return None
    with open(path) as f:
        rows = [r for r in csv.reader(f) if len(r) >= 2 and r[0] != "t"]
    if rows and rows[0][1].endswith("%"):
        vals = [float(r[1].rstrip("%")) for r in rows]
        return statistics.mean(vals) if vals else None
    pts = [(float(r[0]), float(r[1])) for r in rows if r[1]]
    if len(pts) < 2:
        return None
    return (pts[-1][1] - pts[0][1]) / 1e6 / (pts[-1][0] - pts[0][0]) * 100


STALL_LIMIT_MS = 300  # jeda heartbeat di atas ini = VM tersendat, run tidak valid


def vm_stall_ms(d):
    """Jeda terpanjang heartbeat GNS3 VM (ms); None jika run tidak punya heartbeat."""
    path = os.path.join(d, "heartbeat.txt")
    if not os.path.exists(path):
        return None
    with open(path) as f:
        ts = [float(x) for x in f.read().split()]
    return max(((b - a) * 1000 for a, b in zip(ts, ts[1:])), default=None)


def parse_run(d):
    meta = read_meta(d)
    r = {"scenario": meta["scenario"], "method": meta["method"], "rep": int(meta["rep"]), "dir": d}
    scen = meta["scenario"]

    flows = [iperf_stats(os.path.join(d, f)) for f in ("iperf_h1_h3.json", "iperf_h2_h4.json")]
    flows = [x for x in flows if x]
    if flows:
        r["throughput_mbps"] = sum(x[0] for x in flows)
        if flows[0][1] is not None:  # UDP
            r["jitter_ms"], r["loss_pct"] = flows[0][1], flows[0][2]
            if scen == "failure":
                interval_ms = int(meta["udp_len"]) * 8 / (float(meta["udp_rate"].rstrip("M")) * 1e6) * 1000
                r["udp_outage_ms"] = flows[0][3] * interval_ms

    p = ping_stats(os.path.join(d, "ping_h1_h3.txt"))
    if p:
        r["rtt_avg_ms"] = p.get("rtt_avg_ms")
        r.setdefault("jitter_ms", p.get("rtt_mdev_ms"))
        r.setdefault("loss_pct", p.get("loss_pct"))
        if scen == "failure":
            # Dua gangguan terpisah: failover (saat link putus) dan failback (saat link
            # pulih dan jalur dikembalikan ke jalur utama). Celah ping dihitung per jendela.
            interval_ms = float(meta["ping_interval"]) * 1000
            ev = read_events(d)
            series = [p["series"]]
            p2 = ping_stats(os.path.join(d, "ping_h4_h2.txt"))
            if p2:
                series.append(p2["series"])
            r["recovery_ms"] = window_gap(series, ev["link_down"] - 0.2, ev["link_down"] + 2) - interval_ms
            r["failback_ms"] = window_gap(series, ev["link_up"] - 0.2, ev["link_up"] + 3) - interval_ms

    r["ctrl_msgs"], reaction = controller_stats(os.path.join(d, "controller.log"))
    if scen == "failure":
        r["reaction_ms"] = reaction
    r["cpu_avg_pct"] = cpu_avg(os.path.join(d, "controller_cpu.csv"))
    r["vm_stall_ms"] = vm_stall_ms(d)
    r["valid"] = r["vm_stall_ms"] is None or r["vm_stall_ms"] <= STALL_LIMIT_MS
    return r


# ------------------------------------------------------------ statistik
def stats(values):
    v = [x for x in values if x is not None and not math.isnan(x)]
    if not v:
        return None, None, 0
    return statistics.mean(v), (statistics.stdev(v) if len(v) > 1 else 0.0), len(v)


def improvement(base, prop, lower_better):
    if base in (None, 0) or prop is None:
        return None
    return (base - prop) / base * 100 if lower_better else (prop - base) / base * 100


# --------------------------------------------------------------- grafik
def style(ax, title, unit):
    ax.set_title(title, loc="left", fontsize=11, color=INK, pad=10)
    ax.set_ylabel(unit, color=INK2)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(GRID)
    ax.tick_params(colors=INK2)


def bar_chart(table, metric, out_dir):
    label, unit, _ = METRICS[metric]
    if LANG == "en":
        label, unit = METRICS_EN[metric]
    scens = [s for s in SCENARIOS if any(table.get((s, m, metric), (None,))[0] is not None for m in METHODS)]
    if not scens:
        return None
    fig, ax = plt.subplots(figsize=(6.4, 3.6), dpi=200)
    width = 0.36
    for i, m in enumerate(METHODS):
        xs, ys, es = [], [], []
        for j, s in enumerate(scens):
            mean, std, n = table.get((s, m, metric), (None, None, 0))
            if mean is None:
                continue
            xs.append(j + (i - 0.5) * (width + 0.02))
            ys.append(mean)
            es.append(std)
        bars = ax.bar(xs, ys, width, yerr=es, color=COLORS[m], label=LABELS[m],
                      error_kw={"ecolor": INK2, "elinewidth": 1, "capsize": 3}, edgecolor="white", linewidth=1)
        for b, y, e in zip(bars, ys, es):
            ax.annotate("%.3g" % y, (b.get_x() + b.get_width() / 2, y + (e or 0)), xytext=(0, 4),
                        textcoords="offset points", ha="center", va="bottom", fontsize=7, color=INK2)
    ax.set_xticks(range(len(scens)))
    ax.set_xticklabels(scens)
    style(ax, label, unit)
    ax.legend(frameon=False, fontsize=8, loc="upper left", bbox_to_anchor=(0, -0.12), ncol=2)
    fig.tight_layout()
    path = os.path.join(out_dir, "%s.png" % metric)
    fig.savefig(path)
    plt.close(fig)
    return path


def failure_timeline(runs, out_dir):
    """RTT ping H1->H3 di sekitar link failure, satu run representatif per metode (median recovery)."""
    fig, ax = plt.subplots(figsize=(6.4, 3.4), dpi=200)
    drawn = False
    for m in METHODS:
        cands = sorted([r for r in runs if r["scenario"] == "failure" and r["method"] == m and r["valid"]
                        and r.get("recovery_ms") is not None], key=lambda r: r["recovery_ms"])
        if not cands:
            continue
        r = cands[len(cands) // 2]
        p = ping_stats(os.path.join(r["dir"], "ping_h1_h3.txt"))
        with open(os.path.join(r["dir"], "events.txt")) as f:
            t_down = float(next(line.split()[1] for line in f if line.startswith("link_down")))
        pts = [((t - t_down) * 1000, rtt) for t, rtt in p["series"] if -300 <= (t - t_down) * 1000 <= 700]
        # putuskan garis pada celah (paket hilang) agar outage terlihat, bukan dijembatani
        xs, ys = [], []
        for (x0, y0), nxt in zip(pts, pts[1:] + [None]):
            xs.append(x0)
            ys.append(y0)
            if nxt and nxt[0] - x0 > 15:
                xs.append(float("nan"))
                ys.append(float("nan"))
        ax.plot(xs, ys, color=COLORS[m], linewidth=2,
                marker="o", markersize=3, label="%s (run%d)" % (LABELS[m], r["rep"]))
        drawn = True
    if not drawn:
        plt.close(fig)
        return None
    ax.axvline(0, color=INK2, linewidth=1, linestyle="--")
    ax.annotate("link down", (0, 0), xycoords=("data", "axes fraction"), xytext=(4, 6),
                textcoords="offset points", fontsize=8, color=INK2)
    ax.set_xlabel(TEXT[LANG]["xlabel"], color=INK2)
    style(ax, TEXT[LANG]["timeline"], "RTT (ms)")
    ax.legend(frameon=False, fontsize=8, loc="upper left", bbox_to_anchor=(0, -0.2), ncol=2)
    fig.tight_layout()
    path = os.path.join(out_dir, "failure_timeline.png")
    fig.savefig(path)
    plt.close(fig)
    return path


# ------------------------------------------------------------------ main
def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    global LANG
    args = sys.argv[1:]
    if "--lang" in args:
        i = args.index("--lang")
        LANG = args[i + 1]
        del args[i:i + 2]
    srcs = args
    res_dir = os.path.join(ROOT, "results")
    fig_dir = os.path.join(ROOT, "figures") if LANG == "id" else os.path.join(ROOT, "figures", LANG)
    os.makedirs(res_dir, exist_ok=True)
    os.makedirs(fig_dir, exist_ok=True)

    runs = []
    for dirpath, _, files in (w for src in srcs for w in os.walk(src)):
        if "meta.txt" in files:
            try:
                runs.append(parse_run(dirpath))
            except Exception as e:  # run rusak tidak menghentikan analisis
                print("[lewati]", dirpath, e)
    if not runs:
        sys.exit("tidak ada run (meta.txt) di %s" % ", ".join(srcs))
    runs.sort(key=lambda r: (SCENARIOS.index(r["scenario"]), r["method"], r["rep"]))

    with open(os.path.join(res_dir, "summary_runs.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["scenario", "method", "rep", "valid", "vm_stall_ms"] + list(METRICS))
        for r in runs:
            stall = "" if r["vm_stall_ms"] is None else "%.1f" % r["vm_stall_ms"]
            w.writerow([r["scenario"], r["method"], r["rep"], int(r["valid"]), stall] + [
                "" if r.get(k) is None else "%.4f" % r[k] for k in METRICS])

    table = {}
    for s in SCENARIOS:
        for m in METHODS:
            sel = [r for r in runs if r["scenario"] == s and r["method"] == m and r["valid"]]
            for k in METRICS:
                table[(s, m, k)] = stats([r.get(k) for r in sel])

    with open(os.path.join(res_dir, "summary_stats.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["scenario", "metric", "unit", "baseline_mean", "baseline_std", "baseline_n",
                    "proposed_mean", "proposed_std", "proposed_n", "improvement_pct"])
        print("\n%-11s %-16s %22s %22s %9s" % ("skenario", "metrik", "baseline", "proposed", "improve"))
        for s in SCENARIOS:
            for k, (_, unit, lower) in METRICS.items():
                b, p = table[(s, "baseline", k)], table[(s, "proposed", k)]
                if b[0] is None and p[0] is None:
                    continue
                imp = improvement(b[0], p[0], lower)
                w.writerow([s, k, unit] + ["" if v is None else "%.4f" % v for v in (*b, *p)] +
                           ["" if imp is None else "%.2f" % imp])
                fmt = lambda t: "-" if t[0] is None else "%.3f +- %.3f (n=%d)" % t  # noqa: E731
                print("%-11s %-16s %22s %22s %9s" % (s, k, fmt(b), fmt(p), "-" if imp is None else "%+.1f%%" % imp))

    bad = [r for r in runs if not r["valid"]]
    if bad:
        print("\n%d run tidak valid (VM tersendat > %d ms), dikeluarkan dari statistik:" % (len(bad), STALL_LIMIT_MS))
        for r in bad:
            print("   %s/%s/run%d  jeda heartbeat %.0f ms" % (r["scenario"], r["method"], r["rep"], r["vm_stall_ms"]))

    made = [bar_chart(table, k, fig_dir) for k in METRICS] + [failure_timeline(runs, fig_dir)]
    print("\n%d run diproses. CSV -> %s" % (len(runs), res_dir))
    print("grafik:", ", ".join(os.path.basename(p) for p in made if p))


if __name__ == "__main__":
    main()
