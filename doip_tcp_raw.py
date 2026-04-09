#!/usr/bin/env python3
"""
Raw TCP DoIP client using BPF - full TCP stack over raw Ethernet.
Bypasses macOS kernel networking completely.
"""

import os, struct, socket, fcntl, select, time, sys, random

IFACE = "en8"
SRC_MAC = bytes.fromhex("606d3cc789fc")
DST_MAC = bytes.fromhex("020000001001")
SRC_IP_S = "169.254.19.2"
DST_IP_S = "169.254.19.1"
SRC_IP = socket.inet_aton(SRC_IP_S)
DST_IP = socket.inet_aton(DST_IP_S)
SRC_PORT = random.randint(40000, 60000)
DST_PORT = 13400

BIOCSETIF = 0x8020426c
BIOCIMMEDIATE = 0x80044270
BIOCGBLEN = 0x40044266
BIOCSHDRCMPLT = 0x80044275

def checksum(data):
    if len(data) % 2:
        data += b'\x00'
    s = sum(struct.unpack("!%dH" % (len(data) // 2), data))
    s = (s >> 16) + (s & 0xffff)
    s += s >> 16
    return ~s & 0xffff

def build_ip(proto, payload):
    ip_len = 20 + len(payload)
    hdr = bytearray(struct.pack("!BBHHHBBH4s4s",
        0x45, 0, ip_len, random.randint(1,65535), 0x4000, 64, proto, 0, SRC_IP, DST_IP))
    hdr[10:12] = struct.pack("!H", checksum(bytes(hdr)))
    return bytes(hdr) + payload

def tcp_checksum(src_ip, dst_ip, tcp_hdr_payload):
    pseudo = src_ip + dst_ip + struct.pack("!BH", 6, len(tcp_hdr_payload))
    return checksum(pseudo + tcp_hdr_payload)

def build_tcp(src_port, dst_port, seq, ack, flags, payload=b""):
    offset = 5  # 20 bytes, no options
    flag_bits = 0
    if 'S' in flags: flag_bits |= 0x02
    if 'A' in flags: flag_bits |= 0x10
    if 'P' in flags: flag_bits |= 0x08
    if 'F' in flags: flag_bits |= 0x01

    tcp = bytearray(struct.pack("!HHIIHHHH",
        src_port, dst_port, seq, ack, (offset << 12) | flag_bits, 65535, 0, 0))
    tcp += payload
    ck = tcp_checksum(SRC_IP, DST_IP, bytes(tcp))
    tcp[16:18] = struct.pack("!H", ck)
    return bytes(tcp)

def send_frame(fd, payload):
    frame = DST_MAC + SRC_MAC + struct.pack("!H", 0x0800) + payload
    if len(frame) < 60:
        frame = frame.ljust(60, b'\x00')
    os.write(fd, frame)

def read_packets(fd, buflen, timeout=2):
    packets = []
    end = time.time() + timeout
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], min(end - time.time(), 0.1))
        if not r: continue
        try:
            raw = os.read(fd, buflen)
        except: break
        off = 0
        while off < len(raw):
            if off + 18 > len(raw): break
            _, _, caplen, _, hdrlen = struct.unpack("IIIIh", raw[off:off+18])
            pkt = raw[off+hdrlen:off+hdrlen+caplen]
            off = ((off + hdrlen + caplen) + 3) & ~3
            if len(pkt) >= 14 and pkt[6:12] != SRC_MAC:
                packets.append(pkt)
    return packets

def find_tcp_response(packets, expected_sport):
    """Find TCP packet from gateway to our port"""
    for pkt in packets:
        if len(pkt) < 54: continue
        etype = struct.unpack("!H", pkt[12:14])[0]
        if etype != 0x0800: continue
        proto = pkt[14+9]
        if proto != 6: continue
        sport, dport = struct.unpack("!HH", pkt[34:38])
        if sport == expected_sport:
            seq, ack = struct.unpack("!II", pkt[38:46])
            flags = pkt[47]
            payload = pkt[14 + (pkt[14] & 0x0F)*4 + ((pkt[34+12] >> 4)*4):]
            return seq, ack, flags, payload
    return None

def main():
    print(f"[*] Raw TCP DoIP client")
    print(f"[*] {SRC_IP_S}:{SRC_PORT} -> {DST_IP_S}:{DST_PORT}")

    fd = os.open("/dev/bpf0", os.O_RDWR)
    fcntl.ioctl(fd, BIOCSETIF, struct.pack("16sH", IFACE.encode(), 0))
    fcntl.ioctl(fd, BIOCIMMEDIATE, struct.pack("I", 1))
    fcntl.ioctl(fd, BIOCSHDRCMPLT, struct.pack("I", 1))
    buflen = struct.unpack("I", fcntl.ioctl(fd, BIOCGBLEN, struct.pack("I", 0)))[0]

    # First do ARP
    print("[*] Sending ARP...")
    arp = (DST_MAC + SRC_MAC + struct.pack("!H", 0x0806) +  # unicast ARP to known MAC
           struct.pack("!HHBBH", 1, 0x0800, 6, 4, 1) +
           SRC_MAC + SRC_IP + b'\x00'*6 + DST_IP)
    os.write(fd, arp.ljust(60, b'\x00'))
    time.sleep(0.5)

    # TCP SYN
    my_seq = random.randint(100000, 999999)
    print(f"[*] Sending SYN (seq={my_seq})...")
    syn = build_tcp(SRC_PORT, DST_PORT, my_seq, 0, "S")
    send_frame(fd, build_ip(6, syn))

    # Wait for SYN-ACK
    packets = read_packets(fd, buflen, timeout=3)
    result = find_tcp_response(packets, DST_PORT)
    if not result:
        print("[-] No SYN-ACK received")
        os.close(fd)
        return

    srv_seq, srv_ack, flags, _ = result
    print(f"[+] SYN-ACK! server_seq={srv_seq} ack={srv_ack} flags=0x{flags:02x}")

    # Send ACK
    my_seq = srv_ack
    ack_pkt = build_tcp(SRC_PORT, DST_PORT, my_seq, srv_seq + 1, "A")
    send_frame(fd, build_ip(6, ack_pkt))
    print("[+] TCP CONNECTED!")

    # Send DoIP Routing Activation Request
    doip_routing = struct.pack(">BBHI", 0x02, 0xFD, 0x0005, 7) + \
                   struct.pack(">HBI", 0x0E80, 0x00, 0x00000000)
    tcp_data = build_tcp(SRC_PORT, DST_PORT, my_seq, srv_seq + 1, "PA", doip_routing)
    send_frame(fd, build_ip(6, tcp_data))
    my_seq += len(doip_routing)
    print("[+] Sent DoIP Routing Activation")

    # Wait for response
    packets = read_packets(fd, buflen, timeout=3)
    for pkt in packets:
        if len(pkt) < 54: continue
        etype = struct.unpack("!H", pkt[12:14])[0]
        if etype != 0x0800: continue
        proto = pkt[14+9]
        if proto != 6: continue
        sport, dport = struct.unpack("!HH", pkt[34:38])
        if sport == DST_PORT:
            # Extract TCP payload
            ip_hdr_len = (pkt[14] & 0x0F) * 4
            tcp_offset = 14 + ip_hdr_len
            tcp_hdr_len = ((pkt[tcp_offset + 12] >> 4) & 0x0F) * 4
            payload = pkt[tcp_offset + tcp_hdr_len:]

            seq_r, ack_r = struct.unpack("!II", pkt[38:46])
            flags_r = pkt[tcp_offset + 13]

            if payload:
                print(f"[+] Response ({len(payload)} bytes): {payload.hex()}")
                # Parse DoIP
                if len(payload) >= 8:
                    ver, inv, msg_type, length = struct.unpack(">BBHI", payload[:8])
                    print(f"    DoIP type: 0x{msg_type:04x} len={length}")
                    if msg_type == 0x0006:
                        tester = struct.unpack(">H", payload[8:10])[0]
                        entity = struct.unpack(">H", payload[10:12])[0]
                        code = payload[12]
                        codes = {0x10: "ACTIVATED!", 0x00: "denied_unknown",
                                 0x01: "denied_sockets_full", 0x02: "denied_different_SA",
                                 0x06: "denied_auth_missing"}
                        print(f"    Tester: 0x{tester:04x} Entity: 0x{entity:04x}")
                        print(f"    Status: {codes.get(code, f'0x{code:02x}')}")

                # ACK the data
                ack_pkt2 = build_tcp(SRC_PORT, DST_PORT, my_seq, seq_r + len(payload), "A")
                send_frame(fd, build_ip(6, ack_pkt2))

    os.close(fd)
    print("[*] Done")

if __name__ == "__main__":
    main()
