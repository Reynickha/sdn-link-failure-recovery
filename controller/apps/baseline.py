"""Baseline: controller reactive forwarding.

- Flow dipasang saat Packet-In pertama: jalur terpendek (berbobot kapasitas) dari
  switch penerima ke switch tujuan, match eth_dst, idle_timeout.
- Saat PortStatus link down: flow di switch tsb yang keluar lewat port mati dihapus.
  Paket berikutnya memicu Packet-In dan controller menghitung jalur baru.
  -> Pemulihan bergantung pada controller (round-trip + komputasi + instalasi).
- Saat link up kembali: semua flow forwarding dihapus agar jalur dioptimalkan ulang.
"""
import os
import sys

import networkx as nx

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sdn_common import HOSTS, LabBase  # noqa: E402

PRIO_FWD = 10
COOKIE_FWD = 0x10
IDLE_TIMEOUT = 10


class ReactiveBaseline(LabBase):

    def on_packet_in(self, ev, pkt, eth):
        msg = ev.msg
        dp = msg.datapath
        ofp, parser = dp.ofproto, dp.ofproto_parser

        host = HOSTS.get(eth.dst)
        if host is None:
            return  # tujuan tidak dikenal: dibuang, tidak di-flood (topologi loop)
        _, dst_dpid, dst_port = host

        g = self.graph()
        try:
            path = nx.shortest_path(g, dp.id, dst_dpid, weight="weight")
        except nx.NetworkXNoPath:
            self.metric("no_path", src=dp.id, dst=eth.dst)
            return

        out_here = None
        for i, sw in enumerate(path):
            out = dst_port if sw == dst_dpid else self.port_to(g, sw, path[i + 1])
            if sw == dp.id:
                out_here = out
            sw_dp = self.datapaths.get(sw)
            if sw_dp is not None:
                self.add_flow(sw_dp, PRIO_FWD, sw_dp.ofproto_parser.OFPMatch(eth_dst=eth.dst),
                              [sw_dp.ofproto_parser.OFPActionOutput(out)], idle_timeout=IDLE_TIMEOUT,
                              cookie=COOKIE_FWD)

        self.send(dp, parser.OFPPacketOut(datapath=dp, buffer_id=ofp.OFP_NO_BUFFER,
                                          in_port=msg.match["in_port"],
                                          actions=[parser.OFPActionOutput(out_here)],
                                          data=msg.data), "packet_out")
        self.metric("path_install", src=dp.id, dst=eth.dst, path="-".join(map(str, path)))

    def on_link_change(self, dpid, port, up, t_event):
        if not up:
            dp = self.datapaths.get(dpid)
            if dp is None:
                return
            self.delete_flows(dp, cookie=COOKIE_FWD, out_port=port)
            self.barrier(dp, "flush_dead_port", t_event)
            return

        for dp in self.datapaths.values():
            self.delete_flows(dp, cookie=COOKIE_FWD)
            self.barrier(dp, "reoptimize", t_event)
