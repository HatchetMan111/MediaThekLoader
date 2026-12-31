#!/usr/bin/env python3
"""Erzeugt die PWA-Icons (192, 512, maskable 512, apple-touch 180) für MediathekLoader.

Aufruf: python3 scripts/generate_icons.py
Verwendet Pillow; die Icons sind deterministisch aus Farbverlauf + Play-Symbol.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "web" / "public"
ICON_DIR = PUBLIC / "icons"

TOP = (70, 163, 255)     # #46a3ff
BOTTOM = (31, 111, 208)  # #1f6fd0


def _gradient(size: int) -> Image.Image:
    small = Image.new("RGB", (256, 256))
    px = small.load()
    for y in range(256):
        for x in range(256):
            t = (x + y) / 510.0
            px[x, y] = (
                int(TOP[0] + (BOTTOM[0] - TOP[0]) * t),
                int(TOP[1] + (BOTTOM[1] - TOP[1]) * t),
                int(TOP[2] + (BOTTOM[2] - TOP[2]) * t),
            )
    return small.resize((size, size), Image.Resampling.BILINEAR)


def _icon(size: int, maskable: bool = False) -> Image.Image:
    scale = 4
    s = size * scale
    img = _gradient(s)
    draw = ImageDraw.Draw(img)
    if maskable:
        # Safe Zone: Motiv bleibt in den mittleren ~60 % (Maskierung schneidet Rand ab).
        points = [(0.40 * s, 0.34 * s), (0.40 * s, 0.66 * s), (0.66 * s, 0.50 * s)]
    else:
        points = [(0.34 * s, 0.25 * s), (0.34 * s, 0.75 * s), (0.76 * s, 0.50 * s)]
    draw.polygon([(int(x), int(y)) for x, y in points], fill=(255, 255, 255))
    return img.resize((size, size), Image.Resampling.LANCZOS)


def main() -> None:
    ICON_DIR.mkdir(parents=True, exist_ok=True)
    _icon(192).save(ICON_DIR / "icon-192.png", optimize=True)
    _icon(512).save(ICON_DIR / "icon-512.png", optimize=True)
    _icon(512, maskable=True).save(ICON_DIR / "icon-512-maskable.png", optimize=True)
    _icon(180).save(PUBLIC / "apple-touch-icon.png", optimize=True)
    for p in (ICON_DIR / "icon-192.png", ICON_DIR / "icon-512.png",
              ICON_DIR / "icon-512-maskable.png", PUBLIC / "apple-touch-icon.png"):
        print(f"{p.relative_to(ROOT)}: {p.stat().st_size} bytes")


if __name__ == "__main__":
    main()
