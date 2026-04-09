#!/usr/bin/env python3
"""
Raw DoIP client using BPF - bypasses ARP/routing issues on macOS.
Sends/receives raw Ethernet frames directly.
"""

import os, struct, socket, time, sys, fcntl, select

IFACE = "en8"
SRC_MAC = bytes.fromhex("606d3cc789fc")
DST_MAC = bytes.fromhex("020000001001")
SRC_IP = "169.254.19.2"
DST_IP = "169.254.19.1"
DOIP_PORT = 13400

# BPF constants
BIOCSETIF = 0x8020426c
BIOCIMMEDIATE = 0x80044270
BIOCGBLEN = 0x40044266
BIOCSETF = 0x80104267  # set filter
BIOCSHDRCMPLT = 0x80044275  # don't auto-fill src MAC

def open_bpf():
    for i in range(20):
        try:
            fd = os.open(f"/dev/bpf{i}", os.O_RDWR)
            return fd
        except:
            continue
    raise Exception("No BPF device available")

def setup_bpf(fd):
    # Bind to interface
    ifr = struct.pack("16sH", IFACE.encode(), 0)
    fcntl.ioctl(fd, BIOCSETIF, ifr)

    # Immediate mode
    fcntl.ioctl(fd, BIOCIMMEDIATE, struct.pack("I", 1))

    # Complete headers (we provide full Ethernet header)
    fcntl.ioctl(fd, BIOCSHDRCMPLT, struct.pack("I", 1))

    # Get buffer length
    buf = fcntl.ioctl(fd, BIOCGBLEN, struct.pack("I", 0))
    buflen = struct.unpack("I", buf)[0]
    return buflen

def ip_checksum(data):
    if len(data) % 2:
        data += b'\x00'
    s = sum(struct.unpack("!%dH" % (len(data) // 2), data))
    s = (s >> 16) + (s & 0xffff)
    s += s >> 16
    return ~s & 0xffff

def build_udp_packet(src_ip, dst_ip, src_port, dst_port, payload):
    """Build complete Ethernet + IP + UDP packet"""
    # UDP header
    udp_len = 8 + len(payload)
    udp_hdr = struct.pack("!HHHH", src_port, dst_port, udp_len, 0)

    # IP header
    ip_hdr = struct.pack("!BBHHHBBH4s4s",
        0x45, 0, 20 + udp_len, 0x1234, 0x4000, 64, 17, 0,
        socket.inet_aton(src_ip), socket.inet_aton(dst_ip))
    # Fix checksum
    ck = ip_checksum(ip_hdr)
    ip_hdr = ip_hdr[:10] + struct.pack("!H", ck) + ip_hdr[12:]

    # Ethernet frame
    eth = DST_MAC + SRC_MAC + struct.pack("!H", 0x0800)

    return eth + ip_hdr + udp_hdr + payload

def doip_header(msg_type, payload):
    return struct.pack(">BBHI", 0x02, 0xFD, msg_type, len(payload)) + payload

def read_bpf_packets(fd, buflen, timeout=3):
    """Read packets from BPF with timeout"""
    packets = []
    end_time = time.time() + timeout
    while time.time() < end_time:
        remaining = end_time - time.time()
        if remaining <= 0:
            break
        r, _, _ = select.select([fd], [], [], min(remaining, 0.5))
        if not r:
            continue
        try:
            raw = os.read(fd, buflen)
        except:
            break
        # Parse BPF header(s)
        offset = 0
        while offset < len(raw):
            if offset + 18 > len(raw):
                break
            # BPF header: timestamp(16) + caplen(4) + datalen(4) + hdrlen(2)
            ts_sec, ts_usec, caplen, datalen, hdrlen = struct.unpack("IIIIh", raw[offset:offset+18])
            pkt_start = offset + hdrlen
            pkt_end = pkt_start + caplen
            if pkt_end > len(raw):
                break
            pkt = raw[pkt_start:pkt_end]
            packets.append(pkt)
            # BPF aligns to word boundary
            offset = pkt_end
            offset = (offset + 3) & ~3
    return packets

def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "discover"

    print(f"[*] Opening BPF on {IFACE}")
    fd = open_bpf()
    buflen = setup_bpf(fd)
    print(f"[+] BPF ready, buffer={buflen}")

    if cmd == "discover":
        # Send DoIP Vehicle Identification Request
        doip_req = doip_header(0x0001, b"")  # Vehicle ID Request
        pkt = build_udp_packet(SRC_IP, DST_IP, 13400, DOIP_PORT, doip_req)
        os.write(fd, pkt)
        print("[+] Sent Vehicle ID Request")

        # Also send to broadcast
        pkt_bc = build_udp_packet(SRC_IP, "255.255.255.255", 13400, DOIP_PORT, doip_req)
        # Fix broadcast dst MAC
        pkt_bc = b"\xff\xff\xff\xff\xff\xff" + pkt_bc[6:]
        os.write(fd, pkt_bc)
        print("[+] Sent broadcast Vehicle ID Request")

        # Listen for responses
        print("[*] Listening for responses...")
        packets = read_bpf_packets(fd, buflen, timeout=5)

        for pkt in packets:
            if len(pkt) < 42:
                continue
            # Skip our own packets
            src_mac = pkt[6:12]
            if src_mac == SRC_MAC:
                continue

            eth_type = struct.unpack("!H", pkt[12:14])[0]
            if eth_type != 0x0800:
                continue

            # IP header
            ip_hdr = pkt[14:34]
            proto = ip_hdr[9]
            src_ip = socket.inet_ntoa(ip_hdr[12:16])
            dst_ip_pkt = socket.inet_ntoa(ip_hdr[16:20])

            if proto == 17:  # UDP
                udp_hdr = pkt[34:42]
                sport, dport = struct.unpack("!HH", udp_hdr[:4])
                udp_payload = pkt[42:]

                if sport == 13400 or dport == 13400:
                    if len(udp_payload) >= 8:
                        ver, inv, msg_type, length = struct.unpack(">BBHI", udp_payload[:8])
                        doip_data = udp_payload[8:]
                        print(f"\n[DoIP] From {src_ip}:{sport} type=0x{msg_type:04x} len={length}")

                        if msg_type == 0x0004:  # Vehicle Announcement
                            vin = doip_data[0:17].decode('ascii', errors='replace')
                            logical = struct.unpack(">H", doip_data[17:19])[0]
                            print(f"  VIN: {vin}")
                            print(f"  Logical: 0x{logical:04x}")
                            print(f"  EID: {doip_data[19:25].hex(':')}")
                            print(f"  GID: {doip_data[25:31].hex(':')}")
                        elif msg_type == 0x0004 or msg_type == 0x0002:
                            print(f"  Response data: {doip_data.hex()}")
                        else:
                            print(f"  Payload: {doip_data[:32].hex()}")

            elif proto == 6 and src_mac == DST_MAC:  # TCP from gateway
                print(f"\n[TCP] From {src_ip} - SYN-ACK received!")

    elif cmd == "scan":
        # Send DoIP Diagnostic Power Mode Request
        doip_req = doip_header(0x4003, b"")  # Diagnostic Power Mode Info Request
        pkt = build_udp_packet(SRC_IP, DST_IP, 13400, DOIP_PORT, doip_req)
        os.write(fd, pkt)
        print("[+] Sent Power Mode Request")

        packets = read_bpf_packets(fd, buflen, timeout=3)
        for p in packets:
            if len(p) > 42:
                src_mac = p[6:12]
                if src_mac != SRC_MAC and p[34+2:34+4] == struct.pack("!H", 13400):
                    print(f"Response: {p[42:].hex()}")

    os.close(fd)
    print("\n[*] Done")

if __name__ == "__main__":
    main()
