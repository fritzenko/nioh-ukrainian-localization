#!/usr/bin/env python3
"""
Nioh: Complete Edition TLSK3100 (DXT5/BC3) UI sprite patcher for archive_13.lnk.

Patches ALL 6 localized Russian graphical text sprite packs in-place (preserving exact byte sizes):
  - archive_13.lnk[1985]: Title Screen ("НАТИСНІТЬ БУДЬ-ЯКУ КНОПКУ") & Main Menu buttons
  - archive_13.lnk[1492]: Cutscene skip prompt ("ПРОПУСТИТИ")
  - archive_13.lnk[2727]: Prologue & DLC historical intro quotes (11 sprites)
  - archive_13.lnk[2176]: Starting Weapon & Guardian Spirit selection screen (13 sprites)
  - archive_13.lnk[280] : All 48 Boss intro nameplates (Kovalenko Ukrainian transcription)
  - archive_13.lnk[1967]: All 41 Mission start location/date banners + Abyss planes

Originals of all 6 entries (~9.9 MB total) are safely backed up in
ukrainizer/backup/archive_13/ so restore is instant and lossless.
"""

from __future__ import annotations

import hashlib
import os
import struct
from typing import Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from lnk_tool import LnkArchive


# All localized Russian TLSK3100 entries in archive_13.lnk
TITLE_SCREEN_ENTRY = 1985
SKIP_PROMPT_ENTRY = 1492
QUOTES_ENTRY = 2727
WEAPON_SPIRIT_ENTRY = 2176
BOSS_NAMES_ENTRY = 280
MISSION_START_ENTRY = 1967

MANAGED_ARCHIVE13_ENTRIES = [
    TITLE_SCREEN_ENTRY,
    SKIP_PROMPT_ENTRY,
    QUOTES_ENTRY,
    WEAPON_SPIRIT_ENTRY,
    BOSS_NAMES_ENTRY,
    MISSION_START_ENTRY,
]

WIN_FONTS = r"C:\Windows\Fonts"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------
# Fast vectorized DXT5 (BC3) encoder in NumPy
# ---------------------------------------------------------------------------

def _rgb888_to_rgb565(rgb: np.ndarray) -> np.ndarray:
    r = (rgb[..., 0].astype(np.uint16) >> 3) << 11
    g = (rgb[..., 1].astype(np.uint16) >> 2) << 5
    b = (rgb[..., 2].astype(np.uint16) >> 3)
    return r | g | b


def _rgb565_to_rgb888(c565: np.ndarray) -> np.ndarray:
    r = ((c565 >> 11) & 0x1F).astype(np.float32)
    g = ((c565 >> 5) & 0x3F).astype(np.float32)
    b = (c565 & 0x1F).astype(np.float32)
    r = np.floor(r * 255.0 / 31.0 + 0.5)
    g = np.floor(g * 255.0 / 63.0 + 0.5)
    b = np.floor(b * 255.0 / 31.0 + 0.5)
    return np.stack([r, g, b], axis=-1)


def encode_dxt5(img: Image.Image) -> bytes:
    """Encode an RGBA Pillow image (dimensions divisible by 4) into raw DXT5/BC3 bytes."""
    rgba = np.array(img.convert("RGBA"), dtype=np.uint8)
    h, w, _ = rgba.shape
    if (w % 4) != 0 or (h % 4) != 0:
        raise ValueError(f"DXT5 dimensions must be multiples of 4, got {w}x{h}")

    bh, bw = h // 4, w // 4
    n = bh * bw
    blocks = rgba.reshape(bh, 4, bw, 4, 4).transpose(0, 2, 1, 3, 4).reshape(n, 16, 4)

    # 1. Alpha block (8 bytes/block): 8-level interpolation
    alpha = blocks[:, :, 3].astype(np.int32)
    a0 = alpha.max(axis=1)
    a1 = alpha.min(axis=1)

    a_pal = np.empty((n, 8), dtype=np.int32)
    a_pal[:, 0] = a0
    a_pal[:, 1] = a1
    for k in range(1, 7):
        a_pal[:, k + 1] = ((7 - k) * a0 + k * a1 + 3) // 7

    a_diff = np.abs(alpha[:, :, None] - a_pal[:, None, :])
    a_idx = np.argmin(a_diff, axis=2).astype(np.uint64)
    a_idx[a0 == a1] = 0

    shifts = (np.arange(16, dtype=np.uint64) * 3)[None, :]
    a_bits = np.bitwise_or.reduce(a_idx << shifts, axis=1)

    out = np.empty((n, 16), dtype=np.uint8)
    out[:, 0] = a0.astype(np.uint8)
    out[:, 1] = a1.astype(np.uint8)
    for byte_i in range(6):
        out[:, 2 + byte_i] = ((a_bits >> np.uint64(byte_i * 8)) & np.uint64(0xFF)).astype(np.uint8)

    # 2. Color block (8 bytes/block): 4-color RGB565 interpolation
    rgb = blocks[:, :, :3].astype(np.float32)
    vis = alpha > 4
    has_vis = vis.any(axis=1)

    cmax = np.where(vis[:, :, None], rgb, -1.0).max(axis=1)
    cmin = np.where(vis[:, :, None], rgb, 256.0).min(axis=1)
    cmax = np.where(has_vis[:, None], cmax, 0.0)
    cmin = np.where(has_vis[:, None], cmin, 0.0)

    inset = (cmax - cmin) * (1.0 / 16.0)
    cmax = np.clip(cmax - inset, 0.0, 255.0)
    cmin = np.clip(cmin + inset, 0.0, 255.0)

    c0_565 = _rgb888_to_rgb565(np.round(cmax).astype(np.uint8))
    c1_565 = _rgb888_to_rgb565(np.round(cmin).astype(np.uint8))

    swap = c0_565 < c1_565
    tmp = np.where(swap, c1_565, c0_565)
    c1_565 = np.where(swap, c0_565, c1_565)
    c0_565 = tmp

    p0 = _rgb565_to_rgb888(c0_565)
    p1 = _rgb565_to_rgb888(c1_565)
    p2 = (2.0 * p0 + p1) / 3.0
    p3 = (p0 + 2.0 * p1) / 3.0
    c_pal = np.stack([p0, p1, p2, p3], axis=1)

    c_diff = ((rgb[:, :, None, :] - c_pal[:, None, :, :]) ** 2).sum(axis=3)
    c_idx = np.argmin(c_diff, axis=2).astype(np.uint32)
    c_idx[c0_565 == c1_565] = 0

    c_shifts = (np.arange(16, dtype=np.uint32) * 2)[None, :]
    c_bits = np.bitwise_or.reduce(c_idx << c_shifts, axis=1)

    out[:, 8] = (c0_565 & 0xFF).astype(np.uint8)
    out[:, 9] = ((c0_565 >> 8) & 0xFF).astype(np.uint8)
    out[:, 10] = (c1_565 & 0xFF).astype(np.uint8)
    out[:, 11] = ((c1_565 >> 8) & 0xFF).astype(np.uint8)
    out[:, 12] = (c_bits & 0xFF).astype(np.uint8)
    out[:, 13] = ((c_bits >> 8) & 0xFF).astype(np.uint8)
    out[:, 14] = ((c_bits >> 16) & 0xFF).astype(np.uint8)
    out[:, 15] = ((c_bits >> 24) & 0xFF).astype(np.uint8)

    return out.tobytes()


# ---------------------------------------------------------------------------
# TLSK3100 parser & in-place texture replacer
# ---------------------------------------------------------------------------

def parse_tlsk(data: bytes) -> List[Dict[str, object]]:
    magic, scnt, body_sz, tbl_sz, name_sz, tcnt = struct.unpack_from("<8sIIIII", data, 0)
    if magic != b"TLSK3100":
        raise ValueError(f"Expected TLSK3100, got {magic!r}")
    off_tbl = 0x40 + tbl_sz
    tex_offs = [struct.unpack_from("<I", data, off_tbl + k * 20)[0] for k in range(tcnt)]
    name_start = off_tbl + tcnt * 20
    names = [
        n.decode("ascii", errors="replace")
        for n in data[name_start : name_start + name_sz].split(b"\x00")[:-1]
    ]
    result = []
    for k, toff in enumerate(tex_offs):
        fmt, w, h = struct.unpack_from("<IHH", data, toff)
        data_sz, pitch = struct.unpack_from("<II", data, toff + 0x1C)
        result.append(
            {
                "index": k,
                "name": names[k] if k < len(names) else f"tex_{k}",
                "fmt": fmt,
                "w": w,
                "h": h,
                "data_offset": toff + 0x48,
                "data_size": data_sz,
            }
        )
    return result


def replace_tlsk_textures(data: bytes, replacements: Dict[str, Image.Image]) -> bytes:
    """Replace named textures inside a TLSK3100 blob without changing total byte length."""
    buf = bytearray(data)
    infos = parse_tlsk(data)
    replaced = 0
    for info in infos:
        name = str(info["name"])
        if name not in replacements:
            continue
        img = replacements[name]
        w, h = int(info["w"]), int(info["h"])
        if img.size != (w, h):
            raise ValueError(f"Sprite {name} expects {w}x{h}, got {img.size}")
        if int(info["fmt"]) != 3:
            raise NotImplementedError(f"Unsupported TLSK texture fmt={info['fmt']} for {name}")
        encoded = encode_dxt5(img)
        dsz = int(info["data_size"])
        if len(encoded) != dsz:
            raise AssertionError(f"DXT5 size mismatch for {name}: {len(encoded)} != {dsz}")
        doff = int(info["data_offset"])
        buf[doff : doff + dsz] = encoded
        replaced += 1
    if replaced != len(replacements):
        missing = set(replacements.keys()) - {str(i["name"]) for i in infos}
        raise KeyError(f"Sprites not found in TLSK3100: {missing}")
    return bytes(buf)


# ---------------------------------------------------------------------------
# Text rendering helpers
# ---------------------------------------------------------------------------

def _load_font(filename: str, size: int) -> ImageFont.FreeTypeFont:
    path = os.path.join(WIN_FONTS, filename)
    if not os.path.exists(path):
        raise FileNotFoundError(f"Required system font not found: {path}")
    return ImageFont.truetype(path, size)


def _draw_tracked_mask(
    size: Tuple[int, int],
    text: str,
    font: ImageFont.FreeTypeFont,
    x_start: int | None,
    y_center: int,
    tracking: float = 0.0,
    scale_x: float = 1.0,
    stroke_2x: int = 0,
    right_align_x: int | None = None,
) -> Tuple[Image.Image, Tuple[int, int, int, int]]:
    """Render 2x-supersampled alpha mask with optional tracking, semibold stroke, and alignment."""
    w, h = size
    ss = 2
    big_font = ImageFont.truetype(font.path, int(round(font.size * ss)))
    canvas_w = max(w * ss * 2, int(big_font.getlength(text) * 1.5) + 128)
    canvas_h = max(h * ss, int(font.size * ss * 2.2) + 32)
    tmp = Image.new("L", (canvas_w, canvas_h), 0)
    dr = ImageDraw.Draw(tmp)

    cur_x = float(stroke_2x + 8)
    for idx, ch in enumerate(text):
        dr.text(
            (cur_x, canvas_h // 4),
            ch,
            fill=255,
            font=big_font,
            stroke_width=stroke_2x,
            stroke_fill=255,
        )
        adv = big_font.getlength(ch)
        cur_x += adv + (tracking * ss if idx + 1 < len(text) else 0.0)

    bbox = tmp.getbbox()
    if not bbox:
        return Image.new("L", (w, h), 0), (0, 0, 0, 0)
    cropped = tmp.crop(bbox)
    cw, ch_px = cropped.size
    target_w = max(1, int(round((cw / ss) * scale_x)))
    target_h = max(1, int(round(ch_px / ss)))
    resized = cropped.resize((target_w, target_h), Image.Resampling.LANCZOS)

    mask = Image.new("L", (w, h), 0)
    if right_align_x is not None:
        px = right_align_x - target_w
    elif x_start is None:
        px = (w - target_w) // 2
    else:
        px = x_start
    py = y_center - target_h // 2
    mask.paste(resized, (px, py))
    return mask, (px, py, px + target_w, py + target_h)


def _colorize_alpha(mask: Image.Image, rgb: Tuple[int, int, int], alpha_mult: float = 1.0) -> Image.Image:
    a = np.clip(np.array(mask, dtype=np.float32) * alpha_mult, 0, 255).astype(np.uint8)
    h, w = a.shape
    out = np.zeros((h, w, 4), dtype=np.uint8)
    out[:, :, 0] = rgb[0]
    out[:, :, 1] = rgb[1]
    out[:, :, 2] = rgb[2]
    out[:, :, 3] = a
    return Image.fromarray(out)


# ---------------------------------------------------------------------------
# Pack 1: [1985] Title Screen & Main Menu
# ---------------------------------------------------------------------------

def render_menu_button_variants(text: str, include_no_active: bool = False) -> Dict[str, Image.Image]:
    size = (640, 120)
    font = _load_font("arial.ttf", 64)
    base_scale_x = 0.86 if len(text) >= 13 else 0.96
    tracking = 1.6 if len(text) < 13 else 0.6
    mask, (x0, y0, x1, y1) = _draw_tracked_mask(
        size, text, font, x_start=43, y_center=56, tracking=tracking, scale_x=base_scale_x, stroke_2x=2
    )
    if x1 > 585:
        adj = (585 - 43) / max(1, (x1 - x0))
        mask, (x0, y0, x1, y1) = _draw_tracked_mask(
            size, text, font, x_start=43, y_center=56, tracking=0.4, scale_x=base_scale_x * adj, stroke_2x=2
        )

    glow_wide = mask.filter(ImageFilter.GaussianBlur(radius=9.5))
    glow_mid = mask.filter(ImageFilter.GaussianBlur(radius=4.2))
    normal = Image.new("RGBA", size, (0, 0, 0, 0))
    normal = Image.alpha_composite(normal, _colorize_alpha(glow_wide, (215, 110, 12), alpha_mult=1.0))
    normal = Image.alpha_composite(normal, _colorize_alpha(glow_mid, (248, 150, 22), alpha_mult=0.95))
    normal = Image.alpha_composite(normal, _colorize_alpha(mask, (255, 248, 232), alpha_mult=1.0))

    b_blur1 = mask.filter(ImageFilter.GaussianBlur(radius=7.0))
    b_blur2 = mask.filter(ImageFilter.GaussianBlur(radius=3.5))
    b_img = Image.new("RGBA", size, (0, 0, 0, 0))
    b_img = Image.alpha_composite(b_img, _colorize_alpha(b_blur1, (58, 38, 16), alpha_mult=0.85))
    b_img = Image.alpha_composite(b_img, _colorize_alpha(b_blur2, (88, 68, 46), alpha_mult=0.85))

    eff = Image.new("RGBA", size, (0, 0, 0, 0))
    eff_glow = mask.filter(ImageFilter.GaussianBlur(radius=5.0))
    eff = Image.alpha_composite(eff, _colorize_alpha(eff_glow, (180, 110, 35), alpha_mult=0.55))
    eff = Image.alpha_composite(eff, _colorize_alpha(mask, (215, 185, 145), alpha_mult=0.68))

    slash_y = 56
    sx0 = max(4, x0 - 24)
    sx1 = min(635, x1 + 24)
    cx = (sx0 + sx1) / 2.0
    half_len = max(1.0, (sx1 - sx0) / 2.0)
    yy, xx = np.mgrid[0:120, 0:640]
    dx = np.abs(xx - cx) / half_len
    dy = np.abs(yy - slash_y)
    horiz = np.clip(1.0 - dx ** 2.2, 0.0, 1.0)
    beam_core = np.exp(-(dy / 2.2) ** 2) * horiz
    beam_halo = np.exp(-(dy / 7.5) ** 2) * horiz * 0.72
    slash_rgba = np.zeros((120, 640, 4), dtype=np.uint8)
    slash_rgba[:, :, 0] = np.clip(255 * beam_core + 245 * beam_halo, 0, 255).astype(np.uint8)
    slash_rgba[:, :, 1] = np.clip(220 * beam_core + 145 * beam_halo, 0, 255).astype(np.uint8)
    slash_rgba[:, :, 2] = np.clip(165 * beam_core + 45 * beam_halo, 0, 255).astype(np.uint8)
    slash_rgba[:, :, 3] = np.clip((beam_core * 0.95 + beam_halo * 0.65) * 255, 0, 255).astype(np.uint8)
    eff = Image.alpha_composite(eff, Image.fromarray(slash_rgba))

    out = {"normal": normal, "B": b_img, "eff": eff}
    if include_no_active:
        na_glow = mask.filter(ImageFilter.GaussianBlur(radius=3.5))
        na = Image.new("RGBA", size, (0, 0, 0, 0))
        na = Image.alpha_composite(na, _colorize_alpha(na_glow, (32, 24, 16), alpha_mult=0.65))
        na = Image.alpha_composite(na, _colorize_alpha(mask, (98, 82, 62), alpha_mult=0.88))
        out["no_active"] = na
    return out


def render_press_any_button(text: str = "НАТИСНІТЬ БУДЬ-ЯКУ КНОПКУ") -> Image.Image:
    size = (600, 80)
    font = _load_font("timesbd.ttf", 44)
    mask, (x0, y0, x1, y1) = _draw_tracked_mask(
        size, text, font, x_start=None, y_center=38, tracking=0.4, scale_x=0.84
    )
    if (x1 - x0) > 560:
        adj = 560.0 / (x1 - x0)
        mask, _ = _draw_tracked_mask(
            size, text, font, x_start=None, y_center=38, tracking=0.2, scale_x=0.84 * adj
        )
    glow_wide = mask.filter(ImageFilter.GaussianBlur(radius=8.5))
    glow_mid = mask.filter(ImageFilter.GaussianBlur(radius=3.5))
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    img = Image.alpha_composite(img, _colorize_alpha(glow_wide, (205, 105, 10), alpha_mult=1.0))
    img = Image.alpha_composite(img, _colorize_alpha(glow_mid, (245, 150, 22), alpha_mult=0.92))
    img = Image.alpha_composite(img, _colorize_alpha(mask, (255, 244, 220), alpha_mult=1.0))
    return img


# ---------------------------------------------------------------------------
# Pack 2: [1492] Cutscene Skip Prompt
# ---------------------------------------------------------------------------

def render_skip_prompt(text: str = "ПРОПУСТИТИ") -> Image.Image:
    size = (184, 60)
    font = _load_font("arial.ttf", 34)
    mask, (x0, y0, x1, y1) = _draw_tracked_mask(
        size, text, font, x_start=None, y_center=30, tracking=0.0, scale_x=0.72
    )
    if (x1 - x0) > 168:
        adj = 168.0 / (x1 - x0)
        mask, _ = _draw_tracked_mask(
            size, text, font, x_start=None, y_center=30, tracking=0.0, scale_x=0.72 * adj
        )
    shadow = mask.filter(ImageFilter.GaussianBlur(radius=2.5))
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    img = Image.alpha_composite(img, _colorize_alpha(shadow, (0, 0, 0), alpha_mult=0.9))
    img = Image.alpha_composite(img, _colorize_alpha(mask, (248, 248, 248), alpha_mult=1.0))
    return img


# ---------------------------------------------------------------------------
# Pack 3: [2727] Prologue & DLC Historical Intro Quotes (11 x 1728x64)
# ---------------------------------------------------------------------------

QUOTES_UK: List[Tuple[str, str, str]] = [
    ("GText_01", "left",  "На далекому сході лежить Джіпанґу — край золотих палаців і сяйливих самоцвітів."),
    ("GText_02", "left",  "Хубілай-хан, володар Монгольської імперії, послав на завоювання цих земель"),
    ("GText_03", "left",  "величезне військо, але воїни Джіпанґу скористалися таємничими «дивовижними каменями»,"),
    ("GText_04", "left",  "щоб зупинити вторгнення."),
    ("GText_05", "right", "«Подорожі Марко Поло», розділ 6, стор. 174–175."),
    ("GText_06", "mid",   "3 КВІТНЯ 1603 РОКУ."),
    ("GText_07", "mid",   "Єлизавета I, охоплена глибокою тугою, помирає."),
    ("GText_08", "left",  "Дате Масамуне, володар Ошю, є одним із наймогутніших правителів Джіпанґу."),
    ("GText_09", "left",  "Йому кориться найбільше військо в країні, і дехто вважає,"),
    ("GText_10", "left",  "що саме він має стати правителем після смерті великого шьоґуна."),
    ("GText_11", "right", "— Із листа до Севільї місіонера Луїса Сотеро"),
]


def render_quote_sprite(text: str, align: str) -> Image.Image:
    size = (1728, 64)
    font = _load_font("arial.ttf", 48)
    scale_x = 0.72
    x_start = 37 if align == "left" else (310 if align == "mid" else None)
    r_align = 1685 if align == "right" else None
    mask, (x0, y0, x1, y1) = _draw_tracked_mask(
        size, text, font, x_start=x_start, y_center=32, tracking=0.2, scale_x=scale_x, right_align_x=r_align
    )
    max_w = 1650 if align == "left" else (1360 if align == "mid" else 1500)
    if (x1 - x0) > max_w:
        adj = max_w / max(1, (x1 - x0))
        mask, _ = _draw_tracked_mask(
            size, text, font, x_start=x_start, y_center=32, tracking=0.0, scale_x=scale_x * adj, right_align_x=r_align
        )
    shadow = mask.filter(ImageFilter.GaussianBlur(radius=2.2))
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    img = Image.alpha_composite(img, _colorize_alpha(shadow, (0, 0, 0), alpha_mult=0.85))
    img = Image.alpha_composite(img, _colorize_alpha(mask, (215, 215, 215), alpha_mult=0.95))
    return img


# ---------------------------------------------------------------------------
# Pack 4: [2176] Starting Weapon & Guardian Spirit Selection (13 sprites)
# ---------------------------------------------------------------------------

WEAPON_SPIRIT_UK: List[Tuple[str, Tuple[int, int], str, str]] = [
    ("daibawashi",     (600, 88), "center", "Дайба-Ваші"),
    ("guardian",       (600, 72), "left",   "ДУХ-ОХОРОНЕЦЬ"),
    ("isonade",        (600, 88), "center", "Ісонаде"),
    ("kato",           (600, 88), "center", "Като"),
    ("title_weapon_1", (600, 72), "left",   "ЗБРОЯ 1"),
    ("title_weapon_2", (600, 72), "left",   "ЗБРОЯ 2"),
    ("weapon_01",      (800, 88), "center", "КАТАНА"),
    ("weapon_02",      (800, 88), "center", "ПАРНІ МЕЧІ"),
    ("weapon_03",      (800, 88), "center", "СПИС"),
    ("weapon_04",      (800, 88), "center", "СОКИРА"),
    ("weapon_05",      (800, 88), "center", "КУСАРІҐАМА"),
    ("weapon_06",      (800, 88), "center", "ОДАЧІ"),
    ("weapon_07",      (800, 88), "center", "ТОНФА"),
]


def render_weapon_spirit_sprite(size: Tuple[int, int], align: str, text: str) -> Image.Image:
    w, h = size
    font = _load_font("timesbd.ttf", 56 if h >= 88 else 48)
    x_start = 12 if align == "left" else None
    scale_x = 0.94
    mask, (x0, y0, x1, y1) = _draw_tracked_mask(
        size, text, font, x_start=x_start, y_center=h // 2, tracking=1.0, scale_x=scale_x
    )
    max_w = w - 28
    if (x1 - x0) > max_w:
        adj = max_w / max(1, (x1 - x0))
        mask, _ = _draw_tracked_mask(
            size, text, font, x_start=x_start, y_center=h // 2, tracking=0.3, scale_x=scale_x * adj
        )
    # Match antique dark-bronze / golden-brown embossed look from original [2176]
    edge = mask.filter(ImageFilter.GaussianBlur(radius=3.0))
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    img = Image.alpha_composite(img, _colorize_alpha(edge, (28, 20, 12), alpha_mult=0.9))
    img = Image.alpha_composite(img, _colorize_alpha(mask, (98, 76, 52), alpha_mult=0.95))
    return img


# ---------------------------------------------------------------------------
# Pack 5: [280] All 48 Boss Intro Nameplates (704x52) — Kovalenko Ukrainian
# ---------------------------------------------------------------------------

BOSS_NAMES_UK: Dict[str, str] = {
    "GText_ARACHNE":    "Джьоро-ґумо",
    "GText_BYAKKO":     "Б'якко",
    "GText_CENTIPEDE":  "Велика стонога",
    "GText_DEREK":      "Деррік-Кат",
    "GText_DOKURO":     "Ґашя-докуро",
    "GText_D_Samurai":  "Обсидіановий самурай",
    "GText_FUKU":       "Фуку",
    "GText_GAMA":       "Велетенська жаба",
    "GText_HANZO":      "Хатторі Хандзо",
    "GText_HAYABUSA":   "Джін Хаябуса",
    "GText_HIDEYORI":   "Тойотомі Хідейорі",
    "GText_HINOENMA":   "Хіно-енма",
    "GText_HYAKUME":    "Стоокий",
    "GText_INEI":       "Ходзоїн Іней",
    "GText_KELLEY":     "Келлі",
    "GText_KINTOKI":    "Саката Кінтокі",
    "GText_KIZYO":      "Огриха",
    "GText_KOJIROU":    "Загадковий самурай",
    "GText_KOJIROU_2":  "Сасакі Коджіро",
    "GText_KOUSEN":     "Шісенін Косен",
    "GText_KYUBI":      "Дев'ятихвоста лисиця",
    "GText_MAGOICHI":   "Сайка Маґоічі",
    "GText_MARIA":      "Марія",
    "GText_MASAMUNE":   "Дате Масамуне",
    "GText_MITSUNARI":  "Ішіда Міцунарі",
    "GText_MUNESHIGE":  "Тачібана Мунешіґе",
    "GText_MUSASHI":    "Міямото Мусаші",
    "GText_NAGAYOSHI":  "Маруме Наґайоші",
    "GText_NAOMASA":    "Ії Наомаса",
    "GText_NOBUNAGA":   "Ода Нобунаґа",
    "GText_NUE":        "Нуе",
    "GText_OKATSU":     "Окацу",
    "GText_ONMORAKI":   "Онморакі",
    "GText_ONRYOUKI":   "Онрьокі",
    "GText_OROCHI":     "Ямата-но-Орочі",
    "GText_RYUNOSHIN":  "Рюношін",
    "GText_SAKON":      "Шіма Сакон",
    "GText_SASUKE":     "Сарутобі Сасуке",
    "GText_SEABONZE":   "Умібодзу",
    "GText_SEKISYU":    "Яґю Секішюсай",
    "GText_SHIGENAGA":  "Катакура Шіґенаґа",
    "GText_SHIGEZANE":  "Дате Шіґедзане",
    "GText_TADAKATSU":  "Хонда Тадакацу",
    "GText_YASUKE":     "Ясуке",
    "GText_YOSHITERU":  "Ашікаґа Йошітеру",
    "GText_YOSHITSUGU": "Отані Йошіцуґу",
    "GText_YUKIMURA":   "Санада Юкімура",
    "GText_YUKIONNA":   "Юкі-онна",
}


def render_boss_name_sprite(text: str) -> Image.Image:
    """Render 704x52 boss intro nameplate: silver-ivory serif with crisp dark drop-outline."""
    size = (704, 52)
    font = _load_font("timesbd.ttf", 38)
    mask, (x0, y0, x1, y1) = _draw_tracked_mask(
        size, text, font, x_start=10, y_center=26, tracking=0.8, scale_x=0.95
    )
    if x1 > 685:
        adj = (685 - 10) / max(1, (x1 - x0))
        mask, _ = _draw_tracked_mask(
            size, text, font, x_start=10, y_center=26, tracking=0.2, scale_x=0.95 * adj
        )
    # Match exact dark opaque outline + silver-gray core of original [280]
    outline = mask.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(radius=1.5))
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    img = Image.alpha_composite(img, _colorize_alpha(outline, (2, 2, 2), alpha_mult=0.92))
    img = Image.alpha_composite(img, _colorize_alpha(mask, (198, 198, 198), alpha_mult=0.88))
    return img


# ---------------------------------------------------------------------------
# Pack 6: [1967] All 41 Mission Start Location/Date Banners (600x200)
# Each entry: (sprite_name, [(line_text, font_size, rgb), ...])
# ---------------------------------------------------------------------------

IVORY = (210, 210, 210)
ABYSS_RED = (182, 92, 90)
ABYSS_BLUE = (102, 120, 185)
ABYSS_GOLD = (186, 178, 94)

MISSIONS_START_UK: List[Tuple[str, List[Tuple[str, int, Tuple[int, int, int]]]]] = [
    ("mission_start_text_00", [("КВІТЕНЬ 1598 РОКУ", 24, IVORY), ("ТАУЕР", 46, IVORY), ("АНГЛІЯ", 26, IVORY)]),
    ("mission_start_text_01", [("КВІТЕНЬ 1600 РОКУ", 24, IVORY), ("УСУКІ", 46, IVORY)]),
    ("mission_start_text_02", [("ТРАВЕНЬ 1600 РОКУ", 24, IVORY), ("ДАДЗАЙФУ", 44, IVORY)]),
    ("mission_start_text_03", [("ТРАВЕНЬ 1600 РОКУ", 24, IVORY), ("НАКАЦУ", 46, IVORY), ("ПРОВІНЦІЯ БУДЗЕН", 24, IVORY)]),
    ("mission_start_text_04", [("ТРАВЕНЬ 1600 РОКУ", 24, IVORY), ("СРІБНА КОПАЛЬНЯ ІВАМІ-ҐІНДЗАН", 34, IVORY), ("ПРОВІНЦІЯ ІВАМІ", 24, IVORY)]),
    ("mission_start_text_05", [("ТРАВЕНЬ 1600 РОКУ", 24, IVORY), ("ОСТРІВ ІЦУКУШІМА", 40, IVORY), ("ПРОВІНЦІЯ АКІ", 24, IVORY)]),
    ("mission_start_text_06", [("ТРАВЕНЬ 1600 РОКУ", 24, IVORY), ("ЗАМОК ШІҐІСАН", 42, IVORY), ("ПРОВІНЦІЯ ЯМАТО", 24, IVORY)]),
    ("mission_start_text_07", [("ЧЕРВЕНЬ 1600 РОКУ", 24, IVORY), ("ХРАМ ХОННОДЖІ", 42, IVORY), ("ПРОВІНЦІЯ ЯМАШІРО", 24, IVORY)]),
    ("mission_start_text_08", [("ЧЕРВЕНЬ 1600 РОКУ", 24, IVORY), ("ГОРА ХІЕЙ", 44, IVORY), ("ПРОВІНЦІЯ ЯМАШІРО", 24, IVORY)]),
    ("mission_start_text_09", [("ЧЕРВЕНЬ 1600 РОКУ", 24, IVORY), ("ТАЄМНЕ СЕЛИЩЕ", 40, IVORY), ("ПРОВІНЦІЯ ІҐА", 24, IVORY)]),
    ("mission_start_text_10", [("ЧЕРВЕНЬ 1600 РОКУ", 24, IVORY), ("ФУТАМАТА", 44, IVORY), ("ПРОВІНЦІЯ ТОТОМІ", 24, IVORY)]),
    ("mission_start_text_11", [("ЛИПЕНЬ 1600 РОКУ", 24, IVORY), ("ЗАМОК ЕДО", 44, IVORY), ("ПРОВІНЦІЯ МУСАШІ", 24, IVORY)]),
    ("mission_start_text_12", [("ЛИПЕНЬ 1600 РОКУ", 24, IVORY), ("ЗАМОК ФУШІМІ", 42, IVORY), ("ПРОВІНЦІЯ ЯМАШІРО", 24, IVORY)]),
    ("mission_start_text_13", [("ВЕРЕСЕНЬ 1600 РОКУ", 24, IVORY), ("СЕКІҐАХАРА", 44, IVORY), ("ПРОВІНЦІЯ МІНО", 24, IVORY)]),
    ("mission_start_text_14", [("ВЕРЕСЕНЬ 1600 РОКУ", 24, IVORY), ("СЕКІҐАХАРА", 44, IVORY), ("ПРОВІНЦІЯ МІНО", 24, IVORY)]),
    ("mission_start_text_15", [("ВЕРЕСЕНЬ 1600 РОКУ", 24, IVORY), ("ГОРА ІБУКІ", 44, IVORY), ("ПРОВІНЦІЯ ОМІ", 24, IVORY)]),
    ("mission_start_text_16", [("ВЕРЕСЕНЬ 1600 РОКУ", 24, IVORY), ("ЗАМОК САВАЯМА", 42, IVORY), ("ПРОВІНЦІЯ ОМІ", 24, IVORY)]),
    ("mission_start_text_17", [("ВЕРЕСЕНЬ 1600 РОКУ", 24, IVORY), ("ЗАМОК АДЗУЧІ", 42, IVORY), ("ПРОВІНЦІЯ ОМІ", 24, IVORY)]),
    ("mission_start_text_18", [("КВІТЕНЬ 1603 РОКУ", 24, IVORY), ("ТАУЕР", 46, IVORY), ("АНГЛІЯ", 26, IVORY)]),
    ("mission_start_text_19", [("ЗАМОК САВАЯМА", 40, IVORY), ("ПРОВІНЦІЯ ОМІ", 24, IVORY)]),
    ("mission_start_text_20", [("ЗАМОК ЕДО", 42, IVORY), ("ПРОВІНЦІЯ МУСАШІ", 24, IVORY)]),
    ("mission_start_text_21", [("ГРУДЕНЬ 1613 РОКУ", 24, IVORY), ("ТОНО", 46, IVORY), ("ПРОВІНЦІЯ МУЦУ", 24, IVORY)]),
    ("mission_start_text_22", [("ГРУДЕНЬ 1613 РОКУ", 24, IVORY), ("ЗАМОК АОБА", 44, IVORY), ("ПРОВІНЦІЯ МУЦУ", 24, IVORY)]),
    ("mission_start_text_23", [("1613 РІК", 24, IVORY), ("ЗАМОК АОБА", 44, IVORY), ("ПРОВІНЦІЯ МУЦУ", 24, IVORY)]),
    ("mission_start_text_24", [("ПОРТ ЦУЧІДЗАКІ", 40, IVORY), ("ПРОВІНЦІЯ ДЕВА", 24, IVORY)]),
    ("mission_start_text_25", [("САНАДА-МАРУ", 42, IVORY), ("ПРОВІНЦІЯ СЕЦУ", 24, IVORY)]),
    ("mission_start_text_26", [("ЛИСТОПАД 1614 РОКУ", 24, IVORY), ("ОБЛОГА ОСАКИ (ЗИМА)", 36, IVORY), ("ПРОВІНЦІЯ СЕЦУ", 24, IVORY)]),
    ("mission_start_text_27", [("ЛИСТОПАД 1614 РОКУ", 24, IVORY), ("САНАДА-МАРУ", 42, IVORY), ("ПРОВІНЦІЯ СЕЦУ", 24, IVORY)]),
    ("mission_start_text_28", [("1614 РІК", 24, IVORY), ("ОСАКА: САНАДА-МАРУ", 38, IVORY), ("ПРОВІНЦІЯ СЕЦУ", 24, IVORY)]),
    ("mission_start_text_29", [("ВЕЖА ЗАМКУ ОСАКА", 38, IVORY), ("ПРОВІНЦІЯ СЕЦУ", 24, IVORY)]),
    ("mission_start_text_30", [("ТРАВЕНЬ 1615 РОКУ", 24, IVORY), ("ГОРА ЧЯУСУ", 42, IVORY), ("ПРОВІНЦІЯ СЕЦУ", 24, IVORY)]),
    ("mission_start_text_31", [("ТРАВЕНЬ 1615 РОКУ", 22, IVORY), ("ЗАМОК ОСАКА", 36, IVORY), ("(ГОЛОВНА БУДІВЛЯ)", 28, IVORY), ("ПРОВІНЦІЯ СЕЦУ", 22, IVORY)]),
    ("mission_start_text_32", [("ТРАВЕНЬ 1615 РОКУ", 22, IVORY), ("ЗАМОК ОСАКА", 36, IVORY), ("(ГОЛОВНА ВЕЖА)", 28, IVORY), ("ПРОВІНЦІЯ СЕЦУ", 22, IVORY)]),
    ("mission_start_text_33", [("1615 РІК", 24, IVORY), ("ВЕЖА ЗАМКУ ОСАКА", 38, IVORY), ("ПРОВІНЦІЯ СЕЦУ", 24, IVORY)]),
    ("mission_start_text_34", [("1615", 22, IVORY), ("ГОЛОВНИЙ ТАБІР ІЄЯСУ", 32, IVORY), ("ОСАКА", 28, IVORY), ("ПРОВІНЦІЯ СЕЦУ", 22, IVORY)]),
    ("mission_start_text_35", [("Безодня", 42, IVORY), ("Terra Firma", 38, IVORY)]),
    ("mission_start_text_36", [("Безодня", 42, ABYSS_RED), ("Світ нескінченності", 38, ABYSS_RED)]),
    ("mission_start_text_37", [("Безодня", 42, ABYSS_BLUE), ("Світ вічності", 38, ABYSS_BLUE)]),
    ("mission_start_text_38", [("Безодня", 42, IVORY), ("Світ всюдисущості", 38, IVORY)]),
    ("mission_start_text_39", [("Безодня", 42, ABYSS_GOLD), ("Світ безчасовості", 38, ABYSS_GOLD)]),
    ("mission_start_text_40", [("Безодня", 42, IVORY), ("Горнило", 40, IVORY)]),
]


def render_mission_start_sprite(lines: List[Tuple[str, int, Tuple[int, int, int]]]) -> Image.Image:
    size = (600, 200)
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    n = len(lines)
    # Compute vertical centers evenly spaced around y=100
    heights = [sz for _, sz, _ in lines]
    gap = 10 if n <= 3 else 6
    total_h = sum(heights) + gap * (n - 1)
    cur_y = (200 - total_h) // 2

    for text, fsz, rgb in lines:
        font = _load_font("timesbd.ttf", fsz)
        yc = cur_y + fsz // 2
        cur_y += fsz + gap
        scale_x = 0.92
        mask, (x0, y0, x1, y1) = _draw_tracked_mask(
            size, text, font, x_start=None, y_center=yc, tracking=0.5, scale_x=scale_x
        )
        if (x1 - x0) > 568:
            adj = 568.0 / max(1, (x1 - x0))
            mask, _ = _draw_tracked_mask(
                size, text, font, x_start=None, y_center=yc, tracking=0.1, scale_x=scale_x * adj
            )
        shadow = mask.filter(ImageFilter.GaussianBlur(radius=2.5))
        img = Image.alpha_composite(img, _colorize_alpha(shadow, (0, 0, 0), alpha_mult=0.85))
        img = Image.alpha_composite(img, _colorize_alpha(mask, rgb, alpha_mult=0.95))
    return img


# ---------------------------------------------------------------------------
# Backup, build, preview, install, and restore for archive_13.lnk
# ---------------------------------------------------------------------------

def ensure_archive13_backups(game_dir: str, backup_dir: str) -> None:
    arc13_path = os.path.join(game_dir, "archive", "archive_13.lnk")
    bak13_dir = os.path.join(backup_dir, "archive_13")
    os.makedirs(bak13_dir, exist_ok=True)
    arc = LnkArchive(arc13_path)
    for idx in MANAGED_ARCHIVE13_ENTRIES:
        bak_file = os.path.join(bak13_dir, f"entry_{idx}.bin")
        if not os.path.exists(bak_file):
            blob = arc.read_entry(idx)
            with open(bak_file, "wb") as f:
                f.write(blob)
            print(f"  [BACKED UP] archive_13[{idx}] ({len(blob):,} bytes) -> archive_13\\entry_{idx}.bin")


def build_patched_archive13_entries(
    game_dir: str, backup_dir: str, build_dir: str, preview_png: str | None = None
) -> Dict[int, bytes]:
    ensure_archive13_backups(game_dir, backup_dir)
    bak13_dir = os.path.join(backup_dir, "archive_13")
    out13_dir = os.path.join(build_dir, "archive_13")
    os.makedirs(out13_dir, exist_ok=True)

    def load_bak(idx: int) -> bytes:
        with open(os.path.join(bak13_dir, f"entry_{idx}.bin"), "rb") as f:
            return f.read()

    # 1. Title Screen & Main Menu [1985]
    orig_1985 = load_bak(TITLE_SCREEN_ENTRY)
    v_new = render_menu_button_variants("НОВА ГРА", include_no_active=False)
    v_con = render_menu_button_variants("ПРОДОВЖИТИ", include_no_active=True)
    v_lod = render_menu_button_variants("ЗАВАНТАЖИТИ ГРУ", include_no_active=True)
    patched_1985 = replace_tlsk_textures(
        orig_1985,
        {
            "gtext_01B_newgame": v_new["B"],
            "gtext_01eff_newgame": v_new["eff"],
            "gtext_01_newgame": v_new["normal"],
            "gtext_02B_continue": v_con["B"],
            "gtext_02eff_continue": v_con["eff"],
            "gtext_02_continue": v_con["normal"],
            "gtext_02_continue_no_active": v_con["no_active"],
            "gtext_03B_loadgame": v_lod["B"],
            "gtext_03eff_loadgame": v_lod["eff"],
            "gtext_03_loadgame": v_lod["normal"],
            "gtext_03_loadgame_no_active": v_lod["no_active"],
            "PRESS_ANY_BUTTON": render_press_any_button("НАТИСНІТЬ БУДЬ-ЯКУ КНОПКУ"),
        },
    )

    # 2. Cutscene Skip [1492]
    patched_1492 = replace_tlsk_textures(
        load_bak(SKIP_PROMPT_ENTRY),
        {"GText_skip": render_skip_prompt("ПРОПУСТИТИ")},
    )

    # 3. Prologue & DLC Quotes [2727]
    patched_2727 = replace_tlsk_textures(
        load_bak(QUOTES_ENTRY),
        {name: render_quote_sprite(txt, align) for name, align, txt in QUOTES_UK},
    )

    # 4. Starting Weapon & Guardian Spirit Selection [2176]
    patched_2176 = replace_tlsk_textures(
        load_bak(WEAPON_SPIRIT_ENTRY),
        {name: render_weapon_spirit_sprite(sz, align, txt) for name, sz, align, txt in WEAPON_SPIRIT_UK},
    )

    # 5. All 48 Boss Intro Nameplates [280]
    patched_280 = replace_tlsk_textures(
        load_bak(BOSS_NAMES_ENTRY),
        {name: render_boss_name_sprite(txt) for name, txt in BOSS_NAMES_UK.items()},
    )

    # 6. All 41 Mission Start Banners [1967]
    patched_1967 = replace_tlsk_textures(
        load_bak(MISSION_START_ENTRY),
        {name: render_mission_start_sprite(lines) for name, lines in MISSIONS_START_UK},
    )

    built = {
        TITLE_SCREEN_ENTRY: patched_1985,
        SKIP_PROMPT_ENTRY: patched_1492,
        QUOTES_ENTRY: patched_2727,
        WEAPON_SPIRIT_ENTRY: patched_2176,
        BOSS_NAMES_ENTRY: patched_280,
        MISSION_START_ENTRY: patched_1967,
    }
    for idx, blob in built.items():
        orig_len = os.path.getsize(os.path.join(bak13_dir, f"entry_{idx}.bin"))
        assert len(blob) == orig_len, f"Size mismatch for archive_13[{idx}]: {len(blob)} != {orig_len}"
        with open(os.path.join(out13_dir, f"entry_{idx}.bin"), "wb") as f:
            f.write(blob)
        print(f"  [OK] Built archive_13[{idx:4d}] ({len(blob):,} bytes, DXT5 exact size)")

    if preview_png:
        _render_combined_preview(built, preview_png)

    return built


def _render_combined_preview(built: Dict[int, bytes], out_png: str) -> None:
    """Render a compact round-trip DXT5 verification sheet across all 6 patched sprite packs."""
    samples: List[Tuple[str, Image.Image]] = []

    def pull(idx: int, names: List[str]) -> None:
        blob = built[idx]
        by_n = {str(i["name"]): i for i in parse_tlsk(blob)}
        for n in names:
            info = by_n[n]
            im = Image.frombytes(
                "RGBA",
                (int(info["w"]), int(info["h"])),
                blob[int(info["data_offset"]) : int(info["data_offset"]) + int(info["data_size"])],
                "bcn",
                3,
            )
            samples.append((f"[{idx}] {n}", im))

    pull(TITLE_SCREEN_ENTRY, ["PRESS_ANY_BUTTON", "gtext_02_continue", "gtext_01_newgame", "gtext_03_loadgame", "gtext_04_option"])
    pull(SKIP_PROMPT_ENTRY, ["GText_skip"])
    pull(QUOTES_ENTRY, ["GText_01", "GText_06", "GText_07"])
    pull(WEAPON_SPIRIT_ENTRY, ["guardian", "title_weapon_1", "weapon_02", "weapon_05", "weapon_06"])
    pull(BOSS_NAMES_ENTRY, ["GText_DEREK", "GText_MUNESHIGE", "GText_ARACHNE", "GText_HAYABUSA"])
    pull(MISSION_START_ENTRY, ["mission_start_text_00", "mission_start_text_07", "mission_start_text_36", "mission_start_text_37"])

    row_h = 74
    sheet = Image.new("RGBA", (1020, len(samples) * row_h + 20), (13, 14, 19, 255))
    dr = ImageDraw.Draw(sheet)
    for r, (lbl, im) in enumerate(samples):
        y = 10 + r * row_h
        dr.text((8, y + 26), lbl, fill=(170, 215, 255, 255))
        im_copy = im.copy()
        im_copy.thumbnail((740, row_h - 8))
        sheet.alpha_composite(im_copy, (265, y + (row_h - im_copy.height) // 2))
    os.makedirs(os.path.dirname(os.path.abspath(out_png)), exist_ok=True)
    sheet.save(out_png)
    print(f"Saved combined DXT5 sprite preview: {out_png}")


def apply_archive13_entries_inplace(game_dir: str, entries_blobs: Dict[int, bytes]) -> None:
    arc13_path = os.path.join(game_dir, "archive", "archive_13.lnk")
    arc = LnkArchive(arc13_path)
    with open(arc13_path, "r+b") as f:
        for idx, blob in entries_blobs.items():
            off, zsz, sz, flag = arc.entries[idx]
            if flag != 0 or len(blob) != sz:
                raise ValueError(
                    f"Cannot in-place patch archive_13[{idx}]: flag={flag}, len={len(blob)} != {sz}"
                )
            f.seek(off)
            f.write(blob)
            print(f"  [PATCHED IN-PLACE] archive_13.lnk[{idx:4d}] @0x{off:08x} ({sz:,} bytes)")


def restore_archive13_inplace(game_dir: str, backup_dir: str) -> None:
    bak13_dir = os.path.join(backup_dir, "archive_13")
    blobs: Dict[int, bytes] = {}
    for idx in MANAGED_ARCHIVE13_ENTRIES:
        bak_file = os.path.join(bak13_dir, f"entry_{idx}.bin")
        if os.path.exists(bak_file):
            with open(bak_file, "rb") as f:
                blobs[idx] = f.read()
    if blobs:
        apply_archive13_entries_inplace(game_dir, blobs)


def get_archive13_state(game_dir: str, backup_dir: str, build_dir: str) -> str:
    arc13_path = os.path.join(game_dir, "archive", "archive_13.lnk")
    bak13_dir = os.path.join(backup_dir, "archive_13")
    out13_dir = os.path.join(build_dir, "archive_13")
    arc = LnkArchive(arc13_path)
    states = []
    for idx in MANAGED_ARCHIVE13_ENTRIES:
        bak_p = os.path.join(bak13_dir, f"entry_{idx}.bin")
        if not os.path.exists(bak_p):
            states.append("UNBACKED")
            continue
        cur = sha256_bytes(arc.read_entry(idx))
        with open(bak_p, "rb") as f:
            bak = sha256_bytes(f.read())
        bld_p = os.path.join(out13_dir, f"entry_{idx}.bin")
        bld = sha256_bytes(open(bld_p, "rb").read()) if os.path.exists(bld_p) else None
        if cur == bak:
            states.append("ORIGINAL")
        elif bld and cur == bld:
            states.append("PATCHED")
        else:
            states.append("MODIFIED")
    if all(s == "ORIGINAL" for s in states):
        return "ORIGINAL"
    if all(s == "PATCHED" for s in states):
        return f"PATCHED ({len(states)}/6 packs match current build)"
    return f"MIXED ({', '.join(states)})"


if __name__ == "__main__":
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    game_dir = os.path.dirname(root)
    backup_dir = os.path.join(root, "backup")
    build_dir = os.path.join(root, "build")
    preview = os.path.join(build_dir, "title_sprites_preview.png")
    build_patched_archive13_entries(game_dir, backup_dir, build_dir, preview_png=preview)
