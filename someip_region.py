#!/usr/bin/env python3
"""
Send SOME/IP GET/SET request for vehicleRegionInf attribute
to ADCU_HmiService (service 0x1001) on Zeekr DHU.

Usage (from device via adb shell):
  python3 /sdcard/someip_region.py get
  python3 /sdcard/someip_region.py set <value>

Values (IdtVehicleRegion enum, uint8):
  0 = China (zh-CN)
  1 = International/English (en)
  2 = Europe?
  Try different values if 1 doesn't work.
"""

import socket
import struct
import sys

ADCU_IP = "198.99.36.3"
ADCU_PORT = 58097

# SOME/IP header format
# Service ID (2) | Method ID (2) | Length (4) | Client ID (2) | Session ID (2)
# Protocol Version (1) | Interface Version (1) | Message Type (1) | Return Code (1)

SERVICE_ID = 0x1001
GETTER_METHOD = 0x0044
SETTER_METHOD = 0x0045
CLIENT_ID = 0x0100
SESSION_ID = 0x0001
PROTO_VER = 0x01
IFACE_VER = 0x03
MSG_REQUEST = 0x00
MSG_REQUEST_NO_RETURN = 0x01
RET_OK = 0x00


def build_someip(method_id, payload=b"", msg_type=MSG_REQUEST):
    length = 8 + len(payload)  # 8 bytes of header after length field + payload
    header = struct.pack(">HHIHH BBBB",
        SERVICE_ID, method_id,
        length,
        CLIENT_ID, SESSION_ID,
        PROTO_VER, IFACE_VER, msg_type, RET_OK
    )
    return header + payload


def send_someip(packet, timeout=3):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect((ADCU_IP, ADCU_PORT))
        sock.sendall(packet)
        try:
            resp = sock.recv(1024)
            return resp
        except socket.timeout:
            return None
    except Exception as e:
        print(f"Error: {e}")
        return None
    finally:
        sock.close()


def decode_someip(data):
    if not data or len(data) < 16:
        print(f"Raw response ({len(data) if data else 0} bytes): {data.hex() if data else 'none'}")
        return

    svc, method, length, client, session, proto, iface, msg_type, ret_code = \
        struct.unpack(">HHIHHBBBB", data[:16])

    payload = data[16:]

    type_names = {0x00: "REQUEST", 0x01: "REQUEST_NO_RETURN",
                  0x02: "NOTIFICATION", 0x80: "RESPONSE", 0x81: "ERROR"}

    print(f"Service: 0x{svc:04x}, Method: 0x{method:04x}")
    print(f"Length: {length}, Client: 0x{client:04x}, Session: 0x{session:04x}")
    print(f"Proto: {proto}, IFace: {iface}, Type: {type_names.get(msg_type, hex(msg_type))}")
    print(f"Return code: {ret_code}")
    print(f"Payload ({len(payload)} bytes): {payload.hex()}")

    if len(payload) == 1:
        print(f"  → Value (uint8): {payload[0]}")


def main():
    if len(sys.argv) < 2:
        print("Usage: python3 someip_region.py get")
        print("       python3 someip_region.py set <value>")
        print("       python3 someip_region.py scan  (try all short-payload methods)")
        sys.exit(1)

    cmd = sys.argv[1]

    if cmd == "get":
        print(f"Sending GET vehicleRegionInf (method 0x{GETTER_METHOD:04x})...")
        packet = build_someip(GETTER_METHOD)
        print(f"Packet: {packet.hex()}")
        resp = send_someip(packet)
        if resp:
            decode_someip(resp)
        else:
            print("No response (timeout)")

    elif cmd == "set":
        if len(sys.argv) < 3:
            print("Usage: python3 someip_region.py set <value>")
            sys.exit(1)
        value = int(sys.argv[2])
        print(f"Sending SET vehicleRegionInf = {value} (method 0x{SETTER_METHOD:04x})...")
        payload = struct.pack("B", value)
        packet = build_someip(SETTER_METHOD, payload)
        print(f"Packet: {packet.hex()}")
        resp = send_someip(packet)
        if resp:
            decode_someip(resp)
        else:
            print("No response (timeout)")

    elif cmd == "scan":
        print("Scanning all notification event methods for single-byte attributes...")
        # Try getter for each known event ID
        events = [0x44, 0x52, 0x53, 0x54, 0x55, 0x66, 0x67, 0x68, 0x69,
                  0x70, 0x71, 0x72, 0x73, 0x75]
        for method in events:
            packet = build_someip(method)
            resp = send_someip(packet, timeout=2)
            if resp and len(resp) >= 16:
                payload = resp[16:]
                ret_code = resp[15]
                print(f"  Method 0x{method:04x}: ret={ret_code}, payload={payload.hex()} ({len(payload)} bytes)")
            else:
                print(f"  Method 0x{method:04x}: no response")

    else:
        print(f"Unknown command: {cmd}")


if __name__ == "__main__":
    main()
