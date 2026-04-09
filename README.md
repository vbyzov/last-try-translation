# APK Translation Pipeline

Инструмент для локализации Android-приложений: скачивание APK с устройства через ADB, извлечение переводимых строк, машинный перевод и пересборка подписанного APK.

---

## Содержание

- [Быстрый старт](#быстрый-старт)
- [Требования](#требования)
- [Структура проекта](#структура-проекта)
- [Запуск](#запуск)
- [Описание скриптов](#описание-скриптов)
  - [run.sh — главное меню](#runsh--главное-меню)
  - [01_pull_apks.sh — скачать APK](#01_pull_apkssh--скачать-apk)
  - [02_extract_strings.sh — извлечь строки](#02_extract_stringssh--извлечь-строки)
  - [03_translate.py — перевести](#03_translatepy--перевести)
  - [04_rebuild.sh — пересобрать и подписать](#04_rebuildsh--пересобрать-и-подписать)
  - [check_locales.py — анализ языкового покрытия](#check_localespy--анализ-языкового-покрытия)
- [Pipeline целиком](#pipeline-целиком)
- [Конфигурация](#конфигурация)
- [Возможные доработки](#возможные-доработки)

---

## Быстрый старт

```bash
# Подключить планшет по USB, включить USB-отладку
./run.sh
```

Либо вручную по шагам:

```bash
./01_pull_apks.sh                          # скачать APK
./01_pull_apks.sh -s -r                    # системные APK с root
./02_extract_strings.sh                    # декомпилировать и извлечь строки
python3 03_translate.py -t en              # перевести через Google (бесплатно)
python3 03_translate.py -e deepseek -t en  # перевести через DeepSeek (API key)
./04_rebuild.sh                            # пересобрать и подписать
adb install recompiled/<pkg>_signed.apk   # установить
```

---

## Требования

| Инструмент | Версия | Установка |
|---|---|---|
| adb | 1.0.41+ | `brew install android-platform-tools` |
| apktool | 2.12+ | `brew install apktool` |
| java (OpenJDK) | 25+ | `brew install openjdk` |
| python3 | 3.9+ | встроен в macOS |
| deep-translator | 1.11+ | `pip3 install deep-translator` |
| Android build-tools | 35.0.1 | `sdkmanager "build-tools;35.0.1"` |

**Пути по умолчанию (macOS Apple Silicon):**
- Java: `/opt/homebrew/opt/openjdk`
- Android build-tools: `/opt/homebrew/share/android-commandlinetools/build-tools/35.0.1`
- Keystore: `./signing/debug.keystore` (создаётся автоматически)

---

## Структура проекта

```
mygreatestproject/
├── run.sh                        # Главное интерактивное меню
├── 01_pull_apks.sh               # Шаг 1: скачать APK с устройства (+ root)
├── 02_extract_strings.sh         # Шаг 2: декомпиляция + извлечение строк
├── 03_translate.py               # Шаг 3: машинный перевод (Google / DeepSeek)
├── 04_rebuild.sh                 # Шаг 4: пересборка + подпись APK
├── check_locales.py              # Анализ языкового покрытия APK
├── config.json                   # Настройки переводчика и API ключи
│
├── apks/                         # Скачанные APK (создаётся на шаге 1)
│   └── <package>/
│       ├── base.apk
│       └── split_config.arm64.apk
│
├── decompiled/                   # Декомпилированные исходники (шаг 2)
│   └── <package>/
│       ├── res/
│       ├── smali/
│       └── AndroidManifest.xml
│
├── translated/
│   ├── strings_original/         # Оригинальные строки (шаг 2)
│   │   └── <package>/
│   │       ├── values/strings.xml
│   │       └── values-ru/strings.xml
│   └── strings_translated/       # Переведённые строки (шаг 3)
│       └── <package>/
│           └── values-en/strings.xml
│
├── recompiled/                   # Готовые подписанные APK (шаг 4)
│   └── <package>_signed.apk
│
├── backup/                       # Бекапы (создаются по запросу)
│   └── 20260304_142500/
│       ├── apks/
│       └── manifest.txt
│
└── signing/
    └── debug.keystore            # Тестовый ключ подписи (создаётся автоматически)
```

---

## Запуск

```bash
./run.sh
```

Меню:

```
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  APK Translation Pipeline
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  Устройство:   подключён (Samsung Galaxy Tab)
  APK скачаны:  есть (5 элем.)
  Декомпил.:    пусто
  Переводы:     пусто
  Собранные:    пусто
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

  Pipeline:
  1) Скачать APK с планшета
  2) Извлечь строки (декомпиляция)
  3) Перевести строки
  4) Пересобрать и подписать APK

  Устройство:
  5) Установить APK на планшет
  6) Очистить кеш приложения на планшете

  Утилиты:
  7) Проверить языковое покрытие APK
  8) Управление бекапами
  9) Переключить локаль на планшете
  c) Очистить временные файлы (локально)
  f) Запустить весь pipeline (1→4)
  0) Выход
```

---

## Описание скриптов

---

### run.sh — главное меню

Интерактивное меню, объединяющее все шаги pipeline. Показывает текущее состояние (подключение устройства, наличие файлов в папках).

#### Функции

| Функция | Описание |
|---|---|
| `device_status()` | Проверяет подключение устройства через ADB, возвращает модель |
| `dir_status()` | Показывает наличие и количество файлов в папке |
| `print_header()` | Отрисовывает меню с текущим состоянием всех папок |
| `require_device()` | Завершает текущий шаг с ошибкой если устройство не подключено |
| `pick_package()` | Показывает список пакетов из локальной папки, возвращает выбор в `$SELECTED_PACKAGE` |
| `pick_device_package()` | Показывает список пакетов с устройства (user / all / ввод вручную) |
| `do_backup_apks()` | Создаёт бекап папки `apks/` с timestamp и `manifest.txt` |
| `step1_pull()` | Меню выбора типа приложений → вопрос об использовании root → запуск `01_pull_apks.sh` → предложение бекапа |
| `step2_extract()` | Выбор пакета → запуск `02_extract_strings.sh` |
| `step3_translate()` | Выбор пакета + язык + выбор движка (Google / DeepSeek) → запуск `03_translate.py` |
| `step4_rebuild()` | Выбор пакета → запуск `04_rebuild.sh` |
| `step5_install()` | Список подписанных APK → `adb install -r` |
| `step6_clear_cache()` | Выбор пакета с устройства → `adb shell pm clear` |
| `step7_check_locales()` | Выбор пакета → запуск `check_locales.py` |
| `step8_backups()` | Управление бекапами: создать / восстановить / удалить / просмотреть |
| `step9_locale()` | Переключить системную локаль на устройстве (Android 13+ и legacy) |
| `step_clean()` | Удалить временные файлы: декомпилированные, промежуточные APK, переводы и т.д. |
| `step_full()` | Запустить шаги 1→4 последовательно с одним вопросом о языке |

#### Пункт 8 — Управление бекапами

- **Создать** — копирует `apks/` в `backup/<timestamp>/`, создаёт `manifest.txt` с датой, моделью устройства и списком пакетов
- **Восстановить** — заменяет текущую папку `apks/` содержимым выбранного бекапа
- **Удалить** — удаляет один бекап или все
- **Просмотреть** — показывает список бекапов с размером и содержимым `manifest.txt`

#### Пункт 9 — Переключение локали

Определяет версию Android и выбирает метод:

| Android | Метод | Сохраняется после перезагрузки |
|---|---|---|
| 13+ (API ≥ 33) | `adb shell cmd locale set-system-locale <bcp47>` | ✅ Да |
| < 13 | `setprop persist.sys.locale` + `settings put system system_locales` | ⚠️ Предлагает `adb reboot` |

Поддерживаемые локали в меню: `en-US`, `ru-RU`, `zh-CN`, `zh-TW`, `de-DE`, `fr-FR`, `es-ES`, `ja-JP`, `ko-KR`, `tr-TR`, `pl-PL`, `uk-UA`, ввод вручную (BCP 47).

---

### 01_pull_apks.sh — скачать APK

Скачивает APK-файлы с подключённого Android-устройства через ADB. Поддерживает root для доступа к защищённым системным APK.

#### Использование

```bash
./01_pull_apks.sh              # пользовательские приложения
./01_pull_apks.sh -s           # системные приложения
./01_pull_apks.sh -s -r        # системные с root доступом
./01_pull_apks.sh -a -r        # все приложения с root
./01_pull_apks.sh -p com.x     # один конкретный пакет
./01_pull_apks.sh -p com.x -r  # конкретный пакет с root
```

#### Флаги

| Флаг | Описание |
|---|---|
| `-s` | Только системные приложения (`pm list packages -s`) |
| `-a` | Все приложения |
| `-p <pkg>` | Один конкретный пакет |
| `-r` | Включить root режим для скачивания защищённых APK |

#### Функции

| Функция | Описание |
|---|---|
| `detect_root()` | Определяет доступный метод root: пробует `adb root`, затем `su -c id` на устройстве. Результат сохраняется в `$ROOT_METHOD` |
| `pull_with_root <src> <dst>` | Скачивает APK через root: `adb root` — повторяет обычный pull; `su` — копирует в `/sdcard/.apktmp`, тянет, удаляет |
| `pull_package <pkg>` | Получает путь к APK через `pm path`, скачивает все файлы пакета. При ошибке и активном `-r` автоматически повторяет через root |

#### Методы root

| Метод | Когда работает |
|---|---|
| `adb root` | Эмуляторы, некоторые dev-устройства (перезапускает adb-демон от root) |
| `su` (Magisk/SuperSU) | Обычные устройства с root: копирует APK в `/sdcard/.apktmp_<pid>`, тянет, чистит |

#### Выходная структура

```
apks/
  com.example.app/
    base.apk
    split_config.arm64.apk    # если split APK
```

#### Особенности
- Корректно обрабатывает **split APK** (несколько файлов на пакет)
- Root используется как **fallback**: сначала пробует обычный pull, только при ошибке — root
- Показывает прогресс `[N/Total]` и метку `(root)` когда используется root

---

### 02_extract_strings.sh — извлечь строки

Декомпилирует APK через apktool и извлекает переводимые XML-ресурсы.

#### Использование

```bash
./02_extract_strings.sh              # все пакеты из apks/
./02_extract_strings.sh -p com.x     # один пакет
```

#### Функции

| Функция | Описание |
|---|---|
| `decompile_apk <pkg>` | Запускает `apktool d` для `base.apk`. Пропускает если уже декомпилировано |
| `extract_strings <pkg>` | Копирует `strings.xml` из всех `values-*/` в `translated/strings_original/` |
| `show_stats <pkg>` | Выводит количество строк по каждой локали |
| `process_package <pkg>` | Последовательно вызывает decompile → extract → show_stats |

#### Что извлекается

- `res/values/strings.xml` — базовый язык
- `res/values-XX/strings.xml` — все имеющиеся локали
- Любые другие `*.xml` в `values-*/` содержащие `<string>`, `<plurals>`, `<string-array>`

#### Особенности
- Ищет `base.apk` первым; если нет — берёт первый `.apk` не содержащий `split_` в имени
- Уже декомпилированные пакеты пропускаются (идемпотентность)

---

### 03_translate.py — перевести

Переводит извлечённые строки. Поддерживает два движка: **Google Translate** (бесплатно) и **DeepSeek** (API key, батчевый, контекстный). Умеет дополнять частичный перевод, не трогая уже переведённые строки.

#### Использование

```bash
python3 03_translate.py                          # все пакеты, движок из config.json
python3 03_translate.py -p com.example.app       # один пакет
python3 03_translate.py -t ru                    # без интерактивного вопроса
python3 03_translate.py -p com.x -t en           # один пакет на английский
python3 03_translate.py -e deepseek -t en        # через DeepSeek
python3 03_translate.py -e claude -t en          # через Claude
python3 03_translate.py -e google -t en          # через Google (принудительно)
```

#### Аргументы

| Аргумент | Описание |
|---|---|
| `-p`, `--package` | Имя пакета |
| `-t`, `--target` | Код целевого языка: `ru`, `en`, `zh`, `de`, `fr`, `es`, `ja`, `ko`, `ar`, `tr`, `uk`, `pt`, `it`, `pl`, `nl` |
| `-e`, `--engine` | Движок перевода: `google` (по умолчанию), `deepseek` или `claude` |

#### Переводчики

| Движок | Стоимость | Скорость | Качество | Требует |
|---|---|---|---|---|
| `google` | Бесплатно | ~50ms/строка | Хорошее | `deep-translator` |
| `deepseek` | ~$0.001/1K токенов | Батч 50 строк за 1 запрос | Лучше (видит контекст) | API key в `config.json` |
| `claude` | ~$0.003/1K токенов | Батч 50 строк за 1 запрос | Лучшее (понимает UI контекст) | API key в `config.json` |

#### Ключевые функции

| Функция | Описание |
|---|---|
| `load_config()` | Загружает `config.json`, возвращает настройки движка и API ключи |
| `make_translator(engine, source, target, config)` | Фабрика: создаёт `GoogleTranslator`, `DeepSeekTranslator` или `ClaudeTranslator` |
| `GoogleTranslator.translate_batch(texts)` | Переводит по одной строке с задержкой 50ms |
| `DeepSeekTranslator.translate_batch(texts)` | Отправляет батч строк одним запросом к DeepSeek API, возвращает JSON-массив |
| `ClaudeTranslator.translate_batch(texts)` | Отправляет батч строк одним запросом к Anthropic API с system-промптом для UI локализации |
| `get_best_source_locale(pkg_dir)` | Сканирует все `values-*/strings.xml`, выбирает папку с наибольшим числом строк как источник |
| `load_strings(xml_path)` | Парсит XML, возвращает `dict[name → {tag, text, translatable, elem}]` |
| `protect_placeholders(text)` | Заменяет `%s`, `%1$d`, `\n` и т.п. на токены `XPLACEHOLDERX0X` перед переводом |
| `restore_placeholders(text, tokens)` | Восстанавливает оригинальные плейсхолдеры после перевода |
| `should_skip(text)` | Пропускает строки: пустые, только цифры/спецсимволы, URL, имена пакетов, константы |
| `build_translated_xml(...)` | Двухпроходный алгоритм: 1) собирает все строки для перевода, 2) батчем переводит, 3) строит XML |
| `process_package(pkg, target_lang, engine, config)` | Определяет источник, загружает частичный перевод, запускает перевод, сохраняет |

#### Логика DeepSeek (батчевый режим)

```
1. Собрать все строки требующие перевода → список texts[]
2. Разбить на батчи по batch_size (по умолчанию 50)
3. Для каждого батча → один запрос к DeepSeek API:
   prompt: "Translate from X to Y. Return JSON: {"t": [...]}"
4. Сопоставить ответы с именами строк
5. Построить XML
```

#### Логика дополнения перевода

1. Ищет уже переведённые строки в `strings_original/<pkg>/values-<lang>/`
2. Затем в `strings_translated/<pkg>/values-<lang>/` (из предыдущего запуска)
3. Переводит только строки, **отсутствующие** в найденном переводе
4. Итог: `Переведено: N, уже было: M, пропущено: K`

#### Что НЕ переводится
- Строки с атрибутом `translatable="false"`
- Пустые строки
- Строки, состоящие только из цифр, символов или спецсимволов
- URL (`http://`, `https://`, `www.`)
- Имена пакетов вида `com.example.app`
- Константы в верхнем регистре длиной до 20 символов (`MAX_COUNT`, `DEBUG_MODE`)

---

### 04_rebuild.sh — пересобрать и подписать

Вставляет переведённые строки в декомпилированный пакет, пересобирает APK и подписывает его.

#### Использование

```bash
./04_rebuild.sh                  # все пакеты
./04_rebuild.sh -p com.example   # один пакет
./04_rebuild.sh -t ru            # явно указать язык перевода
```

#### Флаги

| Флаг | Описание |
|---|---|
| `-p <pkg>` | Один пакет |
| `-t <lang>` | Код языка перевода (если не указан — определяется по папкам в `strings_translated/`) |

#### Функции

| Функция | Описание |
|---|---|
| `create_keystore()` | Создаёт `signing/debug.keystore` через `keytool` если файл отсутствует. Пароль: `android`, alias: `androiddebugkey` |
| `find_translation_lang <pkg>` | Возвращает первый найденный `values-XX` в `strings_translated/<pkg>/` |
| `inject_translations <pkg> <lang>` | Копирует все `*.xml` из `strings_translated/<pkg>/values-<lang>/` в `decompiled/<pkg>/res/values-<lang>/` |
| `rebuild_apk <pkg>` | Запускает: `apktool b` → `zipalign -f -v 4` → `apksigner sign` → `apksigner verify`. Удаляет промежуточные файлы |
| `process_package <pkg>` | Последовательно: find_lang → inject → rebuild |

#### Цепочка сборки

```
decompiled/<pkg>/   →  apktool b  →  _unsigned.apk
                    →  zipalign   →  _aligned.apk
                    →  apksigner  →  _signed.apk  ✓
```

#### Параметры подписи (debug)
- Keystore: `signing/debug.keystore`
- Пароль: `android`
- Key alias: `androiddebugkey`
- Алгоритм: RSA 2048, срок 10000 дней

> ⚠️ Для публикации в Google Play необходим production-ключ. Debug-ключ подходит только для тестирования.

---

### check_locales.py — анализ языкового покрытия

Анализирует декомпилированные ресурсы и определяет, поддерживает ли приложение нужный язык без пересборки.

#### Использование

```bash
python3 check_locales.py                          # все пакеты
python3 check_locales.py -p com.example.app       # один пакет
python3 check_locales.py -p com.x -t en           # проверить конкретный язык
```

#### Аргументы

| Аргумент | Описание |
|---|---|
| `-p`, `--package` | Имя пакета |
| `-t`, `--target` | Проверить конкретный язык (код BCP 47) |

#### Функции

| Функция | Описание |
|---|---|
| `collect_locale_stats(pkg_dir)` | Сканирует все `values-*/` директории, считает строки в каждой |
| `get_best_source_locale()` | Возвращает путь к наиболее полному файлу строк |
| `bar(pct)` | Цветная полоска прогресса: зелёная ≥70%, жёлтая ≥40%, красная <40% |
| `analyze_package(pkg, target_lang)` | Выводит таблицу покрытия и команды ADB для переключения |
| `get_device_android_version()` | Запрашивает `ro.build.version.sdk` с устройства |

#### Вывод

```
  Папка                Язык                   Строк   Покрытие
  -------------------- ---------------------- ------  --------------------------
  values               (базовый)                 342  ████████████████████ base
  values-en            English                   298  ████████████████░░░░  87%
  values-ru            Русский                    45  ████░░░░░░░░░░░░░░░░  13%

  ✓ English — переключение БЕЗ пересборки возможно (87% покрытие)

  Команды для переключения:
  # Per-app язык (Android 13+):
  adb shell cmd locale set-app-locales com.example.app --locales en
  # Системная локаль:
  adb shell cmd locale set-system-locale en
```

#### Константы

| Константа | Значение | Описание |
|---|---|---|
| `COVERAGE_THRESHOLD` | `70` | Минимальный % для статуса «поддерживается» |

---

## Pipeline целиком

```
Планшет (USB)
    │
    ▼
01_pull_apks.sh ──────────────── apks/<pkg>/base.apk
    │
    ▼
02_extract_strings.sh ─────────── decompiled/<pkg>/res/
                                   translated/strings_original/<pkg>/values*/
    │
    ▼
03_translate.py ───────────────── translated/strings_translated/<pkg>/values-en/
    │
    ▼
04_rebuild.sh ─────────────────── recompiled/<pkg>_signed.apk
    │
    ▼
adb install
```

---

## Конфигурация

### config.json

Главный файл настроек переводчика:

```json
{
  "translator": "google",
  "deepseek": {
    "api_key": "sk-...",
    "model": "deepseek-chat",
    "batch_size": 50
  }
}
```

| Поле | Значения | Описание |
|---|---|---|
| `translator` | `"google"` / `"deepseek"` / `"claude"` | Движок по умолчанию (можно переопределить флагом `-e`) |
| `deepseek.api_key` | `"sk-..."` | API ключ с [platform.deepseek.com/api_keys](https://platform.deepseek.com/api_keys) |
| `deepseek.model` | `"deepseek-chat"` | Модель DeepSeek (DeepSeek-V3). Также доступна `"deepseek-reasoner"` |
| `deepseek.batch_size` | `50` | Строк на один запрос к API |
| `claude.api_key` | `"sk-ant-..."` | API ключ с [console.anthropic.com/settings/keys](https://console.anthropic.com/settings/keys) |
| `claude.model` | `"claude-sonnet-4-6"` | Модель Claude. Варианты: `claude-sonnet-4-6`, `claude-opus-4-6`, `claude-haiku-4-5-20251001` |
| `claude.batch_size` | `50` | Строк на один запрос к API |

### Пути окружения

Задаются в начале `run.sh` и `04_rebuild.sh`:

```bash
JAVA_HOME="/opt/homebrew/opt/openjdk"
ANDROID_BUILD_TOOLS="/opt/homebrew/share/android-commandlinetools/build-tools/35.0.1"
```

### Прочие настройки

Порог покрытия языка в `check_locales.py`:

```python
COVERAGE_THRESHOLD = 70  # %
```

Задержка между запросами для Google Translate в `03_translate.py`:

```python
time.sleep(0.05)  # 50ms между строками (только Google, DeepSeek — батч)
```

---

## Реализованные доработки

- [x] **Поддержка root** — скачивание защищённых системных APK через `adb root` или `su` (Magisk)
- [x] **DeepSeek переводчик** — батчевый контекстный перевод через API, настраивается в `config.json`

## Возможные доработки

- [ ] **Поддержка AAB** (Android App Bundle) — сейчас только APK
- [ ] **Параллельный перевод** — использовать `ThreadPoolExecutor` для ускорения Google-режима
- [ ] **Глоссарий** — JSON-файл с терминами которые не нужно переводить или переводить определённым образом
- [ ] **Diff-режим** — показывать только изменённые строки между двумя версиями APK
- [ ] **Production-подпись** — поддержка кастомного keystore через параметры `04_rebuild.sh`
- [ ] **Веб-интерфейс** — простой локальный UI вместо bash-меню
- [ ] **Экспорт в XLIFF / PO** — для интеграции с профессиональными CAT-инструментами (Poedit, OmegaT)
- [ ] **Автоматическая проверка** — запуск приложения и скриншот после установки для визуальной проверки
- [ ] **Claude API** — альтернативный переводчик с возможностью задать tone of voice и контекст приложения
