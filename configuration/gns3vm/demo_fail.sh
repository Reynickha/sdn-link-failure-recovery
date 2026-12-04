#!/bin/bash
# Demo link failure manual: putus link OVS1-OVS3 (kedua ujung serentak), tunggu, lalu pulihkan.
#
#   sudo bash demo_fail.sh            # putus 10 detik
#   sudo bash demo_fail.sh 15         # putus 15 detik
#   sudo bash demo_fail.sh down|up    # hanya putus / hanya pulihkan

set -e
HOLD=${1:-10}

pid_of() {
    docker inspect -f '{{.State.Pid}}' "$(docker ps -qf "name=GNS3.$1.")"
}
P1=$(pid_of OVS1)
P3=$(pid_of OVS3)

link() {
    nsenter -t "$P1" -n ip link set eth3 "$1" &
    nsenter -t "$P3" -n ip link set eth1 "$1" &
    wait
    echo "[$(date +%T.%3N)] link OVS1 eth3 <-> OVS3 eth1 : $1"
}

case "$HOLD" in
    down) link down ;;
    up)   link up ;;
    *)
        link down
        for i in $(seq "$HOLD" -1 1); do printf "\r  pulih dalam %2d detik " "$i"; sleep 1; done
        echo
        link up
        ;;
esac
