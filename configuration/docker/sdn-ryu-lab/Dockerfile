# Turunan dari image controller yang sudah ada (Ryu + patch WSGI).
# Build di GNS3 VM:
#   docker build -t sdn-ryu-controller:lab .
FROM sdn-ryu-controller:stage03-candidate

RUN apt-get update && apt-get install -y --no-install-recommends procps iproute2 iputils-ping \
    && rm -rf /var/lib/apt/lists/*

COPY run.sh /opt/sdn-controller/run.sh
COPY switch-app /usr/local/bin/switch-app

# apps/ dan logs/ dijadikan persistent directory di GNS3, sehingga kode controller
# bisa diunggah tanpa rebuild image dan log eksperimen tidak hilang.
RUN chmod +x /usr/local/bin/switch-app \
    && mkdir -p /opt/sdn-controller/apps /opt/sdn-controller/logs \
    && cp /opt/sdn-controller/fast_recovery.py /opt/sdn-controller/apps/ \
    && echo fast_recovery > /opt/sdn-controller/apps/ACTIVE

EXPOSE 6653
CMD ["sh", "/opt/sdn-controller/run.sh"]
