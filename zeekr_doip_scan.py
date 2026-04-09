#!/usr/bin/env python3
"""
Zeekr DoIP diagnostic scanner.
Run with: sudo python3 zeekr_doip_scan.py

Requires VPN to be OFF and en8 configured:
  sudo ifconfig en8 169.254.19.2 netmask 255.255.255.0 up
"""

import socket, struct, sys, time, json

DOIP_GW = "169.254.19.1"
DOIP_PORT = 13400
TESTER_ADDR = 0x0E80
TIMEOUT = 5

RESULTS = {}

# ─── DoIP Protocol ───

def doip_header(msg_type, payload):
    return struct.pack(">BBHI", 0x02, 0xFD, msg_type, len(payload)) + payload

def parse_doip(data):
    if len(data) < 8:
        return None, None, b""
    ver, inv, msg_type, length = struct.unpack(">BBHI", data[:8])
    return msg_type, length, data[8:8+length]

# ─── DoIP Connection ───

def connect_doip():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(TIMEOUT)
    print(f"[*] Connecting to {DOIP_GW}:{DOIP_PORT}...")
    sock.connect((DOIP_GW, DOIP_PORT))
    print("[+] TCP connected")

    # Routing Activation
    payload = struct.pack(">HBI", TESTER_ADDR, 0x00, 0x00000000)
    sock.sendall(doip_header(0x0005, payload))

    resp = sock.recv(4096)
    msg_type, _, pl = parse_doip(resp)
    if msg_type == 0x0006 and len(pl) >= 5:
        code = pl[4]
        entity = struct.unpack(">H", pl[2:4])[0]
        status = {0x10: "ACTIVATED", 0x00: "denied", 0x01: "no sockets",
                  0x02: "different SA", 0x06: "need auth"}
        print(f"[+] Routing: entity=0x{entity:04X} status={status.get(code, f'0x{code:02x}')}")
        if code != 0x10:
            print("[-] Routing activation failed")
            return None
    else:
        print(f"[-] Unexpected response: type=0x{msg_type:04x}")
        return None

    return sock

# ─── UDS over DoIP ───

def send_uds(sock, target, uds_data, timeout=3):
    payload = struct.pack(">HH", TESTER_ADDR, target) + uds_data
    sock.sendall(doip_header(0x8001, payload))

    old_timeout = sock.gettimeout()
    sock.settimeout(timeout)

    while True:
        try:
            resp = sock.recv(4096)
        except socket.timeout:
            sock.settimeout(old_timeout)
            return None
        msg_type, _, pl = parse_doip(resp)
        if msg_type == 0x8002:  # ACK
            continue
        elif msg_type == 0x8001 and len(pl) >= 4:  # Diagnostic message
            sock.settimeout(old_timeout)
            return pl[4:]
        elif msg_type == 0x8003:  # NACK
            sock.settimeout(old_timeout)
            return None
        else:
            sock.settimeout(old_timeout)
            return None

NRC_NAMES = {
    0x10: "generalReject", 0x11: "serviceNotSupported", 0x12: "subFunctionNotSupported",
    0x13: "incorrectMessageLength", 0x14: "responseTooLong", 0x22: "conditionsNotCorrect",
    0x24: "requestSequenceError", 0x25: "noResponseFromSubnetComponent",
    0x31: "requestOutOfRange", 0x33: "securityAccessDenied", 0x35: "invalidKey",
    0x36: "exceededNumberOfAttempts", 0x37: "requiredTimeDelayNotExpired",
    0x70: "uploadDownloadNotAccepted", 0x71: "transferDataSuspended",
    0x72: "generalProgrammingFailure", 0x73: "wrongBlockSequenceCounter",
    0x78: "requestCorrectlyReceivedResponsePending", 0x7E: "subFunctionNotSupportedInActiveSession",
    0x7F: "serviceNotSupportedInActiveSession",
}

# ─── Scanning ───

def scan_ecus(sock):
    print("\n" + "="*60)
    print("SCANNING ECUs (TesterPresent 0x3E)")
    print("="*60)

    found = []
    ranges = (
        list(range(0x0001, 0x0040)) +
        list(range(0x0100, 0x0120)) +
        list(range(0x0700, 0x0740)) +
        list(range(0x1001, 0x1040)) +
        list(range(0x1F00, 0x1F10)) +
        list(range(0x0E00, 0x0E10)) +
        [0x7DF]  # functional broadcast
    )

    total = len(ranges)
    for i, addr in enumerate(ranges):
        sys.stdout.write(f"\r  Scanning 0x{addr:04X} ({i+1}/{total})...")
        sys.stdout.flush()
        resp = send_uds(sock, addr, bytes([0x3E, 0x00]), timeout=1)
        if resp:
            if resp[0] == 0x7E:
                print(f"\n  [+] ECU 0x{addr:04X}: ALIVE")
                found.append(addr)
            elif resp[0] == 0x7F:
                nrc = resp[2] if len(resp) > 2 else 0
                print(f"\n  [+] ECU 0x{addr:04X}: NRC 0x{nrc:02X} ({NRC_NAMES.get(nrc, '?')})")
                found.append(addr)

    print(f"\n\nFound {len(found)} ECU(s): {[f'0x{a:04X}' for a in found]}")
    RESULTS["ecus"] = [f"0x{a:04X}" for a in found]
    return found

def read_ecu_info(sock, target):
    print(f"\n{'='*60}")
    print(f"ECU 0x{target:04X} — Reading DIDs")
    print("="*60)

    dids = [
        (0xF186, "ActiveDiagSession"),
        (0xF187, "SparePartNumber"),
        (0xF188, "ECUSoftwareNumber"),
        (0xF189, "ECUSoftwareVersion"),
        (0xF18A, "SystemSupplierID"),
        (0xF18B, "ManufacturingDate"),
        (0xF18C, "ECUSerialNumber"),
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

    ecu_info = {}
    for did, name in dids:
        resp = send_uds(sock, target, bytes([0x22, (did >> 8) & 0xFF, did & 0xFF]), timeout=2)
        if resp and resp[0] == 0x62 and len(resp) >= 3:
            data = resp[3:]
            try:
                text = data.decode('utf-8', errors='replace').rstrip('\x00')
                if all(32 <= b < 127 for b in data if b != 0):
                    print(f"  0x{did:04X} {name}: {text}")
                else:
                    print(f"  0x{did:04X} {name}: {data.hex()} (str: {text})")
            except:
                print(f"  0x{did:04X} {name}: {data.hex()}")
            ecu_info[f"0x{did:04X}_{name}"] = data.hex()
        elif resp and resp[0] == 0x7F:
            nrc = resp[2] if len(resp) > 2 else 0
            if nrc not in (0x31, 0x11, 0x7F):  # skip common "not found" errors
                print(f"  0x{did:04X} {name}: NRC 0x{nrc:02X} ({NRC_NAMES.get(nrc, '?')})")

    RESULTS[f"ecu_0x{target:04X}"] = ecu_info
    return ecu_info

def try_extended_session(sock, target):
    print(f"\n  Trying Extended Diagnostic Session (0x03)...")
    resp = send_uds(sock, target, bytes([0x10, 0x03]))
    if resp and resp[0] == 0x50:
        print(f"  [+] Extended session ACTIVE")
        return True
    elif resp and resp[0] == 0x7F:
        nrc = resp[2] if len(resp) > 2 else 0
        print(f"  [-] Session denied: NRC 0x{nrc:02X} ({NRC_NAMES.get(nrc, '?')})")
    return False

def try_write_language(sock, target, lang_code):
    """Try to write language DID 0xF1B0"""
    print(f"\n  Writing language={lang_code} to DID 0xF1B0...")

    # First try to enter extended session
    if not try_extended_session(sock, target):
        print("  Cannot enter extended session, trying write anyway...")

    # WriteDataByIdentifier (0x2E) for DID 0xF1B0
    uds = bytes([0x2E, 0xF1, 0xB0, lang_code & 0xFF])
    resp = send_uds(sock, target, uds)
    if resp and resp[0] == 0x6E:
        print(f"  [+] WRITE SUCCESS! Language set to {lang_code}")
        return True
    elif resp and resp[0] == 0x7F:
        nrc = resp[2] if len(resp) > 2 else 0
        print(f"  [-] Write failed: NRC 0x{nrc:02X} ({NRC_NAMES.get(nrc, '?')})")

        # If security access needed, try it
        if nrc == 0x33:
            print("  Security access required. Trying default seed/key...")
            # Request seed
            resp2 = send_uds(sock, target, bytes([0x27, 0x01]))
            if resp2 and resp2[0] == 0x67:
                seed = resp2[2:]
                print(f"  Seed: {seed.hex()}")
                # Try zero key or simple XOR
                key = bytes([b ^ 0xFF for b in seed])
                resp3 = send_uds(sock, target, bytes([0x27, 0x02]) + key)
                if resp3 and resp3[0] == 0x67:
                    print("  [+] Security unlocked! Retrying write...")
                    resp4 = send_uds(sock, target, uds)
                    if resp4 and resp4[0] == 0x6E:
                        print(f"  [+] WRITE SUCCESS!")
                        return True
    return False

# ─── Main ───

def main():
    # Setup interface
    import subprocess
    subprocess.run(["sudo", "ifconfig", "en8", "169.254.19.2", "netmask", "255.255.255.0", "up"],
                   capture_output=True)

    print("="*60)
    print("  ZEEKR DoIP DIAGNOSTIC SCANNER")
    print(f"  Target: {DOIP_GW}:{DOIP_PORT}")
    print("="*60)

    sock = connect_doip()
    if not sock:
        print("\n[-] Cannot connect. Make sure:")
        print("    1. VPN is OFF")
        print("    2. ELM adapter is connected")
        print("    3. Car ignition is ON")
        sys.exit(1)

    # Scan ECUs
    ecus = scan_ecus(sock)

    # Read info from each ECU
    for addr in ecus:
        info = read_ecu_info(sock, addr)

        # If we find language DID, try to write it
        if any("LanguageConfig" in k or "RegionConfig" in k for k in info):
            print(f"\n  >>> Language/Region DID found on ECU 0x{addr:04X}!")
            print(f"  >>> Attempting to set language to 11 (American English)...")
            try_write_language(sock, addr, 11)

    # Save results
    with open("doip_scan_results.json", "w") as f:
        json.dump(RESULTS, f, indent=2)
    print(f"\n[*] Results saved to doip_scan_results.json")

    sock.close()
    print("[*] Done")

if __name__ == "__main__":
    main()
