#!/usr/bin/env python3
"""
Nioh: Complete Edition Ukrainian localization builder, installer, and restorer.

Usage:
    python build_patch.py build      # Build patched archives into ukrainizer/build/
    python build_patch.py install    # Build and install patched files into the game
    python build_patch.py restore    # Restore untouched original game files from backup
    python build_patch.py status     # Show translation progress and install state
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from typing import List, Tuple

from font_patcher import patch_archive_05
from lnk_tool import LnkArchive
from msg_tool import FILE_MAP, build_replacement_blobs
from tlsk_patcher import (
    apply_archive13_entries_inplace,
    build_patched_archive13_entries,
    get_archive13_state,
    restore_archive13_inplace,
)


ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GAME_DIR = os.path.dirname(ROOT_DIR)
BACKUP_DIR = os.path.join(ROOT_DIR, "backup")
TRANS_DIR = os.path.join(ROOT_DIR, "translations")
BUILD_DIR = os.path.join(ROOT_DIR, "build")

MANAGED_FILES: List[Tuple[str, str]] = [
    ("archive_05.lnk", os.path.join("archive", "archive_05.lnk")),
    ("load_inf_05.bin", os.path.join("archive", "load_inf_05.bin")),
    ("archive_19.lnk", os.path.join("archive", "archive_19.lnk")),
    ("load_inf_19.bin", os.path.join("archive", "load_inf_19.bin")),
    ("mes_steam_rus.bin", os.path.join("launcher_data", "bin", "string", "mes_steam_rus.bin")),
]


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def ensure_backups_exist() -> None:
    for _build_name, rel in MANAGED_FILES:
        bak = os.path.join(BACKUP_DIR, rel)
        if not os.path.exists(bak):
            raise FileNotFoundError(
                f"Missing backup file: {bak}. Refusing to modify game files without complete backup!"
            )


def cmd_build() -> None:
    ensure_backups_exist()
    os.makedirs(BUILD_DIR, exist_ok=True)

    print("=== 1/4 Patching G1N fonts (archive_05.lnk + load_inf_05.bin) ===")
    patch_archive_05(
        BACKUP_DIR,
        os.path.join(BUILD_DIR, "archive_05.lnk"),
        os.path.join(BUILD_DIR, "load_inf_05.bin"),
        preview_png=os.path.join(BUILD_DIR, "ukrainian_fonts_preview.png"),
    )

    print("\n=== 2/4 Repacking localized texts (archive_19.lnk + load_inf_19.bin) ===")
    replacements, stats = build_replacement_blobs(BACKUP_DIR, TRANS_DIR, strict_placeholders=False)
    arc19 = LnkArchive(os.path.join(BACKUP_DIR, "archive", "archive_19.lnk"))
    arc19.repack(
        os.path.join(BUILD_DIR, "archive_19.lnk"),
        replacements,
        os.path.join(BACKUP_DIR, "archive", "load_inf_19.bin"),
        os.path.join(BUILD_DIR, "load_inf_19.bin"),
    )
    pct = (100.0 * stats["translated"] / stats["total"]) if stats["total"] else 0.0
    print(
        f"[OK] Built archive_19.lnk ({os.path.getsize(os.path.join(BUILD_DIR, 'archive_19.lnk')):,} bytes) "
        f"— {stats['translated']}/{stats['total']} strings translated ({pct:.2f}%), "
        f"placeholder warnings: {stats['warnings']}"
    )

    print("\n=== 3/4 Writing launcher strings (mes_steam_rus.bin) ===")
    launcher_blob = replacements.get(264)
    if launcher_blob is None:
        launcher_blob = arc19.read_entry(264)
    out_launcher = os.path.join(BUILD_DIR, "mes_steam_rus.bin")
    with open(out_launcher, "wb") as f:
        f.write(launcher_blob)
    print(f"[OK] Built mes_steam_rus.bin ({len(launcher_blob):,} bytes)")

    print("\n=== 4/4 Building title screen & menu DXT5 sprites (archive_13.lnk) ===")
    return build_patched_archive13_entries(
        GAME_DIR,
        BACKUP_DIR,
        BUILD_DIR,
        preview_png=os.path.join(BUILD_DIR, "title_sprites_preview.png"),
    )


def cmd_install() -> None:
    ensure_backups_exist()
    arc13_blobs = cmd_build()
    print("\n=== Installing patched files into Nioh directory ===")
    for build_name, rel in MANAGED_FILES:
        src = os.path.join(BUILD_DIR, build_name)
        dst = os.path.join(GAME_DIR, rel)
        shutil.copy2(src, dst)
        print(f"  [INSTALLED] {rel} ({os.path.getsize(dst):,} bytes)")
    apply_archive13_entries_inplace(GAME_DIR, arc13_blobs)
    print("\n[DONE] Ukrainizer installed! In-game: SYSTEM -> LANGUAGE SETTINGS -> TEXT -> Russian (switches to Українська).")


def cmd_restore() -> None:
    ensure_backups_exist()
    print("=== Restoring untouched original game files from backup ===")
    for _build_name, rel in MANAGED_FILES:
        src = os.path.join(BACKUP_DIR, rel)
        dst = os.path.join(GAME_DIR, rel)
        shutil.copy2(src, dst)
        assert sha256(src) == sha256(dst)
        print(f"  [RESTORED] {rel} ({os.path.getsize(dst):,} bytes)")
    restore_archive13_inplace(GAME_DIR, BACKUP_DIR)
    print("\n[DONE] Original game files restored cleanly.")


def cmd_status() -> None:
    print("=== Translation progress ===")
    tot_all = 0
    tr_all = 0
    for _ru_idx, _en_idx, slug, _desc in FILE_MAP:
        p = os.path.join(TRANS_DIR, f"{slug}.json")
        if not os.path.exists(p):
            continue
        with open(p, "r", encoding="utf-8") as f:
            doc = json.load(f)
        entries = [e for e in doc["entries"] if e.get("ru") or e.get("uk")]
        done = sum(1 for e in entries if e.get("uk"))
        tot_all += len(entries)
        tr_all += done
        pct = (100.0 * done / len(entries)) if entries else 0.0
        print(f"  {slug:30s}: {done:5d} / {len(entries):5d} ({pct:5.1f}%)")
    tot_pct = (100.0 * tr_all / tot_all) if tot_all else 0.0
    print(f"  {'TOTAL':30s}: {tr_all:5d} / {tot_all:5d} ({tot_pct:5.2f}%)")

    print("\n=== Game file install state ===")
    for build_name, rel in MANAGED_FILES:
        game_f = os.path.join(GAME_DIR, rel)
        bak_f = os.path.join(BACKUP_DIR, rel)
        bld_f = os.path.join(BUILD_DIR, build_name)
        hg = sha256(game_f) if os.path.exists(game_f) else None
        hb = sha256(bak_f) if os.path.exists(bak_f) else None
        hp = sha256(bld_f) if os.path.exists(bld_f) else None
        if hg == hb:
            state = "ORIGINAL"
        elif hp and hg == hp:
            state = "PATCHED (matches current build)"
        else:
            state = "MODIFIED (custom / older build)"
        print(f"  {rel:45s}: {state}")
    a13_label = r"archive\archive_13.lnk [6 packs / 126 sprites]"
    print(f"  {a13_label:45s}: {get_archive13_state(GAME_DIR, BACKUP_DIR, BUILD_DIR)}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "build":
        cmd_build()
    elif cmd == "install":
        cmd_install()
    elif cmd == "restore":
        cmd_restore()
    elif cmd == "status":
        cmd_status()
    else:
        print(__doc__)
        sys.exit(1)
