#!/bin/sh
# Proses utama container controller.
# Menjalankan app Ryu yang namanya tertulis di apps/ACTIVE. Jika ryu-manager berhenti
# (mis. lewat switch-app), loop ini menjalankannya lagi dengan app yang baru, sehingga
# container (dan aturan tc di OVS) tidak perlu di-restart.

APPS=/opt/sdn-controller/apps
LOGS=/opt/sdn-controller/logs
mkdir -p "$LOGS"

# Sebagai PID 1, sinyal tanpa handler diabaikan kernel; tanpa trap ini
# "Stop" di GNS3 (docker stop) akan menggantung.
stop() {
    echo "=== stop diterima, menghentikan ryu-manager ==="
    pkill -TERM -f ryu-manager
    exit 0
}
trap stop TERM INT

while true; do
    app=$(tr -d ' \r\n' < "$APPS/ACTIVE" 2>/dev/null)
    app=${app:-fast_recovery}
    ts=$(date +%Y%m%d-%H%M%S)
    echo "=== [$ts] start $app ==="
    # Jalankan di background + wait agar trap bisa dieksekusi saat menunggu
    # shellcheck disable=SC2086
    ryu-manager --observe-links --ofp-tcp-listen-port 6653 $RYU_ARGS "$APPS/$app.py" 2>&1 \
        | tee "$LOGS/${ts}_${app}.log" &
    wait $!
    echo "=== ryu-manager berhenti; start ulang dalam 2 detik ==="
    sleep 2 &
    wait $!
done
