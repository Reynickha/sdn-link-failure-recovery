# Image host eksperimen (Client1/2, Server1/2) dengan tool pengukuran.
# Build di GNS3 VM (console/SSH GNS3 VM -> Shell):
#   docker build -t sdn-host:latest .
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        iproute2 iputils-ping iperf3 tcpdump tshark net-tools \
        ethtool hping3 fping python3 procps nano ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Folder hasil eksperimen (didaftarkan sebagai persistent dir di template GNS3)
RUN mkdir -p /root/results
VOLUME ["/root/results"]

CMD ["/bin/bash"]
