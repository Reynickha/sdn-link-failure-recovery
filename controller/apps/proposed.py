"""Metode usulan: proaktif + OpenFlow Fast-Failover (FF) Group + reoptimasi controller.

Fase 1 - pemulihan lokal di data plane (tanpa controller):
  Untuk setiap host tujuan dan setiap switch dipasang sejak awal:
    * group FF:  bucket-1 watch port utama  -> output port utama
                 bucket-2 watch port cadangan -> output port cadangan
      Port cadangan = next hop jalur terpendek setelah link utama dihapus.
    * flow "bounce" (prioritas lebih tinggi): paket untuk tujuan tsb yang DATANG dari
      next hop utama berarti dipantulkan oleh tetangga yang link-nya putus
      -> langsung kirim lewat port cadangan.
    * flow "crankback": paket yang masuk dari port cadangan memakai group varian
      yang bucket cadangannya output:IN_PORT (OpenFlow membuang output ke port
      asal kecuali lewat OFPP_IN_PORT), sehingga paket dipantulkan balik.
  Ketika port utama down, OVS langsung berpindah ke bucket berikutnya.

Fase 2 - reoptimasi global oleh controller:
  Setelah PortStatus diterima, controller menghitung ulang semua jalur pada topologi
  baru dan memperbarui group/flow (hanya yang berubah), sehingga trafik tidak lagi
  memantul dan memakai jalur terbaik yang tersisa.
"""
import os
import sys
import time

import networkx as nx

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sdn_common import HOSTS, SWITCHES, LabBase  # noqa: E402

PRIO_FWD = 20
PRIO_CRANKBACK = 25
PRIO_BOUNCE = 30
GID_CRANKBACK_OFFSET = 100
IN_PORT = "in_port"  # penanda bucket yang mengirim balik ke port asal
COOKIE_FF = 0x20


class FastFailoverProposed(LabBase):

    def __init__(self, *args, **kwargs):
        super(FastFailoverProposed, self).__init__(*args, **kwargs)
        # status yang sudah terpasang di tiap switch, untuk update yang minimal
        self.installed_flows = {}   # dpid -> {(prio, in_port, mac): out}
        self.installed_groups = {}  # dpid -> {gid: (p1, p2)}

    # --------------------------------------------------------------- hooks
    def on_switch_ready(self, dp):
        self.installed_flows[dp.id] = {}
        self.installed_groups[dp.id] = {}
        if all(s in self.datapaths for s in SWITCHES):
            self.install_all("initial", time.time())

    def on_link_change(self, dpid, port, up, t_event):
        self.install_all("link_up" if up else "reroute", t_event)

    # ---------------------------------------------------------- perhitungan
    def next_hops(self, g, src, dst):
        """(port utama, port cadangan) dari src menuju switch dst; None jika tidak ada."""
        try:
            path = nx.shortest_path(g, src, dst, weight="weight")
        except nx.NetworkXNoPath:
            return None, None
        p1 = self.port_to(g, src, path[1])
        h = g.copy()
        h.remove_edge(src, path[1])
        try:
            bpath = nx.shortest_path(h, src, dst, weight="weight")
            p2 = self.port_to(h, src, bpath[1])
        except nx.NetworkXNoPath:
            p2 = None
        return p1, p2

    def desired_state(self, g, dpid):
        flows, groups, paths = {}, {}, []
        for gid, (mac, (_, dst_dpid, host_port)) in enumerate(sorted(HOSTS.items()), start=1):
            if dpid == dst_dpid:
                flows[(PRIO_FWD, None, mac)] = ("port", host_port)
                continue
            p1, p2 = self.next_hops(g, dpid, dst_dpid)
            if p1 is None:
                continue
            groups[gid] = (p1, p2)
            flows[(PRIO_FWD, None, mac)] = ("group", gid)
            if p2 is not None:
                flows[(PRIO_BOUNCE, p1, mac)] = ("port", p2)
                groups[gid + GID_CRANKBACK_OFFSET] = (p1, IN_PORT)
                flows[(PRIO_CRANKBACK, p2, mac)] = ("group", gid + GID_CRANKBACK_OFFSET)
            paths.append("%s:%s/%s" % (mac[-2:], p1, p2 if p2 is not None else "-"))
        return flows, groups, paths

    # ------------------------------------------------------------- instalasi
    def install_all(self, reason, t_event):
        g = self.graph()
        t_calc = time.time()
        changed = 0
        for dpid in SWITCHES:
            dp = self.datapaths.get(dpid)
            if dp is None:
                continue
            flows, groups, paths = self.desired_state(g, dpid)
            n = self._apply(dp, flows, groups)
            changed += n
            if n:
                self.barrier(dp, reason, t_event)
            self.metric("ff_state", reason=reason, dpid=dpid, nexthops=",".join(paths) or "-")
        self.metric("ff_install", reason=reason, changed=changed,
                    calc_ms="%.3f" % ((time.time() - t_calc) * 1000))

    def _apply(self, dp, flows, groups):
        ofp, parser = dp.ofproto, dp.ofproto_parser
        old_flows = self.installed_flows.setdefault(dp.id, {})
        old_groups = self.installed_groups.setdefault(dp.id, {})
        changed = 0

        # 1. group baru / berubah (harus ada sebelum flow yang merujuknya)
        for gid, (p1, p2) in groups.items():
            if old_groups.get(gid) == (p1, p2):
                continue
            buckets = [parser.OFPBucket(watch_port=p1, watch_group=ofp.OFPG_ANY,
                                        actions=[parser.OFPActionOutput(p1)])]
            if p2 == IN_PORT:
                # crankback: watch port masuk (= port cadangan grup utama)
                back = groups[gid - GID_CRANKBACK_OFFSET][1]
                buckets.append(parser.OFPBucket(watch_port=back, watch_group=ofp.OFPG_ANY,
                                                actions=[parser.OFPActionOutput(ofp.OFPP_IN_PORT)]))
            elif p2 is not None:
                buckets.append(parser.OFPBucket(watch_port=p2, watch_group=ofp.OFPG_ANY,
                                                actions=[parser.OFPActionOutput(p2)]))
            cmd = ofp.OFPGC_MODIFY if gid in old_groups else ofp.OFPGC_ADD
            self.send(dp, parser.OFPGroupMod(dp, cmd, ofp.OFPGT_FF, gid, buckets), "group_mod")
            old_groups[gid] = (p1, p2)
            changed += 1

        # 2. flow baru / berubah (ADD dengan match+prioritas sama = menimpa)
        for key, action in flows.items():
            if old_flows.get(key) == action:
                continue
            prio, in_port, mac = key
            match = (parser.OFPMatch(in_port=in_port, eth_dst=mac) if in_port is not None
                     else parser.OFPMatch(eth_dst=mac))
            kind, val = action
            act = parser.OFPActionGroup(val) if kind == "group" else parser.OFPActionOutput(val)
            self.add_flow(dp, prio, match, [act], cookie=COOKIE_FF)
            old_flows[key] = action
            changed += 1

        # 3. flow yang tidak diperlukan lagi
        for key in [k for k in old_flows if k not in flows]:
            prio, in_port, mac = key
            match = (parser.OFPMatch(in_port=in_port, eth_dst=mac) if in_port is not None
                     else parser.OFPMatch(eth_dst=mac))
            self.send(dp, parser.OFPFlowMod(datapath=dp, command=ofp.OFPFC_DELETE_STRICT,
                                            table_id=0, priority=prio, out_port=ofp.OFPP_ANY,
                                            out_group=ofp.OFPG_ANY, match=match), "flow_mod")
            del old_flows[key]
            changed += 1

        # 4. group yang tidak diperlukan lagi
        for gid in [k for k in old_groups if k not in groups]:
            self.send(dp, parser.OFPGroupMod(dp, ofp.OFPGC_DELETE, 0, gid), "group_mod")
            del old_groups[gid]
            changed += 1

        return changed
