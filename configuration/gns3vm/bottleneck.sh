#!/bin/bash
# Pasang / hapus batas bandwidth link antar-OVS dari GNS3 VM.
# Image gns3/openvswitch tidak punya 'tc', jadi tc dijalankan dari GNS3 VM
# di dalam network namespace container OVS (nsenter).
#
# Pemakaian (di shell GNS3 VM, sebagai user gns3):
#   sudo bash bottleneck.sh apply   # pasang semua batas (jalankan ulang tiap node OVS di-start)
#   sudo bash bottleneck.sh clear   # hapus semua batas
#   sudo bash bottleneck.sh show    # tampilkan qdisc saat ini

set -e

CORE=100mbit        # link biasa (jalur A + sisi OVS2-OVS4)
BOTTLENECK=20mbit   # link OVS1-OVS2 (jalur B)

# node:interface:rate  (kedua ujung link agar dua arah terbatas)
LIMITS="
OVS1:eth3:$CORE
OVS3:eth1:$CORE
OVS3:eth2:$CORE
OVS4:eth3:$CORE
OVS1:eth4:$BOTTLENECK
OVS2:eth1:$BOTTLENECK
OVS2:eth2:$CORE
OVS4:eth4:$CORE
"

pid_of() {
    # Nama container GNS3 memuat nama node; cocokkan sebagai segmen utuh
    local cid
    cid=$(docker ps --format '{{.ID}} {{.Names}}' | awk -v n="$1" '
        { split($2, s, /[.]/); for (i in s) if (s[i] == n) { print $1; exit } }')
    if [ -z "$cid" ]; then
        echo "container untuk node $1 tidak ditemukan (node sudah di-start?)" >&2
        docker ps --format '  {{.Names}}' >&2
        return 1
    fi
    docker inspect -f '{{.State.Pid}}' "$cid"
}

action="${1:-show}"
for entry in $LIMITS; do
    IFS=: read -r node dev rate <<< "$entry"
    pid=$(pid_of "$node")
    case "$action" in
        apply)
            nsenter -t "$pid" -n tc qdisc replace dev "$dev" root tbf rate "$rate" burst 32kbit latency 50ms
            echo "[ok] $node $dev -> $rate"
            ;;
        clear)
            nsenter -t "$pid" -n tc qdisc del dev "$dev" root 2>/dev/null || true
            echo "[ok] $node $dev -> tanpa batas"
            ;;
        show)
            echo "$node $dev: $(nsenter -t "$pid" -n tc qdisc show dev "$dev" | head -1)"
            ;;
        *)
            echo "usage: $0 apply|clear|show"; exit 1
            ;;
    esac
done
