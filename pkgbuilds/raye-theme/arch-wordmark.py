#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Turns the boot screen's "Raye Linux" into "Raye Arch".

    arch-wordmark.py <theme folder> <Poppins-Bold.ttf>

The boot screen draws its wordmark from nine small pictures, one a letter
(logo-l0.png to logo-l8.png, and the same in white as logo-lw*.png), and
places them with the L_X and L_W numbers in raye.script. The first four,
"Raye", stay as they are. This draws "Arch" in the same typeface, size,
baseline and colour run for the next four, empties the ninth, and moves all
of them so the shorter word sits in the middle as the longer one did.
"""
import re
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

OLD, NEW = "Raye Linux", "Raye Arch"
PAD_L, PAD_R = 4, 5          # clear columns around a letter, as upstream cuts them
SS = 8                       # the letters are drawn eight times larger, then shrunk


def ink(path):
    """Left, top, right, bottom of what is drawn in a picture."""
    return Image.open(path).getchannel("A").point(lambda v: 255 if v > 128 else 0).getbbox()


def colour(path):
    """The colour of a letter: the mean of its solid pixels."""
    im = Image.open(path).convert("RGBA")
    raw = im.tobytes()
    px = [raw[i:i + 3] for i in range(0, len(raw), 4) if raw[i + 3] > 200]
    return [sum(c[i] for c in px) / len(px) for i in range(3)]


def fit(xs, ys):
    """Straight line through the points: slope and value at zero."""
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    k = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
    return k, my - k * mx


def main(theme, font_file):
    script = open(f"{theme}/raye.script").read()
    lx = [int(v) for v in re.findall(r"^L_X\[\d\] = (\d+);", script, re.M)]
    lw = [int(v) for v in re.findall(r"L_W\[\d\] = (\d+);", script)]
    assert len(lx) == 9 and len(lw) == 9, "the script no longer has nine letters"
    boxes = [ink(f"{theme}/logo-l{j}.png") for j in range(9)]
    height = Image.open(f"{theme}/logo-l0.png").height
    baseline = boxes[0][3]                              # the foot of the R
    left, right = lx[0] + boxes[0][0], lx[8] + boxes[8][2]

    # The size at which the typeface draws the old word as wide as it is.
    def width(size, text):
        l, _, r, _ = ImageFont.truetype(font_file, size).getbbox(text)
        return r - l
    size = 99.0
    for _ in range(6):
        size *= (right - left) / width(size, OLD)
    font = ImageFont.truetype(font_file, size)

    # Where the typeface puts each new letter, measured from the R.
    r_left = font.getbbox("R")[0]
    spots = []
    for i, ch in enumerate("Arch"):
        before = NEW[:5 + i]
        l, _, r, _ = font.getbbox(ch)
        start = font.getlength(before) + l - r_left
        spots.append((start, r - l))
    new_width = spots[-1][0] + spots[-1][1]
    shift = round(((right - left) - new_width) / 2)     # keeps the word centred

    # Any run of colour along the word goes on in the new letters.
    centres = [lx[j] + (boxes[j][0] + boxes[j][2]) / 2 - left for j in range(9)]
    cols = [colour(f"{theme}/logo-l{j}.png") for j in range(9)]
    run = [fit(centres, [c[i] for c in cols]) for i in range(3)]

    big = ImageFont.truetype(font_file, size * SS)
    new_x, new_w = list(lx), list(lw)
    for j in range(4):
        new_x[j] = lx[j] + shift
    for i, ch in enumerate("Arch"):
        j = 4 + i
        start, w = spots[i]
        w_px = round(w) + PAD_L + PAD_R
        mask = Image.new("L", (w_px * SS, height * SS), 0)
        l = big.getbbox(ch)[0]
        ImageDraw.Draw(mask).text((PAD_L * SS - l, baseline * SS), ch, font=big, fill=255, anchor="ls")
        mask = mask.resize((w_px, height), Image.LANCZOS).filter(ImageFilter.GaussianBlur(0.45))
        out = Image.new("RGBA", (w_px, height))
        for x in range(w_px):
            at = start + x - PAD_L
            rgb = tuple(max(0, min(255, round(k * at + b))) for k, b in run)
            for y in range(height):
                a = mask.getpixel((x, y))
                if a:
                    out.putpixel((x, y), rgb + (a,))
        out.save(f"{theme}/logo-l{j}.png", optimize=True)
        white = Image.new("RGBA", (w_px, height), (255, 255, 255, 0))
        white.putalpha(mask)
        white.save(f"{theme}/logo-lw{j}.png", optimize=True)
        new_x[j] = left + shift + round(start) - PAD_L
        new_w[j] = w_px
    # Nothing in the ninth place.
    for name in ("logo-l8.png", "logo-lw8.png"):
        Image.new("RGBA", (2, height), (255, 255, 255, 0)).save(f"{theme}/{name}", optimize=True)
    new_x[8], new_w[8] = new_x[7] + new_w[7], 2

    for name in ("raye.script", "raye.script.in"):
        path = f"{theme}/{name}"
        text = open(path).read()
        for j in range(9):
            text, n = re.subn(rf"^L_X\[{j}\] = \d+;(.*?)L_W\[{j}\] = \d+;",
                              rf"L_X[{j}] = {new_x[j]};\g<1>L_W[{j}] = {new_w[j]};", text, flags=re.M)
            assert n == 1, f"{name}: letter {j} not found once"
        open(path, "w").write(text)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
