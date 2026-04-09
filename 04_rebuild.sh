#!/usr/bin/env bash
# 04_rebuild.sh — вставить переводы, пересобрать APK и подписать
# Использование:
#   ./04_rebuild.sh                    — все пакеты
#   ./04_rebuild.sh -p com.example     — один пакет
#   ./04_rebuild.sh -t ru              — указать язык перевода (по умолчанию ищет сам)

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
DECOMPILED_DIR="$SCRIPT_DIR/decompiled"
TRANSLATED_DIR="$SCRIPT_DIR/translated/strings_translated"
RECOMPILED_DIR="$SCRIPT_DIR/recompiled"
KEYSTORE="$SCRIPT_DIR/signing/debug.keystore"
ANDROID_BUILD_TOOLS="/opt/homebrew/share/android-commandlinetools/build-tools/35.0.1"
JAVA_HOME_PATH="/opt/homebrew/opt/openjdk"
SINGLE_PACKAGE=""
TARGET_LANG=""

while getopts "p:t:" opt; do
  case $opt in
    p) SINGLE_PACKAGE="$OPTARG" ;;
    t) TARGET_LANG="$OPTARG" ;;
    *) echo "Usage: $0 [-p com.package.name] [-t ru]"; exit 1 ;;
  esac
done

export JAVA_HOME="$JAVA_HOME_PATH"
export PATH="$JAVA_HOME/bin:$ANDROID_BUILD_TOOLS:$PATH"

# --- Проверки ---
for tool in apktool java; do
  if ! command -v "$tool" &>/dev/null; then
    echo "ERROR: $tool не найден"
    exit 1
  fi
done

if [ ! -f "$ANDROID_BUILD_TOOLS/apksigner" ]; then
  echo "ERROR: apksigner не найден в $ANDROID_BUILD_TOOLS"
  exit 1
fi

if [ ! -d "$TRANSLATED_DIR" ]; then
  echo "ERROR: $TRANSLATED_DIR не существует. Сначала запусти 03_translate.py"
  exit 1
fi

mkdir -p "$RECOMPILED_DIR" "$(dirname "$KEYSTORE")"

# --- Создать keystore если не существует ---
create_keystore() {
  if [ -f "$KEYSTORE" ]; then
    return 0
  fi

  echo "Создаю тестовый keystore для подписи..."
  keytool -genkeypair \
    -keystore "$KEYSTORE" \
    -alias androiddebugkey \
    -keyalg RSA \
    -keysize 2048 \
    -validity 10000 \
    -storepass android \
    -keypass android \
    -dname "CN=Android Debug,O=Android,C=US" 2>/dev/null
  echo "  Keystore создан: $KEYSTORE"
  echo "  Пароль: android"
}

# --- Найти доступные переводы для пакета ---
find_translation_lang() {
  local pkg="$1"
  local pkg_dir="$TRANSLATED_DIR/$pkg"

  if [ -n "$TARGET_LANG" ]; then
    echo "$TARGET_LANG"
    return
  fi

  if [ ! -d "$pkg_dir" ]; then
    echo ""
    return
  fi

  # Взять первую найденную values-XX папку
  local lang_dir
  lang_dir=$(ls "$pkg_dir" | grep "^values-" | head -1)
  if [ -n "$lang_dir" ]; then
    echo "${lang_dir#values-}"
  else
    echo ""
  fi
}

# --- Вставить переводы в декомпилированную папку ---
inject_translations() {
  local pkg="$1"
  local lang="$2"
  local decompiled="$DECOMPILED_DIR/$pkg"
  local translations="$TRANSLATED_DIR/$pkg/values-$lang"

  if [ ! -d "$translations" ]; then
    echo "  WARNING: нет переводов для $pkg (values-$lang)"
    return 1
  fi

  local target_res="$decompiled/res/values-$lang"
  mkdir -p "$target_res"

  local count=0
  for xml_file in "$translations"/*.xml; do
    [ -f "$xml_file" ] || continue
    cp "$xml_file" "$target_res/"
    count=$((count + 1))
  done

  echo "  Вставлено файлов: $count → res/values-$lang/"
}

# --- Пересобрать APK ---
rebuild_apk() {
  local pkg="$1"
  local decompiled="$DECOMPILED_DIR/$pkg"
  local unsigned="$RECOMPILED_DIR/${pkg}_unsigned.apk"
  local aligned="$RECOMPILED_DIR/${pkg}_aligned.apk"
  local signed="$RECOMPILED_DIR/${pkg}_signed.apk"

  echo -n "  Сборка apktool ... "
  if apktool b -f "$decompiled" -o "$unsigned" 2>/dev/null; then
    echo "OK"
  else
    echo "ОШИБКА"
    echo "  Попробуйте запустить вручную: apktool b $decompiled -o $unsigned"
    return 1
  fi

  # zipalign
  echo -n "  zipalign ... "
  if "$ANDROID_BUILD_TOOLS/zipalign" -f -v 4 "$unsigned" "$aligned" 2>/dev/null; then
    echo "OK"
  else
    echo "ОШИБКА (продолжаем без выравнивания)"
    cp "$unsigned" "$aligned"
  fi

  # Подписать
  echo -n "  Подпись apksigner ... "
  if "$ANDROID_BUILD_TOOLS/apksigner" sign \
    --ks "$KEYSTORE" \
    --ks-pass pass:android \
    --key-pass pass:android \
    --ks-key-alias androiddebugkey \
    --out "$signed" \
    "$aligned" 2>/dev/null; then
    echo "OK"
  else
    echo "ОШИБКА при подписи"
    return 1
  fi

  # Проверить подпись
  echo -n "  Проверка подписи ... "
  if "$ANDROID_BUILD_TOOLS/apksigner" verify "$signed" 2>/dev/null; then
    echo "OK"
  else
    echo "WARNING: не удалось проверить"
  fi

  # Очистить промежуточные файлы
  rm -f "$unsigned" "$aligned"

  local size
  size=$(du -sh "$signed" | cut -f1)
  echo "  Готово: $signed ($size)"
}

# --- Обработать один пакет ---
process_package() {
  local pkg="$1"
  echo ""
  echo "=== $pkg ==="

  # Проверить декомпилированную папку
  if [ ! -d "$DECOMPILED_DIR/$pkg" ]; then
    echo "  ПРОПУЩЕН: нет декомпилированной папки. Запусти 02_extract_strings.sh"
    return
  fi

  # Найти язык перевода
  local lang
  lang=$(find_translation_lang "$pkg")
  if [ -z "$lang" ]; then
    echo "  ПРОПУЩЕН: нет переводов в $TRANSLATED_DIR/$pkg"
    return
  fi

  echo "  Язык перевода: $lang"

  inject_translations "$pkg" "$lang" || return
  rebuild_apk "$pkg" || return
}

# --- Точка входа ---
create_keystore

if [ -n "$SINGLE_PACKAGE" ]; then
  process_package "$SINGLE_PACKAGE"
else
  PACKAGES=$(ls "$DECOMPILED_DIR" 2>/dev/null || true)
  if [ -z "$PACKAGES" ]; then
    echo "Нет декомпилированных пакетов в $DECOMPILED_DIR"
    exit 1
  fi

  TOTAL=$(echo "$PACKAGES" | grep -c . || true)
  COUNT=0
  while IFS= read -r pkg; do
    [ -z "$pkg" ] && continue
    COUNT=$((COUNT + 1))
    echo -n "[$COUNT/$TOTAL] "
    process_package "$pkg"
  done <<< "$PACKAGES"
fi

echo ""
echo "==============================="
echo "Готово! Подписанные APK в:"
echo "  $RECOMPILED_DIR"
echo ""
ls "$RECOMPILED_DIR"/*_signed.apk 2>/dev/null | while read -r f; do
  echo "  $(basename "$f")  $(du -sh "$f" | cut -f1)"
done
echo ""
echo "Установка на устройство:"
echo ""
echo "  Обычные приложения:"
echo "    adb install -r $RECOMPILED_DIR/<package>_signed.apk"
echo ""
echo "  Системные приложения (если adb install не работает):"
echo "    adb root"
echo "    adb remount"
echo "    adb push $RECOMPILED_DIR/<package>_signed.apk /system-ext/priv-app/<AppDir>/<AppName>.apk"
echo "    adb reboot"
echo "==============================="
