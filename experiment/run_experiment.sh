#!/bin/bash
# Otomasi eksperimen link failure. Dijalankan di GNS3 VM (semua node GNS3 sudah Start):
#
#   cd /home/gns3/experiment
#   sudo bash run_experiment.sh                    # 5 pengulangan, semua skenario & metode
#   sudo bash run_experiment.sh 1 failure          # uji cepat: 1x skenario failure
#   METHODS=proposed sudo -E bash run_experiment.sh 5 failure
#   START=6 sudo -E bash run_experiment.sh 3       # tambah run6..run8 (mis. mengganti run tidak valid)
#
# Skenario:
#   normal      UDP 10 Mbit/s H1->H3 + ping 10 ms H1->H3
#   congestion  TCP 4 stream H1->H3 dan H2->H4 sekaligus (jalur A 100 Mbit/s jadi penuh) + ping
#   failure     UDP 10 Mbit/s H1->H3 + ping H1->H3 + ping H4->H2; link OVS1-OVS3 diputus
#               (kedua ujung serentak) pada detik ke-5 selama 7 detik
#
# Hasil: results/<waktu>/<skenario>/<metode>/run<N>/

set -u

HERE=$(cd "$(dirname "$0")" && pwd)
CONF=${CONF:-$HERE/../configuration}
REPS=${1:-5}
START=${START:-1}
shift || true
SCENARIOS=${*:-"normal congestion failure"}
METHODS=${METHODS:-"baseline proposed"}
OUT=${OUT:-$HERE/results/$(date +%Y%m%d-%H%M%S)}

DURATION=20        # detik trafik per run
FAIL_AT=5          # detik ke-berapa link diputus
FAIL_FOR=7         # lama link putus (detik)
UDP_RATE=10M       # < 20M bottleneck: loss setelah failover murni karena pemulihan
UDP_LEN=1000       # byte payload -> 1250 paket/detik
PING_INTERVAL=0.01
FAIL_LINK="OVS1:eth3 OVS3:eth1"
STALL_LIMIT_MS=${STALL_LIMIT_MS:-300}  # jeda heartbeat di atas ini = VM tersendat -> run diulang
MAX_TRIES=${MAX_TRIES:-4}

H1=sdn-host-1; H2=sdn-host-2; H3=sdn-host-3; H4=sdn-host-4; CTL=sdn-ryu-controller

log() { echo "[$(date +%T)] $*"; }
now() { date +%s.%N; }

cid_of() {
    docker ps --format '{{.ID}} {{.Names}}' | awk -v n="$1" '
        { split($2, s, /[.]/); for (i in s) if (s[i] == n) { print $1; exit } }'
}

declare -A CID
for n in $H1 $H2 $H3 $H4 $CTL OVS1 OVS2 OVS3 OVS4; do
    CID[$n]=$(cid_of "$n")
    if [ -z "${CID[$n]}" ]; then
        echo "container node $n tidak ditemukan; pastikan semua node GNS3 sudah Start" >&2
        exit 1
    fi
done
ex() { local n=$1; shift; docker exec "${CID[$n]}" "$@"; }

# PID network namespace untuk pemutusan link yang serentak
declare -a FAIL_PID FAIL_DEV
for e in $FAIL_LINK; do
    FAIL_PID+=("$(docker inspect -f '{{.State.Pid}}' "${CID[${e%%:*}]}")")
    FAIL_DEV+=("${e#*:}")
done

link_set() {
    local i
    for i in "${!FAIL_PID[@]}"; do
        nsenter -t "${FAIL_PID[$i]}" -n ip link set "${FAIL_DEV[$i]}" "$1" &
    done
    wait
}

start_controller() {
    local method=$1 i
    ex $CTL switch-app "$method" >/dev/null
    sleep 4
    for i in $(seq 30); do
        n=$(ex $CTL sh -c 'grep -c switch_connected $(ls -t /opt/sdn-controller/logs/*.log | head -1)' 2>/dev/null)
        [ "${n:-0}" -ge 4 ] && break
        sleep 1
    done
    sleep 2
    [ "${n:-0}" -ge 4 ] || log "PERINGATAN: hanya ${n:-0} switch tersambung"
}

warmup() {
    ex $H1 ping -c 2 -W 1 10.0.0.3 >/dev/null
    ex $H2 ping -c 2 -W 1 10.0.0.4 >/dev/null
    ex $H4 ping -c 2 -W 1 10.0.0.2 >/dev/null
}

snapshot_tables() {
    local f=$1 s
    for s in OVS1 OVS2 OVS3 OVS4; do
        echo "### $s"
        ex $s ovs-ofctl -O OpenFlow13 dump-groups br0
        ex $s ovs-ofctl -O OpenFlow13 dump-flows br0
    done > "$f" 2>&1
}

cgroup_dir() {
    local id d
    id=$(docker inspect -f '{{.Id}}' "$1")
    for d in /sys/fs/cgroup/system.slice/docker-$id.scope /sys/fs/cgroup/docker/$id              /sys/fs/cgroup/cpu,cpuacct/docker/$id /sys/fs/cgroup/cpuacct/docker/$id; do
        [ -d "$d" ] && { echo "$d"; return; }
    done
}

cpu_sampler() {
    # Membaca counter cgroup (murah). 'docker stats' terlalu berat untuk VM 2 vCPU
    # dan terbukti ikut menyebabkan VM tersendat.
    local d; d=$(cgroup_dir "${CID[$CTL]}")
    echo "t,cpu_usec,mem_bytes"
    while true; do
        if [ -f "$d/cpu.stat" ]; then
            echo "$EPOCHREALTIME,$(awk '/^usage_usec/{print $2}' "$d/cpu.stat"),$(cat "$d/memory.current" 2>/dev/null)"
        else
            echo "$EPOCHREALTIME,$(( $(cat "$d/cpuacct.usage") / 1000 )),"
        fi
        sleep 0.5
    done
}

heartbeat() {
    # Detektor "VM membeku": jeda besar antar baris = seluruh VM tersendat
    while true; do echo "$EPOCHREALTIME"; sleep 0.02; done
}

run_one() {
    local scenario=$1 method=$2 rep=$3 dir=$4
    mkdir -p "$dir"
    link_set up
    start_controller "$method"
    warmup

    cpu_sampler > "$dir/controller_cpu.csv" &
    local cpu_pid=$!
    heartbeat > "$dir/heartbeat.txt" &
    local hb_pid=$!
    local t_start; t_start=$(now)

    case $scenario in
        normal)
            ex $H1 iperf3 -c 10.0.0.3 -u -b $UDP_RATE -l $UDP_LEN -t $DURATION -J > "$dir/iperf_h1_h3.json" &
            ex $H1 ping -D -i $PING_INTERVAL -w $DURATION 10.0.0.3 > "$dir/ping_h1_h3.txt" &
            ;;
        congestion)
            ex $H1 iperf3 -c 10.0.0.3 -P 4 -t $DURATION -J > "$dir/iperf_h1_h3.json" &
            ex $H2 iperf3 -c 10.0.0.4 -P 4 -t $DURATION -J > "$dir/iperf_h2_h4.json" &
            ex $H1 ping -D -i $PING_INTERVAL -w $DURATION 10.0.0.3 > "$dir/ping_h1_h3.txt" &
            ;;
        failure)
            ex $H1 iperf3 -c 10.0.0.3 -u -b $UDP_RATE -l $UDP_LEN -t $DURATION -J > "$dir/iperf_h1_h3.json" &
            ex $H1 ping -D -i $PING_INTERVAL -w $DURATION 10.0.0.3 > "$dir/ping_h1_h3.txt" &
            ex $H4 ping -D -i $PING_INTERVAL -w $DURATION 10.0.0.2 > "$dir/ping_h4_h2.txt" &
            (
                sleep $FAIL_AT
                echo "link_down $(now)" >> "$dir/events.txt"
                link_set down
                sleep 3
                snapshot_tables "$dir/tables_during_failure.txt"
                sleep $((FAIL_FOR - 3))
                echo "link_up $(now)" >> "$dir/events.txt"
                link_set up
            ) &
            ;;
    esac

    sleep $((DURATION + 3))
    wait $(jobs -p | grep -vE "^($cpu_pid|$hb_pid)$") 2>/dev/null
    kill $cpu_pid $hb_pid 2>/dev/null
    wait $cpu_pid $hb_pid 2>/dev/null

    {
        echo "scenario=$scenario"; echo "method=$method"; echo "rep=$rep"
        echo "t_start=$t_start"; echo "duration=$DURATION"
        echo "udp_rate=$UDP_RATE"; echo "udp_len=$UDP_LEN"; echo "ping_interval=$PING_INTERVAL"
        echo "fail_link=$FAIL_LINK"
    } > "$dir/meta.txt"
    ex $CTL sh -c 'cat $(ls -t /opt/sdn-controller/logs/*.log | head -1)' > "$dir/controller.log"
    snapshot_tables "$dir/tables_end.txt"
    bash "$CONF/gns3vm/bottleneck.sh" show > "$dir/tc.txt" 2>&1
}

max_heartbeat_gap() {
    awk 'NR > 1 { g = ($1 - p) * 1000; if (g > m) m = g } { p = $1 } END { printf "%d", m }' "$1"
}

# ------------------------------------------------------------------ main
log "hasil -> $OUT"
mkdir -p "$OUT"
bash "$CONF/gns3vm/bottleneck.sh" apply > "$OUT/bottleneck_apply.txt" 2>&1 || {
    echo "bottleneck.sh apply gagal, lihat $OUT/bottleneck_apply.txt" >&2; exit 1; }

for h in $H3 $H4; do
    ex $h sh -c 'pkill iperf3; iperf3 -s -D'
done

total=0
for s in $SCENARIOS; do for m in $METHODS; do total=$((total + REPS)); done; done
i=0
for rep in $(seq "$START" $((START + REPS - 1))); do
    for s in $SCENARIOS; do
        for m in $METHODS; do       # metode diselang-seling tiap pengulangan agar adil
            i=$((i + 1))
            dir="$OUT/$s/$m/run$rep"
            for try in $(seq "$MAX_TRIES"); do
                log "[$i/$total] $s / $m / run$rep (percobaan $try)"
                run_one "$s" "$m" "$rep" "$dir"
                stall=$(max_heartbeat_gap "$dir/heartbeat.txt")
                [ "$stall" -le "$STALL_LIMIT_MS" ] && break
                log "    VM tersendat ${stall} ms -> run diulang (data disimpan di run$rep.invalid$try)"
                mv "$dir" "$dir.invalid$try"
            done
        done
    done
done

link_set up
chown -R "${SUDO_UID:-0}:${SUDO_GID:-0}" "$OUT" 2>/dev/null
log "selesai: $OUT"
