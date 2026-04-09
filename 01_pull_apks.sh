#!/usr/bin/env bash
# 01_pull_apks.sh — скачать APK с планшета через ADB
# Использование:
#   ./01_pull_apks.sh                  — все пользовательские приложения
#   ./01_pull_apks.sh -s               — все системные приложения
#   ./01_pull_apks.sh -s -r            — системные приложения с root доступом
#   ./01_pull_apks.sh -p com.example   — конкретный пакет
#   ./01_pull_apks.sh -r               — с root (для защищённых APK)

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
OUT_DIR="$SCRIPT_DIR/apks"
MODE="user"  # user | system | all
SINGLE_PACKAGE=""
ROOT_MODE=false
ROOT_METHOD=""  # "adb_root" | "su" | ""

# --- Параметры ---
while getopts "sp:ar" opt; do
  case $opt in
    s) MODE="system" ;;
    a) MODE="all" ;;
    p) SINGLE_PACKAGE="$OPTARG" ;;
    r) ROOT_MODE=true ;;
    *) echo "Usage: $0 [-s] [-a] [-r] [-p com.package.name]"; exit 1 ;;
  esac
done

# --- Проверка ADB ---
if ! command -v adb &>/dev/null; then
  echo "ERROR: adb не найден. Установи: brew install android-platform-tools"
  exit 1
fi

# --- Проверка устройства ---
DEVICE_COUNT=$(adb devices | grep -c "device$" || true)
if [ "$DEVICE_COUNT" -eq 0 ]; then
  echo "ERROR: Устройство не найдено. Подключи планшет и включи USB-отладку."
  echo ""
  echo "Текущий статус:"
  adb devices
  exit 1
fi

echo "Устройство найдено:"
adb devices | grep "device$"
echo ""

mkdir -p "$OUT_DIR"

# --- Определить доступный метод root ---
detect_root() {
  echo "Проверка root доступа..."

  # Метод 1: adb root (работает на эмуляторах и некоторых dev-устройствах)
  local out
  out=$(adb root 2>&1)
  if echo "$out" | grep -qE "restarting adbd as root|already running as root"; then
    sleep 1  # ждём перезапуска демона
    ROOT_METHOD="adb_root"
    echo "  Root метод: adb root (adb запущен от root)"
    return 0
  fi

  # Метод 2: su на устройстве (Magisk, SuperSU и т.п.)
  if adb shell "su -c 'id'" 2>/dev/null | grep -q "uid=0"; then
    ROOT_METHOD="su"
    echo "  Root метод: su (Magisk / SuperSU)"
    return 0
  fi

  ROOT_METHOD=""
  echo "  Root: недоступен (продолжаем без root)"
  return 1
}

# --- Скачать APK через root ---
pull_with_root() {
  local apk_path="$1"
  local dest="$2"

  if [ "$ROOT_METHOD" = "adb_root" ]; then
    # adb уже работает от root — обычный pull теперь работает
    adb pull "$apk_path" "$dest" 2>/dev/null
    return $?
  elif [ "$ROOT_METHOD" = "su" ]; then
    # Копируем во временный файл на sdcard, затем тянем
    local tmp="/sdcard/.apktmp_$$_$(basename "$apk_path")"
    if adb shell "su -c 'cp \"$apk_path\" \"$tmp\"'" 2>/dev/null; then
      adb pull "$tmp" "$dest" 2>/dev/null
      local ret=$?
      adb shell "rm -f '$tmp'" 2>/dev/null || true
      return $ret
    fi
    return 1
  fi
  return 1
}

# --- Активировать root если нужно ---
if [ "$ROOT_MODE" = "true" ]; then
  detect_root
  echo ""
fi

# --- Функция скачивания одного пакета ---
pull_package() {
  local pkg="$1"
  echo -n "  $pkg ... "

  # Получить путь к APK (может быть несколько — split APK)
  local paths
  paths=$(adb shell pm path "$pkg" 2>/dev/null | sed 's/package://' | tr -d '\r')

  if [ -z "$paths" ]; then
    echo "ПРОПУЩЕН (путь не найден)"
    return
  fi

  local pkg_dir="$OUT_DIR/$pkg"
  mkdir -p "$pkg_dir"

  local count=0
  while IFS= read -r apk_path; do
    apk_path=$(echo "$apk_path" | tr -d '[:space:]')
    [ -z "$apk_path" ] && continue

    local filename
    filename=$(basename "$apk_path")

    if adb pull "$apk_path" "$pkg_dir/$filename" 2>/dev/null; then
      count=$((count + 1))
    elif [ "$ROOT_MODE" = "true" ] && [ -n "$ROOT_METHOD" ]; then
      # Повторить через root
      echo -n "(root) "
      if pull_with_root "$apk_path" "$pkg_dir/$filename"; then
        count=$((count + 1))
      else
        echo ""
        echo "    WARNING: не удалось скачать через root: $apk_path"
      fi
    else
      echo ""
      echo "    WARNING: нет доступа к $apk_path (попробуй флаг -r для root)"
    fi
  done <<< "$paths"

  if [ "$count" -gt 0 ]; then
    echo "OK ($count файл(ов))"
  else
    echo "ОШИБКА"
    rmdir "$pkg_dir" 2>/dev/null || true
  fi
}

# --- Один пакет ---
if [ -n "$SINGLE_PACKAGE" ]; then
  echo "Скачиваем пакет: $SINGLE_PACKAGE"
  pull_package "$SINGLE_PACKAGE"
  echo "Готово. Файлы в: $OUT_DIR/$SINGLE_PACKAGE"
  exit 0
fi

# --- Список пакетов ---
case "$MODE" in
  user)
    echo "Режим: пользовательские приложения (-3)"
    PACKAGES=$(adb shell pm list packages -3 | sed 's/package://' | tr -d '\r' | sort)
    ;;
  system)
    echo "Режим: системные приложения (-s)"
    PACKAGES=$(adb shell pm list packages -s | sed 's/package://' | tr -d '\r' | sort)
    ;;
  all)
    echo "Режим: все приложения"
    PACKAGES=$(adb shell pm list packages | sed 's/package://' | tr -d '\r' | sort)
    ;;
esac

TOTAL=$(echo "$PACKAGES" | grep -c . || true)
echo "Найдено пакетов: $TOTAL"
echo ""

COUNT=0
FAILED=0

while IFS= read -r pkg; do
  [ -z "$pkg" ] && continue
  COUNT=$((COUNT + 1))
  echo "[$COUNT/$TOTAL]"
  pull_package "$pkg"
done <<< "$PACKAGES"

echo ""
echo "==============================="
echo "Готово!"
echo "Скачано папок: $OUT_DIR"
ls "$OUT_DIR" | wc -l | xargs echo "Пакетов:"
echo "==============================="
