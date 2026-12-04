import time
import networkx as nx
from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import CONFIG_DISPATCHER, MAIN_DISPATCHER, set_ev_cls
from ryu.ofproto import ofproto_v1_3
from ryu.lib.packet import packet, ethernet, ether_types
from ryu.topology import event
from ryu.topology.api import get_switch, get_link

class FastLinkRecovery(app_manager.RyuApp):
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    def __init__(self, *args, **kwargs):
        super(FastLinkRecovery, self).__init__(*args, **kwargs)
        self.topology_api_app = self
        self.net = nx.DiGraph()
        self.datapaths = {}
        self.hosts = {}  # mac -> (dpid, port)

        self.overhead_count = {
            'packet_in': 0,
            'flow_mod': 0,
            'port_status': 0
        }

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def switch_features_handler(self, ev):
        datapath = ev.msg.datapath
        self.datapaths[datapath.id] = datapath
        self.install_table_miss(datapath)
        self.logger.info("Switch Connected: DPID = %s", datapath.id)

    def install_table_miss(self, datapath):
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        match = parser.OFPMatch()
        actions = [parser.OFPActionOutput(ofproto.OFPP_CONTROLLER, ofproto.OFPCML_NO_BUFFER)]
        self.add_flow(datapath, 0, match, actions)

    def add_flow(self, datapath, priority, match, actions, idle_timeout=0, hard_timeout=0):
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        inst = [parser.OFPInstructionActions(ofproto.OFPIT_APPLY_ACTIONS, actions)]
        mod = parser.OFPFlowMod(
            datapath=datapath,
            priority=priority,
            match=match,
            instructions=inst,
            idle_timeout=idle_timeout,
            hard_timeout=hard_timeout
        )
        datapath.send_msg(mod)
        self.overhead_count['flow_mod'] += 1

    @set_ev_cls(event.EventLinkAdd)
    def link_add_handler(self, ev):
        self.update_topology()

    @set_ev_cls(ofp_event.EventOFPPortStatus, MAIN_DISPATCHER)
    def port_status_handler(self, ev):
        start_time = time.time()
        self.overhead_count['port_status'] += 1
        
        msg = ev.msg
        dp = msg.datapath
        ofp = dp.ofproto
        reason = msg.reason
        port_no = msg.desc.port_no
        link_down = msg.desc.state & ofp.OFPPS_LINK_DOWN

        if link_down or reason in [ofp.OFPPR_DELETE]:
            self.logger.warning("!!! PORT STATUS CHANGE DETECTED ON DPID %s PORT %s !!!", dp.id, port_no)
            
            # Hapus link terdampak dari graf NetworkX
            neighbors_to_remove = []
            for u, v, data in self.net.edges(data=True):
                if u == dp.id and data.get('port') == port_no:
                    neighbors_to_remove.append(v)

            for v in neighbors_to_remove:
                if self.net.has_edge(dp.id, v):
                    self.net.remove_edge(dp.id, v)
                if self.net.has_edge(v, dp.id):
                    self.net.remove_edge(v, dp.id)

            # Hapus semua flow table agar paket TCP langsung memicu Packet-In ke Controller
            self.clear_all_flows()
            
            exec_time = (time.time() - start_time) * 1000
            self.logger.info(f"[METRIK] Controller Failover Processing Time: {exec_time:.3f} ms")
            self.logger.info(f"[METRIK] Total Controller Overhead: {self.overhead_count}")

    def update_topology(self):
        switches = get_switch(self.topology_api_app, None)
        links = get_link(self.topology_api_app, None)

        self.net.clear()
        for sw in switches:
            self.net.add_node(sw.dp.id)

        for link in links:
            src = link.src.dpid
            dst = link.dst.dpid
            src_port = link.src.port_no
            dst_port = link.dst.port_no
            self.net.add_edge(src, dst, port=src_port)
            self.net.add_edge(dst, src, port=dst_port)

    def clear_all_flows(self):
        for dp in self.datapaths.values():
            ofproto = dp.ofproto
            parser = dp.ofproto_parser
            match = parser.OFPMatch()
            mod = parser.OFPFlowMod(
                datapath=dp,
                command=ofproto.OFPFC_DELETE,
                out_port=ofproto.OFPP_ANY,
                out_group=ofproto.OFPG_ANY,
                match=match
            )
            dp.send_msg(mod)
            self.overhead_count['flow_mod'] += 1
            self.install_table_miss(dp)

    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def _packet_in_handler(self, ev):
        start_time = time.time()
        self.overhead_count['packet_in'] += 1

        msg = ev.msg
        datapath = msg.datapath
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        in_port = msg.match['in_port']

        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocols(ethernet.ethernet)[0]

        if eth.ethertype == ether_types.ETH_TYPE_LLDP:
            return

        dst = eth.dst
        src = eth.src
        dpid = datapath.id

        if src not in self.hosts:
            self.hosts[src] = (dpid, in_port)

        if dst in self.hosts:
            dst_dpid, dst_port = self.hosts[dst]
            
            if dpid == dst_dpid:
                out_port = dst_port
            else:
                try:
                    path = nx.shortest_path(self.net, dpid, dst_dpid)
                    next_node = path[1]
                    out_port = self.net[dpid][next_node]['port']
                except (nx.NetworkXNoPath, KeyError):
                    out_port = ofproto.OFPP_FLOOD

            actions = [parser.OFPActionOutput(out_port)]
            # Pasang flow dengan match IP / Ethernet tanpa idle_timeout tinggi agar cepat failover
            match = parser.OFPMatch(eth_dst=dst)
            self.add_flow(datapath, 10, match, actions, idle_timeout=2)

            data = None
            if msg.buffer_id == ofproto.OFP_NO_BUFFER:
                data = msg.data

            out = parser.OFPPacketOut(
                datapath=datapath, buffer_id=msg.buffer_id,
                in_port=in_port, actions=actions, data=data
            )
            datapath.send_msg(out)

            resp_time = (time.time() - start_time) * 1000
            self.logger.info(f"[METRIK] Controller Response Time: {resp_time:.3f} ms")
        else:
            actions = [parser.OFPActionOutput(ofproto.OFPP_FLOOD)]
            data = None
            if msg.buffer_id == ofproto.OFP_NO_BUFFER:
                data = msg.data

            out = parser.OFPPacketOut(
                datapath=datapath, buffer_id=msg.buffer_id,
                in_port=in_port, actions=actions, data=data
            )
            datapath.send_msg(out)
