"""Rebuild the wide hero flags from the pristine sources.

The hero card draws the flag of the server under test behind its name, as a watermark. That
look is defined by the constants below; rerun this script to reproduce every `assets/flags/*.png`
byte for byte instead of hand-editing the PNGs.

    python tools/build_hero_flags.py                 # rewrite assets/flags/*.png
    python tools/build_hero_flags.py --preview p.png # and composite a check image

Only the wide flags are built here. The 20x14 badges (`*_s.png`) are untouched.

Sources: `tools/hero_flag_sources/<iso>.png`, straight from flagcdn's w320 set, so the build
needs no network and no dependencies beyond the standard library.
"""
import argparse
import os
import struct
import sys
import zlib

SIZE = (360, 114)          # every wide flag is drawn into this box
PEAK_ALPHA = 86            # peak out of 255 for emblems/stripes; white highlights soften via LUM_KNEE
FADE_UP = 0.48             # bell fade-in across left half of the aspect-fitted flag
FADE_DOWN = 0.48           # bell fade-out across right half of the aspect-fitted flag
FEATHER = 38               # top and bottom feather in px (soft on both 114 px hero and 96 px live)
DESATURATE = 0.14          # preserve natural flag hues without glare
TINT = (0x0B, 0x0D, 0x10)  # neutral dark base shared by hero cards
TINT_AMOUNT = 0.12
LUM_KNEE = 0.62            # dims white stripes to ~12.8% smoky aura while stripes/emblems hold ~30%
RADIAL_SOFTEN = 0.30       # gentle vignette softening corners while keeping striped flags clear

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SOURCES = os.path.join(HERE, "hero_flag_sources")
TARGET = os.path.join(ROOT, "assets", "flags")

BG = {"REC_BG": (0x11, 0x1A, 0x22), "CONN_BG": (0x0E, 0x22, 0x38)}


def _smoothstep(t):
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    return 3.0 * t * t - 2.0 * t * t * t


def _chunks(data):
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos = 8
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        yield kind, data[pos + 8:pos + 8 + length]
        pos += 12 + length


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def read_png(path):
    """Returns (width, height, bytearray of RGBA rows).

    Three shapes matter here: flagcdn's palette PNGs (the sources) and the 8-bit RGB/RGBA files
    this script writes (the preview reads them back).
    """
    raw = open(path, "rb").read()
    header = None
    palette, trns, idat = [], b"", []
    for kind, payload in _chunks(raw):
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", payload)
            if header[6]:
                raise ValueError("%s: interlaced PNG" % path)
        elif kind == b"PLTE":
            palette = [tuple(payload[i:i + 3]) for i in range(0, len(payload), 3)]
        elif kind == b"tRNS":
            trns = payload
        elif kind == b"IDAT":
            idat.append(payload)
    if header is None:
        raise ValueError("%s: no IHDR" % path)
    width, height, depth, colour = header[0], header[1], header[2], header[3]
    if colour not in (2, 3, 6):
        raise ValueError("%s: colour type %d" % (path, colour))
    if colour != 3 and depth != 8:
        raise ValueError("%s: %d-bit truecolour PNG" % (path, depth))

    channels = 4 if colour == 6 else 3 if colour == 2 else 1
    stride = width * channels if colour != 3 else (width * depth + 7) // 8
    bits = zlib.decompress(b"".join(idat))
    prev = bytearray(stride)
    out = bytearray()
    pos = 0
    for _ in range(height):
        ftype = bits[pos]
        line = bytearray(bits[pos + 1:pos + 1 + stride])
        pos += 1 + stride
        for i in range(stride):
            left = line[i - 1] if i >= 1 else 0
            up = prev[i]
            upleft = prev[i - 1] if i >= 1 else 0
            if ftype == 0:
                continue
            if ftype == 1:
                line[i] = (line[i] + left) & 0xFF
            elif ftype == 2:
                line[i] = (line[i] + up) & 0xFF
            elif ftype == 3:
                line[i] = (line[i] + ((left + up) >> 1)) & 0xFF
            elif ftype == 4:
                line[i] = (line[i] + _paeth(left, up, upleft)) & 0xFF
            else:
                raise ValueError("%s: filter %d" % (path, ftype))
        if colour == 6:
            out += line
        elif colour == 2:
            for x in range(width):
                out += line[x * 3:x * 3 + 3] + b"\xff"
        else:
            if not palette:
                raise ValueError("%s: palette PNG without a palette" % path)
            mask = (1 << depth) - 1
            for x in range(width):
                if depth == 8:
                    index = line[x]
                else:
                    bit = x * depth
                    index = (line[bit >> 3] >> (8 - depth - (bit & 7))) & mask
                r, g, b = palette[index] if index < len(palette) else (0, 0, 0)
                out += bytes((r, g, b, trns[index] if index < len(trns) else 255))
        prev = line
    return width, height, out


def resample(width, height, pixels, out_w, out_h):
    """Bilinear into the target box; flags are flat colour, so this stays clean at 360 px."""
    out = bytearray(out_w * out_h * 4)
    for y in range(out_h):
        sy = min(height - 1.0, max(0.0, (y + 0.5) * height / out_h - 0.5))
        y0 = int(sy)
        y1 = min(height - 1, y0 + 1)
        fy = sy - y0
        for x in range(out_w):
            sx = min(width - 1.0, max(0.0, (x + 0.5) * width / out_w - 0.5))
            x0 = int(sx)
            x1 = min(width - 1, x0 + 1)
            fx = sx - x0
            for channel in range(4):
                p00 = pixels[(y0 * width + x0) * 4 + channel]
                p10 = pixels[(y0 * width + x1) * 4 + channel]
                p01 = pixels[(y1 * width + x0) * 4 + channel]
                p11 = pixels[(y1 * width + x1) * 4 + channel]
                top = p00 + (p10 - p00) * fx
                bottom = p01 + (p11 - p01) * fx
                out[(y * out_w + x) * 4 + channel] = int(round(top + (bottom - top) * fy))
    return out


def aspect_fit_and_watermark(width, height, pixels, out_w, out_h):
    """Fits flag proportions into *out_w x out_h* without stretching and applies a soft bell glow."""
    flag_w = min(out_w, max(1, int(round(out_h * width / max(1, height)))))
    sized = resample(width, height, pixels, flag_w, out_h)
    ox = (out_w - flag_w) // 2
    out = bytearray(out_w * out_h * 4)
    up_px = max(1.0, flag_w * FADE_UP)
    down_px = max(1.0, flag_w * FADE_DOWN)
    for y in range(out_h):
        fy = min(_smoothstep(y / FEATHER), _smoothstep((out_h - 1 - y) / FEATHER))
        ny = (y - (out_h - 1) * 0.5) / max(1.0, out_h * 0.5)
        for lx in range(flag_w):
            fx = min(_smoothstep(lx / up_px), _smoothstep((flag_w - 1 - lx) / down_px))
            nx = (lx - (flag_w - 1) * 0.5) / max(1.0, flag_w * 0.5)
            r2 = min(1.0, nx * nx + ny * ny)
            rad = 1.0 - RADIAL_SOFTEN * _smoothstep(r2)
            si = (y * flag_w + lx) * 4
            r, g, b, src_a = sized[si], sized[si + 1], sized[si + 2], sized[si + 3]
            gray = 0.299 * r + 0.587 * g + 0.114 * b
            lum_01 = min(1.0, max(0.0, gray / 255.0))
            lum_scale = 1.0 - LUM_KNEE * (lum_01 ** 1.35)
            di = (y * out_w + ox + lx) * 4
            for offset, (value, tint) in enumerate(((r, TINT[0]), (g, TINT[1]), (b, TINT[2]))):
                flat = value + (gray - value) * DESATURATE
                out[di + offset] = int(round(flat + (tint - flat) * TINT_AMOUNT))
            out[di + 3] = int(round((src_a / 255.0) * PEAK_ALPHA * lum_scale * fx * fy * rad))
    return out


def write_png(path, width, height, pixels):
    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)                                  # filter: none, these images are tiny
        raw += pixels[y * stride:(y + 1) * stride]

    def chunk(kind, payload):
        return (struct.pack(">I", len(payload)) + kind + payload
                + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF))

    body = (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))
    open(path, "wb").write(body)


def build():
    if not os.path.isdir(SOURCES):
        sys.exit("missing sources: %s" % SOURCES)
    built = 0
    for name in sorted(os.listdir(SOURCES)):
        if not name.endswith(".png"):
            continue
        iso = name[:-4]
        width, height, pixels = read_png(os.path.join(SOURCES, name))
        out = aspect_fit_and_watermark(width, height, pixels, *SIZE)
        write_png(os.path.join(TARGET, iso + ".png"), SIZE[0], SIZE[1], out)
        built += 1
    return built


def preview(path, isos=("ca", "ir", "ru", "jp")):
    """Composites the flags over both hero backgrounds, LTR and RTL, for a quick look."""
    tile_w, tile_h = 380, 240
    width, height = tile_w * len(isos), tile_h
    canvas = bytearray(width * height * 4)
    for y in range(height):
        bg = BG["REC_BG" if y < tile_h // 2 else "CONN_BG"]
        for x in range(width):
            i = (y * width + x) * 4
            canvas[i:i + 4] = bytes((bg[0], bg[1], bg[2], 255))
    for index, iso in enumerate(isos):
        sw, sh, pixels = read_png(os.path.join(TARGET, iso + ".png"))
        for ltr in (True, False):
            ox = index * tile_w + (0 if ltr else tile_w - 210)
            oy = 8 if ltr else tile_h // 2 + 8
            for y in range(sh):
                for x in range(sw):
                    if ox + x >= width:
                        continue
                    si = (y * sw + x) * 4
                    alpha = pixels[si + 3] / 255.0
                    if alpha <= 0:
                        continue
                    di = ((oy + y) * width + ox + x) * 4
                    for channel in range(3):
                        canvas[di + channel] = int(round(
                            pixels[si + channel] * alpha + canvas[di + channel] * (1 - alpha)))
    write_png(path, width, height, canvas)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", metavar="PNG", help="write a composited check image too")
    args = parser.parse_args()
    count = build()
    print("built %d wide flags into %s" % (count, TARGET))
    if args.preview:
        print("preview:", preview(args.preview))


if __name__ == "__main__":
    main()
