#!/usr/bin/env python3
"""
DoIP diagnostic tool for Zeekr vehicle.
Connects to DoIP gateway and sends UDS commands.
"""

import socket
import struct
import sys
import time

DOIP_GW = "169.254.19.1"
DOIP_PORT = 13400
TESTER_ADDR = 0x0E80  # standard tester address
TIMEOUT = 5

# DoIP header: version(1) inv_version(1) type(2) length(4)
def doip_header(msg_type, payload):
    return struct.pack(">BBHI", 0x02, 0xFD, msg_type, len(payload)) + payload

def parse_doip(data):
    if len(data) < 8:
        return None, None, b""
    ver, inv, msg_type, length = struct.unpack(">BBHI", data[:8])
    payload = data[8:8+length]
    return msg_type, length, payload

# DoIP message types
ROUTING_ACTIVATION_REQ = 0x0005
ROUTING_ACTIVATION_RESP = 0x0006
DIAGNOSTIC_MSG = 0x8001
DIAGNOSTIC_MSG_ACK = 0x8002
DIAGNOSTIC_MSG_NACK = 0x8003

def connect_doip(target_addr):
    """Connect to DoIP gateway and activate routing"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(TIMEOUT)
    sock.connect((DOIP_GW, DOIP_PORT))
    print(f"[+] Connected to {DOIP_GW}:{DOIP_PORT}")

    # Routing Activation Request
    # source_addr(2) activation_type(1) reserved(4)
    payload = struct.pack(">HBI", TESTER_ADDR, 0x00, 0x00000000)
    sock.sendall(doip_header(ROUTING_ACTIVATION_REQ, payload))

    resp = sock.recv(1024)
    msg_type, length, payload = parse_doip(resp)

    if msg_type == ROUTING_ACTIVATION_RESP:
        tester = struct.unpack(">H", payload[0:2])[0]
        entity = struct.unpack(">H", payload[2:4])[0]
        code = payload[4]
        codes = {0x10: "activated", 0x11: "confirmation required", 0x00: "denied (unknown)",
                 0x01: "denied (all sockets used)", 0x02: "denied (different SA)", 0x06: "denied (auth missing)"}
        status = codes.get(code, f"code 0x{code:02x}")
        print(f"[+] Routing activation: tester=0x{tester:04x} entity=0x{entity:04x} status={status}")
        if code != 0x10:
            print(f"[-] Routing activation failed!")
            return None
    else:
        print(f"[-] Unexpected response type: 0x{msg_type:04x}")
        return None

    return sock

def send_uds(sock, target_addr, uds_data):
    """Send UDS request via DoIP and return UDS response"""
    # DoIP diagnostic message: source(2) target(2) uds_data
    payload = struct.pack(">HH", TESTER_ADDR, target_addr) + uds_data
    sock.sendall(doip_header(DIAGNOSTIC_MSG, payload))

    # Wait for ACK then response
    while True:
        try:
            resp = sock.recv(4096)
        except socket.timeout:
            return None

        msg_type, length, payload = parse_doip(resp)

        if msg_type == DIAGNOSTIC_MSG_ACK:
            continue  # wait for actual response
        elif msg_type == DIAGNOSTIC_MSG:
            src = struct.unpack(">H", payload[0:2])[0]
            dst = struct.unpack(">H", payload[2:4])[0]
            uds_resp = payload[4:]
            return uds_resp
        elif msg_type == DIAGNOSTIC_MSG_NACK:
            nack_code = payload[0] if payload else 0xFF
            print(f"  NACK: 0x{nack_code:02x}")
            return None
        else:
            print(f"  Unknown DoIP msg: 0x{msg_type:04x}")

def uds_read_did(sock, target, did):
    """ReadDataByIdentifier (0x22)"""
    resp = send_uds(sock, target, bytes([0x22, (did >> 8) & 0xFF, did & 0xFF]))
    if resp and resp[0] == 0x62:
        return resp[3:]  # skip service_id + DID
    elif resp and resp[0] == 0x7F:
        nrc = resp[2] if len(resp) > 2 else 0
        nrc_names = {0x13: "incorrectMessageLength", 0x14: "responseTooLong",
                     0x22: "conditionsNotCorrect", 0x31: "requestOutOfRange",
                     0x33: "securityAccessDenied", 0x72: "generalProgrammingFailure"}
        print(f"  NRC: 0x{nrc:02x} ({nrc_names.get(nrc, 'unknown')})")
        return None
    return None

def uds_write_did(sock, target, did, data):
    """WriteDataByIdentifier (0x2E)"""
    uds = bytes([0x2E, (did >> 8) & 0xFF, did & 0xFF]) + data
    resp = send_uds(sock, target, uds)
    if resp and resp[0] == 0x6E:
        print(f"  Write DID 0x{did:04X} OK!")
        return True
    elif resp and resp[0] == 0x7F:
        nrc = resp[2] if len(resp) > 2 else 0
        nrc_names = {0x13: "incorrectMessageLength", 0x22: "conditionsNotCorrect",
                     0x31: "requestOutOfRange", 0x33: "securityAccessDenied",
                     0x72: "generalProgrammingFailure", 0x7F: "serviceNotSupportedInActiveSession"}
        print(f"  Write NRC: 0x{nrc:02x} ({nrc_names.get(nrc, 'unknown')})")
    return False

def uds_diag_session(sock, target, session=0x03):
    """DiagnosticSessionControl"""
    resp = send_uds(sock, target, bytes([0x10, session]))
    if resp and resp[0] == 0x50:
        print(f"  Session 0x{session:02x} activated")
        return True
    elif resp and resp[0] == 0x7F:
        nrc = resp[2] if len(resp) > 2 else 0
        print(f"  Session NRC: 0x{nrc:02x}")
    return False

def scan_ecus(sock):
    """Scan for responding ECUs by sending TesterPresent"""
    print("\n=== Scanning ECUs ===")
    found = []
    # Common automotive ECU addresses
    addresses = (list(range(0x0001, 0x0040)) + list(range(0x0100, 0x0120)) +
                list(range(0x0700, 0x0740)) + list(range(0x1001, 0x1040)) +
                list(range(0x1F00, 0x1F10)) + list(range(0x0E00, 0x0E10)) +
                [0x7DF])

    for addr in addresses:
        try:
            resp = send_uds(sock, addr, bytes([0x3E, 0x00]))  # TesterPresent
            if resp:
                name = ""
                if resp[0] == 0x7E:
                    name = "OK"
                    found.append(addr)
                elif resp[0] == 0x7F:
                    name = f"NRC=0x{resp[2]:02x}" if len(resp) > 2 else "reject"
                    found.append(addr)
                print(f"  ECU 0x{addr:04X}: {name} (raw: {resp.hex()})")
        except:
            pass
    return found

def read_ecu_info(sock, target):
    """Read standard diagnostic info from ECU"""
    print(f"\n=== ECU 0x{target:04X} Info ===")

    dids = {
        0xF186: "ActiveDiagSession",
        0xF187: "VehicleManufSparePartNumber",
        0xF188: "VehicleManufECUSoftwareNumber",
        0xF189: "VehicleManufECUSoftwareVersion",
        0xF18A: "SystemSupplierIdentifier",
        0xF18B: "ECUManufacturingDate",
        0xF190: "VIN",
        0xF191: "HardwareVersionNumber",
        0xF192: "SystemSupplierECUHWNumber",
        0xF193: "SystemSupplierECUHWVersion",
        0xF194: "SystemSupplierECUSWNumber",
        0xF195: "SystemSupplierECUSWVersion",
        0xF1A2: "RegionConfig",
        0xF1B0: "LanguageConfig",
    }

    for did, name in dids.items():
        data = uds_read_did(sock, target, did)
        if data:
            # Try to decode as string
            try:
                text = data.decode('utf-8', errors='replace').strip('\x00')
                print(f"  DID 0x{did:04X} ({name}): {text} (hex: {data.hex()})")
            except:
                print(f"  DID 0x{did:04X} ({name}): {data.hex()}")

def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "scan"

    print(f"[*] DoIP Diagnostic Tool - command: {cmd}")
    sock = connect_doip(0x1001)
    if not sock:
        print("[-] Connection failed")
        sys.exit(1)

    if cmd == "scan":
        ecus = scan_ecus(sock)
        print(f"\nFound {len(ecus)} ECU(s)")
        for addr in ecus:
            read_ecu_info(sock, addr)

    elif cmd == "info":
        target = int(sys.argv[2], 16) if len(sys.argv) > 2 else 0x1001
        read_ecu_info(sock, target)

    elif cmd == "set_lang":
        target = int(sys.argv[2], 16)
        lang_code = int(sys.argv[3])
        print(f"Setting language to {lang_code} on ECU 0x{target:04X}")
        # Extended session
        if uds_diag_session(sock, target, 0x03):
            # Try writing language DID
            uds_write_did(sock, target, 0xF1B0, bytes([lang_code]))

    sock.close()
    print("[*] Done")

if __name__ == "__main__":
    main()
