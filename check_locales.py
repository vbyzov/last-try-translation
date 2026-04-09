#!/usr/bin/env python3
"""
check_locales.py — анализ языкового покрытия APK
Показывает:
  - какие языки уже есть в пакете
  - процент покрытия каждого языка
  - можно ли переключить без пересборки
  - готовую команду ADB для переключения

Использование:
  python3 check_locales.py                        — все пакеты
  python3 check_locales.py -p com.example.app     — один пакет
  python3 check_locales.py -p com.example -t en   — проверить конкретный язык
"""

import os
import sys
import argparse
import subprocess
from pathlib import Path
from xml.etree import ElementTree as ET

SCRIPT_DIR = Path(__file__).parent
DECOMPILED_DIR = SCRIPT_DIR / "decompiled"

# Порог покрытия при котором считаем язык поддерживаемым
COVERAGE_THRESHOLD = 70  # %

LOCALE_NAMES = {
    "en": "English",
    "ru": "Русский",
    "zh": "中文 (Chinese)",
    "zh-rCN": "中文简体",
    "zh-rTW": "中文繁體",
    "de": "Deutsch",
    "fr": "Français",
    "es": "Español",
    "ja": "日本語",
    "ko": "한국어",
    "ar": "العربية",
    "pt": "Português",
    "it": "Italiano",
    "tr": "Türkçe",
    "pl": "Polski",
    "nl": "Nederlands",
    "uk": "Українська",
    "vi": "Tiếng Việt",
    "th": "ภาษาไทย",
    "id": "Bahasa Indonesia",
}

# Цвета
GREEN  = "\033[0;32m"
YELLOW = "\033[1;33m"
RED    = "\033[0;31m"
CYAN   = "\033[0;36m"
BOLD   = "\033[1m"
RESET  = "\033[0m"
GRAY   = "\033[0;37m"


def values_dir_to_lang(values_dir: str) -> str:
    """values-ru → ru, values-zh-rCN → zh-rCN, values → (default)"""
    if values_dir == "values":
        return "(default)"
    return values_dir[len("values-"):]


def count_strings(xml_path: Path) -> tuple[int, int]:
    """
    Считает строки в XML.
    Возвращает (всего, переводимых).
    """
    total = 0
    translatable = 0
    try:
        tree = ET.parse(xml_path)
        root = tree.getroot()
        for elem in root:
            if elem.tag not in ("string", "plurals", "string-array"):
                continue
            total += 1
            if elem.get("translatable", "true").lower() != "false":
                translatable += 1
    except ET.ParseError:
        pass
    return total, translatable


def collect_locale_stats(pkg_dir: Path) -> dict:
    """
    Собрать статистику по всем локалям пакета.
    Возвращает dict: lang_code → {count, translatable, files, dir}
    """
    stats = {}
    res_dir = pkg_dir / "res"
    if not res_dir.exists():
        return stats

    for values_dir in sorted(res_dir.iterdir()):
        if not values_dir.is_dir():
            continue
        if not values_dir.name.startswith("values"):
            continue

        lang = values_dir_to_lang(values_dir.name)
        xml_files = list(values_dir.glob("*.xml"))

        total = 0
        translatable = 0
        files = []
        for xml_file in xml_files:
            t, tr = count_strings(xml_file)
            if t > 0:
                total += t
                translatable += tr
                files.append(xml_file.name)

        if total > 0:
            stats[lang] = {
                "count": total,
                "translatable": translatable,
                "files": files,
                "dir": values_dir.name,
            }

    return stats


def get_device_android_version() -> int:
    """Получить версию Android на подключённом устройстве."""
    try:
        result = subprocess.run(
            ["adb", "shell", "getprop", "ro.build.version.sdk"],
            capture_output=True, text=True, timeout=5
        )
        return int(result.stdout.strip())
    except Exception:
        return 0


def check_device_connected() -> bool:
    try:
        result = subprocess.run(
            ["adb", "devices"], capture_output=True, text=True, timeout=5
        )
        return result.stdout.count("device") > 1
    except Exception:
        return False


def bar(pct: int, width: int = 20) -> str:
    filled = int(width * pct / 100)
    empty = width - filled
    if pct >= COVERAGE_THRESHOLD:
        color = GREEN
    elif pct >= 40:
        color = YELLOW
    else:
        color = RED
    return f"{color}{'█' * filled}{'░' * empty}{RESET} {pct:3d}%"


def analyze_package(pkg_name: str, target_lang: str | None = None):
    pkg_dir = DECOMPILED_DIR / pkg_name
    if not pkg_dir.exists():
        print(f"{RED}  Пакет не декомпилирован: {pkg_name}{RESET}")
        print(f"  Запустите сначала: ./02_extract_strings.sh -p {pkg_name}")
        return

    stats = collect_locale_stats(pkg_dir)
    if not stats:
        print(f"  {YELLOW}Нет ресурсных файлов{RESET}")
        return

    # Базовый язык — default (наибольший)
    default_stats = stats.get("(default)", {})
    default_count = default_stats.get("translatable", 0)

    # Если нет default — берём наибольший
    if default_count == 0:
        default_count = max((v["translatable"] for v in stats.values()), default=0)

    # --- Таблица языков ---
    print(f"\n  {'Папка':<20} {'Язык':<22} {'Строк':>6}   {'Покрытие'}")
    print(f"  {'-'*20} {'-'*22} {'-'*6}   {'-'*26}")

    supported = []
    partial = []

    for lang, info in stats.items():
        tr = info["translatable"]
        pct = int(tr * 100 / default_count) if default_count > 0 else 100
        pct = min(pct, 100)

        lang_name = LOCALE_NAMES.get(lang, lang)
        is_default = lang == "(default)"

        if is_default:
            label = f"{CYAN}(базовый){RESET}"
            coverage_bar = f"{CYAN}{'█' * 20}{RESET} base"
        else:
            coverage_bar = bar(pct)
            if pct >= COVERAGE_THRESHOLD:
                supported.append((lang, pct))
            elif pct > 0:
                partial.append((lang, pct))

        dir_label = f"{GRAY}{info['dir']}{RESET}"
        print(f"  {dir_label:<29} {lang_name:<22} {tr:>6}   {coverage_bar}")

    print()

    # --- Вывод по целевому языку ---
    check_langs = [target_lang] if target_lang else [l for l, _ in supported + partial]

    device_connected = check_device_connected()
    android_version = get_device_android_version() if device_connected else 0

    for lang in check_langs:
        if lang == "(default)":
            continue
        lang_info = stats.get(lang)
        lang_name = LOCALE_NAMES.get(lang, lang)

        if lang_info:
            tr = lang_info["translatable"]
            pct = int(tr * 100 / default_count) if default_count > 0 else 100
            pct = min(pct, 100)

            if pct >= COVERAGE_THRESHOLD:
                print(f"  {GREEN}✓ {lang_name} ({lang}) — переключение БЕЗ пересборки возможно ({pct}% покрытие){RESET}")
            else:
                print(f"  {YELLOW}~ {lang_name} ({lang}) — частичная поддержка ({pct}%), рекомендуется пересборка{RESET}")
        else:
            print(f"  {RED}✗ {lang_name} ({lang if lang else '?'}) — язык отсутствует, нужна пересборка{RESET}")

        # --- Команды ADB ---
        if lang_info and lang_info["translatable"] > 0:
            print()
            print(f"  {BOLD}Команды для переключения:{RESET}")

            # Android 13+ per-app
            if android_version >= 33 or android_version == 0:
                bcp47 = lang.replace("-r", "-")  # values-zh-rCN → zh-CN
                note = "" if android_version >= 33 else f"  {GRAY}(только Android 13+){RESET}"
                print(f"  {CYAN}# Per-app язык (Android 13+):{RESET}{note}")
                print(f"  adb shell cmd locale set-app-locales {pkg_name} --locales {bcp47}")
                print(f"  adb shell cmd locale get-app-locales {pkg_name}  {GRAY}# проверить{RESET}")
                print()

            # Системная локаль
            bcp47_system = lang.replace("-r", "-")
            print(f"  {CYAN}# Системная локаль (все приложения):{RESET}")
            print(f"  adb shell cmd locale set-system-locale {bcp47_system}")
            print()

            # Перезапуск приложения
            print(f"  {CYAN}# Перезапустить приложение:{RESET}")
            print(f"  adb shell am force-stop {pkg_name}")
            print(f"  adb shell am start $(adb shell cmd package resolve-activity --brief {pkg_name} | tail -1)")

        print()


def main():
    parser = argparse.ArgumentParser(description="Анализ языкового покрытия APK")
    parser.add_argument("-p", "--package", help="Имя пакета")
    parser.add_argument("-t", "--target",  help="Целевой язык для проверки (ru, en, zh...)")
    args = parser.parse_args()

    if not DECOMPILED_DIR.exists():
        print(f"{RED}ERROR: {DECOMPILED_DIR} не существует.{RESET}")
        print("Сначала запустите: ./02_extract_strings.sh")
        sys.exit(1)

    if args.package:
        packages = [args.package]
    else:
        packages = sorted(d.name for d in DECOMPILED_DIR.iterdir() if d.is_dir())

    if not packages:
        print("Нет декомпилированных пакетов.")
        sys.exit(0)

    device_connected = check_device_connected()
    android_version = get_device_android_version() if device_connected else 0

    print()
    print(f"  {BOLD}Анализ языкового покрытия{RESET}")
    print(f"  Порог для 'поддерживается': {COVERAGE_THRESHOLD}%")
    if device_connected:
        print(f"  Устройство: {GREEN}подключено{RESET}, Android API {android_version}")
    else:
        print(f"  Устройство: {YELLOW}не подключено{RESET} (команды ADB будут показаны)")
    print()

    for pkg in packages:
        print(f"{'━'*55}")
        print(f"  {BOLD}{pkg}{RESET}")
        analyze_package(pkg, args.target)

    print(f"{'━'*55}")


if __name__ == "__main__":
    main()
