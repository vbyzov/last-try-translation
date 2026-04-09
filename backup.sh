#!/usr/bin/env bash
# backup.sh — полный бэкап планшета Zeekr
# Использование:
#   ./backup.sh              — все приложения (system + user) + системная информация
#   ./backup.sh -u           — только пользовательские приложения
#   ./backup.sh -s           — только системные приложения
#   ./backup.sh -r           — с root (для защищённых APK)
#   ./backup.sh -n           — только системная информация (без APK)

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
MODE="all"  # all | user | system | noapk
ROOT_MODE=false
ROOT_METHOD=""

while getopts "usrn" opt; do
  case $opt in
    u) MODE="user" ;;
    s) MODE="system" ;;
    r) ROOT_MODE=true ;;
    n) MODE="noapk" ;;
    *) echo "Usage: $0 [-u|-s|-n] [-r]"; exit 1 ;;
  esac
done

# --- Проверки ---
if ! command -v adb &>/dev/null; then
  echo "ERROR: adb не найден. Установи: brew install android-platform-tools"
  exit 1
fi

DEVICE_COUNT=$(adb devices | grep -c "device$" || true)
if [ "$DEVICE_COUNT" -eq 0 ]; then
  echo "ERROR: Устройство не найдено."
  adb devices
  exit 1
fi

# --- Имя бэкапа ---
DEVICE_MODEL=$(adb shell getprop ro.product.model 2>/dev/null | tr -d '\r' | tr ' /' '_')
DEVICE_SERIAL=$(adb shell getprop ro.serialno 2>/dev/null | tr -d '\r')
TIMESTAMP=$(date +%Y%m%d_%H%M%S)
BACKUP_DIR="$SCRIPT_DIR/backup/${DEVICE_MODEL:-zeekr}_${TIMESTAMP}"

mkdir -p "$BACKUP_DIR/apks"
mkdir -p "$BACKUP_DIR/system_info"
mkdir -p "$BACKUP_DIR/configs"

echo "═══════════════════════════════════════════════════════"
echo "  ZEEKR FULL BACKUP"
echo "  Device: ${DEVICE_MODEL:-unknown} (${DEVICE_SERIAL:-?})"
echo "  Folder: $BACKUP_DIR"
echo "═══════════════════════════════════════════════════════"
echo ""

# --- Root ---
detect_root() {
  echo "[*] Проверка root..."
  local out
  out=$(adb root 2>&1)
  if echo "$out" | grep -qE "restarting adbd as root|already running as root"; then
    sleep 1
    ROOT_METHOD="adb_root"
    echo "  Root: adb root"
    return 0
  fi
  if adb shell "su -c 'id'" 2>/dev/null | grep -q "uid=0"; then
    ROOT_METHOD="su"
    echo "  Root: su"
    return 0
  fi
  echo "  Root: недоступен"
  return 1
}

pull_with_root() {
  local src="$1" dst="$2"
  if [ "$ROOT_METHOD" = "adb_root" ]; then
    adb pull "$src" "$dst" 2>/dev/null
  elif [ "$ROOT_METHOD" = "su" ]; then
    local tmp="/sdcard/.backup_tmp_$(basename "$src")"
    adb shell "su -c 'cp \"$src\" \"$tmp\"'" 2>/dev/null && \
    adb pull "$tmp" "$dst" 2>/dev/null
    local ret=$?
    adb shell "rm -f '$tmp'" 2>/dev/null || true
    return $ret
  fi
}

if [ "$ROOT_MODE" = "true" ]; then
  detect_root || true
  echo ""
fi

# ═══════════════════════════════════════════════════════════
# 1. СИСТЕМНАЯ ИНФОРМАЦИЯ
# ═══════════════════════════════════════════════════════════
echo "[1/4] Сохранение системной информации..."

# Свойства устройства
adb shell getprop > "$BACKUP_DIR/system_info/getprop.txt" 2>/dev/null || true
echo "  getprop — OK"

# Информация о сборке
for prop in \
  ro.build.display.id ro.build.version.release ro.build.version.sdk \
  ro.product.model ro.product.brand ro.product.device ro.product.locale \
  ro.hardware ro.hardware.type ro.serialno \
  ro.zeekr.version ro.zeekr.region ro.zeekr.vin \
  persist.sys.locale persist.sys.language persist.sys.country \
  persist.zeekr.carcfg.197 ro.build.fingerprint; do
  val=$(adb shell getprop "$prop" 2>/dev/null | tr -d '\r')
  [ -n "$val" ] && echo "  $prop = $val"
done | tee "$BACKUP_DIR/system_info/key_props.txt"

# Displays
adb shell dumpsys display 2>/dev/null | head -200 > "$BACKUP_DIR/system_info/display.txt" || true

# Дисковое пространство
adb shell df -h > "$BACKUP_DIR/system_info/disk.txt" 2>/dev/null || true
echo "  df — OK"

# Сетевые интерфейсы
adb shell ip addr > "$BACKUP_DIR/system_info/ip_addr.txt" 2>/dev/null || true
adb shell ip route > "$BACKUP_DIR/system_info/ip_route.txt" 2>/dev/null || true
echo "  network — OK"

# Запущенные сервисы
adb shell dumpsys activity services 2>/dev/null | head -500 > "$BACKUP_DIR/system_info/services.txt" || true
echo "  services — OK"

# Пользователи и аккаунты
adb shell pm list users > "$BACKUP_DIR/system_info/users.txt" 2>/dev/null || true

# Установленные features
adb shell pm list features > "$BACKUP_DIR/system_info/features.txt" 2>/dev/null || true

# Settings (system, secure, global)
for ns in system secure global; do
  adb shell settings list "$ns" > "$BACKUP_DIR/system_info/settings_${ns}.txt" 2>/dev/null || true
done
echo "  settings — OK"

# Locale / language info
adb shell "cmd locale get-system-locale 2>/dev/null || getprop persist.sys.locale" \
  > "$BACKUP_DIR/system_info/locale.txt" 2>/dev/null || true

# build.prop
adb pull /system/build.prop "$BACKUP_DIR/system_info/build.prop" 2>/dev/null || true
adb pull /vendor/build.prop "$BACKUP_DIR/system_info/vendor_build.prop" 2>/dev/null || true
echo "  build.prop — OK"

# ═══════════════════════════════════════════════════════════
# 2. КОНФИГУРАЦИИ ZEEKR
# ═══════════════════════════════════════════════════════════
echo ""
echo "[2/4] Конфигурации Zeekr..."

# SOME/IP config
adb pull /system/zeekr/someip/ "$BACKUP_DIR/configs/someip/" 2>/dev/null || true

# FOTA config
adb shell "ls /data/fota/ 2>/dev/null" > "$BACKUP_DIR/configs/fota_files.txt" 2>/dev/null || true
if [ "$ROOT_MODE" = "true" ] && [ -n "$ROOT_METHOD" ]; then
  mkdir -p "$BACKUP_DIR/configs/fota"
  for f in $(adb shell "su -c 'ls /data/fota/ 2>/dev/null'" 2>/dev/null | tr -d '\r'); do
    pull_with_root "/data/fota/$f" "$BACKUP_DIR/configs/fota/$f" 2>/dev/null || true
  done
fi

# Zeekr system configs
for dir in /system/zeekr /system/etc/zeekr /vendor/zeekr /vendor/etc; do
  dirname=$(echo "$dir" | tr '/' '_')
  adb pull "$dir" "$BACKUP_DIR/configs/$dirname" 2>/dev/null || true
done
echo "  configs — OK"

# ═══════════════════════════════════════════════════════════
# 3. APK ФАЙЛЫ
# ═══════════════════════════════════════════════════════════
if [ "$MODE" = "noapk" ]; then
  echo ""
  echo "[3/4] APK — пропущено (режим -n)"
else
  echo ""
  echo "[3/4] Скачивание APK ($MODE)..."

  # Получить список пакетов
  case "$MODE" in
    user)   PACKAGES=$(adb shell pm list packages -3 2>/dev/null | sed 's/package://' | tr -d '\r' | sort) ;;
    system) PACKAGES=$(adb shell pm list packages -s 2>/dev/null | sed 's/package://' | tr -d '\r' | sort) ;;
    all)    PACKAGES=$(adb shell pm list packages 2>/dev/null | sed 's/package://' | tr -d '\r' | sort) ;;
  esac

  TOTAL=$(echo "$PACKAGES" | grep -c . || true)
  echo "  Пакетов: $TOTAL"

  # Сохраняем полный список с версиями
  echo "# Package list — $(date)" > "$BACKUP_DIR/packages.txt"
  echo "$PACKAGES" >> "$BACKUP_DIR/packages.txt"

  # Подробная информация о каждом пакете
  echo "# Package details — $(date)" > "$BACKUP_DIR/packages_detail.txt"
  for pkg in $PACKAGES; do
    ver=$(adb shell dumpsys package "$pkg" 2>/dev/null | grep "versionName" | head -1 | sed 's/.*=//' | tr -d '\r')
    echo "$pkg=$ver" >> "$BACKUP_DIR/packages_detail.txt"
  done
  echo "  packages_detail.txt — OK"

  COUNT=0
  OK=0
  FAIL=0
  SKIP=0

  while IFS= read -r pkg; do
    [ -z "$pkg" ] && continue
    COUNT=$((COUNT + 1))

    # Получить пути к APK
    PATHS=$(adb shell pm path "$pkg" 2>/dev/null | sed 's/package://' | tr -d '\r')
    if [ -z "$PATHS" ]; then
      echo "  [$COUNT/$TOTAL] $pkg — SKIP (путь не найден)"
      SKIP=$((SKIP + 1))
      continue
    fi

    PKG_DIR="$BACKUP_DIR/apks/$pkg"
    mkdir -p "$PKG_DIR"

    pkg_ok=true
    while IFS= read -r apk_path; do
      apk_path=$(echo "$apk_path" | tr -d '[:space:]')
      [ -z "$apk_path" ] && continue
      fname=$(basename "$apk_path")

      if adb pull "$apk_path" "$PKG_DIR/$fname" 2>/dev/null; then
        : # ok
      elif [ "$ROOT_MODE" = "true" ] && [ -n "$ROOT_METHOD" ]; then
        if ! pull_with_root "$apk_path" "$PKG_DIR/$fname" 2>/dev/null; then
          pkg_ok=false
        fi
      else
        pkg_ok=false
      fi
    done <<< "$PATHS"

    if [ "$pkg_ok" = "true" ]; then
      OK=$((OK + 1))
      # Прогресс каждые 20 пакетов
      if [ $((COUNT % 20)) -eq 0 ]; then
        echo "  [$COUNT/$TOTAL] ... ($OK ok, $FAIL fail)"
      fi
    else
      FAIL=$((FAIL + 1))
      echo "  [$COUNT/$TOTAL] $pkg — FAIL"
    fi

  done <<< "$PACKAGES"

  echo "  Скачано: $OK / $TOTAL (ошибок: $FAIL, пропущено: $SKIP)"
fi

# ═══════════════════════════════════════════════════════════
# 4. МАНИФЕСТ
# ═══════════════════════════════════════════════════════════
echo ""
echo "[4/4] Создание манифеста..."

cat > "$BACKUP_DIR/manifest.txt" << MEOF
═══════════════════════════════════════════════════════════
ZEEKR BACKUP MANIFEST
═══════════════════════════════════════════════════════════
Date:     $(date)
Device:   ${DEVICE_MODEL:-unknown}
Serial:   ${DEVICE_SERIAL:-unknown}
Android:  $(adb shell getprop ro.build.version.release 2>/dev/null | tr -d '\r')
SDK:      $(adb shell getprop ro.build.version.sdk 2>/dev/null | tr -d '\r')
Build:    $(adb shell getprop ro.build.display.id 2>/dev/null | tr -d '\r')
Locale:   $(adb shell getprop persist.sys.locale 2>/dev/null | tr -d '\r')
VIN:      $(adb shell getprop ro.zeekr.vin 2>/dev/null | tr -d '\r')
Mode:     $MODE
Root:     $ROOT_MODE ($ROOT_METHOD)
MEOF

# Размер бэкапа
BACKUP_SIZE=$(du -sh "$BACKUP_DIR" | cut -f1)
echo "Backup size: $BACKUP_SIZE" >> "$BACKUP_DIR/manifest.txt"

echo ""
echo "═══════════════════════════════════════════════════════"
echo "  БЭКАП ЗАВЕРШЁН"
echo "  Папка: $BACKUP_DIR"
echo "  Размер: $BACKUP_SIZE"
echo "═══════════════════════════════════════════════════════"
