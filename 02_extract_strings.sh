#!/usr/bin/env bash
# 02_extract_strings.sh — декомпилировать APK и извлечь переводимые строки
# Использование:
#   ./02_extract_strings.sh            — обработать все APK из папки apks/
#   ./02_extract_strings.sh -p com.x   — один пакет

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
APKS_DIR="$SCRIPT_DIR/apks"
DECOMPILED_DIR="$SCRIPT_DIR/decompiled"
STRINGS_DIR="$SCRIPT_DIR/translated/strings_original"
SINGLE_PACKAGE=""

while getopts "p:" opt; do
  case $opt in
    p) SINGLE_PACKAGE="$OPTARG" ;;
    *) echo "Usage: $0 [-p com.package.name]"; exit 1 ;;
  esac
done

# --- Проверки ---
if ! command -v apktool &>/dev/null; then
  echo "ERROR: apktool не найден"
  exit 1
fi

if [ ! -d "$APKS_DIR" ]; then
  echo "ERROR: Папка $APKS_DIR не существует. Сначала запусти 01_pull_apks.sh"
  exit 1
fi

mkdir -p "$DECOMPILED_DIR" "$STRINGS_DIR"

# --- Декомпилировать один APK ---
decompile_apk() {
  local pkg="$1"
  local apk_dir="$APKS_DIR/$pkg"
  local out_dir="$DECOMPILED_DIR/$pkg"

  # Найти base.apk или единственный apk (не split)
  local apk_file
  apk_file=$(find "$apk_dir" -name "base.apk" -o -name "*.apk" 2>/dev/null | grep -v "split_" | head -1)

  if [ -z "$apk_file" ]; then
    echo "  ПРОПУЩЕН: нет APK файла в $apk_dir"
    return 1
  fi

  echo -n "  Декомпилирую ... "

  if [ -d "$out_dir" ]; then
    echo "уже существует, пропускаю"
    return 0
  fi

  if apktool d -f -o "$out_dir" "$apk_file" 2>/dev/null; then
    echo "OK"
  else
    echo "ОШИБКА"
    rm -rf "$out_dir" 2>/dev/null || true
    return 1
  fi
}

# --- Извлечь строки из декомпилированного пакета ---
extract_strings() {
  local pkg="$1"
  local src_dir="$DECOMPILED_DIR/$pkg/res"
  local out_dir="$STRINGS_DIR/$pkg"

  if [ ! -d "$src_dir" ]; then
    echo "  ПРОПУЩЕН: нет res/ в $DECOMPILED_DIR/$pkg"
    return 1
  fi

  local found=0

  # strings.xml из всех values-* папок
  while IFS= read -r strings_file; do
    local values_dir
    values_dir=$(basename "$(dirname "$strings_file")")
    mkdir -p "$out_dir/$values_dir"
    cp "$strings_file" "$out_dir/$values_dir/strings.xml"
    found=$((found + 1))
  done < <(find "$src_dir" -name "strings.xml" -path "*/values*")

  # Другие XML с переводимым контентом (plurals, arrays)
  while IFS= read -r xml_file; do
    local values_dir filename
    values_dir=$(basename "$(dirname "$xml_file")")
    filename=$(basename "$xml_file")
    if grep -qE "<string|<plurals|<string-array" "$xml_file" 2>/dev/null; then
      mkdir -p "$out_dir/$values_dir"
      if [ ! -f "$out_dir/$values_dir/$filename" ]; then
        cp "$xml_file" "$out_dir/$values_dir/$filename"
        found=$((found + 1))
      fi
    fi
  done < <(find "$src_dir" -name "*.xml" -path "*/values*" ! -name "strings.xml")

  if [ "$found" -gt 0 ]; then
    echo "  Извлечено файлов: $found → $out_dir"
  else
    echo "  Нет переводимых строк"
  fi
}

# --- Статистика по локалям ---
show_stats() {
  local pkg="$1"
  local pkg_dir="$STRINGS_DIR/$pkg"
  [ ! -d "$pkg_dir" ] && return

  while IFS= read -r f; do
    local locale count
    locale=$(basename "$(dirname "$f")")
    count=$(grep -c "<string " "$f" 2>/dev/null || echo 0)
    echo "    $locale/strings.xml — $count строк"
  done < <(find "$pkg_dir" -name "strings.xml" | sort)
}

# --- Обработать пакет ---
process_package() {
  local pkg="$1"
  echo ""
  echo "=== $pkg ==="
  decompile_apk "$pkg" && extract_strings "$pkg" && show_stats "$pkg"
}

# --- Точка входа ---
if [ -n "$SINGLE_PACKAGE" ]; then
  process_package "$SINGLE_PACKAGE"
else
  PACKAGES=$(ls "$APKS_DIR")
  TOTAL=$(echo "$PACKAGES" | grep -c . || true)
  echo "Найдено пакетов: $TOTAL"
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
echo "Готово! Строки сохранены в:"
echo "  $STRINGS_DIR"
echo ""
echo "Структура:"
echo "  translated/strings_original/<package>/values/strings.xml"
echo "  translated/strings_original/<package>/values-ru/strings.xml"
echo "==============================="
