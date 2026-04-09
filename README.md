# Zeekr Localization Toolkit

Набор инструментов для перевода китайского Zeekr на английский язык: перевод APK-приложений планшета + диагностика приборной панели через DoIP/UDS.

## Проблема

Zeekr для китайского рынка поставляется с однолзыковыми приложениями на zh-CN. При переключении системной локали на `en-US` часть интерфейса остается на китайском, потому что у приложений нет папки `values-en/strings.xml`. Приборная панель (кластер) управляется отдельным ECU и не зависит от Android-локали.

### Что не переключается на английский

| Компонент | Package | Причина |
|---|---|---|
| Настройки авто | `com.geely.pma.settings` | Нет `values-en` |
| Bluetooth телефон | `com.ecarx.btphone` | Нет `values-en` |
| SystemUI (части) | `com.android.systemui` | Кастомные Zeekr-строки |
| Launcher виджеты | XCLauncher3 | Нет `values-en` |
| Климат | `com.zeekr.climate` | Нет перевода |
| Медиаплеер | `com.zeekr.media` | Нет перевода |
| Голосовой ассистент | | Только zh-CN |
| Навигация | Baidu Maps | Только для Китая |
| Приборная панель | DIS ECU (не Android) | Отдельная прошивка |

## Решение

### Путь 1: Перевод APK (планшет)

```
Планшет (ADB/USB)
    |
    v
01_pull_apks.sh -s -r        Скачать системные APK с root
    |
    v
02_extract_strings.sh         Декомпилировать, извлечь strings.xml
    |
    v
03_translate.py -t en         Перевести zh-CN -> en (Google/DeepSeek/Claude)
    |
    v
04_rebuild.sh                 Пересобрать + подписать APK
    |
    v
adb install / adb push        Установить обратно
```

### Путь 2: Приборная панель (DoIP/UDS)

```
Mac -> USB Ethernet -> BMW ENET кабель -> OBD-II
    |
    v
zeekr_full_scan.py            Сканирование сети (15 тестов, raw BPF)
    |
    v
DoIP TCP -> VGM Gateway -> CAN -> DIS ECU
    |
    v
UDS WriteDID 0xF1B0 = 11     Язык = American English
```

## Быстрый старт

### Перевод APK

```bash
# Интерактивное меню
./run.sh

# Или вручную:
./01_pull_apks.sh -s -r                    # скачать системные APK с root
./02_extract_strings.sh                    # декомпилировать
python3 03_translate.py -t en              # перевести на английский
./04_rebuild.sh                            # пересобрать

# Установить обычное приложение
adb install -r recompiled/<pkg>_signed.apk

# Установить системное приложение
adb root && adb remount
adb push recompiled/<pkg>_signed.apk /system-ext/priv-app/<AppDir>/<AppName>.apk
adb reboot
```

### Полный бэкап планшета

```bash
./backup.sh              # всё (system + user APK + sysinfo)
./backup.sh -u           # только пользовательские
./backup.sh -s           # только системные
./backup.sh -n           # только sysinfo (без APK)
./backup.sh -r           # с root для защищённых APK
```

### Диагностика кластера

```bash
# Подключить BMW ENET кабель к OBD-II, отключить VPN
sudo python3 zeekr_full_scan.py
# Результаты: zeekr_scan_results.json + zeekr_scan_log.txt
```

## Требования

| Инструмент | Установка |
|---|---|
| adb | `brew install android-platform-tools` |
| apktool 2.9.3 | `brew install apktool` (для system apps нужна 2.9.3) |
| OpenJDK | `brew install openjdk` |
| python3 | встроен в macOS |
| deep-translator | `pip3 install deep-translator` |
| Android build-tools | `sdkmanager "build-tools;35.0.1"` |

## Структура проекта

```
.
├── run.sh                    # Главное интерактивное меню (пункты 1-9, b, c, f)
├── backup.sh                 # Полный бэкап планшета (APK + sysinfo + configs)
├── 01_pull_apks.sh           # Скачать APK с устройства (+ root)
├── 02_extract_strings.sh     # Декомпиляция + извлечение строк
├── 03_translate.py           # Перевод (Google / DeepSeek / Claude)
├── 04_rebuild.sh             # Пересборка + подпись APK
├── check_locales.py          # Анализ языкового покрытия
├── config.json               # API ключи и настройки переводчика
│
├── zeekr_full_scan.py        # DoIP/UDS диагностический сканер (raw BPF, 15 тестов)
├── zeekr_doip_scan.py        # DoIP сканер ECU + чтение DID
├── doip_diag.py              # DoIP диагностика (kernel sockets)
├── doip_raw.py               # Raw UDP DoIP (BPF)
├── doip_tcp_raw.py           # Raw TCP DoIP (BPF)
├── someip_region.py          # SOME/IP vehicleRegionInf GET/SET
│
├── zeekr_region_app/         # Android APK для смены языка через AdaptService
│   ├── build.sh
│   ├── AndroidManifest.xml
│   └── src/com/zeekr/langset/MainActivity.java
│
├── apks/                     # Скачанные APK
├── decompiled/               # Декомпилированные исходники
├── translated/               # Оригинальные и переведённые строки
├── recompiled/               # Готовые подписанные APK
├── backup/                   # Бэкапы планшета
└── signing/                  # debug.keystore (пароль: android)
```

## Скрипты перевода APK

### 03_translate.py — переводчики

| Движок | Стоимость | Качество | Использование |
|---|---|---|---|
| `google` | Бесплатно | Хорошее | `python3 03_translate.py -e google -t en` |
| `deepseek` | ~$0.001/1K | Лучше (контекст) | `python3 03_translate.py -e deepseek -t en` |
| `claude` | ~$0.003/1K | Лучшее | `python3 03_translate.py -e claude -t en` |

Автоматически определяет китайский как исходный язык по содержимому CJK-символов в `values/strings.xml`. Защищает плейсхолдеры (`%s`, `%1$d`, `\n`) от перевода. Дополняет частичный перевод — уже переведённые строки не трогает.

### Установка системных APK

Обычные приложения ставятся через `adb install -r`. Системные (в `/system-ext/priv-app/`) требуют:

```bash
adb root
adb remount
adb push app_signed.apk /system-ext/priv-app/AppName/AppName.apk
adb reboot
```

При использовании `run.sh` пункт 5 автоматически предлагает root push если обычная установка не удалась.

## Диагностика кластера (DoIP/UDS)

Приборная панель (DIS — Driver Information Screen) управляется отдельным ECU через CAN-шину. Доступ через OBD-II Ethernet:

**Оборудование:** Mac + USB Ethernet адаптер + BMW ENET кабель (F/G серия)

**Протокол:** DoIP (ISO 13400) -> VGM Gateway -> CAN -> DIS ECU -> UDS WriteDID

**Ключевые DID:**
- `0xF1B0` — LanguageConfig (11 = American English, 30 = Russian)
- `0xF1A2` — RegionConfig
- `0xF190` — VIN

`zeekr_full_scan.py` — автономный сканер (15 тестов):
1. Passive listen
2. ARP bidirectional check
3. ARP scan (/24 + car subnets)
4. ICMP ping
5. DoIP UDP (5 типов запросов)
6. UDS over UDP
7. DoIP Routing Activation (все варианты)
8. TCP port scan (100+ портов)
9. UDP port scan (30+ портов)
10. VLAN tagged frames (802.1Q)
11. Raw protocols (UDS, SOME/IP, XCP)
12. Proper DoIP TCP (ZDS-style sequence)
13. Full TCP port scan (1-65535)
14. Spoofed source IPs
15. Full UDS diagnostic session (ECU scan + DID read + language write)

## Конфигурация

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

## Автомобиль

- **Zeekr 001** (VIN: XXXXXXXXXXXXXXXXX)
- **Zeekr OS 6.7.2**, Android 12 (userdebug), Qualcomm SA8155
- **4 дисплея:** центральный 2560x1600, кластер 2560x536, HUD 1024x576, задний 1280x360
- **51 ECU** через DoIP Gateway (VGM) на `169.254.19.1:13400`
- **Платформа:** ECARX / Geely SEA

## Благодарности

- [maxim-saplin/zeekr_apk_mod](https://github.com/maxim-saplin/zeekr_apk_mod) — пионерская работа по переводу Zeekr APK
