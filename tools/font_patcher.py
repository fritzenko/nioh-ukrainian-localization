#!/usr/bin/env python3
"""
Nioh: Complete Edition (_N1G0000 / G1N) Ukrainian font patcher.

Synthesizes missing Ukrainian glyphs (І, і, Ї, ї, Є, є, Ґ, ґ) directly from
existing native glyphs of each Cyrillic font inside archive_05.lnk so stroke
weight, serifs, anti-aliasing, baseline, and style match the original game
typography natively.
"""

from __future__ import annotations

import os
import struct
import sys
from typing import Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw

from lnk_tool import LnkArchive


# Fonts in archive_05.lnk that contain Cyrillic characters (Font[4] is the main proportional Russian UI font)
CYRILLIC_FONT_INDICES = [0, 1, 4, 5, 6]
UKRAINIAN_CHARS = ["І", "і", "Ї", "ї", "Є", "є", "Ґ", "ґ"]

GLYPH_CELL_H = 40
GLYPH_SLOT_BYTES = 800  # 40 * 40 / 2 (4bpp)


def decode_glyph(d: bytes, data_off: int, gid: int) -> Tuple[Tuple[int, ...], np.ndarray]:
    """Decode descriptor and 4bpp glyph bitmap into a (40, w) uint8 array with values 0..15."""
    desc = struct.unpack_from("<BBBBbbbbI", d, 0x20064 + gid * 12)
    w, h = desc[0], desc[1]
    boff = desc[8]
    raw = d[data_off + boff : data_off + boff + GLYPH_SLOT_BYTES]
    stride = (w + 1) // 2
    arr = np.zeros((h, w), dtype=np.uint8)
    for y in range(h):
        row_start = y * stride
        for x in range(w):
            b = raw[row_start + (x >> 1)]
            arr[y, x] = ((b >> 4) & 0xF) if (x % 2 == 0) else (b & 0xF)
    return desc, arr


def encode_glyph(arr: np.ndarray) -> bytes:
    """Encode a (40, w) uint8 array (values 0..15) into an 800-byte 4bpp G1N slot."""
    h, w = arr.shape
    assert h == GLYPH_CELL_H and 1 <= w <= 40, f"Invalid glyph shape: {arr.shape}"
    stride = (w + 1) // 2
    buf = bytearray(GLYPH_SLOT_BYTES)
    clipped = np.clip(arr, 0, 15).astype(np.uint8)
    for y in range(h):
        row_start = y * stride
        for x in range(0, w, 2):
            hi = int(clipped[y, x])
            lo = int(clipped[y, x + 1]) if (x + 1 < w) else 0
            buf[row_start + (x >> 1)] = (hi << 4) | lo
    return bytes(buf)


def ink_bbox(arr: np.ndarray, thresh: int = 3) -> Tuple[int, int, int, int]:
    """Return (y0, y1, x0, x1) inclusive bounding box of inked pixels."""
    ys, xs = np.where(arr >= thresh)
    if len(ys) == 0:
        return (0, 0, 0, 0)
    return int(ys.min()), int(ys.max()), int(xs.min()), int(xs.max())


def extract_diaeresis(arr: np.ndarray, base_arr: np.ndarray) -> Tuple[np.ndarray, int]:
    """Extract the two dots above Ё/ё by subtracting the rows below the base glyph's top."""
    by0, _, _, _ = ink_bbox(base_arr, thresh=4)
    # Dots sit strictly above base_arr's main body (allow 1px margin)
    dot_region = np.zeros_like(arr)
    cut_y = max(0, by0 - 1)
    dot_region[:cut_y, :] = arr[:cut_y, :]
    return dot_region, cut_y


def paste_centered_x(dst: np.ndarray, patch: np.ndarray, target_cx: float, dy: int = 0) -> np.ndarray:
    """Paste non-zero pixels from patch into dst, centered horizontally at target_cx with vertical shift dy."""
    out = dst.copy()
    py0, py1, px0, px1 = ink_bbox(patch, thresh=1)
    if py1 == 0 and px1 == 0 and patch[0, 0] == 0:
        return out
    sub = patch[py0 : py1 + 1, px0 : px1 + 1]
    sh, sw = sub.shape
    dx0 = int(round(target_cx - sw / 2.0))
    dy0 = py0 + dy
    h, w = out.shape
    for r in range(sh):
        ty = dy0 + r
        if 0 <= ty < h:
            for c in range(sw):
                tx = dx0 + c
                if 0 <= tx < w:
                    if sub[r, c] > out[ty, tx]:
                        out[ty, tx] = sub[r, c]
    return out


def make_ye(c_arr: np.ndarray, e_arr: np.ndarray, is_upper: bool) -> np.ndarray:
    """
    Construct Є or є from С/с + the horizontal middle crossbar extracted from Е/е.
    Preserves outer curve, serif weight distribution, and italic slant of С/с.
    """
    out = c_arr.copy()
    cy0, cy1, cx0, cx1 = ink_bbox(c_arr, thresh=4)
    ey0, ey1, ex0, ex1 = ink_bbox(e_arr, thresh=4)

    # Locate the middle horizontal bar in Е/е strictly in its middle vertical band and middle horizontal span
    mid_top = ey0 + int((ey1 - ey0) * 0.34)
    mid_bot = ey0 + int((ey1 - ey0) * 0.66)
    mid_x0 = ex0 + int((ex1 - ex0) * 0.38)
    mid_x1 = ex0 + int((ex1 - ex0) * 0.68)
    row_energy = e_arr[mid_top : mid_bot + 1, mid_x0 : mid_x1 + 1].mean(axis=1)
    bar_cy = mid_top + int(np.argmax(row_energy))

    # Measure vertical profile strictly at the cleanest horizontal column inside the middle bar
    col_peak_vals = e_arr[bar_cy, mid_x0 : mid_x1 + 1]
    best_col = mid_x0 + int(np.argmax(col_peak_vals))
    bar_rows = [bar_cy]
    for r in range(bar_cy - 1, max(mid_top - 1, bar_cy - 3), -1):
        if int(e_arr[r, best_col]) >= 3:
            bar_rows.insert(0, r)
        else:
            break
    for r in range(bar_cy + 1, min(mid_bot + 2, bar_cy + 3)):
        if int(e_arr[r, best_col]) >= 3:
            bar_rows.append(r)
        else:
            break

    bar_profile = e_arr[bar_rows[0] : bar_rows[-1] + 1, best_col].copy()

    # Align bar vertically to the optical center of С/с
    c_mid_y = (cy0 + cy1) / 2.0
    target_bar_top = int(round(c_mid_y - len(bar_rows) / 2.0))

    # Join cleanly to inner left curve of С/с
    mid_slice = c_arr[max(0, target_bar_top) : min(GLYPH_CELL_H, target_bar_top + len(bar_rows)), :]
    ink_cols = np.where(mid_slice.max(axis=0) >= 6)[0]
    left_join_x = int(ink_cols.min()) + 1 if len(ink_cols) else cx0 + 1
    right_end_x = cx0 + int(round((cx1 - cx0) * (0.78 if is_upper else 0.82)))

    for i, val in enumerate(bar_profile):
        ty = target_bar_top + i
        if 0 <= ty < GLYPH_CELL_H:
            for tx in range(left_join_x, min(out.shape[1], right_end_x + 1)):
                v = int(val)
                if tx == right_end_x:
                    v = (v * 3) // 4
                if v > out[ty, tx]:
                    out[ty, tx] = v

    return out


def make_ghe(g_arr: np.ndarray, is_upper: bool) -> np.ndarray:
    """
    Construct Ґ or ґ from Г/г by adding an upturned vertical tick on the right end
    of the top horizontal bar, matching the glyph's own vertical stem thickness.
    """
    out = g_arr.copy()
    gy0, gy1, gx0, gx1 = ink_bbox(g_arr, thresh=4)

    # Measure vertical stem thickness of Г/г around its vertical midpoint
    mid_y = (gy0 + gy1) // 2
    stem_row = g_arr[mid_y, :]
    stem_cols = np.where(stem_row >= 4)[0]
    if len(stem_cols) == 0:
        return out
    stem_x0, stem_x1 = int(stem_cols.min()), int(stem_cols.max())
    stem_profile = stem_row[stem_x0 : stem_x1 + 1].copy()
    stem_w = len(stem_profile)

    # Measure top horizontal bar thickness near its horizontal midpoint (avoids right-side downward serif!)
    bar_mid_x = (stem_x1 + gx1) // 2
    bar_rows = []
    for r in range(gy0, min(gy1, gy0 + 6)):
        if int(g_arr[r, bar_mid_x]) >= 3:
            bar_rows.append(r)
        elif bar_rows:
            break
    bar_top_y = bar_rows[0] if bar_rows else gy0
    bar_bot_y = bar_rows[-1] if bar_rows else gy0 + 2

    # Find rightmost inked x along the true top horizontal bar
    top_slice = g_arr[bar_top_y : bar_bot_y + 1, :]
    top_cols = np.where(top_slice.max(axis=0) >= 5)[0]
    bar_right_x = int(top_cols.max()) if len(top_cols) else gx1

    # Remove any downward serif strictly BELOW the true top bar on the right side
    clear_left = max(stem_x1 + 2, bar_right_x - stem_w - 2)
    for r in range(bar_bot_y + 1, min(gy1, bar_bot_y + 7)):
        for c in range(clear_left, min(out.shape[1], bar_right_x + 2)):
            out[r, c] = 0

    # Ensure top horizontal bar is solid all the way into the tick corner
    bar_profile = g_arr[bar_top_y : bar_bot_y + 1, bar_mid_x].copy()
    for i, val in enumerate(bar_profile):
        ty = bar_top_y + i
        for tx in range(max(stem_x1, bar_right_x - stem_w), bar_right_x + 1):
            if int(val) > out[ty, tx]:
                out[ty, tx] = int(val)

    # Upturned tick height: ~4px for uppercase Ґ, ~3px for lowercase ґ
    tick_h = 4 if is_upper else 3
    tick_top_y = max(0, bar_top_y - tick_h)

    # Place vertical tick right-aligned with bar_right_x using the stem's horizontal profile
    tick_x0 = max(0, bar_right_x - stem_w + 1)
    for r in range(tick_top_y, bar_top_y + 1):
        scale = 0.72 if r == tick_top_y else 1.0
        for i, v in enumerate(stem_profile):
            tx = tick_x0 + i
            if 0 <= tx < out.shape[1]:
                nv = int(round(int(v) * scale))
                if nv > out[r, tx]:
                    out[r, tx] = nv

    return out


def make_cyrillic_i_family(
    g_up: np.ndarray,
    g_lo: np.ndarray,
    yo_up: np.ndarray,
    ye_up: np.ndarray,
    yo_lo: np.ndarray,
    ye_lo: np.ndarray,
) -> Dict[str, Tuple[int, np.ndarray]]:
    """
    Synthesize proportional sans-serif Cyrillic І, і, Ї, ї matching the exact stem weight,
    cap/x-height, baseline, and diaeresis style of Font[4]'s Cyrillic alphabet.
    """
    # Extract clean vertical stem slice from Г (uppercase) and г (lowercase)
    def extract_stem(arr: np.ndarray, y_top_ref: int, y_bot_ref: int) -> Tuple[np.ndarray, int]:
        mid_y = (y_top_ref + y_bot_ref) // 2
        cols = np.where(arr[mid_y, :] >= 2)[0]
        sx0, sx1 = int(cols.min()), int(cols.max())
        sw = sx1 - sx0 + 1
        # Copy the clean vertical stroke profile from mid_y down to baseline and up to cap/x-height
        # Use actual bottom edge from the stem itself (preserving exact baseline AA)
        stem_patch = np.zeros((GLYPH_CELL_H, sw), dtype=np.uint8)
        mid_profile = arr[mid_y, sx0 : sx1 + 1]
        for y in range(y_top_ref, y_bot_ref + 1):
            if y >= mid_y:
                stem_patch[y, :] = arr[y, sx0 : sx1 + 1]
            else:
                stem_patch[y, :] = mid_profile
        # Soften the very top row slightly to match native anti-aliasing
        if y_top_ref > 0:
            top_scale = float(arr[y_top_ref, sx0 : sx1 + 1].max()) / max(1.0, float(mid_profile.max()))
            if top_scale < 0.95:
                stem_patch[y_top_ref, :] = np.round(mid_profile * max(0.65, top_scale)).astype(np.uint8)
        return stem_patch, sw

    gy0, gy1, _, _ = ink_bbox(g_up, thresh=3)
    ly0, ly1, _, _ = ink_bbox(g_lo, thresh=3)
    # Match Е's exact cap/x-height top if Г sits 1px lower
    ey0, ey1, _, _ = ink_bbox(ye_up, thresh=3)
    ely0, ely1, _, _ = ink_bbox(ye_lo, thresh=3)

    stem_up, sw_up = extract_stem(g_up, ey0, gy1)
    stem_lo, sw_lo = extract_stem(g_lo, ely0, ly1)

    # Extract native diaeresis dots from Ё and ё
    dots_up, _ = extract_diaeresis(yo_up, ye_up)
    dots_lo, _ = extract_diaeresis(yo_lo, ye_lo)

    # Extract a single crisp dot (left dot of ё) for lowercase і
    dy0, dy1, dx0, dx1 = ink_bbox(dots_lo, thresh=2)
    dot_mid_x = (dx0 + dx1) // 2
    single_dot = np.zeros_like(dots_lo)
    single_dot[dy0 : dy1 + 1, dx0 : dot_mid_x] = dots_lo[dy0 : dy1 + 1, dx0 : dot_mid_x]

    # Build І (width = stem + 2px sidebearings each side)
    w_I = sw_up + 4
    arr_I = np.zeros((GLYPH_CELL_H, w_I), dtype=np.uint8)
    arr_I[:, 2 : 2 + sw_up] = stem_up

    # Build і (width = stem + 2px sidebearings each side, centered dot from ё)
    w_i = sw_lo + 4
    arr_i = np.zeros((GLYPH_CELL_H, w_i), dtype=np.uint8)
    arr_i[:, 2 : 2 + sw_lo] = stem_lo
    arr_i = paste_centered_x(arr_i, single_dot, target_cx=w_i / 2.0, dy=0)

    # Build Ї (width accommodating Ё's diaeresis comfortably)
    uy0, uy1, ux0, ux1 = ink_bbox(dots_up, thresh=2)
    dot_up_w = ux1 - ux0 + 1
    w_Yi = max(w_I, dot_up_w + 2)
    arr_Yi = np.zeros((GLYPH_CELL_H, w_Yi), dtype=np.uint8)
    sl = (w_Yi - sw_up) // 2
    arr_Yi[:, sl : sl + sw_up] = stem_up
    arr_Yi = paste_centered_x(arr_Yi, dots_up, target_cx=w_Yi / 2.0, dy=0)

    # Build ї (width accommodating ё's diaeresis comfortably)
    dot_lo_w = dx1 - dx0 + 1
    w_yi = max(w_i, dot_lo_w + 2)
    arr_yi = np.zeros((GLYPH_CELL_H, w_yi), dtype=np.uint8)
    sll = (w_yi - sw_lo) // 2
    arr_yi[:, sll : sll + sw_lo] = stem_lo
    arr_yi = paste_centered_x(arr_yi, dots_lo, target_cx=w_yi / 2.0, dy=0)

    return {
        "І": (w_I, arr_I),
        "і": (w_i, arr_i),
        "Ї": (w_Yi, arr_Yi),
        "ї": (w_yi, arr_yi),
    }


def make_yi_from_i(i_arr: np.ndarray, yo_arr: np.ndarray, ye_arr: np.ndarray, is_upper: bool) -> np.ndarray:
    """Compose Ї/ї from I/i + diaeresis extracted from Ё/ё (for fonts without Ï/ï)."""
    dots, cut_y = extract_diaeresis(yo_arr, ye_arr)
    out = i_arr.copy()
    iy0, iy1, ix0, ix1 = ink_bbox(i_arr, thresh=4)

    if not is_upper:
        # Remove single dot on lowercase 'i': clear ink above main stem top
        # Find where the vertical stem starts (rows with consistent vertical ink below any gap)
        row_has = [bool((i_arr[r, :] >= 4).any()) for r in range(GLYPH_CELL_H)]
        # Look for gap between dot and stem
        seen_dot = False
        stem_top = iy0
        for r in range(iy0, iy1):
            if row_has[r]:
                if not seen_dot:
                    seen_dot = True
            else:
                if seen_dot:
                    # First blank row after dot -> stem begins after gap
                    for r2 in range(r + 1, iy1 + 1):
                        if row_has[r2]:
                            stem_top = r2
                            break
                    break
        if stem_top > iy0:
            out[:stem_top, :] = 0

    # Widen canvas slightly if diaeresis is wider than I/i
    dy0, dy1, dx0, dx1 = ink_bbox(dots, thresh=2)
    dot_w = (dx1 - dx0 + 1) if dx1 >= dx0 else 0
    h, w = out.shape
    new_w = max(w, dot_w + 2)
    if new_w > w:
        pad_l = (new_w - w) // 2
        padded = np.zeros((h, new_w), dtype=np.uint8)
        padded[:, pad_l : pad_l + w] = out
        out = padded
        cx = pad_l + (ix0 + ix1) / 2.0
    else:
        cx = (ix0 + ix1) / 2.0

    # Position dots cleanly 2px above the remaining glyph top
    oy0, _, _, _ = ink_bbox(out, thresh=4)
    dot_h = dy1 - dy0 + 1
    target_dot_top = max(0, oy0 - dot_h - 2)
    dy_shift = target_dot_top - dy0

    return paste_centered_x(out, dots, target_cx=cx, dy=dy_shift)


def patch_g1n_font(data: bytes, font_idx: int) -> Tuple[bytes, Dict[str, Tuple[int, np.ndarray]]]:
    """Append І, і, Ї, ї, Є, є, Ґ, ґ to a single _N1G0000 font blob."""
    magic, fsz, hdr_sz, unk1, data_off, unk2, unk3, pal_off = struct.unpack_from("<8sIIIIIII", data, 0)
    if magic != b"_N1G0000" or hdr_sz != 0x64:
        raise ValueError(f"Unexpected G1N header in Font[{font_idx}]: {magic!r}, hdr_sz={hdr_sz}")

    tbl = list(struct.unpack_from("<65536H", data, 0x64))
    nglyphs = (data_off - 0x20064) // 12
    assert fsz == len(data), f"Font[{font_idx}] size header mismatch: {fsz} != {len(data)}"
    assert (len(data) - data_off) == nglyphs * GLYPH_SLOT_BYTES, f"Font[{font_idx}] bitmap size mismatch"

    def get(ch: str) -> Tuple[Tuple[int, ...], np.ndarray]:
        gid = tbl[ord(ch)]
        if gid == 0:
            raise KeyError(f"Source glyph {ch!r} missing in Font[{font_idx}]")
        return decode_glyph(data, data_off, gid)

    # Read template descriptor fields (u3 varies per font: 40, 35, or 37)
    tmpl_desc, _ = get("А")
    _, h_val, u2_val, u3_val, _, s1_val, s2_val, s3_val, _ = tmpl_desc

    # Synthesize all 8 Ukrainian glyphs
    synth: Dict[str, Tuple[int, np.ndarray]] = {}

    _, arr_G = get("Г")
    _, arr_g = get("г")
    _, arr_Ye_ru = get("Е")
    _, arr_ye_ru = get("е")
    _, arr_Yo = get("Ё")
    _, arr_yo = get("ё")

    # 1 & 2. І, і, Ї, ї
    if font_idx == 4:
        # Font[4] uses thinner condensed Cyrillic than its bold Latin I/i — synthesize from native Cyrillic stems + Ё/ё dots!
        synth.update(make_cyrillic_i_family(arr_G, arr_g, arr_Yo, arr_Ye_ru, arr_yo, arr_ye_ru))
    else:
        _, arr_I = get("I")
        _, arr_i = get("i")
        synth["І"] = (arr_I.shape[1], arr_I)
        synth["і"] = (arr_i.shape[1], arr_i)
        if tbl[ord("Ï")] != 0 and tbl[ord("ï")] != 0:
            _, arr_Idia = get("Ï")
            _, arr_idia = get("ï")
            synth["Ї"] = (arr_Idia.shape[1], arr_Idia)
            synth["ї"] = (arr_idia.shape[1], arr_idia)
        else:
            arr_Yi = make_yi_from_i(arr_I, arr_Yo, arr_Ye_ru, is_upper=True)
            arr_yi = make_yi_from_i(arr_i, arr_yo, arr_ye_ru, is_upper=False)
            synth["Ї"] = (arr_Yi.shape[1], arr_Yi)
            synth["ї"] = (arr_yi.shape[1], arr_yi)

    # 3. Є / є from native С/с + clean crossbar from Е/е
    _, arr_C = get("С")
    _, arr_c = get("с")
    arr_Ye_uk = make_ye(arr_C, arr_Ye_ru, is_upper=True)
    arr_ye_uk = make_ye(arr_c, arr_ye_ru, is_upper=False)
    synth["Є"] = (arr_Ye_uk.shape[1], arr_Ye_uk)
    synth["є"] = (arr_ye_uk.shape[1], arr_ye_uk)

    # 4. Ґ / ґ from native Г/г + upturned tick
    arr_Ghe = make_ghe(arr_G, is_upper=True)
    arr_ghe = make_ghe(arr_g, is_upper=False)
    synth["Ґ"] = (arr_Ghe.shape[1], arr_Ghe)
    synth["ґ"] = (arr_ghe.shape[1], arr_ghe)

    # Append new glyphs (or overwrite if already present)
    extra_descs = bytearray()
    extra_bmps = bytearray()
    next_gid = nglyphs

    for ch in UKRAINIAN_CHARS:
        w, arr = synth[ch]
        gid = next_gid
        next_gid += 1
        tbl[ord(ch)] = gid
        boff = gid * GLYPH_SLOT_BYTES
        extra_descs.extend(
            struct.pack("<BBBBbbbbI", w, h_val, u2_val, u3_val, w, s1_val, s2_val, s3_val, boff)
        )
        extra_bmps.extend(encode_glyph(arr))

    added = next_gid - nglyphs
    new_data_off = data_off + added * 12
    new_fsz = fsz + added * 12 + added * GLYPH_SLOT_BYTES

    out = bytearray()
    out.extend(
        struct.pack("<8sIIIIIII", magic, new_fsz, hdr_sz, unk1, new_data_off, unk2, unk3, pal_off)
    )
    out.extend(data[0x24:0x64])  # 16-entry RGBA palette
    out.extend(struct.pack("<65536H", *tbl))
    out.extend(data[0x20064:data_off])  # existing descriptors
    out.extend(extra_descs)
    out.extend(data[data_off:])  # existing bitmaps
    out.extend(extra_bmps)

    assert len(out) == new_fsz, f"Final G1N size mismatch: {len(out)} != {new_fsz}"
    return bytes(out), synth


def render_preview(patched_fonts: Dict[int, bytes], out_png: str) -> None:
    """Render both a glyph grid (І і Ї ї Є є Ґ ґ beside native neighbors) and Ukrainian sample text."""
    # Row 1..5: glyph grid for fonts [0, 1, 4, 5, 6]
    # Bottom: rendered Ukrainian test strings using Font[4] (main proportional UI font)
    grid_chars = list("ГҐгґСЄсєIІiіЇїЁё")
    cell_w, cell_h = 44, 48
    grid_w = 70 + len(grid_chars) * cell_w
    grid_h = len(CYRILLIC_FONT_INDICES) * cell_h + 24

    sample_lines = [
        "ГОЛОВНЕ МЕНЮ — ПРОДОВЖИТИ ГРУ / НОВА ГРА / НАЛАШТУВАННЯ",
        "Налаштування графіки, керування та інтерфейсу",
        "Їжак, Єдність, Ґанок, ґрунт, Історія, Сім'я, Київ, Львів",
        "Здійснити підношення біля святилища. Вітаємо в Nioh!",
    ]
    sample_h = len(sample_lines) * 48 + 30
    total_w = max(grid_w, 920)
    total_h = grid_h + sample_h

    img = Image.new("RGB", (total_w, total_h), (18, 19, 24))
    draw = ImageDraw.Draw(img)

    for r_idx, fidx in enumerate(CYRILLIC_FONT_INDICES):
        fd = patched_fonts[fidx]
        data_off = struct.unpack_from("<I", fd, 0x14)[0]
        tbl = struct.unpack_from("<65536H", fd, 0x64)
        y0 = 12 + r_idx * cell_h
        draw.text((10, y0 + 14), f"F[{fidx}]", fill=(160, 210, 255))
        for c_idx, ch in enumerate(grid_chars):
            x0 = 70 + c_idx * cell_w
            is_new = ch in UKRAINIAN_CHARS
            outline = (90, 180, 110) if is_new else (50, 52, 62)
            draw.rectangle([x0, y0, x0 + 40, y0 + 40], outline=outline)
            gid = tbl[ord(ch)]
            if gid == 0:
                continue
            desc, arr = decode_glyph(fd, data_off, gid)
            w = desc[0]
            for py in range(40):
                for px in range(w):
                    v = int(arr[py, px]) * 17
                    if v:
                        col = (v, v, int(v * 0.85)) if is_new else (v, v, v)
                        img.putpixel((x0 + px, y0 + py), col)
            draw.line([x0, y0 + 41, x0 + w - 1, y0 + 41], fill=(80, 200, 120) if is_new else (90, 110, 140))

    # Render real Ukrainian text lines with Font[4]
    fd4 = patched_fonts[4]
    data_off4 = struct.unpack_from("<I", fd4, 0x14)[0]
    tbl4 = struct.unpack_from("<65536H", fd4, 0x64)
    draw.line([10, grid_h, total_w - 10, grid_h], fill=(80, 85, 100))
    draw.text((16, grid_h + 6), "Font[4] live text preview (proportional Russian/Ukrainian UI font):", fill=(160, 210, 255))

    for l_idx, text in enumerate(sample_lines):
        cur_x = 20
        cur_y = grid_h + 26 + l_idx * 46
        for ch in text:
            if ch == " ":
                cur_x += 10
                continue
            gid = tbl4[ord(ch)]
            if gid == 0:
                draw.rectangle([cur_x, cur_y + 10, cur_x + 12, cur_y + 30], outline=(220, 60, 60))
                cur_x += 14
                continue
            desc, arr = decode_glyph(fd4, data_off4, gid)
            w = desc[0]
            adv = desc[4]
            is_new = ch in UKRAINIAN_CHARS
            for py in range(40):
                for px in range(w):
                    v = int(arr[py, px]) * 17
                    if v and cur_x + px < total_w:
                        col = (140 + v // 3, 255 if v > 180 else v, 140 + v // 3) if is_new else (v, v, v)
                        img.putpixel((cur_x + px, cur_y + py), col)
            cur_x += adv

    os.makedirs(os.path.dirname(os.path.abspath(out_png)), exist_ok=True)
    img.save(out_png)
    print(f"Saved font verification preview: {out_png}")


def patch_archive_05(
    backup_dir: str, out_lnk: str, out_inf: str, preview_png: str | None = None
) -> Dict[int, bytes]:
    src_lnk = os.path.join(backup_dir, "archive", "archive_05.lnk")
    src_inf = os.path.join(backup_dir, "archive", "load_inf_05.bin")
    arc = LnkArchive(src_lnk)

    replacements: Dict[int, bytes] = {}
    for fidx in CYRILLIC_FONT_INDICES:
        orig = arc.read_entry(fidx)
        patched, _ = patch_g1n_font(orig, fidx)
        replacements[fidx] = patched
        print(
            f"  [OK] Font[{fidx}]: {len(orig):,} -> {len(patched):,} bytes "
            f"(+{len(patched) - len(orig):,} bytes for 8 UK glyphs)"
        )

    arc.repack(out_lnk, replacements, src_inf, out_inf)
    print(f"[OK] Built patched archive_05.lnk ({os.path.getsize(out_lnk):,} bytes) + load_inf_05.bin")

    if preview_png:
        render_preview(replacements, preview_png)
    return replacements


if __name__ == "__main__":
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    backup_dir = os.path.join(root, "backup")
    build_dir = os.path.join(root, "build")
    preview = os.path.join(build_dir, "ukrainian_fonts_preview.png")
    patch_archive_05(
        backup_dir,
        os.path.join(build_dir, "archive_05.lnk"),
        os.path.join(build_dir, "load_inf_05.bin"),
        preview_png=preview,
    )
