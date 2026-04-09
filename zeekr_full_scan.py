#!/usr/bin/env python3
"""
Zeekr Ultimate Diagnostic Scanner.
Raw BPF — bypasses macOS kernel, VPN, routing.
One shot. Every possible method.

sudo python3 zeekr_full_scan.py
"""

import os, struct, socket, fcntl, select, time, random, json, sys, traceback, subprocess, re

# ═══════════════════════════════════════════════════════════
# CONFIG
# ═══════════════════════════════════════════════════════════
DST_MAC = bytes.fromhex("020000001001")  # Known DoIP gateway MAC
SRC_IP_S = "169.254.19.2"
DST_IP_S = "169.254.19.1"
SRC_IP = socket.inet_aton(SRC_IP_S)
DST_IP = socket.inet_aton(DST_IP_S)

def detect_interface():
    """Auto-detect USB Ethernet adapter interface."""
    try:
        out = subprocess.check_output(["networksetup", "-listallhardwareports"], text=True)
        # Parse all interfaces
        interfaces = []
        lines = out.split("\n")
        for i, line in enumerate(lines):
            if line.startswith("Hardware Port:"):
                port_name = line.split(": ", 1)[1]
                dev_line = lines[i+1] if i+1 < len(lines) else ""
                if dev_line.startswith("Device:"):
                    dev = dev_line.split(": ", 1)[1].strip()
                    interfaces.append((port_name, dev))

        # Prefer USB Ethernet adapters
        for name, dev in interfaces:
            name_l = name.lower()
            if any(k in name_l for k in ["usb", "thunderbolt ethernet", "ax88", "asix", "rtl", "enet"]):
                # Check if interface is UP
                try:
                    ifout = subprocess.check_output(["ifconfig", dev], text=True, stderr=subprocess.DEVNULL)
                    if "status: active" in ifout or "inet " in ifout:
                        return dev
                except:
                    pass
                return dev  # return even if not active — we'll configure it

        # Fallback: check en* interfaces for anything that looks like USB ethernet
        for dev_n in range(0, 20):
            dev = f"en{dev_n}"
            try:
                ifout = subprocess.check_output(["ifconfig", dev], text=True, stderr=subprocess.DEVNULL)
                # Skip Wi-Fi and built-in
                if "supported media: autoselect" not in ifout.lower():
                    continue
                # Check if it could be USB (not Wi-Fi)
                if "wi-fi" in ifout.lower() or "airport" in ifout.lower():
                    continue
                return dev
            except:
                continue

        # Last resort: en8
        return "en8"
    except:
        return "en8"

def get_mac(iface):
    """Get MAC address of interface."""
    try:
        out = subprocess.check_output(["ifconfig", iface], text=True)
        m = re.search(r'ether\s+([0-9a-f:]+)', out)
        if m:
            return bytes.fromhex(m.group(1).replace(":", ""))
    except:
        pass
    return bytes.fromhex("606d3cc789fc")  # fallback

IFACE = detect_interface()
SRC_MAC = get_mac(IFACE)

BIOCSETIF    = 0x8020426c
BIOCIMMEDIATE = 0x80044270
BIOCGBLEN    = 0x40044266
BIOCSHDRCMPLT = 0x80044275

ALL_RESULTS = {}
LOG_LINES = []

# ═══════════════════════════════════════════════════════════
# LOGGING
# ═══════════════════════════════════════════════════════════
def log(msg):
    print(msg)
    LOG_LINES.append(msg)

# ═══════════════════════════════════════════════════════════
# BPF RAW SOCKET
# ═══════════════════════════════════════════════════════════
def open_bpf():
    for i in range(256):
        try:
            return os.open(f"/dev/bpf{i}", os.O_RDWR)
        except OSError:
            continue
    raise RuntimeError("Cannot open any /dev/bpfN device. Run as root.")

def setup_bpf(fd):
    fcntl.ioctl(fd, BIOCSETIF, struct.pack("16sH", IFACE.encode(), 0))
    fcntl.ioctl(fd, BIOCIMMEDIATE, struct.pack("I", 1))
    fcntl.ioctl(fd, BIOCSHDRCMPLT, struct.pack("I", 1))
    return struct.unpack("I", fcntl.ioctl(fd, BIOCGBLEN, struct.pack("I", 0)))[0]

# ═══════════════════════════════════════════════════════════
# CHECKSUMS
# ═══════════════════════════════════════════════════════════
def cksum(data):
    if len(data) % 2:
        data += b'\x00'
    s = 0
    for i in range(0, len(data), 2):
        s += (data[i] << 8) + data[i+1]
    s = (s >> 16) + (s & 0xffff)
    s += s >> 16
    return ~s & 0xffff

# ═══════════════════════════════════════════════════════════
# PACKET BUILDERS
# ═══════════════════════════════════════════════════════════
def make_eth(dst_mac, ethertype, payload):
    frame = dst_mac + SRC_MAC + struct.pack("!H", ethertype) + payload
    if len(frame) < 60:
        frame += b'\x00' * (60 - len(frame))
    return frame

def make_eth_ip(dst_mac, ip_payload):
    return make_eth(dst_mac, 0x0800, ip_payload)

def make_ip(proto, payload, src_ip=SRC_IP, dst_ip=DST_IP):
    length = 20 + len(payload)
    ident = random.randint(0, 65535)
    hdr = bytearray(20)
    struct.pack_into("!BBHHHBBH4s4s", hdr, 0,
                     0x45, 0, length, ident, 0x4000, 64, proto, 0, src_ip, dst_ip)
    struct.pack_into("!H", hdr, 10, cksum(bytes(hdr)))
    return bytes(hdr) + payload

def make_udp(src_port, dst_port, payload, src_ip=SRC_IP, dst_ip=DST_IP):
    length = 8 + len(payload)
    udp_hdr = struct.pack("!HHHH", src_port, dst_port, length, 0) + payload
    return make_ip(17, udp_hdr, src_ip, dst_ip)

def make_tcp_syn(src_port, dst_port, src_ip=SRC_IP, dst_ip=DST_IP):
    seq = random.randint(100000, 999999)
    # 24 bytes: 20 hdr + 4 MSS option
    data_off = 6  # 6 * 4 = 24 bytes
    flags = 0x02  # SYN
    mss_opt = struct.pack("!BBH", 2, 4, 1460)
    tcp_hdr = bytearray(struct.pack("!HHIIHHHH",
        src_port, dst_port, seq, 0, (data_off << 12) | flags, 65535, 0, 0))
    tcp_hdr += mss_opt
    # checksum
    pseudo = src_ip + dst_ip + struct.pack("!BxH", 6, len(tcp_hdr))
    struct.pack_into("!H", tcp_hdr, 16, cksum(pseudo + bytes(tcp_hdr)))
    return make_ip(6, bytes(tcp_hdr), src_ip, dst_ip)

def make_icmp_echo(ident=0x1234, seq=1, src_ip=SRC_IP, dst_ip=DST_IP):
    payload = b'ZEEKRSCAN' + b'\x00' * 23
    icmp = bytearray(struct.pack("!BBHHH", 8, 0, 0, ident, seq)) + payload
    struct.pack_into("!H", icmp, 2, cksum(bytes(icmp)))
    return make_ip(1, bytes(icmp), src_ip, dst_ip)

def make_arp_request(src_mac, src_ip_bytes, dst_ip_bytes):
    arp = (b'\xff\xff\xff\xff\xff\xff' + src_mac +
           struct.pack("!H", 0x0806) +
           struct.pack("!HHBBH", 1, 0x0800, 6, 4, 1) +
           src_mac + src_ip_bytes + b'\x00' * 6 + dst_ip_bytes)
    if len(arp) < 60:
        arp += b'\x00' * (60 - len(arp))
    return arp

def make_arp_unicast(dst_mac, src_mac, src_ip_bytes, dst_ip_bytes):
    arp = (dst_mac + src_mac +
           struct.pack("!H", 0x0806) +
           struct.pack("!HHBBH", 1, 0x0800, 6, 4, 1) +
           src_mac + src_ip_bytes + b'\x00' * 6 + dst_ip_bytes)
    if len(arp) < 60:
        arp += b'\x00' * (60 - len(arp))
    return arp

def make_vlan_arp(dst_mac, vlan_id, src_ip_bytes, dst_ip_bytes):
    frame = (dst_mac + SRC_MAC +
             struct.pack("!HH", 0x8100, vlan_id) +
             struct.pack("!H", 0x0806) +
             struct.pack("!HHBBH", 1, 0x0800, 6, 4, 1) +
             SRC_MAC + src_ip_bytes + b'\x00' * 6 + dst_ip_bytes)
    if len(frame) < 64:
        frame += b'\x00' * (64 - len(frame))
    return frame

def make_doip(msg_type, payload=b""):
    return struct.pack(">BBHI", 0x02, 0xFD, msg_type, len(payload)) + payload

# ═══════════════════════════════════════════════════════════
# SEND / RECEIVE
# ═══════════════════════════════════════════════════════════
def tx(fd, frame):
    try:
        os.write(fd, frame)
    except Exception as e:
        log(f"  [!] TX error: {e}")

def rx(fd, buflen, timeout=3):
    """Receive all packets within timeout, return list of raw Ethernet frames."""
    pkts = []
    end = time.time() + timeout
    while True:
        remaining = end - time.time()
        if remaining <= 0:
            break
        ready, _, _ = select.select([fd], [], [], min(remaining, 0.2))
        if not ready:
            continue
        try:
            raw = os.read(fd, buflen)
        except Exception:
            break
        offset = 0
        while offset + 18 <= len(raw):
            bpf_ts1, bpf_ts2, bpf_caplen, bpf_datalen, bpf_hdrlen = \
                struct.unpack("IIIIh", raw[offset:offset+18])
            pkt_start = offset + bpf_hdrlen
            pkt_end = pkt_start + bpf_caplen
            if pkt_end > len(raw):
                break
            pkt = raw[pkt_start:pkt_end]
            # Skip our own frames
            if len(pkt) >= 12 and pkt[6:12] != SRC_MAC:
                pkts.append(pkt)
            # BPF word-aligns
            offset = (pkt_end + 3) & ~3
            if offset <= pkt_start:
                break
    return pkts

def flush_rx(fd, buflen):
    """Drain any pending packets."""
    rx(fd, buflen, timeout=0.3)

# ═══════════════════════════════════════════════════════════
# PACKET PARSING
# ═══════════════════════════════════════════════════════════
def parse_eth(pkt):
    if len(pkt) < 14:
        return None
    dst = pkt[0:6]
    src = pkt[6:12]
    etype = struct.unpack("!H", pkt[12:14])[0]
    payload = pkt[14:]
    # Check for VLAN tag
    vlan = None
    if etype == 0x8100 and len(pkt) >= 18:
        vlan = struct.unpack("!H", pkt[14:16])[0] & 0x0FFF
        etype = struct.unpack("!H", pkt[16:18])[0]
        payload = pkt[18:]
    return {"dst": dst, "src": src, "etype": etype, "vlan": vlan,
            "payload": payload, "is_to_us": dst == SRC_MAC,
            "is_broadcast": dst == b'\xff\xff\xff\xff\xff\xff'}

def parse_ip(data):
    if len(data) < 20:
        return None
    ihl = (data[0] & 0x0F) * 4
    proto = data[9]
    src = socket.inet_ntoa(data[12:16])
    dst = socket.inet_ntoa(data[16:20])
    payload = data[ihl:]
    return {"proto": proto, "src": src, "dst": dst, "payload": payload}

def parse_arp(data):
    if len(data) < 28:
        return None
    op = struct.unpack("!H", data[6:8])[0]
    sender_mac = data[8:14]
    sender_ip = socket.inet_ntoa(data[14:18])
    target_mac = data[18:24]
    target_ip = socket.inet_ntoa(data[24:28])
    return {"op": op, "sender_mac": sender_mac.hex(":"), "sender_ip": sender_ip,
            "target_mac": target_mac.hex(":"), "target_ip": target_ip}

def parse_udp(data):
    if len(data) < 8:
        return None
    sp, dp, length = struct.unpack("!HHH", data[0:6])
    payload = data[8:]
    return {"sport": sp, "dport": dp, "payload": payload}

def parse_tcp(data):
    if len(data) < 20:
        return None
    sp, dp, seq, ack = struct.unpack("!HHII", data[0:12])
    offset_flags = struct.unpack("!H", data[12:14])[0]
    data_off = ((offset_flags >> 12) & 0xF) * 4
    flags = offset_flags & 0x3F
    payload = data[data_off:] if data_off <= len(data) else b""
    flag_str = ""
    if flags & 0x02: flag_str += "S"
    if flags & 0x10: flag_str += "A"
    if flags & 0x01: flag_str += "F"
    if flags & 0x04: flag_str += "R"
    if flags & 0x08: flag_str += "P"
    return {"sport": sp, "dport": dp, "seq": seq, "ack": ack,
            "flags": flags, "flags_str": flag_str, "payload": payload}

def parse_doip(data):
    if len(data) < 8:
        return None
    ver, inv, msg_type, length = struct.unpack(">BBHI", data[:8])
    if ver != 0x02 or inv != 0xFD:
        return None
    return {"type": msg_type, "length": length, "payload": data[8:8+length]}

# ═══════════════════════════════════════════════════════════
# ANALYSIS HELPERS
# ═══════════════════════════════════════════════════════════
def analyze_packets(pkts, tag=""):
    """Parse all packets and categorize them."""
    findings = []
    for pkt in pkts:
        eth = parse_eth(pkt)
        if not eth:
            continue
        entry = {"eth_src": eth["src"].hex(":"), "to_us": eth["is_to_us"],
                 "vlan": eth["vlan"]}

        if eth["etype"] == 0x0806:
            arp = parse_arp(eth["payload"])
            if arp:
                entry["type"] = "ARP"
                entry["arp"] = arp
                findings.append(entry)

        elif eth["etype"] == 0x0800:
            ip = parse_ip(eth["payload"])
            if not ip:
                continue
            entry["ip_src"] = ip["src"]
            entry["ip_dst"] = ip["dst"]

            if ip["proto"] == 17:
                udp = parse_udp(ip["payload"])
                if udp:
                    entry["type"] = "UDP"
                    entry["sport"] = udp["sport"]
                    entry["dport"] = udp["dport"]
                    entry["udp_len"] = len(udp["payload"])
                    # Try DoIP parse
                    doip = parse_doip(udp["payload"])
                    if doip:
                        entry["doip_type"] = doip["type"]
                        entry["doip_payload"] = doip["payload"].hex()
                    else:
                        entry["raw"] = udp["payload"][:64].hex()
                    findings.append(entry)

            elif ip["proto"] == 6:
                tcp = parse_tcp(ip["payload"])
                if tcp:
                    entry["type"] = "TCP"
                    entry["sport"] = tcp["sport"]
                    entry["dport"] = tcp["dport"]
                    entry["tcp_flags"] = tcp["flags_str"]
                    if tcp["payload"]:
                        entry["tcp_data"] = tcp["payload"][:64].hex()
                    findings.append(entry)

            elif ip["proto"] == 1:
                entry["type"] = "ICMP"
                if len(ip["payload"]) >= 2:
                    entry["icmp_type"] = ip["payload"][0]
                    entry["icmp_code"] = ip["payload"][1]
                findings.append(entry)

        elif eth["etype"] not in (0x0800, 0x0806, 0x86DD):
            entry["type"] = "OTHER"
            entry["etype"] = f"0x{eth['etype']:04x}"
            entry["raw"] = eth["payload"][:32].hex()
            findings.append(entry)

    return findings

# ═══════════════════════════════════════════════════════════
# TEST 1: PASSIVE LISTEN
# ═══════════════════════════════════════════════════════════
def test_passive_listen(fd, buflen):
    log("\n" + "="*60)
    log("[1/15] PASSIVE LISTEN (5s) — what does the car broadcast?")
    log("="*60)
    flush_rx(fd, buflen)
    pkts = rx(fd, buflen, timeout=5)
    findings = analyze_packets(pkts)
    unique = {}
    for f in findings:
        key = f"{f.get('type','?')}_{f.get('ip_src','?')}_{f.get('sport','?')}_{f.get('doip_type','')}"
        if key not in unique:
            unique[key] = f
            log(f"  {f}")
    ALL_RESULTS["passive"] = list(unique.values())
    log(f"  Total unique: {len(unique)}")

# ═══════════════════════════════════════════════════════════
# TEST 2: ARP
# ═══════════════════════════════════════════════════════════
def test_arp(fd, buflen):
    log("\n" + "="*60)
    log("[2/15] ARP — bidirectional link check")
    log("="*60)
    flush_rx(fd, buflen)
    tx(fd, make_arp_request(SRC_MAC, SRC_IP, DST_IP))
    tx(fd, make_arp_unicast(DST_MAC, SRC_MAC, SRC_IP, DST_IP))
    pkts = rx(fd, buflen, timeout=2)
    findings = analyze_packets(pkts)
    ok = False
    for f in findings:
        if f.get("type") == "ARP" and f["arp"]["op"] == 2 and f.get("to_us"):
            log(f"  [+] ARP REPLY: {f['arp']['sender_ip']} at {f['arp']['sender_mac']}")
            ok = True
    if not ok:
        log("  [-] No ARP reply — link may be unidirectional")
    ALL_RESULTS["arp_ok"] = ok
    return ok

# ═══════════════════════════════════════════════════════════
# TEST 3: ARP SCAN /24 + other subnets
# ═══════════════════════════════════════════════════════════
def test_arp_scan(fd, buflen):
    log("\n" + "="*60)
    log("[3/15] ARP SCAN — find all hosts on link")
    log("="*60)
    flush_rx(fd, buflen)

    # Full /24 on 169.254.19.x
    for i in range(1, 255):
        if i == 2: continue
        tx(fd, make_arp_request(SRC_MAC, SRC_IP, socket.inet_aton(f"169.254.19.{i}")))
        time.sleep(0.003)

    # Other link-local subnets
    for sub in range(0, 256, 5):
        for host in [1, 2, 3, 100, 254]:
            tx(fd, make_arp_request(SRC_MAC, SRC_IP, socket.inet_aton(f"169.254.{sub}.{host}")))
        time.sleep(0.003)

    # Known car subnets
    for net, hosts in [
        ("192.168.1", [1,2,3,4,5,10,100,254]),
        ("198.18.32", [1,2,3,15,17,18,100]),
        ("198.18.34", [1,15,100]),
        ("198.18.35", [1,161]),
        ("198.18.36", [1,3]),
        ("198.99.34", [1,15]),
        ("198.99.36", [1,3]),
        ("10.1.2", [1,6]),
        ("10.1.3", [1,6]),
    ]:
        for h in hosts:
            ip_s = f"{net}.{h}"
            tx(fd, make_arp_request(SRC_MAC, socket.inet_aton(SRC_IP_S), socket.inet_aton(ip_s)))
        time.sleep(0.003)

    pkts = rx(fd, buflen, timeout=6)
    findings = analyze_packets(pkts)
    hosts = []
    for f in findings:
        if f.get("type") == "ARP":
            a = f["arp"]
            if a["op"] == 2:
                log(f"  [+] HOST: {a['sender_ip']} MAC={a['sender_mac']}")
                hosts.append({"ip": a["sender_ip"], "mac": a["sender_mac"]})
            elif a["op"] == 1 and a["sender_ip"] != SRC_IP_S:
                log(f"  [i] ARP REQ from: {a['sender_ip']} MAC={a['sender_mac']}")
                hosts.append({"ip": a["sender_ip"], "mac": a["sender_mac"], "seen_as": "request"})
    ALL_RESULTS["hosts"] = hosts
    return hosts

# ═══════════════════════════════════════════════════════════
# TEST 4: ICMP PING
# ═══════════════════════════════════════════════════════════
def test_icmp(fd, buflen):
    log("\n" + "="*60)
    log("[4/15] ICMP PING")
    log("="*60)
    flush_rx(fd, buflen)
    tx(fd, make_eth_ip(DST_MAC, make_icmp_echo()))
    pkts = rx(fd, buflen, timeout=3)
    findings = analyze_packets(pkts)
    for f in findings:
        if f.get("type") == "ICMP":
            log(f"  [+] ICMP type={f['icmp_type']} code={f['icmp_code']} from {f['ip_src']}")
            ALL_RESULTS["icmp"] = f
            return True
    log("  [-] No ICMP reply")
    return False

# ═══════════════════════════════════════════════════════════
# TEST 5: DoIP UDP — all message types
# ═══════════════════════════════════════════════════════════
def test_doip_udp(fd, buflen):
    log("\n" + "="*60)
    log("[5/15] DoIP UDP — all standard requests")
    log("="*60)
    flush_rx(fd, buflen)

    requests = [
        (0x0001, b"",                       "VehicleIdentificationRequest"),
        (0x0002, DST_MAC,                   "VehicleIDRequestWithEID"),
        (0x0003, b"XXXXXXXXXXXXXXXXX",      "VehicleIDRequestWithVIN"),
        (0x4001, b"",                       "DoIPEntityStatusRequest"),
        (0x4003, b"",                       "DiagPowerModeInfoRequest"),
    ]

    for msg_type, payload, name in requests:
        doip = make_doip(msg_type, payload)
        # Unicast
        tx(fd, make_eth_ip(DST_MAC, make_udp(13400, 13400, doip)))
        # Broadcast
        bc_ip = make_udp(13400, 13400, doip, dst_ip=socket.inet_aton("255.255.255.255"))
        tx(fd, make_eth(b'\xff\xff\xff\xff\xff\xff', 0x0800, bc_ip))
        time.sleep(0.05)

    pkts = rx(fd, buflen, timeout=4)
    findings = analyze_packets(pkts)
    doip_types_seen = set()
    for f in findings:
        dt = f.get("doip_type")
        if dt is not None and dt not in doip_types_seen:
            doip_types_seen.add(dt)
            DOIP_NAMES = {0x0002: "VehicleIDResponse", 0x0004: "VehicleAnnouncement",
                          0x4002: "EntityStatusResponse", 0x4004: "PowerModeResponse",
                          0x0006: "RoutingActivationResponse"}
            name = DOIP_NAMES.get(dt, f"0x{dt:04x}")
            log(f"  [+] DoIP {name}: {f.get('doip_payload','')[:80]}")

            # Decode specific types
            dp = bytes.fromhex(f.get("doip_payload", ""))
            if dt == 0x4002 and len(dp) >= 7:
                log(f"       NodeType={dp[0]} MaxTCP={dp[1]} CurTCP={dp[2]} MaxData={struct.unpack('>I',dp[3:7])[0]}")
                ALL_RESULTS["entity_status"] = {"node": dp[0], "max_tcp": dp[1], "cur_tcp": dp[2]}
            elif dt == 0x4004 and dp:
                log(f"       PowerMode={dp[0]}")
                ALL_RESULTS["power_mode"] = dp[0]
            elif dt in (0x0002, 0x0004) and len(dp) >= 32:
                vin = dp[0:17].decode("ascii", errors="replace")
                la = struct.unpack(">H", dp[17:19])[0]
                eid = dp[19:25].hex(":")
                gid = dp[25:31].hex(":")
                far = dp[31] if len(dp) > 31 else -1
                log(f"       VIN={vin} LA=0x{la:04X} EID={eid} GID={gid} FurtherAction={far}")
                ALL_RESULTS["vehicle"] = {"vin": vin, "logical_addr": f"0x{la:04X}", "eid": eid, "gid": gid}

            ALL_RESULTS[f"doip_{name}"] = f.get("doip_payload", "")

# ═══════════════════════════════════════════════════════════
# TEST 6: DoIP UDP Diagnostics (UDS over UDP)
# ═══════════════════════════════════════════════════════════
def test_doip_udp_diag(fd, buflen):
    log("\n" + "="*60)
    log("[6/15] UDS OVER UDP DoIP — diagnostic messages")
    log("="*60)
    flush_rx(fd, buflen)

    targets = [0x1001, 0x0001, 0x0010, 0x0017, 0x0018, 0x00FF, 0x0701, 0x0710, 0x7DF,
               0x1F01, 0x1F40, 0x0E80]

    for target in targets:
        for uds in [bytes([0x3E, 0x00]),                    # TesterPresent
                    bytes([0x22, 0xF1, 0x90]),              # ReadDID VIN
                    bytes([0x10, 0x01]),                     # DiagSession default
                    bytes([0x19, 0x02, 0xFF, 0x00])]:       # ReadDTCByStatus
            doip_payload = struct.pack(">HH", 0x0E80, target) + uds
            doip = make_doip(0x8001, doip_payload)
            tx(fd, make_eth_ip(DST_MAC, make_udp(13400, 13400, doip)))
            time.sleep(0.01)

    pkts = rx(fd, buflen, timeout=4)
    findings = analyze_packets(pkts)
    for f in findings:
        dt = f.get("doip_type")
        if dt == 0x8001:
            dp = bytes.fromhex(f.get("doip_payload", ""))
            if len(dp) >= 4:
                uds_resp = dp[4:]
                log(f"  [+] UDS RESPONSE! src=0x{struct.unpack('>H',dp[0:2])[0]:04X} -> 0x{struct.unpack('>H',dp[2:4])[0]:04X} data={uds_resp.hex()}")
                ALL_RESULTS["udp_uds_response"] = uds_resp.hex()
        elif dt == 0x8003:
            dp = bytes.fromhex(f.get("doip_payload", ""))
            nack = dp[0] if dp else 0xFF
            NACK = {0x02:"invalid_SA", 0x03:"unknown_TA", 0x04:"too_large",
                    0x05:"out_of_memory", 0x06:"target_unreachable", 0x08:"transport_error"}
            log(f"  [i] NACK: 0x{nack:02x} ({NACK.get(nack,'?')})")
            ALL_RESULTS.setdefault("doip_nacks", []).append(nack)
        elif dt is not None and dt not in (0x0004,):
            log(f"  [i] DoIP type=0x{dt:04x} payload={f.get('doip_payload','')[:60]}")

# ═══════════════════════════════════════════════════════════
# TEST 7: DoIP Routing Activation variants
# ═══════════════════════════════════════════════════════════
def test_doip_routing(fd, buflen):
    log("\n" + "="*60)
    log("[7/15] DoIP ROUTING ACTIVATION (UDP) — all variants")
    log("="*60)
    flush_rx(fd, buflen)

    for act_type in [0x00, 0x01, 0x02, 0xE0, 0xE1]:
        for tester in [0x0E80, 0x0E00, 0x0F00, 0x0001, 0x0010, 0x1001, 0xFFFF]:
            payload = struct.pack(">HBI", tester, act_type, 0x00000000)
            doip = make_doip(0x0005, payload)
            tx(fd, make_eth_ip(DST_MAC, make_udp(13400, 13400, doip)))
            time.sleep(0.005)

    pkts = rx(fd, buflen, timeout=3)
    findings = analyze_packets(pkts)
    for f in findings:
        dt = f.get("doip_type")
        if dt == 0x0006:
            log(f"  [+] ROUTING ACTIVATION RESPONSE: {f.get('doip_payload','')}")
            ALL_RESULTS["routing_activation"] = f.get("doip_payload", "")
        elif dt is not None and dt not in (0x0004,):
            log(f"  [i] DoIP type=0x{dt:04x}: {f.get('doip_payload','')[:60]}")

# ═══════════════════════════════════════════════════════════
# TEST 8: TCP PORT SCAN
# ═══════════════════════════════════════════════════════════
def test_tcp_scan(fd, buflen):
    log("\n" + "="*60)
    log("[8/15] TCP PORT SCAN — SYN to 100+ ports")
    log("="*60)
    flush_rx(fd, buflen)

    ports = sorted(set([
        13400, 13401, 13402, 80, 443, 8080, 8443, 22, 23, 21, 25, 53,
        110, 143, 502, 503, 1883, 1884, 3490, 30490, 30491,
        56000, 56500, 58097, 58100, 9100, 9200, 4840, 48400,
        161, 162, 5060, 8000, 8888, 2000, 2001, 3000, 3001,
        5000, 5555, 6000, 6666, 7000, 7070, 10000, 10001,
        20000, 50000, 50001, 60000, 554, 1234, 4444, 5432,
        6379, 8008, 8081, 8082, 9000, 9090, 9999, 11000,
        12345, 15000, 20001, 30000, 40000, 49152, 49153,
        # Automotive specific
        3480, 3481, 6801, 51234, 61000, 62000,
    ]))

    for port in ports:
        tx(fd, make_eth_ip(DST_MAC, make_tcp_syn(random.randint(40000, 60000), port)))
        time.sleep(0.005)

    pkts = rx(fd, buflen, timeout=6)
    findings = analyze_packets(pkts)
    open_ports = []
    closed_ports = []
    for f in findings:
        if f.get("type") == "TCP":
            fl = f.get("tcp_flags", "")
            port = f["sport"]
            if "S" in fl and "A" in fl:
                log(f"  [+] PORT {port} OPEN (SYN-ACK)!")
                open_ports.append(port)
            elif "R" in fl:
                closed_ports.append(port)
        elif f.get("type") == "ICMP":
            log(f"  [i] ICMP type={f.get('icmp_type')} code={f.get('icmp_code')} from {f.get('ip_src')}")

    if open_ports:
        log(f"  OPEN: {open_ports}")
    if closed_ports:
        log(f"  CLOSED (RST): {closed_ports[:20]}")
    if not open_ports and not closed_ports:
        log("  [-] All filtered (no response)")
    ALL_RESULTS["tcp_open"] = open_ports
    ALL_RESULTS["tcp_closed"] = closed_ports

# ═══════════════════════════════════════════════════════════
# TEST 9: UDP PORT SCAN
# ═══════════════════════════════════════════════════════════
def test_udp_scan(fd, buflen):
    log("\n" + "="*60)
    log("[9/15] UDP PORT SCAN")
    log("="*60)
    flush_rx(fd, buflen)

    probes = {
        53:    b'\xAA\xBB\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00\x03www\x06google\x03com\x00\x00\x01\x00\x01',
        67:    b'\x01\x01\x06\x00' + b'\x00'*28,
        69:    b'\x00\x01test\x00octet\x00',
        123:   b'\x1b' + b'\x00'*47,
        137:   b'\xAA\xBB\x00\x00\x00\x01\x00\x00\x00\x00\x00\x00\x20CKAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA\x00\x00\x21\x00\x01',
        161:   bytes.fromhex('302602010104067075626c6963a019020400000000020100020100300b300906052b060102010500'),
        1900:  b'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\nST: ssdp:all\r\nMX: 1\r\n\r\n',
        5353:  b'\x00\x00\x00\x00\x00\x01\x00\x00\x00\x00\x00\x00\x09_services\x07_dns-sd\x04_udp\x05local\x00\x00\x0c\x00\x01',
    }

    ports = sorted(set([
        53, 67, 68, 69, 123, 137, 138, 161, 162, 500, 514, 520,
        1883, 1900, 2049, 3490, 3702, 4500, 5060, 5353, 5683,
        6801, 8125, 13400, 13401, 30490, 30491, 33434,
        47808, 51234, 56000, 56500, 58097, 58100,
    ]))

    for port in ports:
        probe = probes.get(port, b'\x00\x00\x00\x00')
        tx(fd, make_eth_ip(DST_MAC, make_udp(random.randint(40000,60000), port, probe)))
        time.sleep(0.01)

    pkts = rx(fd, buflen, timeout=5)
    findings = analyze_packets(pkts)
    responding = []
    for f in findings:
        if f.get("type") == "UDP" and f.get("to_us"):
            sp = f["sport"]
            if not (sp == 13400 and f["dport"] == 13400):  # skip known DoIP broadcast
                log(f"  [+] UDP {f['ip_src']}:{sp} -> :{f['dport']} len={f['udp_len']} data={f.get('raw','')[:40]}")
                responding.append({"port": sp, "from": f["ip_src"]})
        elif f.get("type") == "ICMP" and f.get("icmp_type") == 3 and f.get("icmp_code") == 3:
            pass  # port unreachable — normal

    ALL_RESULTS["udp_responding"] = responding

# ═══════════════════════════════════════════════════════════
# TEST 10: VLAN TAGGED FRAMES
# ═══════════════════════════════════════════════════════════
def test_vlan(fd, buflen):
    log("\n" + "="*60)
    log("[10/15] VLAN TAGGED FRAMES — 802.1Q")
    log("="*60)
    flush_rx(fd, buflen)

    vlans = [0, 1, 2, 3, 4, 5, 6, 7, 10, 11, 20, 50, 99, 100, 200, 300, 400, 500, 1000, 4094]
    for vid in vlans:
        # ARP via VLAN
        tx(fd, make_vlan_arp(b'\xff\xff\xff\xff\xff\xff', vid, SRC_IP, DST_IP))
        tx(fd, make_vlan_arp(DST_MAC, vid, SRC_IP, DST_IP))
        time.sleep(0.01)

    pkts = rx(fd, buflen, timeout=4)
    findings = analyze_packets(pkts)
    for f in findings:
        if f.get("vlan") is not None:
            log(f"  [+] VLAN {f['vlan']} response: {f}")
            ALL_RESULTS.setdefault("vlan_responses", []).append(f)
        elif f.get("type") == "ARP" and f["arp"]["op"] == 2 and f.get("to_us"):
            log(f"  [+] ARP reply (untagged): {f['arp']['sender_ip']}")

# ═══════════════════════════════════════════════════════════
# TEST 11: RAW UDS / CUSTOM PROTOCOLS OVER UDP
# ═══════════════════════════════════════════════════════════
def test_raw_protocols(fd, buflen):
    log("\n" + "="*60)
    log("[11/15] RAW PROTOCOLS — UDS, SOME/IP, XCP, custom")
    log("="*60)
    flush_rx(fd, buflen)

    # Raw UDS without DoIP framing
    uds_cmds = [
        bytes([0x3E, 0x00]),                # TesterPresent
        bytes([0x10, 0x01]),                # DiagSession default
        bytes([0x10, 0x03]),                # DiagSession extended
        bytes([0x22, 0xF1, 0x90]),          # ReadDID VIN
        bytes([0x22, 0xF1, 0x86]),          # ReadDID ActiveSession
        bytes([0x22, 0xF1, 0xB0]),          # ReadDID Language
    ]

    # SOME/IP Service Discovery
    someip_sd = struct.pack(">BBHI", 0xFF, 0xFF, 0x8100, 12) + b'\x00' * 12

    # XCP connect
    xcp_connect = bytes([0xFF, 0x00])

    # Try various ports with various protocols
    test_ports = [13400, 13401, 6801, 8989, 30490, 51234, 56000, 3490, 502, 2000, 5000, 8080]

    for port in test_ports:
        for cmd in uds_cmds:
            tx(fd, make_eth_ip(DST_MAC, make_udp(random.randint(40000,60000), port, cmd)))
        # SOME/IP SD
        tx(fd, make_eth_ip(DST_MAC, make_udp(random.randint(40000,60000), port, someip_sd)))
        # XCP
        tx(fd, make_eth_ip(DST_MAC, make_udp(random.randint(40000,60000), port, xcp_connect)))
        time.sleep(0.01)

    # SOME/IP SD multicast
    someip_sd_mc = make_udp(30490, 30490, someip_sd, dst_ip=socket.inet_aton("224.0.0.171"))
    tx(fd, make_eth(b'\x01\x00\x5e\x00\x00\xab', 0x0800, someip_sd_mc))

    pkts = rx(fd, buflen, timeout=5)
    findings = analyze_packets(pkts)
    for f in findings:
        if f.get("type") == "UDP" and f.get("to_us"):
            sp = f["sport"]
            if not (sp == 13400 and f.get("dport") == 13400):
                log(f"  [+] Response from :{sp} len={f['udp_len']}: {f.get('raw','')[:60]}")
                ALL_RESULTS.setdefault("raw_responses", []).append(f)

# ═══════════════════════════════════════════════════════════
# TEST 12: DIFFERENT SOURCE IPs
# ═══════════════════════════════════════════════════════════
def test_doip_tcp_proper(fd, buflen):
    """Proper DoIP TCP connection sequence as ZDS would do it."""
    log("\n" + "="*60)
    log("[12/15] PROPER DoIP TCP — ZDS-style sequence")
    log("="*60)
    flush_rx(fd, buflen)

    # Step 1: Ensure gateway has our MAC via ARP
    log("  Step 1: ARP — populate gateway's ARP cache")
    tx(fd, make_arp_request(SRC_MAC, SRC_IP, DST_IP))
    time.sleep(0.5)
    # Also send gratuitous ARP (announce our IP)
    garp = (b'\xff\xff\xff\xff\xff\xff' + SRC_MAC + struct.pack("!H", 0x0806) +
            struct.pack("!HHBBH", 1, 0x0800, 6, 4, 1) +
            SRC_MAC + SRC_IP + SRC_MAC + SRC_IP)  # gratuitous: sender=target
    tx(fd, garp.ljust(60, b'\x00'))
    time.sleep(0.3)
    # Read and discard
    rx(fd, buflen, timeout=1)

    # Step 2: Send DoIP Vehicle Identification Request via UDP (wakes up the gateway)
    log("  Step 2: UDP Vehicle Identification Request")
    doip_vid = make_doip(0x0001, b"")
    tx(fd, make_eth_ip(DST_MAC, make_udp(13400, 13400, doip_vid)))
    tx(fd, make_eth(b'\xff\xff\xff\xff\xff\xff', 0x0800,
         make_udp(13400, 13400, doip_vid, dst_ip=socket.inet_aton("255.255.255.255"))))
    time.sleep(1)

    # Read Vehicle Announcement / Response
    pkts = rx(fd, buflen, timeout=2)
    got_announcement = False
    for pkt in pkts:
        eth = parse_eth(pkt)
        if eth and eth["etype"] == 0x0800:
            ip = parse_ip(eth["payload"])
            if ip and ip["proto"] == 17:
                udp = parse_udp(ip["payload"])
                if udp and udp["sport"] == 13400:
                    doip = parse_doip(udp["payload"])
                    if doip and doip["type"] in (0x0002, 0x0004):
                        got_announcement = True
                        log(f"  Got Vehicle ID/Announcement")

    if not got_announcement:
        log("  [-] No Vehicle Announcement received")

    # Step 3: Wait for gateway to potentially ARP for us
    log("  Step 3: Wait 2s for gateway ARP...")
    pkts2 = rx(fd, buflen, timeout=2)
    for pkt in pkts2:
        eth = parse_eth(pkt)
        if eth and eth["etype"] == 0x0806:
            arp = parse_arp(eth["payload"])
            if arp and arp["op"] == 1 and arp["target_ip"] == SRC_IP_S:
                log(f"  [+] Gateway is ARP-ing for US! Sending reply...")
                # Send ARP reply
                arp_reply = (DST_MAC + SRC_MAC + struct.pack("!H", 0x0806) +
                             struct.pack("!HHBBH", 1, 0x0800, 6, 4, 2) +  # op=2 reply
                             SRC_MAC + SRC_IP + DST_MAC + DST_IP)
                tx(fd, arp_reply.ljust(60, b'\x00'))
                time.sleep(0.5)
                ALL_RESULTS["gateway_arped_for_us"] = True

    # Step 4: TCP SYN — try multiple times with different source ports
    log("  Step 4: TCP SYN attempts to port 13400")

    # Try source ports that ZDS might use
    src_ports = [13400, 49152, 49153, 49154, 0x0E80, 1024, 5555, 6666,
                 random.randint(49152, 65535), random.randint(49152, 65535),
                 random.randint(49152, 65535)]

    for attempt, sport in enumerate(src_ports):
        flush_rx(fd, buflen)

        # Send ARP reply proactively (in case gateway asked while we were busy)
        arp_reply = (DST_MAC + SRC_MAC + struct.pack("!H", 0x0806) +
                     struct.pack("!HHBBH", 1, 0x0800, 6, 4, 2) +
                     SRC_MAC + SRC_IP + DST_MAC + DST_IP)
        tx(fd, arp_reply.ljust(60, b'\x00'))
        time.sleep(0.1)

        # TCP SYN
        tx(fd, make_eth_ip(DST_MAC, make_tcp_syn(sport, 13400)))
        time.sleep(0.05)

        # Check for SYN-ACK (short wait)
        pkts = rx(fd, buflen, timeout=2)

        for pkt in pkts:
            eth = parse_eth(pkt)
            if not eth or eth["etype"] != 0x0800:
                # Check if gateway sent ARP for us
                if eth and eth["etype"] == 0x0806:
                    arp = parse_arp(eth["payload"])
                    if arp and arp["op"] == 1 and arp["target_ip"] == SRC_IP_S:
                        log(f"  [!] Gateway ARP-ing for us during TCP! Replying...")
                        tx(fd, arp_reply.ljust(60, b'\x00'))
                        ALL_RESULTS["gateway_arped_during_tcp"] = True
                continue
            ip = parse_ip(eth["payload"])
            if not ip or ip["proto"] != 6:
                if ip and ip["proto"] == 1:
                    icmp_t = ip["payload"][0] if ip["payload"] else -1
                    icmp_c = ip["payload"][1] if len(ip["payload"]) > 1 else -1
                    log(f"  [i] ICMP type={icmp_t} code={icmp_c}")
                continue
            tcp = parse_tcp(ip["payload"])
            if tcp:
                if "S" in tcp["flags_str"] and "A" in tcp["flags_str"]:
                    log(f"  [+] SYN-ACK on src_port {sport}! PORT 13400 OPEN!")
                    ALL_RESULTS["tcp_13400_open"] = True
                    ALL_RESULTS["tcp_working_src_port"] = sport

                    # Complete handshake — send ACK
                    my_seq = tcp["ack"]
                    srv_seq = tcp["seq"] + 1
                    ack_tcp = bytearray(struct.pack("!HHIIHHHH",
                        sport, 13400, my_seq, srv_seq, (5<<12)|0x10, 65535, 0, 0))
                    pseudo = SRC_IP + DST_IP + struct.pack("!BxH", 6, len(ack_tcp))
                    struct.pack_into("!H", ack_tcp, 16, cksum(pseudo + bytes(ack_tcp)))
                    tx(fd, make_eth_ip(DST_MAC, make_ip(6, bytes(ack_tcp))))
                    log(f"  [+] TCP CONNECTED! Sending DoIP Routing Activation...")

                    # Send DoIP Routing Activation Request
                    doip_ra = make_doip(0x0005, struct.pack(">HBI", 0x0E80, 0x00, 0))
                    ra_tcp = bytearray(struct.pack("!HHIIHHHH",
                        sport, 13400, my_seq, srv_seq, (5<<12)|0x18, 65535, 0, 0))  # PSH+ACK
                    ra_tcp += doip_ra
                    pseudo2 = SRC_IP + DST_IP + struct.pack("!BxH", 6, len(ra_tcp))
                    struct.pack_into("!H", ra_tcp, 16, cksum(pseudo2 + bytes(ra_tcp)))
                    tx(fd, make_eth_ip(DST_MAC, make_ip(6, bytes(ra_tcp))))

                    # Read response
                    time.sleep(0.5)
                    resp_pkts = rx(fd, buflen, timeout=3)
                    for rp in resp_pkts:
                        re = parse_eth(rp)
                        if re and re["etype"] == 0x0800:
                            ri = parse_ip(re["payload"])
                            if ri and ri["proto"] == 6:
                                rt = parse_tcp(ri["payload"])
                                if rt and rt["payload"]:
                                    log(f"  [+] DoIP Response: {rt['payload'].hex()}")
                                    doip_r = parse_doip(rt["payload"])
                                    if doip_r:
                                        log(f"  [+] DoIP type=0x{doip_r['type']:04x} data={doip_r['payload'].hex()}")
                                        ALL_RESULTS["doip_tcp_response"] = doip_r["payload"].hex()
                                        if doip_r["type"] == 0x0006:
                                            code = doip_r["payload"][4] if len(doip_r["payload"]) > 4 else -1
                                            log(f"  [+] ROUTING ACTIVATION CODE: 0x{code:02x}")
                                            ALL_RESULTS["routing_code"] = code
                    return True

                elif "R" in tcp["flags_str"]:
                    log(f"  [i] RST from sport {sport}")

    log("  [-] No TCP SYN-ACK after all attempts")
    return False

def test_tcp_full_range(fd, buflen):
    """Blast TCP SYN to ALL ports 1-65535 in batches (fast)."""
    log("\n" + "="*60)
    log("[13/15] TCP FULL PORT SCAN — every port 1-1024 + high")
    log("="*60)
    flush_rx(fd, buflen)

    # Send gratuitous ARP first
    garp = (b'\xff\xff\xff\xff\xff\xff' + SRC_MAC + struct.pack("!H", 0x0806) +
            struct.pack("!HHBBH", 1, 0x0800, 6, 4, 1) +
            SRC_MAC + SRC_IP + SRC_MAC + SRC_IP)
    tx(fd, garp.ljust(60, b'\x00'))
    time.sleep(0.3)

    # All ports 1-1024
    for port in range(1, 1025):
        tx(fd, make_eth_ip(DST_MAC, make_tcp_syn(random.randint(40000,60000), port)))
        if port % 50 == 0:
            time.sleep(0.02)

    # High ports in steps
    for port in range(1025, 65536, 7):
        tx(fd, make_eth_ip(DST_MAC, make_tcp_syn(random.randint(40000,60000), port)))
        if port % 200 == 0:
            time.sleep(0.01)

    pkts = rx(fd, buflen, timeout=8)
    findings = analyze_packets(pkts)
    open_ports = []
    rst_ports = []
    for f in findings:
        if f.get("type") == "TCP":
            if "S" in f.get("tcp_flags","") and "A" in f.get("tcp_flags",""):
                log(f"  [+] PORT {f['sport']} OPEN!")
                open_ports.append(f["sport"])
            elif "R" in f.get("tcp_flags",""):
                rst_ports.append(f["sport"])
    if open_ports:
        ALL_RESULTS["full_scan_open"] = open_ports
    if rst_ports:
        log(f"  RST ports: {rst_ports[:30]}")
        ALL_RESULTS["full_scan_rst"] = rst_ports
    if not open_ports:
        log("  [-] No open ports found in full scan")

def test_other_src_ips(fd, buflen):
    log("\n" + "="*60)
    log("[14/15] DIFFERENT SOURCE IPs — maybe gateway filters by IP")
    log("="*60)
    flush_rx(fd, buflen)

    src_ips = [
        "169.254.19.1",   # same as gateway (spoof)
        "169.254.19.3",
        "169.254.19.10",
        "192.168.1.100",
        "198.18.34.100",
        "198.18.32.100",
        "198.99.34.100",
        "10.1.2.100",
        "172.16.0.100",
    ]

    doip_req = make_doip(0x0001, b"")  # Vehicle ID Request

    for ip_s in src_ips:
        src = socket.inet_aton(ip_s)
        pkt = make_udp(13400, 13400, doip_req, dst_ip=DST_IP, src_ip=src)
        tx(fd, make_eth_ip(DST_MAC, pkt))
        # Also try TCP SYN
        tx(fd, make_eth_ip(DST_MAC, make_tcp_syn(13400, 13400, dst_ip=DST_IP, src_ip=src)))
        time.sleep(0.02)

    pkts = rx(fd, buflen, timeout=5)
    findings = analyze_packets(pkts)
    for f in findings:
        if f.get("to_us"):
            log(f"  [+] Response to us: {f}")
            ALL_RESULTS.setdefault("spoofed_ip_responses", []).append(f)
        elif f.get("type") == "TCP" and "SA" in f.get("tcp_flags", ""):
            log(f"  [+] TCP SYN-ACK on port {f['sport']}!")
            ALL_RESULTS.setdefault("spoofed_tcp_open", []).append(f["sport"])
        elif f.get("type") == "ARP" and f.get("arp", {}).get("op") == 1:
            # Gateway asking for our spoofed IP — means it WANTS to respond!
            log(f"  [+] Gateway ARP-ing for {f['arp']['target_ip']} — it wants to reply!")
            ALL_RESULTS.setdefault("gateway_wants", []).append(f["arp"]["target_ip"])

# ═══════════════════════════════════════════════════════════
# TEST 15: FULL UDS DIAGNOSTIC SESSION (kernel TCP socket)
# ═══════════════════════════════════════════════════════════
NRC_NAMES = {
    0x10: "generalReject", 0x11: "serviceNotSupported", 0x12: "subFunctionNotSupported",
    0x13: "incorrectMessageLength", 0x14: "responseTooLong", 0x22: "conditionsNotCorrect",
    0x24: "requestSequenceError", 0x25: "noResponseFromSubnet", 0x31: "requestOutOfRange",
    0x33: "securityAccessDenied", 0x35: "invalidKey", 0x36: "exceededAttempts",
    0x37: "requiredTimeDelay", 0x70: "uploadDownloadNotAccepted",
    0x78: "responsePending", 0x7E: "subFuncNotSupportedInSession",
    0x7F: "serviceNotSupportedInSession",
}

def doip_send_uds(sock, target, uds_data, timeout=3):
    """Send UDS via DoIP TCP and return UDS response bytes."""
    payload = struct.pack(">HH", 0x0E80, target) + uds_data
    msg = struct.pack(">BBHI", 0x02, 0xFD, 0x8001, len(payload)) + payload
    sock.sendall(msg)

    old_to = sock.gettimeout()
    sock.settimeout(timeout)
    try:
        while True:
            resp = sock.recv(4096)
            if len(resp) < 8:
                return None
            ver, inv, mt, length = struct.unpack(">BBHI", resp[:8])
            pl = resp[8:8+length]
            if mt == 0x8002:  # ACK — wait for real response
                continue
            elif mt == 0x8001 and len(pl) >= 5:
                uds_resp = pl[4:]
                # Handle responsePending
                if len(uds_resp) >= 3 and uds_resp[0] == 0x7F and uds_resp[2] == 0x78:
                    continue
                return uds_resp
            elif mt == 0x8003:  # NACK
                return None
            else:
                return None
    except socket.timeout:
        return None
    finally:
        sock.settimeout(old_to)

def test_doip_uds_full(fd_unused, buflen_unused):
    """Full UDS diagnostic session via kernel TCP socket (needs VPN off or Pin 8)."""
    log("\n" + "="*60)
    log("[15/15] FULL UDS DIAGNOSTIC SESSION — DoIP TCP")
    log("="*60)

    # Try kernel TCP socket to DoIP gateway
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(5)
    try:
        log(f"  Connecting TCP to {DST_IP_S}:13400...")
        sock.connect((DST_IP_S, 13400))
        log(f"  [+] TCP CONNECTED!")
    except Exception as e:
        log(f"  [-] TCP connect failed: {e}")
        log(f"  [-] Skipping UDS phase (need BMW ENET cable with Pin 8 + VPN off)")
        ALL_RESULTS["uds_tcp_connect"] = False
        return
    ALL_RESULTS["uds_tcp_connect"] = True

    # Routing Activation
    log(f"  Sending Routing Activation (tester=0x0E80, type=0x00)...")
    ra_payload = struct.pack(">HBI", 0x0E80, 0x00, 0x00000000)
    ra_msg = struct.pack(">BBHI", 0x02, 0xFD, 0x0005, len(ra_payload)) + ra_payload
    sock.sendall(ra_msg)

    try:
        resp = sock.recv(4096)
        mt = struct.unpack(">H", resp[2:4])[0] if len(resp) >= 4 else 0
        if mt == 0x0006 and len(resp) >= 13:
            code = resp[12]
            entity = struct.unpack(">H", resp[10:12])[0]
            status_names = {0x10: "ACTIVATED", 0x00: "denied", 0x01: "no_sockets",
                            0x02: "different_SA", 0x06: "need_auth"}
            log(f"  [+] Routing: entity=0x{entity:04X} status={status_names.get(code, f'0x{code:02x}')}")
            ALL_RESULTS["uds_routing"] = {"entity": f"0x{entity:04X}", "code": code}
            if code != 0x10:
                log(f"  [-] Routing activation failed, trying type=0xE0...")
                # Retry with centrally connected type
                ra2 = struct.pack(">HBI", 0x0E80, 0xE0, 0x00000000)
                sock.sendall(struct.pack(">BBHI", 0x02, 0xFD, 0x0005, len(ra2)) + ra2)
                resp2 = sock.recv(4096)
                if len(resp2) >= 13:
                    code2 = resp2[12]
                    log(f"  Retry type=0xE0: {status_names.get(code2, f'0x{code2:02x}')}")
                    if code2 != 0x10:
                        sock.close()
                        return
                else:
                    sock.close()
                    return
        else:
            log(f"  [-] Unexpected routing response: {resp.hex()}")
            sock.close()
            return
    except Exception as e:
        log(f"  [-] Routing activation error: {e}")
        sock.close()
        return

    # ── Scan ECUs via TesterPresent ──
    log(f"\n  === SCANNING ECUs (TesterPresent 0x3E) ===")
    ecu_addrs = (
        list(range(0x0001, 0x0030)) +   # Standard ECU range
        list(range(0x0100, 0x0110)) +    # Extended
        list(range(0x0700, 0x0730)) +    # Secondary range
        list(range(0x1001, 0x1030)) +    # Extended range
        list(range(0x1F00, 0x1F10)) +    # Gateway/broadcast
        [0x7DF]                          # Functional broadcast
    )

    found_ecus = []
    total = len(ecu_addrs)
    for i, addr in enumerate(ecu_addrs):
        sys.stdout.write(f"\r  Scanning 0x{addr:04X} ({i+1}/{total})...")
        sys.stdout.flush()
        resp = doip_send_uds(sock, addr, bytes([0x3E, 0x00]), timeout=1)
        if resp:
            if resp[0] == 0x7E:
                log(f"\n  [+] ECU 0x{addr:04X}: ALIVE (TesterPresent OK)")
                found_ecus.append(addr)
            elif resp[0] == 0x7F:
                nrc = resp[2] if len(resp) > 2 else 0
                log(f"\n  [+] ECU 0x{addr:04X}: NRC 0x{nrc:02X} ({NRC_NAMES.get(nrc, '?')})")
                found_ecus.append(addr)

    log(f"\n  Found {len(found_ecus)} ECU(s): {[f'0x{a:04X}' for a in found_ecus]}")
    ALL_RESULTS["uds_ecus"] = [f"0x{a:04X}" for a in found_ecus]

    # ── Read DIDs from each ECU ──
    dids = [
        (0xF186, "ActiveDiagSession"),
        (0xF187, "SparePartNumber"),
        (0xF188, "SoftwareNumber"),
        (0xF189, "SoftwareVersion"),
        (0xF18A, "SupplierID"),
        (0xF18B, "ManufDate"),
        (0xF18C, "SerialNumber"),
        (0xF190, "VIN"),
        (0xF191, "HardwareVersion"),
        (0xF192, "HWNumber"),
        (0xF193, "HWVersion"),
        (0xF194, "SWNumber"),
        (0xF195, "SWVersion"),
        (0xF197, "SystemName"),
        (0xF1A0, "ShortName"),
        (0xF1A2, "RegionConfig"),
        (0xF1B0, "LanguageConfig"),
        (0xF1C0, "ECUConfig"),
    ]

    for addr in found_ecus:
        log(f"\n  === ECU 0x{addr:04X} — Reading DIDs ===")
        ecu_info = {}
        for did, name in dids:
            resp = doip_send_uds(sock, addr, bytes([0x22, (did >> 8) & 0xFF, did & 0xFF]), timeout=2)
            if resp and resp[0] == 0x62 and len(resp) >= 3:
                data = resp[3:]
                try:
                    text = data.decode('utf-8', errors='replace').rstrip('\x00')
                    if all(32 <= b < 127 for b in data if b != 0):
                        log(f"    0x{did:04X} {name}: {text}")
                    else:
                        log(f"    0x{did:04X} {name}: {data.hex()} (str: {text})")
                except:
                    log(f"    0x{did:04X} {name}: {data.hex()}")
                ecu_info[f"0x{did:04X}_{name}"] = data.hex()
            elif resp and resp[0] == 0x7F:
                nrc = resp[2] if len(resp) > 2 else 0
                if nrc not in (0x31, 0x11, 0x7F):
                    log(f"    0x{did:04X} {name}: NRC 0x{nrc:02X} ({NRC_NAMES.get(nrc, '?')})")

        ALL_RESULTS[f"uds_ecu_0x{addr:04X}"] = ecu_info

        # If LanguageConfig or RegionConfig found — try extended session + write
        if any("LanguageConfig" in k or "RegionConfig" in k for k in ecu_info):
            log(f"\n  >>> Language/Region DID found on ECU 0x{addr:04X}!")
            log(f"  >>> Trying Extended Session + Write Language=11 (EN_US)")

            # Extended session
            resp_s = doip_send_uds(sock, addr, bytes([0x10, 0x03]))
            if resp_s and resp_s[0] == 0x50:
                log(f"    [+] Extended session ACTIVE")

                # Try write language DID 0xF1B0 = 11 (American English)
                resp_w = doip_send_uds(sock, addr, bytes([0x2E, 0xF1, 0xB0, 0x0B]))
                if resp_w and resp_w[0] == 0x6E:
                    log(f"    [+] WRITE SUCCESS! Language set to 11 (EN_US)")
                    ALL_RESULTS["language_write_success"] = f"0x{addr:04X}"
                elif resp_w and resp_w[0] == 0x7F:
                    nrc = resp_w[2] if len(resp_w) > 2 else 0
                    log(f"    [-] Write NRC: 0x{nrc:02X} ({NRC_NAMES.get(nrc, '?')})")

                    if nrc == 0x33:  # Security access denied
                        log(f"    Trying Security Access (0x27)...")
                        # Request seed
                        for level in [0x01, 0x03, 0x11, 0x61]:
                            resp_seed = doip_send_uds(sock, addr, bytes([0x27, level]))
                            if resp_seed and resp_seed[0] == 0x67:
                                seed = resp_seed[2:]
                                log(f"    Seed (level 0x{level:02X}): {seed.hex()}")
                                ALL_RESULTS[f"security_seed_0x{addr:04X}_{level:02X}"] = seed.hex()
                                # Try XOR key
                                key = bytes([b ^ 0xFF for b in seed])
                                resp_key = doip_send_uds(sock, addr, bytes([0x27, level+1]) + key)
                                if resp_key and resp_key[0] == 0x67:
                                    log(f"    [+] SECURITY UNLOCKED level 0x{level:02X}!")
                                    # Retry write
                                    resp_w2 = doip_send_uds(sock, addr, bytes([0x2E, 0xF1, 0xB0, 0x0B]))
                                    if resp_w2 and resp_w2[0] == 0x6E:
                                        log(f"    [+] WRITE SUCCESS after security unlock!")
                                        ALL_RESULTS["language_write_success"] = f"0x{addr:04X}"
                                    break
                                elif resp_key and resp_key[0] == 0x7F:
                                    nrc_k = resp_key[2] if len(resp_key) > 2 else 0
                                    log(f"    Key rejected: 0x{nrc_k:02X}")
            elif resp_s and resp_s[0] == 0x7F:
                nrc_s = resp_s[2] if len(resp_s) > 2 else 0
                log(f"    [-] Extended session denied: 0x{nrc_s:02X} ({NRC_NAMES.get(nrc_s, '?')})")

    sock.close()
    log(f"  [*] UDS session complete")

# ═══════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════
def main():
    log("=" * 60)
    log("  ZEEKR ULTIMATE DIAGNOSTIC SCANNER")
    log(f"  Interface: {IFACE} MAC: {SRC_MAC.hex(':')}")
    log("  Raw BPF — 15 tests — one shot")
    log("=" * 60)

    # Setup interface
    subprocess.run(["ifconfig", IFACE, SRC_IP_S, "netmask", "255.255.255.0", "up"],
                   capture_output=True)
    # Add route to ensure traffic goes via our interface
    subprocess.run(["route", "add", "-host", DST_IP_S, "-interface", IFACE],
                   capture_output=True, timeout=5)
    subprocess.run(["route", "add", "-net", "169.254.19.0/24", "-interface", IFACE],
                   capture_output=True, timeout=5)

    fd = open_bpf()
    buflen = setup_bpf(fd)
    log(f"[+] BPF ready on {IFACE}, buffer={buflen}")
    log(f"[+] SRC: {SRC_IP_S} ({SRC_MAC.hex(':')}) -> DST: {DST_IP_S}")

    try:
        test_passive_listen(fd, buflen)       # [1/15]
        test_arp(fd, buflen)                  # [2/15]
        test_arp_scan(fd, buflen)             # [3/15]
        test_icmp(fd, buflen)                 # [4/15]
        test_doip_udp(fd, buflen)             # [5/15]
        test_doip_udp_diag(fd, buflen)        # [6/15]
        test_doip_routing(fd, buflen)         # [7/15]
        test_tcp_scan(fd, buflen)             # [8/15]
        test_udp_scan(fd, buflen)             # [9/15]
        test_vlan(fd, buflen)                 # [10/15]
        test_raw_protocols(fd, buflen)        # [11/15]
        test_doip_tcp_proper(fd, buflen)      # [12/15]
        test_tcp_full_range(fd, buflen)       # [13/15]
        test_other_src_ips(fd, buflen)        # [14/15]
    except Exception as e:
        log(f"\n[!] ERROR: {e}")
        traceback.print_exc()
    finally:
        os.close(fd)

    # Test 15 uses kernel socket, runs after BPF is closed
    try:
        test_doip_uds_full(None, None)        # [15/15]
    except Exception as e:
        log(f"\n[!] UDS ERROR: {e}")
        traceback.print_exc()

    # Save everything
    with open("zeekr_scan_results.json", "w") as f:
        json.dump(ALL_RESULTS, f, indent=2, default=str)

    with open("zeekr_scan_log.txt", "w") as f:
        f.write("\n".join(LOG_LINES))

    log("\n" + "=" * 60)
    log("  SCAN COMPLETE")
    log("=" * 60)
    log(f"Results: zeekr_scan_results.json")
    log(f"Full log: zeekr_scan_log.txt")

    # Summary
    log("\n  KEY FINDINGS:")
    if ALL_RESULTS.get("arp_ok"):
        log("  ✓ Bidirectional link confirmed")
    if ALL_RESULTS.get("vehicle"):
        log(f"  ✓ Vehicle: {ALL_RESULTS['vehicle']}")
    if ALL_RESULTS.get("entity_status"):
        log(f"  ✓ DoIP Entity: {ALL_RESULTS['entity_status']}")
    if ALL_RESULTS.get("tcp_open"):
        log(f"  ✓ TCP OPEN: {ALL_RESULTS['tcp_open']}")
    if ALL_RESULTS.get("udp_responding"):
        log(f"  ✓ UDP responding: {ALL_RESULTS['udp_responding']}")
    if ALL_RESULTS.get("udp_uds_response"):
        log(f"  ✓ UDS over UDP WORKS: {ALL_RESULTS['udp_uds_response']}")
    if ALL_RESULTS.get("routing_activation"):
        log(f"  ✓ Routing activated: {ALL_RESULTS['routing_activation']}")
    if ALL_RESULTS.get("gateway_wants"):
        log(f"  ✓ Gateway wants to reach: {ALL_RESULTS['gateway_wants']}")
    if ALL_RESULTS.get("hosts"):
        log(f"  ✓ Hosts found: {len(ALL_RESULTS['hosts'])}")
    if ALL_RESULTS.get("doip_tcp_proper"):
        log(f"  ✓ DoIP TCP (ZDS-style): {ALL_RESULTS['doip_tcp_proper']}")
    if ALL_RESULTS.get("tcp_full_open"):
        log(f"  ✓ TCP full scan open ports: {ALL_RESULTS['tcp_full_open']}")
    if ALL_RESULTS.get("alt_ip_responding"):
        log(f"  ✓ Alternative IPs responding: {ALL_RESULTS['alt_ip_responding']}")
    if ALL_RESULTS.get("uds_tcp_connect"):
        log(f"  ✓ DoIP TCP connected (kernel socket)!")
    if ALL_RESULTS.get("uds_ecus"):
        log(f"  ✓ ECUs found via UDS: {ALL_RESULTS['uds_ecus']}")
    if ALL_RESULTS.get("language_write_success"):
        log(f"  ★ LANGUAGE WRITTEN on ECU {ALL_RESULTS['language_write_success']}!")
    if ALL_RESULTS.get("security_seed_0x", ""):
        seeds = {k: v for k, v in ALL_RESULTS.items() if k.startswith("security_seed")}
        if seeds:
            log(f"  ✓ Security seeds collected: {seeds}")

if __name__ == "__main__":
    main()
