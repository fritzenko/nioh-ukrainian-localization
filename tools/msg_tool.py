#!/usr/bin/env python3
"""
Nioh: Complete Edition UTF-16LE message table (.bin) extractor & repacker.

Extracts all 18 Russian localization tables from archive_19.lnk (paired with
English reference strings) into human-editable JSON files, validates formatting
placeholders, and repacks modified tables back to exact Koei Tecmo binary format.
"""

from __future__ import annotations

import json
import os
import re
import struct
import sys
from typing import Any, Dict, List, Optional, Tuple

from lnk_tool import LnkArchive


# Verified mapping of (ru_index, en_index, slug, description) in archive_19.lnk
FILE_MAP: List[Tuple[int, int, str, str]] = [
    (9,   1,   "01_system_ui",              "Головне меню, інтерфейс, характеристики, підказки дій"),
    (20,  11,  "02_characters_names",       "Імена персонажів, босів, духів-охоронців, локацій"),
    (31,  23,  "03_items_equipment",        "Предмети, зброя, обладунки та їхні описи"),
    (42,  34,  "04_loading_tips",           "Поради на екрані завантаження"),
    (53,  45,  "05_in_mission_dialogue",    "Репліки під час місій та спогади Амріти"),
    (64,  56,  "06_skills_combat",          "Навички, стійки, бойові мистецтва"),
    (75,  67,  "07_cutscene_subtitles",     "Субтитри катсцен і оповідання"),
    (86,  78,  "08_shrine_online",          "Святилище, ворота Торії, онлайн і клани"),
    (97,  89,  "09_missions",               "Назви й описи місій"),
    (108, 100, "10_tutorials",              "Навчання та довідка"),
    (119, 111, "11_status_effects_misc",    "Особливі ефекти, статуси, титули"),
    (130, 122, "12_movies_theater",         "Назви роликів і сюжетних сцен"),
    (141, 133, "13_records_titles",         "Ігрова статистика, рекорди та звання"),
    (152, 144, "14_blacksmith",             "Кузня: діалоги та меню"),
    (163, 155, "15_amrita_memories_lore",   "Спогади Амріти, енциклопедія персонажів і йокаїв"),
    (174, 166, "16_narrator_prologue",      "Щоденник Вільяма / пролог"),
    (253, 241, "17_pvp_abyss",              "PvP, рейтинги, Безодня"),
    (264, 256, "18_steam_settings_launcher","Налаштування ПК/Steam, керування, збереження, лаунчер"),
]

# Regex for format specifiers and Nioh inline markup tags
PRINTF_RE = re.compile(r"%(?:[-+0 #]*\d*(?:\.\d+)?(?:ll|l|h)?[diuoxXfFeEgGaAcspn%])")
CONTROL_TAG_RE = re.compile(r"(?:\^\d+~[^~]+~|#\d+#)")


def align16(n: int) -> int:
    return (n + 15) & ~15


def parse_msg_bin(data: bytes) -> List[List[Optional[str]]]:
    """Parse a Nioh UTF-16LE message container into a list of subtables."""
    subcnt = struct.unpack_from("<I", data, 0)[0]
    suboffs = list(struct.unpack_from(f"<{subcnt}I", data, 4))
    subtables: List[List[Optional[str]]] = []

    for so in suboffs:
        scnt = struct.unpack_from("<I", data, so)[0]
        if scnt == 0:
            subtables.append([])
            continue
        stoffs = list(struct.unpack_from(f"<{scnt}I", data, so + 4))
        strs: List[Optional[str]] = []
        for sto in stoffs:
            if sto == 0:
                strs.append(None)
            else:
                pos = so + sto
                end = pos
                while end + 1 < len(data) and (data[end] != 0 or data[end + 1] != 0):
                    end += 2
                strs.append(data[pos:end].decode("utf-16le"))
        subtables.append(strs)
    return subtables


def build_msg_bin(subtables: List[List[Optional[str]]]) -> bytes:
    """Serialize subtables back to exact Nioh UTF-16LE message container bytes."""
    subcnt = len(subtables)
    hdr_size = align16(4 + subcnt * 4)
    sub_blobs: List[bytes] = []

    for strs in subtables:
        scnt = len(strs)
        if scnt == 0:
            sub_blobs.append(b"\x00" * 16)
            continue
        shdr_size = align16(4 + scnt * 4)
        offs: List[int] = []
        body = bytearray()
        for s in strs:
            if s is None:
                offs.append(0)
            else:
                offs.append(shdr_size + len(body))
                raw = s.encode("utf-16le") + b"\x00\x00"
                body.extend(raw)
                pad = align16(len(body)) - len(body)
                if pad:
                    body.extend(b"\x00" * pad)
        blob = bytearray(struct.pack(f"<I{scnt}I", scnt, *offs))
        blob.extend(b"\x00" * (shdr_size - len(blob)))
        blob.extend(body)
        sub_blobs.append(bytes(blob))

    suboffs: List[int] = []
    cur = hdr_size
    for b in sub_blobs:
        suboffs.append(cur)
        cur += len(b)

    out = bytearray(struct.pack(f"<I{subcnt}I", subcnt, *suboffs))
    out.extend(b"\x00" * (hdr_size - len(out)))
    for b in sub_blobs:
        out.extend(b)
    return bytes(out)


def check_placeholders(src: str, dst: str) -> List[str]:
    """Compare printf specifiers and Nioh control tags between source and translation."""
    warnings: List[str] = []
    src_p = PRINTF_RE.findall(src)
    dst_p = PRINTF_RE.findall(dst)
    if src_p != dst_p:
        warnings.append(f"printf mismatch: expected {src_p}, got {dst_p}")
    src_t = CONTROL_TAG_RE.findall(src)
    dst_t = CONTROL_TAG_RE.findall(dst)
    if sorted(src_t) != sorted(dst_t):
        warnings.append(f"control tag mismatch: expected {src_t}, got {dst_t}")
    return warnings


def extract_all(backup_dir: str, translations_dir: str, preserve_existing: bool = True) -> None:
    os.makedirs(translations_dir, exist_ok=True)
    arc = LnkArchive(os.path.join(backup_dir, "archive", "archive_19.lnk"))

    total_strings = 0
    total_translated = 0

    for ru_idx, en_idx, slug, desc in FILE_MAP:
        ru_raw = arc.read_entry(ru_idx)
        en_raw = arc.read_entry(en_idx)

        ru_subs = parse_msg_bin(ru_raw)
        en_subs = parse_msg_bin(en_raw)

        # Verify byte-exact round-trip on unmodified Russian binary
        rebuilt = build_msg_bin(ru_subs)
        if rebuilt != ru_raw:
            raise AssertionError(f"Round-trip failed for archive_19[{ru_idx}] ({slug})!")

        json_path = os.path.join(translations_dir, f"{slug}.json")
        existing_uk: Dict[Tuple[int, int], str] = {}
        if preserve_existing and os.path.exists(json_path):
            with open(json_path, "r", encoding="utf-8") as f:
                old = json.load(f)
            for item in old.get("entries", []):
                if item.get("uk"):
                    existing_uk[(item["sub"], item["id"])] = item["uk"]

        # Find active subtable in English (may differ in slot index from Russian: e.g., EN=sub[1] vs RU=sub[8])
        en_active = next((s for s in en_subs if len(s) > 0), [])

        entries: List[Dict[str, Any]] = []
        for si, strs in enumerate(ru_subs):
            for idx, s in enumerate(strs):
                if s is None:
                    continue
                en_s = en_active[idx] if idx < len(en_active) and en_active[idx] is not None else ""
                uk_s = existing_uk.get((si, idx), "")
                entries.append(
                    {
                        "sub": si,
                        "id": idx,
                        "en": en_s,
                        "ru": s,
                        "uk": uk_s,
                    }
                )
                if s:
                    total_strings += 1
                    if uk_s:
                        total_translated += 1

        payload = {
            "slug": slug,
            "description": desc,
            "archive_index": ru_idx,
            "en_archive_index": en_idx,
            "subtable_lengths": [len(s) for s in ru_subs],
            "entries": entries,
        }
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)

        print(f"  [OK] {slug}.json (RU[{ru_idx:3d}] <-> EN[{en_idx:3d}]): {len(entries):4d} entries")

    print(
        f"\nExtracted {len(FILE_MAP)} files ({total_strings} non-empty strings, "
        f"{total_translated} translated). Byte-exact round-trip: 18/18 PASSED."
    )


def build_replacement_blobs(
    backup_dir: str, translations_dir: str, strict_placeholders: bool = False
) -> Tuple[Dict[int, bytes], Dict[str, int]]:
    """Build modified binary message blobs for archive_19.lnk from JSON translations."""
    arc = LnkArchive(os.path.join(backup_dir, "archive", "archive_19.lnk"))
    replacements: Dict[int, bytes] = {}
    stats = {"total": 0, "translated": 0, "warnings": 0}

    for ru_idx, _en_idx, slug, _desc in FILE_MAP:
        json_path = os.path.join(translations_dir, f"{slug}.json")
        if not os.path.exists(json_path):
            continue

        with open(json_path, "r", encoding="utf-8") as f:
            doc = json.load(f)

        # Start from exact original parsed structure so null slots stay null
        orig_raw = arc.read_entry(ru_idx)
        subtables = parse_msg_bin(orig_raw)

        file_translated = 0
        for item in doc.get("entries", []):
            si = item["sub"]
            idx = item["id"]
            ru_val = item.get("ru") or (subtables[si][idx] or "")
            uk_val = item.get("uk", "")
            if ru_val:
                stats["total"] += 1
            if uk_val:
                warns = check_placeholders(ru_val, uk_val)
                if warns:
                    stats["warnings"] += len(warns)
                    msg = f"[WARN] {slug} sub={si} id={idx}: {'; '.join(warns)}"
                    if strict_placeholders:
                        raise ValueError(msg)
                    print(msg)
                subtables[si][idx] = uk_val
                file_translated += 1
                stats["translated"] += 1

        new_raw = build_msg_bin(subtables)
        if file_translated == 0:
            assert new_raw == orig_raw, f"Unmodified {slug} did not round-trip identically!"
        replacements[ru_idx] = new_raw

    return replacements, stats


if __name__ == "__main__":
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    backup_dir = os.path.join(root, "backup")
    trans_dir = os.path.join(root, "translations")

    cmd = sys.argv[1] if len(sys.argv) > 1 else "extract"
    if cmd == "extract":
        extract_all(backup_dir, trans_dir, preserve_existing=True)
    elif cmd == "verify":
        blobs, stats = build_replacement_blobs(backup_dir, trans_dir)
        print(f"Verified {len(blobs)} message files: {stats}")
    else:
        print("Usage: python msg_tool.py [extract|verify]")
