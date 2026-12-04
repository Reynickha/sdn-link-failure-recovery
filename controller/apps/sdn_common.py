"""Bagian bersama baseline.py dan proposed.py.

Berisi model topologi lab (sesuai gns3-project/README.md), proxy ARP, reset switch,
deteksi link down/up dari PortStatus, dan pencatatan metrik ke log controller.
Semua baris metrik berformat:  METRIC <event> t=<epoch> key=value ...
"""
import time

import networkx as nx
from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import CONFIG_DISPATCHER, MAIN_DISPATCHER, set_ev_cls
from ryu.lib import hub
from ryu.lib.packet import arp, ether_types, ethernet, packet
from ryu.ofproto import ofproto_v1_3

SWITCHES = (1, 2, 3, 4)

# (dpid_a, port_a, dpid_b, port_b, kapasitas Mbit/s)
LINKS = [
    (1, 3, 3, 1, 100),  # jalur A
    (3, 2, 4, 3, 100),  # jalur A
    (1, 4, 2, 1, 20),   # jalur B (bottleneck)
    (2, 2, 4, 4, 100),  # jalur B
]

# mac -> (ip, dpid, port)
HOSTS = {
    "00:00:00:00:00:01": ("10.0.0.1", 1, 1),
    "00:00:00:00:00:02": ("10.0.0.2", 1, 2),
    "00:00:00:00:00:03": ("10.0.0.3", 4, 1),
    "00:00:00:00:00:04": ("10.0.0.4", 4, 2),
}

LINK_PORTS = {(a, pa) for a, pa, _, _, _ in LINKS} | {(b, pb) for _, _, b, pb, _ in LINKS}
IP_TO_MAC = {ip: mac for mac, (ip, _, _) in HOSTS.items()}

STATS_INTERVAL = 5  # detik, periode log counter overhead


class LabBase(app_manager.RyuApp):
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    def __init__(self, *args, **kwargs):
        super(LabBase, self).__init__(*args, **kwargs)
        self.datapaths = {}
        self.down_ports = set()  # (dpid, port) yang sedang down
        self.counters = {
            "packet_in": 0, "packet_in_arp": 0, "packet_out": 0,
            "flow_mod": 0, "group_mod": 0, "port_status": 0,
        }
        self._barriers = {}  # xid -> (tag, dpid, t_mulai)
        hub.spawn(self._stats_loop)

    # ------------------------------------------------------------------ util
    def metric(self, event, **kv):
        fields = " ".join("%s=%s" % (k, v) for k, v in kv.items())
        self.logger.info("METRIC %s t=%.6f %s", event, time.time(), fields)

    def send(self, dp, msg, kind=None):
        dp.send_msg(msg)
        if kind:
            self.counters[kind] += 1

    def barrier(self, dp, tag, t_start):
        """Kirim barrier; balasannya mencatat kapan switch selesai memproses perubahan."""
        req = dp.ofproto_parser.OFPBarrierRequest(dp)
        dp.send_msg(req)
        self._barriers[req.xid] = (tag, dp.id, t_start)

    def add_flow(self, dp, priority, match, actions, idle_timeout=0, cookie=0):
        ofp, parser = dp.ofproto, dp.ofproto_parser
        inst = [parser.OFPInstructionActions(ofp.OFPIT_APPLY_ACTIONS, actions)]
        self.send(dp, parser.OFPFlowMod(datapath=dp, cookie=cookie, priority=priority, match=match,
                                        instructions=inst, idle_timeout=idle_timeout), "flow_mod")

    def delete_flows(self, dp, cookie=None, out_port=None):
        """Hapus flow (non-strict) berdasarkan cookie dan/atau port keluaran."""
        ofp, parser = dp.ofproto, dp.ofproto_parser
        kw = {}
        if cookie is not None:
            kw = {"cookie": cookie, "cookie_mask": 0xFFFFFFFFFFFFFFFF}
        self.send(dp, parser.OFPFlowMod(datapath=dp, command=ofp.OFPFC_DELETE, table_id=ofp.OFPTT_ALL,
                                        out_port=ofp.OFPP_ANY if out_port is None else out_port,
                                        out_group=ofp.OFPG_ANY, match=parser.OFPMatch(), **kw), "flow_mod")

    def graph(self):
        """Graf topologi saat ini; link dengan salah satu ujung down tidak dimasukkan.
        Bobot = 1000 / kapasitas, sehingga jalur A (100M) lebih disukai dari jalur B (20M)."""
        g = nx.Graph()
        g.add_nodes_from(SWITCHES)
        for a, pa, b, pb, cap in LINKS:
            if (a, pa) in self.down_ports or (b, pb) in self.down_ports:
                continue
            g.add_edge(a, b, weight=1000.0 / cap, ports={a: pa, b: pb})
        return g

    @staticmethod
    def port_to(g, u, v):
        return g[u][v]["ports"][u]

    def _stats_loop(self):
        while True:
            hub.sleep(STATS_INTERVAL)
            self.metric("overhead", **self.counters)

    # ------------------------------------------------- hook untuk subclass
    def on_switch_ready(self, dp):
        pass

    def on_link_change(self, dpid, port, up, t_event):
        pass

    def on_packet_in(self, ev, pkt, eth):
        pass

    # -------------------------------------------------------------- handler
    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def _features_handler(self, ev):
        dp = ev.msg.datapath
        ofp, parser = dp.ofproto, dp.ofproto_parser
        self.datapaths[dp.id] = dp

        # Mulai dari tabel bersih agar setiap run eksperimen identik
        self.send(dp, parser.OFPFlowMod(datapath=dp, command=ofp.OFPFC_DELETE, table_id=ofp.OFPTT_ALL,
                                        out_port=ofp.OFPP_ANY, out_group=ofp.OFPG_ANY,
                                        match=parser.OFPMatch()), "flow_mod")
        self.send(dp, parser.OFPGroupMod(dp, ofp.OFPGC_DELETE, 0, ofp.OFPG_ALL), "group_mod")

        # table-miss -> controller; IPv6 (RS/ND) dibuang agar tidak membanjiri controller
        self.add_flow(dp, 0, parser.OFPMatch(),
                      [parser.OFPActionOutput(ofp.OFPP_CONTROLLER, ofp.OFPCML_NO_BUFFER)])
        self.add_flow(dp, 1, parser.OFPMatch(eth_type=0x86dd), [])

        self.metric("switch_connected", dpid=dp.id)
        self.on_switch_ready(dp)

    @set_ev_cls(ofp_event.EventOFPPortStatus, MAIN_DISPATCHER)
    def _port_status_handler(self, ev):
        t_event = time.time()
        self.counters["port_status"] += 1
        msg = ev.msg
        dp, ofp = msg.datapath, msg.datapath.ofproto
        port = msg.desc.port_no
        key = (dp.id, port)
        if key not in LINK_PORTS:
            return  # port host / management, bukan link antar-switch

        down = (msg.reason == ofp.OFPPR_DELETE
                or bool(msg.desc.state & ofp.OFPPS_LINK_DOWN)
                or bool(msg.desc.config & ofp.OFPPC_PORT_DOWN))
        if down and key not in self.down_ports:
            self.down_ports.add(key)
            self.metric("port_down", dpid=dp.id, port=port)
            self.on_link_change(dp.id, port, False, t_event)
        elif not down and key in self.down_ports:
            self.down_ports.discard(key)
            self.metric("port_up", dpid=dp.id, port=port)
            self.on_link_change(dp.id, port, True, t_event)

    @set_ev_cls(ofp_event.EventOFPBarrierReply, MAIN_DISPATCHER)
    def _barrier_reply_handler(self, ev):
        info = self._barriers.pop(ev.msg.xid, None)
        if info:
            tag, dpid, t_start = info
            self.metric("install_done", tag=tag, dpid=dpid, ms="%.3f" % ((time.time() - t_start) * 1000))

    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def _packet_in_handler(self, ev):
        pkt = packet.Packet(ev.msg.data)
        eth = pkt.get_protocol(ethernet.ethernet)
        if eth is None or eth.ethertype == ether_types.ETH_TYPE_LLDP:
            return
        if eth.ethertype == ether_types.ETH_TYPE_ARP:
            self.counters["packet_in_arp"] += 1
            self._proxy_arp(ev.msg, pkt.get_protocol(arp.arp))
            return
        self.counters["packet_in"] += 1
        self.on_packet_in(ev, pkt, eth)

    def _proxy_arp(self, msg, req):
        """Controller menjawab ARP request sendiri, sehingga broadcast tidak pernah
        di-flood ke topologi yang berbentuk loop."""
        if req is None or req.opcode != arp.ARP_REQUEST:
            return
        mac = IP_TO_MAC.get(req.dst_ip)
        if mac is None:
            return
        dp = msg.datapath
        ofp, parser = dp.ofproto, dp.ofproto_parser
        reply = packet.Packet()
        reply.add_protocol(ethernet.ethernet(ethertype=ether_types.ETH_TYPE_ARP,
                                             dst=req.src_mac, src=mac))
        reply.add_protocol(arp.arp(opcode=arp.ARP_REPLY, src_mac=mac, src_ip=req.dst_ip,
                                   dst_mac=req.src_mac, dst_ip=req.src_ip))
        reply.serialize()
        self.send(dp, parser.OFPPacketOut(datapath=dp, buffer_id=ofp.OFP_NO_BUFFER,
                                          in_port=ofp.OFPP_CONTROLLER,
                                          actions=[parser.OFPActionOutput(msg.match["in_port"])],
                                          data=reply.data), "packet_out")
