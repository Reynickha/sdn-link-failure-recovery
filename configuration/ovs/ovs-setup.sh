#!/bin/sh
# Konfigurasi Open vSwitch (image gns3/openvswitch) untuk eksperimen link failure.
# Jalankan SEKALI di console tiap OVS. Konfigurasi tersimpan di /etc/openvswitch
# (volume persisten GNS3), jadi tetap ada setelah node di-restart.
#
# Pemakaian:
#   sh /etc/openvswitch/ovs-setup.sh <dpid> <jumlah_port_data> [ethX=rate_kbps ...]
# Contoh (OVS1):
#   sh /etc/openvswitch/ovs-setup.sh 1 4 eth3=100000 eth4=20000
#
# - eth0 = management (MANAGEMENT_INTERFACE=1), tidak masuk br0
# - ethN dipasang ke br0 dengan OpenFlow port number = N
# - ethX=rate membatasi kecepatan kirim (egress) port tsb dengan tc tbf.
#   Pasang di KEDUA ujung link agar dua arah ikut terbatas.

set -e

DPID="$1"
NPORTS="$2"
CONTROLLER="${CONTROLLER:-tcp:192.168.100.100:6653}"
BR=br0

if [ -z "$DPID" ] || [ -z "$NPORTS" ]; then
    echo "usage: $0 <dpid> <jumlah_port_data> [ethX=rate_kbps ...]"
    exit 1
fi
shift 2

DPID_HEX=$(printf "%016x" "$DPID")

# Image membuat br0..br3 saat boot pertama; cukup br0 saja
for b in br1 br2 br3; do
    ovs-vsctl --if-exists del-br "$b"
done
ovs-vsctl --may-exist add-br "$BR"

# Port data: eth1..ethN -> OpenFlow port 1..N (deterministik untuk controller)
i=1
while [ "$i" -le "$NPORTS" ]; do
    ovs-vsctl --may-exist add-port "$BR" "eth$i" -- set interface "eth$i" ofport_request="$i"
    i=$((i + 1))
done
# Port yang tidak dipakai jangan ikut di bridge
i=$((NPORTS + 1))
while [ "$i" -le 15 ]; do
    ovs-vsctl --if-exists del-port "$BR" "eth$i"
    i=$((i + 1))
done
ovs-vsctl --if-exists del-port "$BR" eth0

ovs-vsctl set bridge "$BR" \
    protocols=OpenFlow13 \
    other-config:datapath-id="$DPID_HEX" \
    other-config:disable-in-band=true \
    stp_enable=false

# secure: tanpa controller switch TIDAK melakukan flooding (topologi punya loop)
ovs-vsctl set-fail-mode "$BR" secure
ovs-vsctl set-controller "$BR" "$CONTROLLER"

# Bottleneck / batas bandwidth link
for spec in "$@"; do
    dev="${spec%%=*}"
    rate="${spec#*=}"
    if command -v tc >/dev/null 2>&1; then
        tc qdisc replace dev "$dev" root tbf rate "${rate}kbit" burst 32kbit latency 50ms
        echo "[ok] $dev dibatasi ${rate} kbit/s (tc tbf)"
    else
        echo "[!!] 'tc' tidak ada di container; $dev TIDAK dibatasi. Lihat README (bagian bottleneck)."
    fi
done

ip link set eth0 up 2>/dev/null || true

echo
echo "== DPID $DPID_HEX, controller $CONTROLLER =="
ovs-vsctl show
ovs-ofctl -O OpenFlow13 show "$BR" | grep -E "^ +[0-9]+\(" || true
