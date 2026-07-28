# Zeekr Localization Toolkit

A toolkit for translating a China-market Zeekr from Chinese to English: translating the tablet's APK apps + diagnosing the instrument cluster over DoIP/UDS.

## Problem

The China-market Zeekr ships with single-language zh-CN apps. When you switch the system locale to `en-US`, part of the UI stays in Chinese because those apps have no `values-en/strings.xml` folder. The instrument cluster is driven by a separate ECU and does not depend on the Android locale.

### What does not switch to English

| Component | Package | Reason |
|---|---|---|
| Car settings | `com.geely.pma.settings` | No `values-en` |
| Bluetooth phone | `com.ecarx.btphone` | No `values-en` |
| SystemUI (parts) | `com.android.systemui` | Custom Zeekr strings |
| Launcher widgets | XCLauncher3 | No `values-en` |
| Climate | `com.zeekr.climate` | No translation |
| Media player | `com.zeekr.media` | No translation |
| Voice assistant | | zh-CN only |
| Navigation | Baidu Maps | China only |
| Instrument cluster | DIS ECU (not Android) | Separate firmware |

## Solution

### Path 1: APK translation (tablet)

```
Tablet (ADB/USB)
    |
    v
01_pull_apks.sh -s -r        Pull system APKs with root
    |
    v
02_extract_strings.sh         Decompile, extract strings.xml
    |
    v
03_translate.py -t en         Translate zh-CN -> en (Google/DeepSeek/Claude)
    |
    v
04_rebuild.sh                 Rebuild + sign APK
    |
    v
adb install / adb push        Install back
```

### Path 2: Instrument cluster (DoIP/UDS)

```
Mac -> USB Ethernet -> BMW ENET cable -> OBD-II
    |
    v
zeekr_full_scan.py            Network scan (15 tests, raw BPF)
    |
    v
DoIP TCP -> VGM Gateway -> CAN -> DIS ECU
    |
    v
UDS WriteDID 0xF1B0 = 11     Language = American English
```

## Quick start

### APK translation

```bash
# Interactive menu
./run.sh

# Or manually:
./01_pull_apks.sh -s -r                    # pull system APKs with root
./02_extract_strings.sh                    # decompile
python3 03_translate.py -t en              # translate to English
./04_rebuild.sh                            # rebuild

# Install a regular app
adb install -r recompiled/<pkg>_signed.apk

# Install a system app
adb root && adb remount
adb push recompiled/<pkg>_signed.apk /system-ext/priv-app/<AppDir>/<AppName>.apk
adb reboot
```

### Full tablet backup

```bash
./backup.sh              # everything (system + user APKs + sysinfo)
./backup.sh -u           # user apps only
./backup.sh -s           # system apps only
./backup.sh -n           # sysinfo only (no APKs)
./backup.sh -r           # with root for protected APKs
```

### Cluster diagnostics

```bash
# Connect the BMW ENET cable to OBD-II, disable VPN
sudo python3 zeekr_full_scan.py
# Output: zeekr_scan_results.json + zeekr_scan_log.txt
```

## Requirements

| Tool | Install |
|---|---|
| adb | `brew install android-platform-tools` |
| apktool 2.9.3 | `brew install apktool` (system apps need 2.9.3) |
| OpenJDK | `brew install openjdk` |
| python3 | built into macOS |
| deep-translator | `pip3 install deep-translator` |
| Android build-tools | `sdkmanager "build-tools;35.0.1"` |

## Project structure

```
.
├── run.sh                    # Main interactive menu (items 1-9, b, c, f)
├── backup.sh                 # Full tablet backup (APKs + sysinfo + configs)
├── 01_pull_apks.sh           # Pull APKs from the device (+ root)
├── 02_extract_strings.sh     # Decompile + extract strings
├── 03_translate.py           # Translate (Google / DeepSeek / Claude)
├── 04_rebuild.sh             # Rebuild + sign APK
├── check_locales.py          # Language-coverage analysis
├── config.json               # Translator API keys and settings
│
├── zeekr_full_scan.py        # DoIP/UDS diagnostic scanner (raw BPF, 15 tests)
├── zeekr_doip_scan.py        # DoIP ECU scanner + DID read
├── doip_diag.py              # DoIP diagnostics (kernel sockets)
├── doip_raw.py               # Raw UDP DoIP (BPF)
├── doip_tcp_raw.py           # Raw TCP DoIP (BPF)
├── someip_region.py          # SOME/IP vehicleRegionInf GET/SET
│
├── zeekr_region_app/         # Android APK to change language via AdaptService
│   ├── build.sh
│   ├── AndroidManifest.xml
│   └── src/com/zeekr/langset/MainActivity.java
│
├── apks/                     # Pulled APKs
├── decompiled/               # Decompiled sources
├── translated/               # Original and translated strings
├── recompiled/               # Final signed APKs
├── backup/                   # Tablet backups
└── signing/                  # debug.keystore (password: android)
```

## APK translation scripts

### 03_translate.py — translators

| Engine | Cost | Quality | Usage |
|---|---|---|---|
| `google` | Free | Good | `python3 03_translate.py -e google -t en` |
| `deepseek` | ~$0.001/1K | Better (context) | `python3 03_translate.py -e deepseek -t en` |
| `claude` | ~$0.003/1K | Best | `python3 03_translate.py -e claude -t en` |

Auto-detects Chinese as the source language from the share of CJK characters in `values/strings.xml`. Protects placeholders (`%s`, `%1$d`, `\n`) from translation. Fills in partial translations — already-translated strings are left untouched.

### Installing system APKs

Regular apps install via `adb install -r`. System apps (in `/system-ext/priv-app/`) require:

```bash
adb root
adb remount
adb push app_signed.apk /system-ext/priv-app/AppName/AppName.apk
adb reboot
```

When using `run.sh`, item 5 automatically offers a root push if a normal install fails.

## Cluster diagnostics (DoIP/UDS)

The instrument cluster (DIS — Driver Information Screen) is driven by a separate ECU over the CAN bus. Access is via OBD-II Ethernet:

**Hardware:** Mac + USB Ethernet adapter + BMW ENET cable (F/G series)

**Protocol:** DoIP (ISO 13400) -> VGM Gateway -> CAN -> DIS ECU -> UDS WriteDID

**Key DIDs:**
- `0xF1B0` — LanguageConfig (11 = American English, 30 = Russian)
- `0xF1A2` — RegionConfig
- `0xF190` — VIN

`zeekr_full_scan.py` — standalone scanner (15 tests):
1. Passive listen
2. ARP bidirectional check
3. ARP scan (/24 + car subnets)
4. ICMP ping
5. DoIP UDP (5 request types)
6. UDS over UDP
7. DoIP Routing Activation (all variants)
8. TCP port scan (100+ ports)
9. UDP port scan (30+ ports)
10. VLAN tagged frames (802.1Q)
11. Raw protocols (UDS, SOME/IP, XCP)
12. Proper DoIP TCP (ZDS-style sequence)
13. Full TCP port scan (1-65535)
14. Spoofed source IPs
15. Full UDS diagnostic session (ECU scan + DID read + language write)

## Configuration

### config.json

```json
{
  "translator": "google",
  "deepseek": {
    "api_key": "sk-...",
    "model": "deepseek-chat",
    "batch_size": 50
  },
  "claude": {
    "api_key": "",
    "model": "claude-sonnet-4-6",
    "batch_size": 50
  }
}
```

## Vehicle

- **Zeekr 001** (VIN: XXXXXXXXXXXXXXXXX)
- **Zeekr OS 6.7.2**, Android 12 (userdebug), Qualcomm SA8155
- **4 displays:** central 2560x1600, cluster 2560x536, HUD 1024x576, rear 1280x360
- **51 ECUs** via the DoIP Gateway (VGM) at `169.254.19.1:13400`
- **Platform:** ECARX / Geely SEA

## Acknowledgements

- [maxim-saplin/zeekr_apk_mod](https://github.com/maxim-saplin/zeekr_apk_mod) — pioneering work on Zeekr APK translation
