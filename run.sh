#!/usr/bin/env bash
# run.sh — главное меню управления pipeline переводом APK

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
APKS_DIR="$SCRIPT_DIR/apks"
DECOMPILED_DIR="$SCRIPT_DIR/decompiled"
TRANSLATED_DIR="$SCRIPT_DIR/translated"
RECOMPILED_DIR="$SCRIPT_DIR/recompiled"
SIGNING_DIR="$SCRIPT_DIR/signing"

export JAVA_HOME="/opt/homebrew/opt/openjdk"
export PATH="$JAVA_HOME/bin:/opt/homebrew/share/android-commandlinetools/build-tools/35.0.1:$PATH"

# --- Цвета ---
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
BOLD='\033[1m'
RESET='\033[0m'

ok()   { echo -e "  ${GREEN}✓${RESET} $*"; }
warn() { echo -e "  ${YELLOW}!${RESET} $*"; }
err()  { echo -e "  ${RED}✗${RESET} $*"; }
info() { echo -e "  ${CYAN}→${RESET} $*"; }
hr()   { echo -e "${CYAN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${RESET}"; }

# --- Статус устройства ---
device_status() {
  local count
  count=$(adb devices 2>/dev/null | grep -c "device$" || true)
  if [ "$count" -gt 0 ]; then
    local model
    model=$(adb shell getprop ro.product.model 2>/dev/null | tr -d '\r' || echo "неизвестно")
    echo -e "${GREEN}подключён${RESET} ($model)"
  else
    echo -e "${RED}не подключён${RESET}"
  fi
}

# --- Статус папок ---
dir_status() {
  local dir="$1"
  if [ -d "$dir" ] && [ -n "$(ls "$dir" 2>/dev/null)" ]; then
    local count
    count=$(ls "$dir" | wc -l | tr -d ' ')
    echo -e "${GREEN}есть${RESET} ($count элем.)"
  else
    echo -e "${YELLOW}пусто${RESET}"
  fi
}

# --- Шапка с состоянием ---
print_header() {
  clear
  hr
  echo -e "  ${BOLD}APK Translation Pipeline${RESET}"
  hr
  echo -e "  Устройство:   $(device_status)"
  echo -e "  APK скачаны:  $(dir_status "$APKS_DIR")"
  echo -e "  Декомпил.:    $(dir_status "$DECOMPILED_DIR")"
  echo -e "  Переводы:     $(dir_status "$TRANSLATED_DIR/strings_translated")"
  echo -e "  Собранные:    $(dir_status "$RECOMPILED_DIR")"
  hr
  echo ""
  echo -e "  ${BOLD}Pipeline:${RESET}"
  echo -e "  ${CYAN}1)${RESET} Скачать APK с планшета"
  echo -e "  ${CYAN}2)${RESET} Извлечь строки (декомпиляция)"
  echo -e "  ${CYAN}3)${RESET} Перевести строки"
  echo -e "  ${CYAN}4)${RESET} Пересобрать и подписать APK"
  echo ""
  echo -e "  ${BOLD}Устройство:${RESET}"
  echo -e "  ${CYAN}5)${RESET} Установить APK на планшет"
  echo -e "  ${CYAN}6)${RESET} Очистить кеш приложения на планшете"
  echo ""
  echo -e "  ${BOLD}Утилиты:${RESET}"
  echo -e "  ${CYAN}7)${RESET} Проверить языковое покрытие APK"
  echo -e "  ${CYAN}8)${RESET} Управление бекапами"
  echo -e "  ${CYAN}9)${RESET} Переключить локаль на планшете"
  echo -e "  ${CYAN}b)${RESET} Полный бэкап планшета (APK + sysinfo)"
  echo -e "  ${CYAN}c)${RESET} Очистить временные файлы (локально)"
  echo -e "  ${CYAN}f)${RESET} Запустить весь pipeline (1→4)"
  echo -e "  ${CYAN}0)${RESET} Выход"
  echo ""
}

# --- Пауза ---
pause() {
  echo ""
  read -rp "  Нажмите Enter для продолжения..."
}

# --- Проверка устройства ---
require_device() {
  local count
  count=$(adb devices 2>/dev/null | grep -c "device$" || true)
  if [ "$count" -eq 0 ]; then
    err "Устройство не подключено"
    warn "Подключи планшет и включи USB-отладку"
    return 1
  fi
  return 0
}

# --- Выбор пакета из списка ---
pick_package() {
  local source_dir="$1"
  SELECTED_PACKAGE=""

  if [ ! -d "$source_dir" ] || [ -z "$(ls "$source_dir" 2>/dev/null)" ]; then
    err "Нет пакетов в $source_dir"
    return 1
  fi

  echo ""
  echo -e "  ${BOLD}Доступные пакеты:${RESET}"
  local i=0
  local pkg_array=()
  while IFS= read -r pkg; do
    [ -z "$pkg" ] && continue
    i=$((i + 1))
    pkg_array+=("$pkg")
    echo "  $i) $pkg"
  done < <(ls "$source_dir")
  echo "  a) Все пакеты"
  echo ""
  read -rp "  Выберите [1-$i / a]: " choice

  if [ "$choice" = "a" ]; then
    return 0
  fi
  if [[ "$choice" =~ ^[0-9]+$ ]] && [ "$choice" -ge 1 ] && [ "$choice" -le "$i" ]; then
    SELECTED_PACKAGE="${pkg_array[$((choice - 1))]}"
    return 0
  fi

  err "Неверный выбор"
  return 1
}

# --- Выбор пакета с устройства (через adb) ---
pick_device_package() {
  SELECTED_PACKAGE=""
  echo ""
  echo -e "  ${BOLD}Источник списка пакетов:${RESET}"
  echo "  1) Пользовательские приложения"
  echo "  2) Все приложения (включая системные)"
  echo "  3) Ввести имя пакета вручную"
  echo ""
  read -rp "  Выбор [1-3]: " src

  local packages=""
  case "$src" in
    1) packages=$(adb shell pm list packages -3 2>/dev/null | sed 's/package://' | tr -d '\r' | sort) ;;
    2) packages=$(adb shell pm list packages   2>/dev/null | sed 's/package://' | tr -d '\r' | sort) ;;
    3)
      read -rp "  Имя пакета: " SELECTED_PACKAGE
      return 0
      ;;
    *) err "Неверный выбор"; return 1 ;;
  esac

  echo ""
  echo -e "  ${BOLD}Пакеты на устройстве:${RESET}"
  local i=0
  local pkg_array=()
  while IFS= read -r pkg; do
    [ -z "$pkg" ] && continue
    i=$((i + 1))
    pkg_array+=("$pkg")
    echo "  $i) $pkg"
  done <<< "$packages"
  echo "  a) Все"
  echo ""
  read -rp "  Выберите [1-$i / a]: " choice

  if [ "$choice" = "a" ]; then
    SELECTED_PACKAGE="__all__"
    return 0
  fi
  if [[ "$choice" =~ ^[0-9]+$ ]] && [ "$choice" -ge 1 ] && [ "$choice" -le "$i" ]; then
    SELECTED_PACKAGE="${pkg_array[$((choice - 1))]}"
    return 0
  fi

  err "Неверный выбор"
  return 1
}

# =============================================================
# Шаг 1: Скачать APK
# =============================================================
step1_pull() {
  echo ""
  hr
  echo -e "  ${BOLD}Шаг 1: Скачать APK с планшета${RESET}"
  hr

  require_device || { pause; return; }

  echo ""
  echo "  Что скачать?"
  echo "  1) Пользовательские приложения"
  echo "  2) Системные приложения"
  echo "  3) Все приложения"
  echo "  4) Конкретный пакет"
  echo ""
  read -rp "  Выбор [1-4]: " sub

  local args=""
  case "$sub" in
    1) args="" ;;
    2) args="-s" ;;
    3) args="-a" ;;
    4)
      read -rp "  Имя пакета: " pkg
      args="-p $pkg"
      ;;
    *) warn "Неверный выбор"; pause; return ;;
  esac

  echo ""
  read -rp "  Использовать root для скачивания защищённых APK? [y/N]: " use_root
  [[ "$use_root" =~ ^[Yy]$ ]] && args="$args -r"

  echo ""
  bash "$SCRIPT_DIR/01_pull_apks.sh" $args

  # --- Предложить бекап после скачивания ---
  if [ -d "$APKS_DIR" ] && [ -n "$(ls "$APKS_DIR" 2>/dev/null)" ]; then
    echo ""
    read -rp "  Создать бекап скачанных APK? [Y/n]: " do_backup
    if [[ ! "$do_backup" =~ ^[Nn]$ ]]; then
      do_backup_apks
    fi
  fi

  pause
}

# --- Создать бекап папки apks/ ---
do_backup_apks() {
  local backup_base="$SCRIPT_DIR/backup"
  local timestamp
  timestamp=$(date +"%Y%m%d_%H%M%S")
  local backup_dir="$backup_base/$timestamp"

  echo ""
  info "Создаю бекап → backup/$timestamp/"
  mkdir -p "$backup_dir"

  # Копируем apks/
  if cp -R "$APKS_DIR/" "$backup_dir/apks"; then
    local size
    size=$(du -sh "$backup_dir" | cut -f1)
    ok "Бекап создан: backup/$timestamp/ ($size)"
  else
    err "Ошибка при создании бекапа"
    return 1
  fi

  # Сохранить манифест: список пакетов и дата
  {
    echo "Дата: $(date '+%Y-%m-%d %H:%M:%S')"
    echo "Устройство: $(adb shell getprop ro.product.model 2>/dev/null | tr -d '\r' || echo 'неизвестно')"
    echo "Android: $(adb shell getprop ro.build.version.release 2>/dev/null | tr -d '\r' || echo '?')"
    echo ""
    echo "Пакеты:"
    ls "$APKS_DIR" | sed 's/^/  /'
  } > "$backup_dir/manifest.txt"

  ok "Манифест: backup/$timestamp/manifest.txt"

  # Показать список бекапов
  echo ""
  echo -e "  ${BOLD}Существующие бекапы:${RESET}"
  ls "$backup_base" 2>/dev/null | while read -r b; do
    local bsize
    bsize=$(du -sh "$backup_base/$b" 2>/dev/null | cut -f1)
    echo "  $b  ($bsize)"
  done
}

# =============================================================
# Шаг 2: Извлечь строки
# =============================================================
step2_extract() {
  echo ""
  hr
  echo -e "  ${BOLD}Шаг 2: Декомпиляция и извлечение строк${RESET}"
  hr

  pick_package "$APKS_DIR" || { pause; return; }

  if [ -n "$SELECTED_PACKAGE" ]; then
    bash "$SCRIPT_DIR/02_extract_strings.sh" -p "$SELECTED_PACKAGE"
  else
    bash "$SCRIPT_DIR/02_extract_strings.sh"
  fi
  pause
}

# =============================================================
# Шаг 3: Перевести
# =============================================================
step3_translate() {
  echo ""
  hr
  echo -e "  ${BOLD}Шаг 3: Перевод строк${RESET}"
  hr

  pick_package "$TRANSLATED_DIR/strings_original" || { pause; return; }

  echo ""
  read -rp "  Код языка (ru/en/zh/de/fr/... или Enter — спросит скрипт): " lang

  echo ""
  echo -e "  ${BOLD}Выбор переводчика:${RESET}"
  echo "  1) Google Translate  (бесплатно, без ключа)"
  echo "  2) DeepSeek          (API key в config.json, батчевый)"
  echo "  3) Claude            (API key в config.json, батчевый, лучшее качество)"
  echo ""
  read -rp "  Выбор [1/2/3, Enter = из config.json]: " engine_choice

  local args=""
  [ -n "$SELECTED_PACKAGE" ] && args="$args -p $SELECTED_PACKAGE"
  [ -n "$lang" ]             && args="$args -t $lang"
  case "$engine_choice" in
    1) args="$args -e google" ;;
    2) args="$args -e deepseek" ;;
    3) args="$args -e claude" ;;
  esac

  python3 "$SCRIPT_DIR/03_translate.py" $args
  pause
}

# =============================================================
# Шаг 4: Пересобрать и подписать
# =============================================================
step4_rebuild() {
  echo ""
  hr
  echo -e "  ${BOLD}Шаг 4: Пересборка и подпись APK${RESET}"
  hr

  pick_package "$DECOMPILED_DIR" || { pause; return; }

  local args=""
  [ -n "$SELECTED_PACKAGE" ] && args="$args -p $SELECTED_PACKAGE"

  bash "$SCRIPT_DIR/04_rebuild.sh" $args
  pause
}

# =============================================================
# Шаг 5: Установить APK на планшет
# =============================================================
step5_install() {
  echo ""
  hr
  echo -e "  ${BOLD}Установка APK на планшет${RESET}"
  hr

  require_device || { pause; return; }

  if [ ! -d "$RECOMPILED_DIR" ] || [ -z "$(ls "$RECOMPILED_DIR"/*_signed.apk 2>/dev/null)" ]; then
    err "Нет подписанных APK в $RECOMPILED_DIR"
    warn "Сначала выполните шаг 4"
    pause
    return
  fi

  echo ""
  echo -e "  ${BOLD}Доступные APK:${RESET}"
  local i=0
  local apk_array=()
  for apk in "$RECOMPILED_DIR"/*_signed.apk; do
    [ -f "$apk" ] || continue
    i=$((i + 1))
    apk_array+=("$apk")
    local size
    size=$(du -sh "$apk" | cut -f1)
    echo "  $i) $(basename "$apk") ($size)"
  done
  echo "  a) Все"
  echo ""
  read -rp "  Выберите [1-$i / a]: " choice

  _install_apk() {
    local apk="$1"
    info "Устанавливаю $(basename "$apk")..."
    if adb install -r "$apk" 2>/dev/null; then
      ok "Установлено"
    else
      warn "Стандартная установка не удалась. Попробовать через root push?"
      read -rp "  Установить как системное приложение? [y/N]: " use_push
      if [[ "$use_push" =~ ^[Yy]$ ]]; then
        _install_system_apk "$apk"
      else
        err "Пропущено"
      fi
    fi
  }

  _install_system_apk() {
    local apk="$1"
    local pkg_name
    pkg_name=$(basename "$apk" | sed 's/_signed\.apk$//' | sed 's/_unsigned\.apk$//')

    info "Устанавливаю через root push..."
    if ! adb root 2>/dev/null | grep -qE "root|already"; then
      err "Не удалось получить root. Попробуйте adb root вручную."
      return 1
    fi
    sleep 1

    if ! adb remount 2>/dev/null | grep -qE "remount succeeded|already"; then
      warn "remount мог не сработать, пробуем всё равно..."
    fi

    # Найти оригинальный путь на устройстве
    local orig_path
    orig_path=$(adb shell pm path "$pkg_name" 2>/dev/null | head -1 | sed 's/package://' | tr -d '\r')
    if [ -n "$orig_path" ]; then
      info "Оригинальный путь: $orig_path"
      adb push "$apk" "$orig_path" 2>/dev/null
    else
      # Fallback: push to system-ext
      local target_dir="/system-ext/priv-app/$pkg_name"
      info "Путь не найден, создаю $target_dir"
      adb shell "mkdir -p $target_dir" 2>/dev/null
      adb push "$apk" "$target_dir/$(basename "$apk" | sed 's/_signed//')" 2>/dev/null
    fi

    if [ $? -eq 0 ]; then
      ok "Файл загружен. Нужна перезагрузка."
      read -rp "  Перезагрузить устройство? [y/N]: " do_reboot
      [[ "$do_reboot" =~ ^[Yy]$ ]] && adb reboot
    else
      err "Не удалось загрузить APK"
    fi
  }

  if [ "$choice" = "a" ]; then
    for apk in "${apk_array[@]}"; do _install_apk "$apk"; done
  elif [[ "$choice" =~ ^[0-9]+$ ]] && [ "$choice" -ge 1 ] && [ "$choice" -le "$i" ]; then
    _install_apk "${apk_array[$((choice - 1))]}"
  else
    err "Неверный выбор"
  fi

  pause
}

# =============================================================
# Шаг 6: Очистить кеш приложения на планшете
# =============================================================
step6_clear_cache() {
  echo ""
  hr
  echo -e "  ${BOLD}Очистка кеша приложения на планшете${RESET}"
  hr

  require_device || { pause; return; }

  pick_device_package || { pause; return; }

  _clear_pkg_cache() {
    local pkg="$1"
    info "Очищаю кеш: $pkg"
    if adb shell pm clear "$pkg" 2>/dev/null | grep -q "Success"; then
      ok "$pkg — кеш очищен"
    else
      # Попробовать через run-as (для отладочных приложений)
      if adb shell "run-as $pkg rm -rf /data/data/$pkg/cache/*" 2>/dev/null; then
        ok "$pkg — кеш очищен (run-as)"
      else
        warn "$pkg — не удалось очистить (нужны права или приложение не найдено)"
      fi
    fi
  }

  if [ "$SELECTED_PACKAGE" = "__all__" ]; then
    warn "Очистка кеша всех пакетов может занять время"
    read -rp "  Подтвердить? [y/N]: " yn
    [[ "$yn" =~ ^[Yy]$ ]] || { warn "Отменено"; pause; return; }
    local packages
    packages=$(adb shell pm list packages 2>/dev/null | sed 's/package://' | tr -d '\r')
    while IFS= read -r pkg; do
      [ -z "$pkg" ] && continue
      _clear_pkg_cache "$pkg"
    done <<< "$packages"
  else
    _clear_pkg_cache "$SELECTED_PACKAGE"
  fi

  pause
}

# =============================================================
# Шаг 7: Очистить временные файлы локально
# =============================================================
step7_clean() {
  echo ""
  hr
  echo -e "  ${BOLD}Очистка временных файлов (локально)${RESET}"
  hr
  echo ""
  echo "  Что удалить?"
  echo "  1) Декомпилированные исходники  ($DECOMPILED_DIR)"
  echo "  2) Промежуточные APK            (*_unsigned, *_aligned)"
  echo "  3) Скачанные APK                ($APKS_DIR)"
  echo "  4) Переводы                     ($TRANSLATED_DIR)"
  echo "  5) Собранные APK                ($RECOMPILED_DIR)"
  echo "  6) Всё кроме готовых APK и keystore"
  echo "  7) Полная очистка"
  echo ""
  read -rp "  Выбор [1-7]: " sub

  _confirm() {
    read -rp "  Удалить '$1'? [y/N]: " yn
    [[ "$yn" =~ ^[Yy]$ ]]
  }

  case "$sub" in
    1) _confirm "$DECOMPILED_DIR"  && rm -rf "$DECOMPILED_DIR"  && ok "Удалено" || warn "Отменено" ;;
    2)
      local n
      n=$(find "$RECOMPILED_DIR" \( -name "*_unsigned.apk" -o -name "*_aligned.apk" \) 2>/dev/null | wc -l | tr -d ' ')
      info "Промежуточных файлов: $n"
      _confirm "промежуточных APK" && \
        find "$RECOMPILED_DIR" \( -name "*_unsigned.apk" -o -name "*_aligned.apk" \) -delete 2>/dev/null && \
        ok "Удалено" || warn "Отменено"
      ;;
    3) _confirm "$APKS_DIR"       && rm -rf "$APKS_DIR"       && ok "Удалено" || warn "Отменено" ;;
    4) _confirm "$TRANSLATED_DIR" && rm -rf "$TRANSLATED_DIR" && ok "Удалено" || warn "Отменено" ;;
    5) _confirm "$RECOMPILED_DIR" && rm -rf "$RECOMPILED_DIR" && ok "Удалено" || warn "Отменено" ;;
    6)
      _confirm "decompiled + apks + translated" && \
        rm -rf "$DECOMPILED_DIR" "$APKS_DIR" "$TRANSLATED_DIR" && \
        ok "Удалено" || warn "Отменено"
      ;;
    7)
      _confirm "ВСЕГО (включая APK и keystore)" && \
        rm -rf "$DECOMPILED_DIR" "$APKS_DIR" "$TRANSLATED_DIR" "$RECOMPILED_DIR" "$SIGNING_DIR" && \
        ok "Удалено" || warn "Отменено"
      ;;
    *) warn "Неверный выбор" ;;
  esac

  pause
}

# =============================================================
# Шаг 7: Проверить языковое покрытие
# =============================================================
step7_check_locales() {
  echo ""
  hr
  echo -e "  ${BOLD}Проверка языкового покрытия APK${RESET}"
  hr

  SELECTED_PACKAGE=""
  pick_package "$DECOMPILED_DIR" || { pause; return; }

  echo ""
  read -rp "  Проверить конкретный язык? (ru/en/zh/... или Enter — показать все): " lang

  local args=""
  [ -n "$SELECTED_PACKAGE" ] && args="$args -p $SELECTED_PACKAGE"
  [ -n "$lang" ]             && args="$args -t $lang"

  python3 "$SCRIPT_DIR/check_locales.py" $args
  pause
}

# =============================================================
# Шаг 8: Управление бекапами
# =============================================================
step8_backups() {
  echo ""
  hr
  echo -e "  ${BOLD}Управление бекапами${RESET}"
  hr

  local backup_base="$SCRIPT_DIR/backup"

  echo ""
  echo "  1) Создать бекап прямо сейчас"
  echo "  2) Восстановить бекап"
  echo "  3) Удалить бекап"
  echo "  4) Показать список бекапов"
  echo ""
  read -rp "  Выбор [1-4]: " sub

  case "$sub" in
    1)
      if [ ! -d "$APKS_DIR" ] || [ -z "$(ls "$APKS_DIR" 2>/dev/null)" ]; then
        err "Нет скачанных APK в $APKS_DIR"
        warn "Сначала выполните шаг 1"
      else
        do_backup_apks
      fi
      ;;

    2)
      if [ ! -d "$backup_base" ] || [ -z "$(ls "$backup_base" 2>/dev/null)" ]; then
        err "Нет доступных бекапов"
      else
        echo ""
        echo -e "  ${BOLD}Доступные бекапы:${RESET}"
        local i=0
        local bk_array=()
        while IFS= read -r b; do
          [ -z "$b" ] && continue
          i=$((i + 1))
          bk_array+=("$b")
          local bsize
          bsize=$(du -sh "$backup_base/$b" 2>/dev/null | cut -f1)
          local manifest_info=""
          [ -f "$backup_base/$b/manifest.txt" ] && \
            manifest_info=$(head -1 "$backup_base/$b/manifest.txt" | sed 's/Дата: //')
          echo "  $i) $b  ($bsize)  $manifest_info"
        done < <(ls "$backup_base" | sort -r)
        echo ""
        read -rp "  Выберите бекап [1-$i]: " choice
        if [[ "$choice" =~ ^[0-9]+$ ]] && [ "$choice" -ge 1 ] && [ "$choice" -le "$i" ]; then
          local selected="${bk_array[$((choice - 1))]}"
          echo ""
          warn "Текущая папка apks/ будет заменена содержимым бекапа $selected"
          read -rp "  Подтвердить? [y/N]: " yn
          if [[ "$yn" =~ ^[Yy]$ ]]; then
            rm -rf "$APKS_DIR"
            cp -R "$backup_base/$selected/apks" "$APKS_DIR"
            ok "Восстановлено из бекапа $selected"
          else
            warn "Отменено"
          fi
        else
          err "Неверный выбор"
        fi
      fi
      ;;

    3)
      if [ ! -d "$backup_base" ] || [ -z "$(ls "$backup_base" 2>/dev/null)" ]; then
        err "Нет бекапов для удаления"
      else
        echo ""
        echo -e "  ${BOLD}Доступные бекапы:${RESET}"
        local i=0
        local bk_array=()
        while IFS= read -r b; do
          [ -z "$b" ] && continue
          i=$((i + 1))
          bk_array+=("$b")
          local bsize
          bsize=$(du -sh "$backup_base/$b" 2>/dev/null | cut -f1)
          echo "  $i) $b  ($bsize)"
        done < <(ls "$backup_base" | sort -r)
        echo "  a) Все бекапы"
        echo ""
        read -rp "  Выберите [1-$i / a]: " choice
        if [ "$choice" = "a" ]; then
          read -rp "  Удалить ВСЕ бекапы? [y/N]: " yn
          [[ "$yn" =~ ^[Yy]$ ]] && rm -rf "$backup_base" && ok "Все бекапы удалены" || warn "Отменено"
        elif [[ "$choice" =~ ^[0-9]+$ ]] && [ "$choice" -ge 1 ] && [ "$choice" -le "$i" ]; then
          local selected="${bk_array[$((choice - 1))]}"
          read -rp "  Удалить $selected? [y/N]: " yn
          [[ "$yn" =~ ^[Yy]$ ]] && rm -rf "$backup_base/$selected" && ok "Удалено" || warn "Отменено"
        else
          err "Неверный выбор"
        fi
      fi
      ;;

    4)
      if [ ! -d "$backup_base" ] || [ -z "$(ls "$backup_base" 2>/dev/null)" ]; then
        warn "Бекапов пока нет"
      else
        echo ""
        echo -e "  ${BOLD}Бекапы:${RESET}"
        while IFS= read -r b; do
          [ -z "$b" ] && continue
          local bsize
          bsize=$(du -sh "$backup_base/$b" 2>/dev/null | cut -f1)
          echo ""
          echo -e "  ${CYAN}$b${RESET}  ($bsize)"
          [ -f "$backup_base/$b/manifest.txt" ] && \
            sed 's/^/    /' "$backup_base/$b/manifest.txt"
        done < <(ls "$backup_base" | sort -r)
      fi
      ;;

    *) warn "Неверный выбор" ;;
  esac

  pause
}

# =============================================================
# Шаг 9: Переключить локаль на планшете
# =============================================================
step9_locale() {
  echo ""
  hr
  echo -e "  ${BOLD}Переключение локали на планшете${RESET}"
  hr

  require_device || { pause; return; }

  # Определить версию Android
  local api
  api=$(adb shell getprop ro.build.version.sdk 2>/dev/null | tr -d '\r')
  local android_ver
  android_ver=$(adb shell getprop ro.build.version.release 2>/dev/null | tr -d '\r')
  local model
  model=$(adb shell getprop ro.product.model 2>/dev/null | tr -d '\r')

  echo ""
  echo -e "  Устройство: ${CYAN}$model${RESET}"
  echo -e "  Android:    ${CYAN}$android_ver${RESET} (API $api)"

  # Показать текущую локаль
  local current_locale
  current_locale=$(adb shell getprop persist.sys.locale 2>/dev/null | tr -d '\r')
  [ -z "$current_locale" ] && \
    current_locale=$(adb shell settings get system system_locales 2>/dev/null | tr -d '\r')
  [ -z "$current_locale" ] || [ "$current_locale" = "null" ] && \
    current_locale="не задана (системная по умолчанию)"
  echo -e "  Текущая локаль: ${YELLOW}$current_locale${RESET}"
  echo ""

  # Метод смены локали зависит от версии Android
  if [ "$api" -ge 33 ] 2>/dev/null; then
    echo -e "  ${GREEN}✓ Android 13+ — смена локали сохраняется после перезагрузки${RESET}"
    local method="api33"
  else
    echo -e "  ${YELLOW}! Android < 13 — используется settings + принудительный перезапуск UI${RESET}"
    echo -e "  ${YELLOW}  Для гарантии сохранения потребуется перезагрузка устройства${RESET}"
    local method="legacy"
  fi

  echo ""
  echo -e "  ${BOLD}Выберите язык:${RESET}"
  echo "   1) English              (en-US)"
  echo "   2) Русский              (ru-RU)"
  echo "   3) 中文简体              (zh-CN)"
  echo "   4) 中文繁體              (zh-TW)"
  echo "   5) Deutsch              (de-DE)"
  echo "   6) Français             (fr-FR)"
  echo "   7) Español              (es-ES)"
  echo "   8) 日本語                (ja-JP)"
  echo "   9) 한국어                (ko-KR)"
  echo "  10) Türkçe               (tr-TR)"
  echo "  11) Polski               (pl-PL)"
  echo "  12) Українська           (uk-UA)"
  echo "  13) Ввести вручную"
  echo ""
  read -rp "  Выбор [1-13]: " lang_choice

  local locale=""
  case "$lang_choice" in
    1)  locale="en-US" ;;
    2)  locale="ru-RU" ;;
    3)  locale="zh-CN" ;;
    4)  locale="zh-TW" ;;
    5)  locale="de-DE" ;;
    6)  locale="fr-FR" ;;
    7)  locale="es-ES" ;;
    8)  locale="ja-JP" ;;
    9)  locale="ko-KR" ;;
    10) locale="tr-TR" ;;
    11) locale="pl-PL" ;;
    12) locale="uk-UA" ;;
    13)
      echo ""
      echo -e "  Формат BCP 47: язык-СТРАНА (например: en-US, zh-CN, pt-BR)"
      read -rp "  Введите локаль: " locale
      ;;
    *) warn "Неверный выбор"; pause; return ;;
  esac

  [ -z "$locale" ] && { err "Локаль не указана"; pause; return; }

  echo ""
  info "Применяю локаль: $locale ..."

  if [ "$method" = "api33" ]; then
    # Android 13+ — официальный метод, сохраняется после перезагрузки
    if adb shell cmd locale set-system-locale "$locale" 2>/dev/null; then
      ok "Локаль установлена: $locale"

      # Перезапустить SystemUI чтобы изменения применились без перезагрузки
      echo -n "  Перезапускаю SystemUI ... "
      adb shell am force-stop com.android.systemui 2>/dev/null || true
      sleep 1
      ok "готово"
    else
      err "Не удалось установить локаль через cmd locale"
    fi
  else
    # Android < 13 — через settings + persist.sys.locale
    local locale_settings="${locale//-/_}"  # en-US → en_US для старых версий

    # Установить через persist-свойства (сохраняется после перезагрузки)
    adb shell "setprop persist.sys.locale $locale" 2>/dev/null || true
    # Установить через settings (применяется немедленно)
    adb shell "settings put system system_locales $locale" 2>/dev/null || true
    # Сообщить системе об изменении
    adb shell "am broadcast -a android.intent.action.LOCALE_CHANGED" 2>/dev/null || true

    ok "Локаль установлена: $locale"
    echo ""
    warn "Для гарантированного сохранения после перезагрузки:"
    echo ""
    echo -e "  Перезагрузить устройство сейчас? (рекомендуется)"
    read -rp "  Перезагрузить? [y/N]: " do_reboot
    if [[ "$do_reboot" =~ ^[Yy]$ ]]; then
      info "Перезагружаю устройство..."
      adb reboot
      echo ""
      info "Устройство перезагружается. Подождите ~30 секунд."
    else
      warn "Без перезагрузки локаль может сброситься. Перезагрузите вручную."
    fi
  fi

  # Проверить результат (только если не ушли на перезагрузку)
  if [[ ! "${do_reboot:-n}" =~ ^[Yy]$ ]]; then
    sleep 1
    local new_locale
    new_locale=$(adb shell getprop persist.sys.locale 2>/dev/null | tr -d '\r')
    [ -z "$new_locale" ] && \
      new_locale=$(adb shell settings get system system_locales 2>/dev/null | tr -d '\r')
    echo ""
    echo -e "  Новая локаль на устройстве: ${GREEN}$new_locale${RESET}"
  fi

  pause
}

# =============================================================
# Очистить временные файлы
# =============================================================
step_clean() {
  echo ""
  hr
  echo -e "  ${BOLD}Очистка временных файлов (локально)${RESET}"
  hr
  echo ""
  echo "  Что удалить?"
  echo "  1) Декомпилированные исходники  ($DECOMPILED_DIR)"
  echo "  2) Промежуточные APK            (*_unsigned, *_aligned)"
  echo "  3) Скачанные APK                ($APKS_DIR)"
  echo "  4) Переводы                     ($TRANSLATED_DIR)"
  echo "  5) Собранные APK                ($RECOMPILED_DIR)"
  echo "  6) Всё кроме готовых APK и keystore"
  echo "  7) Полная очистка"
  echo ""
  read -rp "  Выбор [1-7]: " sub

  _confirm() {
    read -rp "  Удалить '$1'? [y/N]: " yn
    [[ "$yn" =~ ^[Yy]$ ]]
  }

  case "$sub" in
    1) _confirm "$DECOMPILED_DIR"  && rm -rf "$DECOMPILED_DIR"  && ok "Удалено" || warn "Отменено" ;;
    2)
      local n
      n=$(find "$RECOMPILED_DIR" \( -name "*_unsigned.apk" -o -name "*_aligned.apk" \) 2>/dev/null | wc -l | tr -d ' ')
      info "Промежуточных файлов: $n"
      _confirm "промежуточных APK" && \
        find "$RECOMPILED_DIR" \( -name "*_unsigned.apk" -o -name "*_aligned.apk" \) -delete 2>/dev/null && \
        ok "Удалено" || warn "Отменено"
      ;;
    3) _confirm "$APKS_DIR"       && rm -rf "$APKS_DIR"       && ok "Удалено" || warn "Отменено" ;;
    4) _confirm "$TRANSLATED_DIR" && rm -rf "$TRANSLATED_DIR" && ok "Удалено" || warn "Отменено" ;;
    5) _confirm "$RECOMPILED_DIR" && rm -rf "$RECOMPILED_DIR" && ok "Удалено" || warn "Отменено" ;;
    6)
      _confirm "decompiled + apks + translated" && \
        rm -rf "$DECOMPILED_DIR" "$APKS_DIR" "$TRANSLATED_DIR" && \
        ok "Удалено" || warn "Отменено"
      ;;
    7)
      _confirm "ВСЕГО (включая APK и keystore)" && \
        rm -rf "$DECOMPILED_DIR" "$APKS_DIR" "$TRANSLATED_DIR" "$RECOMPILED_DIR" "$SIGNING_DIR" && \
        ok "Удалено" || warn "Отменено"
      ;;
    *) warn "Неверный выбор" ;;
  esac

  pause
}

# =============================================================
# Полный бэкап планшета
# =============================================================
step_backup() {
  echo ""
  hr
  echo -e "  ${BOLD}Полный бэкап планшета${RESET}"
  hr

  require_device || { pause; return; }

  echo ""
  echo "  Что скачать?"
  echo "  1) Всё (system + user APK + sysinfo)"
  echo "  2) Только пользовательские APK + sysinfo"
  echo "  3) Только системные APK + sysinfo"
  echo "  4) Только системная информация (без APK)"
  echo ""
  read -rp "  Выбор [1-4]: " sub

  local args=""
  case "$sub" in
    1) ;;
    2) args="-u" ;;
    3) args="-s" ;;
    4) args="-n" ;;
    *) warn "Неверный выбор"; pause; return ;;
  esac

  echo ""
  read -rp "  Использовать root? [y/N]: " use_root
  [[ "$use_root" =~ ^[Yy]$ ]] && args="$args -r"

  bash "$SCRIPT_DIR/backup.sh" $args
  pause
}

# =============================================================
# Полный pipeline
# =============================================================
step_full() {
  echo ""
  hr
  echo -e "  ${BOLD}Полный pipeline (шаги 1 → 4)${RESET}"
  hr
  echo ""
  warn "Запустит все шаги последовательно"
  read -rp "  Продолжить? [y/N]: " yn
  [[ "$yn" =~ ^[Yy]$ ]] || return

  echo ""
  echo -e "  ${BOLD}--- Шаг 1 ---${RESET}"
  bash "$SCRIPT_DIR/01_pull_apks.sh"

  echo ""
  echo -e "  ${BOLD}--- Шаг 2 ---${RESET}"
  bash "$SCRIPT_DIR/02_extract_strings.sh"

  echo ""
  echo -e "  ${BOLD}--- Шаг 3 ---${RESET}"
  read -rp "  Код целевого языка (ru/en/zh/...): " lang
  python3 "$SCRIPT_DIR/03_translate.py" ${lang:+-t "$lang"}

  echo ""
  echo -e "  ${BOLD}--- Шаг 4 ---${RESET}"
  bash "$SCRIPT_DIR/04_rebuild.sh"

  echo ""
  ok "Pipeline завершён!"
  pause
}

# =============================================================
# Главный цикл
# =============================================================
while true; do
  print_header
  read -rp "  Выбор [0-9]: " choice
  case "$choice" in
    1) step1_pull ;;
    2) step2_extract ;;
    3) step3_translate ;;
    4) step4_rebuild ;;
    5) step5_install ;;
    6) step6_clear_cache ;;
    7) step7_check_locales ;;
    8) step8_backups ;;
    9) step9_locale ;;
    b) step_backup ;;
    c) step_clean ;;
    f) step_full ;;
    0) echo ""; echo "  Выход."; echo ""; exit 0 ;;
    *) warn "Неверный выбор"; sleep 1 ;;
  esac
done
