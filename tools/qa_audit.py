#!/usr/bin/env python3
"""
Strict zero-Russian-leak & technical integrity QA auditor for Nioh Ukrainian localization.

Checks EVERY entry across all 18 JSON translation files for:
  1. Untranslated Cyrillic entries (uk empty while ru contains Cyrillic)
  2. Russian-only letters (ы, э, ъ, ё, Ы, Э, Ъ, Ё)
  3. Printf & Nioh inline control tag mismatches
  4. Characters missing from patched Font[4] G1N glyph table (prevents missing boxes in-game!)
  5. Suspicious identical-to-Russian strings (uk == ru) outside verified cognates
  6. Russian-only words & common Russism/surzhyk markers (word-boundary regex)
"""

from __future__ import annotations

import glob
import json
import os
import re
import struct
import sys
from typing import Dict, List, Set, Tuple

from lnk_tool import LnkArchive
from msg_tool import check_placeholders


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRANS_DIR = os.path.join(ROOT, "translations")
BUILD_DIR = os.path.join(ROOT, "build")

RUSSIAN_ONLY_CHARS = set("ыэъёЫЭЪЁ")

# Verified Ukrainian/Russian identical standalone words/names (lowercase) that are NOT leaks
COGNATE_WHITELIST: Set[str] = {
    "ок", "атака", "сила", "дух", "золото", "катана", "тонфа", "самурай", "блок", "пауза",
    "камера", "система", "система.", "тест", "каппа", "фуку", "като", "така", "маса",
    "да", "но", # NOT whitelisted! Wait: never whitelist "да" or "но"!
}
COGNATE_WHITELIST.discard("да")
COGNATE_WHITELIST.discard("но")
COGNATE_WHITELIST.update({
    "судзаку", "мудзіна", "онюдо", "кодама", "амріта", "самурай", "клан", "раунд", "ранг",
    "бонус", "статус", "ефект", "тип", "тип a", "тип b", "тип c", "тип d", "амулет",
    "талісман", "ніндзя", "майстер", "воїн", "демон", "душа", "тіло", "вогонь", "вода",
    "земля", "метал", "дерево", "лук", "меч", "молот", "маска", "кабуто", "кімоно",
    "саке", "токіо", "осака", "кюсю", "омі", "лондон", "марія", "хандзо", "токуґава",
    "санада", "курода", "дате", "ода", "окацу", "тенкай", "мурамаса", "яґю", "саката",
    "додзьо", "торii", "торії", "катана", "одаті", "тонфа", "кунай", "сюрікен",
    "назад", "вниз", "вгору", "тут", "там", "все", "так", "ні", "а", "б", "в", "г",
    "хм", "ах", "ох", "ха", "хе", "гм", "ну", "ага", "угу", "стоп", "бам", "бум",
    "магія", "музика", "фільтр", "курсор", "кнопка", "клавіатура", "графіка", "звук",
    "режим", "екран", "текст", "меню", "список", "група", "клан", "титул", "титули",
    "арена", "дуель", "матч", "сезон", "ліга", "рейтинг", "статистика", "профіль",
    "сервер", "порт", "код", "пароль", "канал", "чат", "голос", "мікрофон", "вібрація",
})

# High-precision Russian-only word detector (words that NEVER validly occur in Ukrainian)
RUSSIAN_WORD_RE = re.compile(
    r"(?<![А-Яа-яІіЇїЄєҐґ'])("
    r"и|или|если|что|чтобы|чтоб|это|этот|эта|эти|этого|этой|этим|этих|эту|"
    r"который|которая|которое|которые|которого|которой|которым|которых|которую|"
    r"только|очень|больше|меньше|также|однако|когда|всегда|никогда|здесь|сейчас|"
    r"можно|нужно|нельзя|будет|будут|будешь|было|были|была|есть|нет|"
    r"его|ее|её|их|ему|им|ней|ним|них|они|она|оно|вы|мы|ты|"
    r"свой|своя|свое|свои|своего|своей|своих|своим|свою|"
    r"урон|урона|урону|уроном|враг|врага|врагу|врагов|враги|врагами|врагам|"
    r"оружие|оружия|оружию|оружием|уровень|уровня|уровню|уровнем|уровней|"
    r"здоровье|здоровья|здоровью|выносливость|выносливости|предмет|предмета|предметов|предметы|"
    r"задание|задания|заданий|заданию|сражение|сражения|сражений|"
    r"призрак|призрака|призраки|призраков|хранитель|хранителя|хранителю|"
    r"кузнец|кузнеца|кузница|кузницы|"
    r"использовать|используйте|использует|используется|получить|получите|получает|получения|"
    r"является|являются|необходимо|требуется|требуются|позволяет|позволяют|"
    r"увеличивает|увеличивается|уменьшает|уменьшается|снижает|снижается|"
    r"восстанавливает|восстанавливается|наносит|наносят|происходит|находится|находятся|"
    r"обладает|содержит|способность|способности|способностей|следующий|следующая|следующее|следующие|"
    r"текущий|текущая|текущее|текущие|данный|данная|данное|данные|данных|"
    r"пожалуйста|спасибо|извините|здравствуйте|привет|прощай|"
    r"нажмите|выберите|продолжить|загрузить|сохранить|удалить|отмена|закрыть|"
    r"кровавая|могила|оскверненный|оскверненные|подношение|благословение|"
    r"воин|воинов|воины|воинам|доспехи|доспехов|шлем|шлема|меч|меча|копье|копья|топор|топора|"
    r"защита|защиты|защиту|сопротивляемость|подвижность|стойкость|ловкость|сложение|"
    r"настройки|настроек|управление|управления|графика|графики|озвучка|субтитры|"
    r"главное|системное|обучение|пустышка|недостаточно|поврежден|отсутствуют"
    r")(?![А-Яа-яІіЇїЄєҐґ'])",
    re.IGNORECASE,
)

# Careful: remove words from RUSSIAN_WORD_RE that ARE valid Ukrainian words!
# Wait: 'предмет', 'меч', 'воїн'(not воин), 'могила', 'атака', 'сила', 'меню', 'субтитры'(not -и),
# 'зброя', 'графіка'(not графика), 'защита'(RU), 'благословение'(RU vs благословення),
# 'могила' IS Ukrainian! 'предмет'/'предмета' IS Ukrainian! 'меч'/'меча' IS Ukrainian!
# 'святилище'/'святилища' IS Ukrainian! 'кузниця'(not кузница)! 'титул'! 'в'! 'ви'/'ми'/'ти'(not вы/мы/ты)!
# Let's filter false positives explicitly!
VALID_UK_WORDS: Set[str] = {
    "предмет", "предмета", "меч", "меча", "могила", "святилище", "святилища",
    "урон", # NO, урон is NOT good Ukrainian, keep flagged!
}
VALID_UK_WORDS.discard("урон")


def load_font4_charset() -> Set[int]:
    """Read patched archive_05.lnk Font[4] UCS-2 lookup table to get every supported codepoint."""
    p = os.path.join(BUILD_DIR, "archive_05.lnk")
    if not os.path.exists(p):
        p = os.path.join(os.path.dirname(ROOT), "archive", "archive_05.lnk")
    arc = LnkArchive(p)
    fd = arc.read_entry(4)
    tbl = struct.unpack_from("<65536H", fd, 0x64)
    supported = {cp for cp, gid in enumerate(tbl) if gid != 0}
    # Whitespace & control chars always allowed
    supported.update({0x09, 0x0A, 0x0D, 0x20, 0xA0, 0x3000})
    return supported


def audit_all(write_report_path: str | None = None) -> Dict[str, object]:
    font4_cps = load_font4_charset()

    report: Dict[str, object] = {
        "total_cyrillic": 0,
        "untranslated": [],
        "russian_chars": [],
        "placeholder_errors": [],
        "missing_glyphs": {},
        "identical_to_ru": [],
        "russian_word_hits": [],
    }

    for p in sorted(glob.glob(os.path.join(TRANS_DIR, "*.json"))):
        fn = os.path.basename(p)
        with open(p, "r", encoding="utf-8") as f:
            doc = json.load(f)

        for e in doc["entries"]:
            eid = e["id"]
            ru = e.get("ru", "")
            uk = e.get("uk", "")
            has_cyr = any("\u0400" <= c <= "\u04ff" for c in ru)
            if not has_cyr:
                continue
            report["total_cyrillic"] += 1

            if not uk:
                report["untranslated"].append({"file": fn, "id": eid, "ru": ru[:80]})
                continue

            # 1. Russian-only letters
            bad_ch = sorted(set(c for c in uk if c in RUSSIAN_ONLY_CHARS))
            if bad_ch:
                report["russian_chars"].append({"file": fn, "id": eid, "chars": bad_ch, "uk": uk[:120]})

            # 2. Placeholder / tag check
            warns = check_placeholders(ru, uk)
            if warns:
                report["placeholder_errors"].append({"file": fn, "id": eid, "warns": warns, "ru": ru[:80], "uk": uk[:80]})

            # 3. Font[4] glyph support check (strip Nioh control tags first)
            clean_uk = re.sub(r"\^\d+~[^~]+~|#\d+#", "", uk)
            for ch in clean_uk:
                cp = ord(ch)
                if cp not in font4_cps:
                    mg = report["missing_glyphs"]
                    key = f"U+{cp:04X} ({ch!r})"
                    if key not in mg:
                        mg[key] = {"count": 0, "sample": f"{fn}:{eid} -> {uk[:60]}"}
                    mg[key]["count"] += 1

            # 4. Identical to Russian (excluding short whitelisted cognates)
            norm_ru = ru.strip().lower()
            norm_uk = uk.strip().lower()
            if norm_ru == norm_uk and norm_uk not in COGNATE_WHITELIST and len(norm_uk) >= 3:
                report["identical_to_ru"].append({"file": fn, "id": eid, "en": e.get("en", "")[:60], "uk": uk[:100]})

            # 5. Russian-only word regex
            hits = [
                m.group(1)
                for m in RUSSIAN_WORD_RE.finditer(clean_uk)
                if m.group(1).lower() not in VALID_UK_WORDS
            ]
            if hits:
                report["russian_word_hits"].append(
                    {"file": fn, "id": eid, "words": sorted(set(h.lower() for h in hits)), "uk": uk[:120]}
                )

    print("=== STRICT UKRAINIAN QA AUDIT REPORT ===")
    print(f"  Total Cyrillic entries checked : {report['total_cyrillic']:,}")
    print(f"  Untranslated Cyrillic entries  : {len(report['untranslated'])}")
    print(f"  Russian-only letters (ыэъё)    : {len(report['russian_chars'])}")
    print(f"  Placeholder/tag mismatches     : {len(report['placeholder_errors'])}")
    print(f"  Missing Font[4] glyph types    : {len(report['missing_glyphs'])}")
    print(f"  Suspicious uk == ru matches    : {len(report['identical_to_ru'])}")
    print(f"  Suspicious Russian-word hits   : {len(report['russian_word_hits'])}")

    if report["missing_glyphs"]:
        print("\n  Missing glyphs in Font[4]:")
        for k, v in list(report["missing_glyphs"].items())[:20]:
            print(f"    {k}: {v['count']}x (e.g. {v['sample']})")
    if report["russian_chars"]:
        print("\n  Sample Russian-only letter leaks:")
        for x in report["russian_chars"][:10]:
            print(f"    {x['file']}:{x['id']} {x['chars']} -> {x['uk']!r}")
    if report["russian_word_hits"]:
        print("\n  Sample Russian-word / Russism flags:")
        for x in report["russian_word_hits"][:15]:
            print(f"    {x['file']}:{x['id']} {x['words']} -> {x['uk']!r}")

    if write_report_path:
        os.makedirs(os.path.dirname(os.path.abspath(write_report_path)), exist_ok=True)
        with open(write_report_path, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        print(f"\nFull QA report written to: {write_report_path}")

    return report


if __name__ == "__main__":
    out_p = os.path.join(BUILD_DIR, "qa_report.json")
    audit_all(out_p)
