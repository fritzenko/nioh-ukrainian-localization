#!/usr/bin/env python3
"""
Builds the compact, self-contained Ukrainian localization payload (uk_patch_payload.dat)
and Windows application icon (nioh_uk.ico) for Nioh_UK_Installer.exe.

Contains ONLY original Ukrainian localization work (zero copyrighted game assets):
  1. Synthesized Ukrainian G1N glyph deltas (І, і, Ї, ї, Є, є, Ґ, ґ) for 5 Cyrillic fonts
  2. All 13,473 Ukrainian text strings across 18 message tables + launcher
  3. 126 newly rendered Ukrainian DXT5 UI sprites for archive_13.lnk (6 packs)
"""

from __future__ import annotations

import gzip
import json
import os
import struct
import sys

from PIL import Image, ImageDraw, ImageFont

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(TOOLS_DIR)
sys.path.insert(0, TOOLS_DIR)

from font_patcher import CYRILLIC_FONT_INDICES, GLYPH_SLOT_BYTES, UKRAINIAN_CHARS
from lnk_tool import LnkArchive
from msg_tool import FILE_MAP
import tlsk_patcher

VERSION = "1.0.0"


def build_payload(out_path: str) -> None:
    bak_dir = os.path.join(ROOT_DIR, "backup")
    bld_dir = os.path.join(ROOT_DIR, "build")
    trn_dir = os.path.join(ROOT_DIR, "translations")

    buf = bytearray()
    buf.extend(b"NIOHUK01")
    ver_b = VERSION.encode("utf-8")
    buf.extend(struct.pack("<H", len(ver_b)))
    buf.extend(ver_b)

    # Pre-collect translations to store exact string count in header
    tables = []
    tot_strings = 0
    for ru_idx, _en_idx, slug, _desc in FILE_MAP:
        with open(os.path.join(trn_dir, f"{slug}.json"), "r", encoding="utf-8") as f:
            doc = json.load(f)
        items = [(int(e["sub"]), int(e["id"]), str(e["uk"])) for e in doc["entries"] if e.get("uk")]
        tot_strings += len(items)
        tables.append((ru_idx, items))

    buf.extend(struct.pack("<I", tot_strings))

    # --- Section 1: Fonts (5 Cyrillic G1N fonts x 8 Ukrainian glyphs) ---
    arc05_bak = LnkArchive(os.path.join(bak_dir, "archive", "archive_05.lnk"))
    arc05_bld = LnkArchive(os.path.join(bld_dir, "archive_05.lnk"))
    buf.extend(struct.pack("<I", len(CYRILLIC_FONT_INDICES)))

    for fidx in CYRILLIC_FONT_INDICES:
        ob = arc05_bak.read_entry(fidx)
        pb = arc05_bld.read_entry(fidx)
        o_doff = struct.unpack_from("<I", ob, 0x14)[0]
        p_doff = struct.unpack_from("<I", pb, 0x14)[0]
        o_nglyphs = (o_doff - 0x20064) // 12
        added_count = (p_doff - o_doff) // 12
        assert added_count == len(UKRAINIAN_CHARS), f"Font[{fidx}]: expected 8 added glyphs, got {added_count}"

        p_tbl = struct.unpack_from("<65536H", pb, 0x64)
        buf.extend(struct.pack("<II", fidx, len(UKRAINIAN_CHARS)))

        for k, ch in enumerate(UKRAINIAN_CHARS):
            cp = ord(ch)
            gid = p_tbl[cp]
            assert gid == o_nglyphs + k, f"Font[{fidx}] char {ch!r}: unexpected gid {gid} vs {o_nglyphs + k}"
            desc12 = pb[0x20064 + gid * 12 : 0x20064 + (gid + 1) * 12]
            boff = struct.unpack_from("<I", desc12, 8)[0]
            assert boff == gid * GLYPH_SLOT_BYTES
            bmp = pb[p_doff + boff : p_doff + boff + GLYPH_SLOT_BYTES]
            assert len(bmp) == GLYPH_SLOT_BYTES
            buf.extend(struct.pack("<H", cp))
            buf.extend(desc12[:8])  # w, h, u2, u3, adv, s1, s2, s3
            buf.extend(bmp)

    # --- Section 2: Texts (18 message tables) ---
    buf.extend(struct.pack("<I", len(tables)))
    for ru_idx, items in tables:
        buf.extend(struct.pack("<II", ru_idx, len(items)))
        for sub, idx, uk in items:
            ub = uk.encode("utf-8")
            buf.extend(struct.pack("<HII", sub, idx, len(ub)))
            buf.extend(ub)

    # --- Section 3: UI Graphical Sprites (6 TLSK3100 packs in archive_13.lnk) ---
    buf.extend(struct.pack("<I", len(tlsk_patcher.MANAGED_ARCHIVE13_ENTRIES)))
    tot_sprites = 0
    for eidx in tlsk_patcher.MANAGED_ARCHIVE13_ENTRIES:
        with open(os.path.join(bak_dir, "archive_13", f"entry_{eidx}.bin"), "rb") as f:
            ob = f.read()
        with open(os.path.join(bld_dir, "archive_13", f"entry_{eidx}.bin"), "rb") as f:
            pb = f.read()
        ospr = tlsk_patcher.parse_tlsk(ob)
        pspr = tlsk_patcher.parse_tlsk(pb)
        changed = []
        for o, p in zip(ospr, pspr):
            od = ob[int(o["data_offset"]) : int(o["data_offset"]) + int(o["data_size"])]
            pd = pb[int(p["data_offset"]) : int(p["data_offset"]) + int(p["data_size"])]
            if od != pd:
                changed.append((str(p["name"]), int(p["w"]), int(p["h"]), pd))
        tot_sprites += len(changed)
        buf.extend(struct.pack("<II", eidx, len(changed)))
        for name, w, h, pd in changed:
            nb = name.encode("ascii")
            buf.extend(struct.pack("<HHHI", len(nb), w, h, len(pd)))
            buf.extend(nb)
            buf.extend(pd)

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    compressed = gzip.compress(bytes(buf), compresslevel=9)
    with open(out_path, "wb") as f:
        f.write(compressed)

    print(
        f"[OK] Built {out_path}\n"
        f"     Raw: {len(buf):,} bytes -> GZip: {len(compressed):,} bytes ({len(compressed)/1024/1024:.2f} MB)\n"
        f"     Fonts: 5x8 glyphs | Texts: {tot_strings:,} strings (18 tables) | UI Sprites: {tot_sprites} (6 packs)"
    )


def build_icon(out_ico: str) -> None:
    """Create a crisp multi-resolution Nioh-inspired Ukrainian icon (.ico)."""
    img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    dr = ImageDraw.Draw(img)

    # Dark obsidian rounded square + gold double border
    dr.rounded_rectangle([10, 10, 246, 246], radius=44, fill=(16, 18, 26, 255), outline=(212, 175, 85, 255), width=8)
    dr.rounded_rectangle([24, 24, 232, 232], radius=32, fill=(22, 24, 34, 255), outline=(140, 38, 38, 255), width=4)

    # Subtle Ukrainian blue & gold horizontal accent bar near bottom
    dr.rounded_rectangle([54, 194, 202, 204], radius=4, fill=(0, 91, 187, 255))
    dr.rounded_rectangle([54, 205, 202, 215], radius=4, fill=(255, 213, 0, 255))

    # Stylized bold serif "UA" / "Ї" monogram in burnished gold
    font_path = r"C:\Windows\Fonts\georgiab.ttf"
    if not os.path.exists(font_path):
        font_path = r"C:\Windows\Fonts\timesbd.ttf"
    f_big = ImageFont.truetype(font_path, 118)
    f_sub = ImageFont.truetype(font_path, 34)

    txt = "Ї"
    bbox = dr.textbbox((0, 0), txt, font=f_big)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    tx = (256 - tw) // 2 - bbox[0]
    ty = 34 - bbox[1]
    # Crimson drop shadow + gold glyph
    dr.text((tx + 4, ty + 4), txt, font=f_big, fill=(115, 22, 22, 230))
    dr.text((tx, ty), txt, font=f_big, fill=(238, 204, 112, 255))

    sub = "NIOH"
    sb = dr.textbbox((0, 0), sub, font=f_sub)
    sw = sb[2] - sb[0]
    dr.text(((256 - sw) // 2 - sb[0], 150 - sb[1]), sub, font=f_sub, fill=(215, 210, 195, 255))

    os.makedirs(os.path.dirname(os.path.abspath(out_ico)), exist_ok=True)
    img.save(out_ico, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print(f"[OK] Built icon {out_ico}")


if __name__ == "__main__":
    inst_dir = os.path.join(ROOT_DIR, "installer")
    build_payload(os.path.join(inst_dir, "uk_patch_payload.dat"))
    ico_path = os.path.join(inst_dir, "nioh_uk.ico")
    if not os.path.exists(ico_path):
        build_icon(ico_path)
    else:
        print(f"[OK] Keeping existing custom icon {ico_path}")
