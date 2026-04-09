#!/usr/bin/env python3
"""
03_translate.py — перевести строки из strings_original
Поддерживаемые движки:
  - google   (бесплатно, по умолчанию, через deep-translator)
  - deepseek (API key в config.json, батчевый перевод)
  - claude   (API key в config.json, батчевый, лучшее качество)

Использование:
  python3 03_translate.py                        — все пакеты, движок из config.json
  python3 03_translate.py -p com.example.app     — один пакет
  python3 03_translate.py -p com.x -t ru         — без интерактивного вопроса
  python3 03_translate.py -e deepseek -t en      — через DeepSeek
  python3 03_translate.py -e claude -t en        — через Claude
  python3 03_translate.py -e google              — через Google (принудительно)
"""

import os
import sys
import re
import json
import argparse
import time
import warnings
from pathlib import Path
from xml.etree import ElementTree as ET

warnings.filterwarnings("ignore")

try:
    from deep_translator import GoogleTranslator as _GoogleTranslator
except ImportError:
    print("ERROR: pip3 install deep-translator")
    sys.exit(1)

# --- Пути ---
SCRIPT_DIR  = Path(__file__).parent
ORIGINAL_DIR   = SCRIPT_DIR / "translated" / "strings_original"
TRANSLATED_DIR = SCRIPT_DIR / "translated" / "strings_translated"
CONFIG_FILE    = SCRIPT_DIR / "config.json"

# Коды языков
LOCALE_NAMES = {
    "values":    "default (вероятно английский)",
    "values-en": "English",
    "values-ru": "Русский",
    "values-zh": "中文 (Chinese)",
    "values-de": "Deutsch",
    "values-fr": "Français",
    "values-es": "Español",
    "values-ja": "日本語",
    "values-ko": "한국어",
    "values-ar": "العربية",
    "values-pt": "Português",
    "values-it": "Italiano",
    "values-tr": "Türkçe",
    "values-pl": "Polski",
    "values-nl": "Nederlands",
    "values-uk": "Українська",
}

LANG_CODE_MAP = {
    "ru": "ru", "en": "en", "zh": "zh-CN", "de": "de",
    "fr": "fr", "es": "es", "ja": "ja", "ko": "ko",
    "ar": "ar", "pt": "pt", "it": "it", "tr": "tr",
    "pl": "pl", "nl": "nl", "uk": "uk",
}

LANG_NAMES = {
    "ru": "Russian", "en": "English", "zh": "Chinese (Simplified)",
    "de": "German",  "fr": "French",  "es": "Spanish",
    "ja": "Japanese","ko": "Korean",  "ar": "Arabic",
    "pt": "Portuguese", "it": "Italian", "tr": "Turkish",
    "pl": "Polish",  "nl": "Dutch",   "uk": "Ukrainian",
}


# =============================================================
# Загрузка конфига
# =============================================================

def load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            return json.loads(CONFIG_FILE.read_text())
        except json.JSONDecodeError:
            pass
    return {"translator": "google", "deepseek": {"api_key": "", "model": "deepseek-chat", "batch_size": 50}}


# =============================================================
# Обёртка для Google Translate
# =============================================================

class GoogleTranslator:
    def __init__(self, source: str, target: str):
        self._t = _GoogleTranslator(source=source, target=target)

    def translate(self, text: str) -> str:
        result = self._t.translate(text)
        time.sleep(0.05)
        return result or text

    def translate_batch(self, texts: list[str]) -> list[str]:
        return [self.translate(t) for t in texts]


# =============================================================
# DeepSeek переводчик
# =============================================================

class DeepSeekTranslator:
    """
    Переводчик на базе DeepSeek API (совместим с OpenAI API).
    Отправляет строки батчами в одном запросе — быстрее и точнее
    чем поштучная отправка, т.к. модель видит контекст соседних строк.
    """

    API_URL = "https://api.deepseek.com/v1/chat/completions"

    def __init__(self, source: str, target: str, api_key: str,
                 model: str = "deepseek-chat", batch_size: int = 50):
        if not api_key:
            print("\nERROR: DeepSeek API key не задан.")
            print("  1. Получи ключ на https://platform.deepseek.com/api_keys")
            print(f"  2. Открой {CONFIG_FILE}")
            print('  3. Вставь ключ в поле "deepseek" → "api_key"')
            sys.exit(1)

        self.source     = source
        self.target     = target
        self.api_key    = api_key
        self.model      = model
        self.batch_size = batch_size

        self._source_name = LANG_NAMES.get(source, source)
        self._target_name = LANG_NAMES.get(target, target)

        # Проверить доступность requests
        try:
            import requests as _r
            self._requests = _r
        except ImportError:
            print("ERROR: pip3 install requests")
            sys.exit(1)

    def _call_api(self, prompt: str) -> str:
        """Отправить один запрос к DeepSeek API."""
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
        }
        resp = self._requests.post(
            self.API_URL, headers=headers, json=payload, timeout=60
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]

    def translate_batch(self, texts: list[str]) -> list[str]:
        """
        Перевести список строк батчами.
        Возвращает список переводов того же размера.
        """
        results = list(texts)  # fallback: оригинал

        # Разбить на батчи
        for batch_start in range(0, len(texts), self.batch_size):
            batch = texts[batch_start : batch_start + self.batch_size]

            # Строки которые нужно переводить (не пустые)
            indices = [i for i, t in enumerate(batch) if t and t.strip()]
            to_translate = [batch[i] for i in indices]

            if not to_translate:
                continue

            prompt = (
                f"Translate the following Android app UI strings from "
                f"{self._source_name} to {self._target_name}.\n\n"
                f"Rules:\n"
                f"- Return ONLY valid JSON: {{\"t\": [\"translation1\", \"translation2\", ...]}}\n"
                f"- Preserve ALL format specifiers exactly as-is: %s %d %1$s %2$d \\n \\t\n"
                f"- Preserve XML entities: &amp; &lt; &gt; &apos; &quot;\n"
                f"- Keep the same number of items in the same order\n"
                f"- Do not add explanations\n\n"
                f"Strings to translate:\n"
                f"{json.dumps(to_translate, ensure_ascii=False)}"
            )

            try:
                raw = self._call_api(prompt)
                parsed = json.loads(raw)
                translations = parsed.get("t", [])

                if len(translations) == len(to_translate):
                    for local_i, global_i in enumerate(indices):
                        results[batch_start + global_i] = translations[local_i]
                else:
                    print(f"\n  WARNING: DeepSeek вернул {len(translations)} строк вместо {len(to_translate)}, использую оригинал для этого батча")

            except Exception as e:
                print(f"\n  WARNING: ошибка DeepSeek API: {e}")

        return results

    def translate(self, text: str) -> str:
        return self.translate_batch([text])[0]


# =============================================================
# Claude переводчик
# =============================================================

class ClaudeTranslator:
    """
    Переводчик на базе Claude API (Anthropic).
    Батчевый режим: отправляет до batch_size строк в одном запросе.
    Claude хорошо понимает контекст UI-строк и точно сохраняет
    плейсхолдеры и XML-сущности.
    """

    API_URL = "https://api.anthropic.com/v1/messages"
    API_VERSION = "2023-06-01"

    def __init__(self, source: str, target: str, api_key: str,
                 model: str = "claude-sonnet-4-6", batch_size: int = 50):
        if not api_key:
            print("\nERROR: Claude API key не задан.")
            print("  1. Получи ключ на https://console.anthropic.com/settings/keys")
            print(f"  2. Открой {CONFIG_FILE}")
            print('  3. Вставь ключ в поле "claude" → "api_key"')
            sys.exit(1)

        self.source     = source
        self.target     = target
        self.api_key    = api_key
        self.model      = model
        self.batch_size = batch_size

        self._source_name = LANG_NAMES.get(source, source)
        self._target_name = LANG_NAMES.get(target, target)

        try:
            import requests as _r
            self._requests = _r
        except ImportError:
            print("ERROR: pip3 install requests")
            sys.exit(1)

    def _call_api(self, texts: list[str]) -> list[str]:
        """Отправить один батч строк в Claude API, вернуть список переводов."""
        system_prompt = (
            "You are a professional Android app localization expert. "
            "Translate UI strings accurately and naturally. "
            "You MUST return ONLY a valid JSON object in format: {\"t\": [...]} "
            "with exactly the same number of items as in the input. "
            "Preserve ALL Android format specifiers exactly as-is: "
            "%s %d %f %1$s %2$d and escape sequences \\n \\t. "
            "Preserve XML entities: &amp; &lt; &gt; &apos; &quot;. "
            "Do not add any explanation or text outside the JSON."
        )

        user_prompt = (
            f"Translate these Android app strings from {self._source_name} "
            f"to {self._target_name}:\n\n"
            f"{json.dumps(texts, ensure_ascii=False)}"
        )

        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": self.API_VERSION,
            "content-type": "application/json",
        }
        payload = {
            "model": self.model,
            "max_tokens": 4096,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }

        resp = self._requests.post(
            self.API_URL, headers=headers, json=payload, timeout=120
        )
        resp.raise_for_status()

        raw = resp.json()["content"][0]["text"].strip()

        # Извлечь JSON даже если модель добавила лишний текст
        match = re.search(r'\{.*"t"\s*:\s*\[.*?\]\s*\}', raw, re.DOTALL)
        if match:
            raw = match.group(0)

        parsed = json.loads(raw)
        return parsed.get("t", [])

    def translate_batch(self, texts: list[str]) -> list[str]:
        """Перевести список строк батчами, вернуть список переводов того же размера."""
        results = list(texts)

        for batch_start in range(0, len(texts), self.batch_size):
            batch = texts[batch_start : batch_start + self.batch_size]

            indices = [i for i, t in enumerate(batch) if t and t.strip()]
            to_translate = [batch[i] for i in indices]

            if not to_translate:
                continue

            try:
                translations = self._call_api(to_translate)

                if len(translations) == len(to_translate):
                    for local_i, global_i in enumerate(indices):
                        results[batch_start + global_i] = translations[local_i]
                else:
                    print(f"\n  WARNING: Claude вернул {len(translations)} строк вместо {len(to_translate)}, использую оригинал для этого батча")

            except Exception as e:
                print(f"\n  WARNING: ошибка Claude API: {e}")

        return results

    def translate(self, text: str) -> str:
        return self.translate_batch([text])[0]


# =============================================================
# Утилиты работы со строками
# =============================================================

def detect_language_from_strings(xml_path: Path) -> str:
    """Detect language by examining string content for CJK characters."""
    try:
        tree = ET.parse(xml_path)
        root = tree.getroot()
        cjk_count = 0
        latin_count = 0
        for elem in root:
            if elem.tag == "string" and elem.text:
                text = elem.text.strip()
                for ch in text:
                    if '\u4e00' <= ch <= '\u9fff' or '\u3400' <= ch <= '\u4dbf':
                        cjk_count += 1
                    elif 'a' <= ch.lower() <= 'z':
                        latin_count += 1
        if cjk_count > latin_count and cjk_count > 10:
            return "zh"
    except:
        pass
    return "en"


def values_dir_to_lang(values_dir: str, xml_path: Path | None = None) -> str:
    if values_dir == "values":
        # Auto-detect: Chinese cars have Chinese in default values/
        if xml_path and xml_path.exists():
            return detect_language_from_strings(xml_path)
        return "en"
    parts = values_dir.split("-", 1)
    return parts[1] if len(parts) > 1 else "en"


def count_strings_in_file(xml_path: Path) -> int:
    try:
        tree = ET.parse(xml_path)
        root = tree.getroot()
        count = 0
        for elem in root:
            if elem.tag == "string":
                if elem.get("translatable", "true").lower() != "false":
                    count += 1
            elif elem.tag in ("plurals", "string-array"):
                count += 1
        return count
    except ET.ParseError:
        return 0


def get_best_source_locale(pkg_dir: Path) -> tuple[str, Path]:
    best_locale, best_count, best_path = None, 0, None
    for values_dir in sorted(pkg_dir.iterdir()):
        if not values_dir.is_dir():
            continue
        strings_file = values_dir / "strings.xml"
        if not strings_file.exists():
            xml_files = list(values_dir.glob("*.xml"))
            if not xml_files:
                continue
            strings_file = xml_files[0]
        count = count_strings_in_file(strings_file)
        if count > best_count:
            best_count, best_locale, best_path = count, values_dir.name, strings_file
    return best_locale, best_path


def load_strings(xml_path: Path) -> dict[str, dict]:
    result = {}
    try:
        tree = ET.parse(xml_path)
        root = tree.getroot()
        for elem in root:
            name = elem.get("name")
            if not name:
                continue
            translatable = elem.get("translatable", "true").lower() != "false"
            if elem.tag == "string":
                result[name] = {"tag": "string", "text": elem.text or "",
                                "translatable": translatable, "elem": elem}
            elif elem.tag == "plurals":
                result[name] = {"tag": "plurals",
                                "items": {item.get("quantity"): item.text for item in elem},
                                "translatable": translatable, "elem": elem}
            elif elem.tag == "string-array":
                result[name] = {"tag": "string-array",
                                "items": [item.text for item in elem],
                                "translatable": translatable, "elem": elem}
    except ET.ParseError as e:
        print(f"  WARNING: не удалось разобрать {xml_path}: {e}")
    return result


PLACEHOLDER_RE = re.compile(r'%(?:\d+\$)?[sdfe]|\\n|\\t')


def protect_placeholders(text: str) -> tuple[str, dict]:
    tokens, counter = {}, [0]
    def replace(m):
        token = f"XPLACEHOLDERX{counter[0]}X"
        tokens[token] = m.group(0)
        counter[0] += 1
        return token
    return PLACEHOLDER_RE.sub(replace, text), tokens


def restore_placeholders(text: str, tokens: dict) -> str:
    for token, original in tokens.items():
        text = text.replace(token, original)
    return text


def should_skip(text: str) -> bool:
    if not text or not text.strip():
        return True
    s = text.strip()
    # Pure numbers/punctuation/symbols
    if re.fullmatch(r'[\d\s\W]+', s):
        return True
    if s.startswith(("http://", "https://", "www.")):
        return True
    # Java-style package names
    if re.fullmatch(r'[a-z][a-z0-9_.]+\.[a-z][a-z0-9_.]+', s):
        return True
    # ALL_CAPS constants (but not CJK)
    if re.fullmatch(r'[A-Z_\d]+', s) and len(s) < 20:
        return True
    # Single character (unless CJK)
    if len(s) == 1 and ord(s) < 0x2000:
        return True
    return False


# =============================================================
# Построение переведённого XML
# =============================================================

def build_translated_xml(
    source_strings: dict,
    existing_strings: dict,
    translator,       # GoogleTranslator | DeepSeekTranslator
    pkg_name: str,
    is_batch: bool = False,
) -> ET.Element:
    """
    Строит XML с переводами.
    Для DeepSeek использует батчевый режим: сначала собирает все строки,
    переводит одним запросом, затем собирает XML.
    """
    root_elem = ET.Element("resources")
    root_elem.text = "\n    "

    to_translate: list[tuple[str, str, str | None]] = []  # (name, tag, text_or_none)
    skipped = already = 0

    # Первый проход: определить что нужно переводить
    for name, info in source_strings.items():
        if not info["translatable"]:
            skipped += 1
            continue
        if name in existing_strings:
            already += 1
            continue
        if info["tag"] == "string":
            if not should_skip(info["text"]):
                protected, _ = protect_placeholders(info["text"])
                to_translate.append((name, "string", protected))
        elif info["tag"] == "plurals":
            for qty, val in info.get("items", {}).items():
                if val and not should_skip(val):
                    protected, _ = protect_placeholders(val)
                    to_translate.append((name, f"plurals:{qty}", protected))
        elif info["tag"] == "string-array":
            for idx, val in enumerate(info.get("items", [])):
                if val and not should_skip(val):
                    protected, _ = protect_placeholders(val)
                    to_translate.append((name, f"array:{idx}", protected))

    # Батчевый перевод
    translated_map: dict[tuple, str] = {}
    if to_translate:
        texts = [t for _, _, t in to_translate]
        print(f"  Отправляю {len(texts)} строк в переводчик...", flush=True)
        translated = translator.translate_batch(texts)

        for (name, tag_key, original), result in zip(to_translate, translated):
            # Восстановить плейсхолдеры
            _, tokens = protect_placeholders(
                source_strings[name]["text"] if tag_key == "string"
                else original
            )
            # protect_placeholders нам нужен только для tokens, но tokens
            # уже встроены в protected строку — восстановим через restore
            restored = restore_placeholders(result, {
                f"XPLACEHOLDERX{i}X": v
                for i, v in enumerate(
                    PLACEHOLDER_RE.findall(
                        source_strings[name]["text"] if tag_key == "string"
                        else (
                            source_strings[name]["items"].get(tag_key.split(":")[1], "")
                            if tag_key.startswith("plurals:")
                            else (source_strings[name]["items"][int(tag_key.split(":")[1])] or "")
                        )
                    )
                )
            })
            translated_map[(name, tag_key)] = restored

    # Второй проход: строим XML
    done = 0
    for name, info in source_strings.items():
        if not info["translatable"]:
            continue

        elem = ET.SubElement(root_elem, info["tag"])
        elem.set("name", name)
        elem.tail = "\n    "

        if name in existing_strings:
            existing = existing_strings[name]
            if info["tag"] == "string":
                elem.text = existing.get("text", "")
            elif info["tag"] == "plurals":
                for qty, val in existing.get("items", {}).items():
                    item = ET.SubElement(elem, "item")
                    item.set("quantity", qty)
                    item.text = val
            elif info["tag"] == "string-array":
                for val in existing.get("items", []):
                    item = ET.SubElement(elem, "item")
                    item.text = val
            continue

        done += 1
        if info["tag"] == "string":
            key = (name, "string")
            elem.text = translated_map.get(key, info["text"])

        elif info["tag"] == "plurals":
            for qty, val in info.get("items", {}).items():
                item = ET.SubElement(elem, "item")
                item.set("quantity", qty)
                key = (name, f"plurals:{qty}")
                item.text = translated_map.get(key, val or "")

        elif info["tag"] == "string-array":
            for idx, val in enumerate(info.get("items", [])):
                item = ET.SubElement(elem, "item")
                key = (name, f"array:{idx}")
                item.text = translated_map.get(key, val or "")

    if len(root_elem):
        root_elem[-1].tail = "\n"

    print(f"  Переведено: {done} строк, уже было: {already}, пропущено: {skipped}")
    return root_elem


def save_xml(root: ET.Element, out_path: Path):
    out_path.parent.mkdir(parents=True, exist_ok=True)
    ET.indent(root, space="    ")
    tree = ET.ElementTree(root)
    ET.register_namespace("", "")
    with open(out_path, "wb") as f:
        f.write(b'<?xml version="1.0" encoding="utf-8"?>\n')
        tree.write(f, encoding="utf-8", xml_declaration=False)


# =============================================================
# Интерактивный выбор
# =============================================================

def ask_target_language() -> str:
    print("\nДоступные языки для перевода:")
    langs = [
        ("ru", "Русский"), ("en", "English"), ("zh", "Chinese (Simplified)"),
        ("de", "Deutsch"), ("fr", "Français"), ("es", "Español"),
        ("ja", "日本語"), ("ko", "한국어"), ("ar", "العربية"),
        ("tr", "Türkçe"), ("uk", "Українська"),
    ]
    for code, name in langs:
        print(f"  {code:4} — {name}")
    while True:
        target = input("\nВведите код языка (например, ru): ").strip().lower()
        if target in LANG_CODE_MAP:
            return target
        print(f"  Неизвестный код '{target}'. Попробуйте снова.")


def make_translator(engine: str, source: str, target: str, config: dict):
    """Создать объект переводчика нужного типа."""
    gt_source = LANG_CODE_MAP.get(source, source)
    gt_target = LANG_CODE_MAP.get(target, target)

    if engine == "deepseek":
        ds = config.get("deepseek", {})
        return DeepSeekTranslator(
            source=gt_source,
            target=gt_target,
            api_key=ds.get("api_key", ""),
            model=ds.get("model", "deepseek-chat"),
            batch_size=ds.get("batch_size", 50),
        )
    elif engine == "claude":
        cl = config.get("claude", {})
        return ClaudeTranslator(
            source=gt_source,
            target=gt_target,
            api_key=cl.get("api_key", ""),
            model=cl.get("model", "claude-sonnet-4-6"),
            batch_size=cl.get("batch_size", 50),
        )
    else:
        return GoogleTranslator(source=gt_source, target=gt_target)


# =============================================================
# Обработка пакета
# =============================================================

def process_package(pkg_name: str, target_lang: str | None, engine: str, config: dict):
    pkg_dir = ORIGINAL_DIR / pkg_name
    if not pkg_dir.exists():
        print(f"ERROR: {pkg_dir} не существует")
        return

    print(f"\n{'='*50}")
    print(f"Пакет:      {pkg_name}")
    print(f"Движок:     {engine}")

    best_locale, best_file = get_best_source_locale(pkg_dir)
    if not best_file:
        print("  Нет строк для перевода")
        return

    source_lang = values_dir_to_lang(best_locale, best_file)
    string_count = count_strings_in_file(best_file)
    locale_label = LOCALE_NAMES.get(best_locale, best_locale)
    print(f"Источник:   {best_locale} ({locale_label}) — {string_count} строк")

    if not target_lang:
        target_lang = ask_target_language()

    target_values_dir = f"values-{target_lang}"
    target_file = TRANSLATED_DIR / pkg_name / target_values_dir / "strings.xml"

    # Загрузить существующий частичный перевод
    existing_strings = {}
    existing_original = ORIGINAL_DIR / pkg_name / target_values_dir / "strings.xml"
    if existing_original.exists():
        existing_strings = load_strings(existing_original)
        print(f"  Частичный перевод: {len(existing_strings)} строк в {target_values_dir}")
    elif target_file.exists():
        existing_strings = load_strings(target_file)
        print(f"  Частичный перевод: {len(existing_strings)} строк (предыдущий запуск)")

    source_strings = load_strings(best_file)
    translator = make_translator(engine, source_lang, target_lang, config)

    # Основной strings.xml
    xml_root = build_translated_xml(source_strings, existing_strings, translator, pkg_name)
    save_xml(xml_root, target_file)
    print(f"  Сохранено: {target_file}")

    # Дополнительные XML файлы
    for xml_file in (pkg_dir / best_locale).glob("*.xml"):
        if xml_file.name == "strings.xml":
            continue
        extra_source = load_strings(xml_file)
        if not extra_source:
            continue
        out_extra = TRANSLATED_DIR / pkg_name / target_values_dir / xml_file.name
        existing_extra = {}
        orig_extra = ORIGINAL_DIR / pkg_name / target_values_dir / xml_file.name
        if orig_extra.exists():
            existing_extra = load_strings(orig_extra)
        elif out_extra.exists():
            existing_extra = load_strings(out_extra)
        print(f"  Обрабатываю {xml_file.name}...")
        extra_root = build_translated_xml(extra_source, existing_extra, translator, pkg_name)
        save_xml(extra_root, out_extra)
        print(f"  Сохранено: {out_extra}")


# =============================================================
# Точка входа
# =============================================================

def main():
    config = load_config()
    default_engine = config.get("translator", "google")

    parser = argparse.ArgumentParser(description="Перевести строки Android приложений")
    parser.add_argument("-p", "--package", help="Имя пакета")
    parser.add_argument("-t", "--target",  help="Код целевого языка (ru, en, zh, ...)")
    parser.add_argument("-e", "--engine",  help="Движок: google | deepseek",
                        default=default_engine, choices=["google", "deepseek", "claude"])
    args = parser.parse_args()

    if not ORIGINAL_DIR.exists():
        print(f"ERROR: {ORIGINAL_DIR} не существует. Сначала запусти 02_extract_strings.sh")
        sys.exit(1)

    TRANSLATED_DIR.mkdir(parents=True, exist_ok=True)

    engine = args.engine
    print(f"Переводчик: {engine.upper()}")

    if args.package:
        process_package(args.package, args.target, engine, config)
    else:
        packages = sorted(d.name for d in ORIGINAL_DIR.iterdir() if d.is_dir())
        if not packages:
            print("Нет пакетов для перевода.")
            sys.exit(0)
        target_lang = args.target or ask_target_language()
        print(f"\nЦелевой язык: {target_lang}")
        for pkg in packages:
            process_package(pkg, target_lang, engine, config)

    print("\n" + "=" * 50)
    print("Готово! Переводы сохранены в:")
    print(f"  {TRANSLATED_DIR}")


if __name__ == "__main__":
    main()
