#!/usr/bin/env python3
"""Deny Everything — the cat on the keyboard, drawn from scratch.

Pure standard library: a small supersampling rasteriser (2x, box-downscaled
for anti-aliasing) paints the emblem pixel by pixel and writes a 1024x1024
PNG to /output/entry.png (MAKEFUN_OUTPUT_DIR overrides /output locally).

One frame: an orange tabby sits squarely on the keyboard, one paw still
planted on the keys, wearing its most innocent face, while the screen glows
with the resignation letter it just typed in pure keyboard gibberish.
Lettering is a hand-drawn 5x7 bitmap font so every word stays crisp.
"""

import math
import os
import random
import struct
import zlib

W = H = 1024
SS = 2  # supersample factor

# Retro screen-print palette: deep navy, cream, signal orange, teal glow.
NAVY = (16, 24, 52)
NAVY2 = (26, 38, 78)
INK = (10, 14, 34)
CREAM = (246, 233, 205)
PAPER = (238, 220, 184)
ORANGE = (242, 118, 46)
RED = (205, 62, 44)
GOLD = (244, 183, 73)
TEAL = (46, 196, 182)
CYAN = (140, 240, 230)
STEEL = (58, 74, 110)


class Canvas:
    """RGB framebuffer in 1024-space, stored at SS resolution."""

    def __init__(self):
        self.w, self.h = W * SS, H * SS
        self.px = bytearray(self.w * self.h * 3)

    def set(self, x, y, color):
        if 0 <= x < self.w and 0 <= y < self.h:
            i = (y * self.w + x) * 3
            self.px[i:i + 3] = bytes(color)

    def blend(self, x, y, color, alpha):
        if 0 <= x < self.w and 0 <= y < self.h and alpha > 0:
            i = (y * self.w + x) * 3
            a = min(1.0, alpha)
            for k in range(3):
                self.px[i + k] = int(self.px[i + k] * (1 - a) + color[k] * a)

    def fill(self, color):
        self.px[:] = bytes(color) * (self.w * self.h)

    def vgradient(self, top, bottom, y0=0, y1=H):
        for yy in range(int(y0 * SS), int(y1 * SS)):
            t = (yy / SS - y0) / max(1.0, (y1 - y0))
            c = tuple(int(top[k] + (bottom[k] - top[k]) * t) for k in range(3))
            row = bytes(c) * self.w
            self.px[yy * self.w * 3:(yy + 1) * self.w * 3] = row

    def span(self, yy, xa, xb, color, alpha=1.0):
        """Fill one horizontal run on row yy (device pixels), fast path solid."""
        xa, xb = max(0, xa), min(self.w, xb)
        if xb <= xa or not 0 <= yy < self.h:
            return
        i = (yy * self.w + xa) * 3
        if alpha >= 1.0:
            self.px[i:i + (xb - xa) * 3] = bytes(color) * (xb - xa)
        else:
            for xx in range(xa, xb):
                self.blend(xx, yy, color, alpha)

    def rect(self, x0, y0, x1, y1, color, alpha=1.0):
        for yy in range(max(0, int(y0 * SS)), min(self.h, int(y1 * SS))):
            self.span(yy, int(x0 * SS), int(x1 * SS), color, alpha)

    def rrect(self, x0, y0, x1, y1, r, color, alpha=1.0):
        self.rect(x0 + r, y0, x1 - r, y1, color, alpha)
        self.rect(x0, y0 + r, x1, y1 - r, color, alpha)
        for cx, cy in ((x0 + r, y0 + r), (x1 - r, y0 + r), (x0 + r, y1 - r), (x1 - r, y1 - r)):
            self.ellipse(cx, cy, r, r, color, alpha)

    def ellipse(self, cx, cy, rx, ry, color, alpha=1.0):
        for yy in range(max(0, int((cy - ry) * SS)), min(self.h, int((cy + ry) * SS) + 1)):
            dy = (yy / SS - cy) / ry
            if abs(dy) > 1:
                continue
            half = rx * math.sqrt(1 - dy * dy)
            self.span(yy, int((cx - half) * SS), int((cx + half) * SS) + 1, color, alpha)

    def ring(self, cx, cy, r, width, color, alpha=1.0, a0=0.0, a1=math.tau):
        steps = max(64, int(r * SS * 2))
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            self.ellipse(cx + r * math.cos(a), cy + r * math.sin(a),
                         width / 2, width / 2, color, alpha)

    def polygon(self, pts, color, alpha=1.0):
        ys = [p[1] for p in pts]
        for yy in range(max(0, int(min(ys) * SS)), min(self.h, int(max(ys) * SS) + 1)):
            y = yy / SS
            nodes = []
            for i in range(len(pts)):
                x1, y1 = pts[i]
                x2, y2 = pts[(i + 1) % len(pts)]
                if (y1 <= y < y2) or (y2 <= y < y1):
                    nodes.append(x1 + (y - y1) / (y2 - y1) * (x2 - x1))
            nodes.sort()
            for i in range(0, len(nodes) - 1, 2):
                self.span(yy, int(nodes[i] * SS), int(nodes[i + 1] * SS) + 1, color, alpha)

    def line(self, x0, y0, x1, y1, width, color, alpha=1.0):
        dist = math.hypot(x1 - x0, y1 - y0)
        steps = max(2, int(dist * SS))
        for i in range(steps + 1):
            t = i / steps
            self.ellipse(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t,
                          width / 2, width / 2, color, alpha)

    def star(self, cx, cy, r, color, alpha=1.0):
        pts = []
        for i in range(8):
            a = -math.pi / 2 + i * math.pi / 4
            rad = r if i % 2 == 0 else r * 0.34
            pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
        self.polygon(pts, color, alpha)

    def text(self, x, y, s, scale, color, spacing=1.6, alpha=1.0):
        """Draw with the 5x7 bitmap font; returns the width used."""
        cx = x
        for ch in s.upper():
            glyph = FONT.get(ch, FONT[' '])
            for row, bits in enumerate(glyph):
                for col in range(5):
                    if bits & (16 >> col):
                        self.rect(cx + col * scale, y + row * scale,
                                  cx + (col + 1) * scale, y + (row + 1) * scale,
                                  color, alpha)
            cx += (5 + spacing) * scale
        return cx - x - spacing * scale

    def text_centered(self, cx, y, s, scale, color, spacing=1.6, alpha=1.0):
        width = len(s) * (5 + spacing) * scale - spacing * scale
        return self.text(cx - width / 2, y, s, scale, color, spacing, alpha)

    def save_png(self, path):
        # Box-downscale 2x. Each channel byte is widened into a 16-bit slot
        # so a whole row can be summed as one big integer (slot sums stay
        # under 1024, so nothing carries into the next slot) — this keeps
        # the pure-Python renderer comfortably inside the time limit.
        raw = bytearray()
        stride = self.w * 3

        def widen(row):
            buf = bytearray(len(row) * 2)
            buf[0::2] = row
            return int.from_bytes(buf, 'little')

        for y in range(H):
            raw.append(0)
            total = 0
            for r in (2 * y, 2 * y + 1):
                wide = widen(self.px[r * stride:(r + 1) * stride])
                total += wide + (wide >> 48)  # add the neighbouring pixel
            summed = (total >> 2).to_bytes(stride * 2, 'little')[0::2]
            out = bytearray(W * 3)
            out[0::3] = summed[0::6]
            out[1::3] = summed[1::6]
            out[2::3] = summed[2::6]
            raw += out

        def chunk(tag, data):
            body = tag + data
            return struct.pack('>I', len(data)) + body + struct.pack('>I', zlib.crc32(body))

        png = (b'\x89PNG\r\n\x1a\n'
               + chunk(b'IHDR', struct.pack('>IIBBBBB', W, H, 8, 2, 0, 0, 0))
               + chunk(b'IDAT', zlib.compress(bytes(raw), 6))
               + chunk(b'IEND', b''))
        with open(path, 'wb') as fh:
            fh.write(png)
        return len(png)


# Hand-drawn 5x7 bitmap font (rows top to bottom, bit 16 = leftmost pixel).
FONT = {
    ' ': [0, 0, 0, 0, 0, 0, 0],
    'A': [14, 17, 17, 31, 17, 17, 17], 'B': [30, 17, 17, 30, 17, 17, 30],
    'C': [14, 17, 16, 16, 16, 17, 14], 'D': [30, 17, 17, 17, 17, 17, 30],
    'E': [31, 16, 16, 30, 16, 16, 31], 'F': [31, 16, 16, 30, 16, 16, 16],
    'G': [14, 17, 16, 23, 17, 17, 15], 'H': [17, 17, 17, 31, 17, 17, 17],
    'I': [14, 4, 4, 4, 4, 4, 14], 'J': [7, 2, 2, 2, 2, 18, 12],
    'K': [17, 18, 20, 24, 20, 18, 17], 'L': [16, 16, 16, 16, 16, 16, 31],
    'M': [17, 27, 21, 21, 17, 17, 17], 'N': [17, 25, 21, 19, 17, 17, 17],
    'O': [14, 17, 17, 17, 17, 17, 14], 'P': [30, 17, 17, 30, 16, 16, 16],
    'Q': [14, 17, 17, 17, 21, 18, 13], 'R': [30, 17, 17, 30, 20, 18, 17],
    'S': [15, 16, 16, 14, 1, 1, 30], 'T': [31, 4, 4, 4, 4, 4, 4],
    'U': [17, 17, 17, 17, 17, 17, 14], 'V': [17, 17, 17, 17, 17, 10, 4],
    'W': [17, 17, 17, 21, 21, 27, 17], 'X': [17, 10, 4, 4, 4, 10, 17],
    'Y': [17, 17, 10, 4, 4, 4, 4], 'Z': [31, 1, 2, 4, 8, 16, 31],
    '0': [14, 17, 19, 21, 25, 17, 14], '1': [4, 12, 4, 4, 4, 4, 14],
    '2': [14, 17, 1, 2, 4, 8, 31], '3': [31, 2, 4, 2, 1, 17, 14],
    '4': [2, 6, 10, 18, 31, 2, 2], '5': [31, 16, 30, 1, 1, 17, 14],
    '6': [6, 8, 16, 30, 17, 17, 14], '7': [31, 1, 2, 4, 8, 8, 8],
    '8': [14, 17, 17, 14, 17, 17, 14], '9': [14, 17, 17, 15, 1, 2, 12],
    ':': [0, 4, 0, 0, 0, 4, 0], '.': [0, 0, 0, 0, 0, 12, 12],
    '-': [0, 0, 0, 31, 0, 0, 0], '!': [4, 4, 4, 4, 4, 0, 4],
    "'": [4, 4, 8, 0, 0, 0, 0], '/': [1, 1, 2, 4, 8, 16, 16],
    '*': [0, 21, 14, 31, 14, 21, 0], ';': [0, 4, 0, 0, 4, 4, 8],
    ',': [0, 0, 0, 0, 12, 4, 8], '?': [14, 17, 1, 2, 4, 0, 4],
}


def draw_scene(cv):
    # Cat palette on top of the shared ink/cream/red set.
    fur = (243, 156, 62)
    fur_dark = (214, 116, 38)
    fur_deep = (176, 84, 28)
    belly = (252, 231, 196)
    pink = (244, 141, 152)
    screen = (10, 42, 52)
    glow = (110, 240, 205)
    desk_top = (122, 79, 52)
    desk_front = (92, 57, 38)
    key_face = (238, 234, 226)
    key_side = (176, 170, 162)

    # --- room: warm plum wall, moon window, picture frame ---
    cv.vgradient((58, 40, 78), (34, 24, 54), 0, 720)
    cv.rrect(52, 330, 196, 540, 14, (24, 18, 40))          # window
    cv.rrect(64, 342, 184, 528, 10, (18, 30, 66))
    cv.ellipse(140, 402, 30, 30, (250, 238, 200))          # moon
    cv.ellipse(154, 392, 26, 26, (18, 30, 66))
    for sx, sy in ((92, 380), (104, 452), (160, 486), (86, 500)):
        cv.star(sx, sy, 7, CREAM, 0.9)
    cv.line(124, 342, 124, 528, 7, (24, 18, 40))
    cv.line(64, 435, 184, 435, 7, (24, 18, 40))

    # --- monitor: the glowing evidence ---
    cv.rrect(318, 58, 978, 586, 26, (22, 22, 34))
    cv.rrect(338, 78, 958, 548, 16, screen)
    cv.rect(338, 78, 958, 118, (16, 62, 74))               # title bar
    for i, col in enumerate((RED, GOLD, TEAL)):
        cv.ellipse(366 + i * 34, 98, 9, 9, col)
    cv.text(486, 88, 'DRAFT - UNSENT', 3.0, CREAM, spacing=1.5)
    cv.text(402, 140, 'DEAR BOSS,', 5.4, CREAM, spacing=1.8)
    gibberish_top = [
        'ASDFJKL;ASDFJKL;QWERTY',
        'ZXCVBNM,./ASDFASDFGHJK',
    ]
    for i, line_text in enumerate(gibberish_top):
        cv.text(372, 196 + i * 44, line_text, 3.9, glow, spacing=1.5)
    gibberish_side = [
        'QQQQWWWWEEEE',
        'ASDFGHJKL;AS',
        'ZZZZXXXXCCCC',
        'I QUIT. ASDF',
    ]
    for i, line_text in enumerate(gibberish_side):
        col = GOLD if i == 3 else glow
        cv.text(668, 300 + i * 46, line_text, 3.9, col, spacing=1.5)
    cv.rect(668, 492, 696, 528, glow)                      # cursor block
    # the big red SEND button the paw is drifting toward
    cv.rrect(798, 470, 930, 532, 14, RED)
    cv.rrect(798, 470, 930, 488, 14, (232, 96, 74))
    cv.text_centered(864, 486, 'SEND', 4.6, CREAM, spacing=2.2)
    # sticky note, ignored
    cv.rect(28, 556, 144, 652, (250, 214, 92))
    cv.rect(28, 556, 144, 574, (240, 196, 70))
    cv.text_centered(86, 588, 'DO NOT', 2.1, INK, spacing=1.0)
    cv.text_centered(86, 616, 'SIT HERE', 2.1, INK, spacing=0.9)
    cv.polygon([(648, 586), (512, 586), (560, 648), (596, 648)], (22, 22, 34))  # stand
    cv.rrect(492, 640, 664, 662, 9, (22, 22, 34))

    # --- desk ---
    cv.polygon([(0, 712), (1024, 712), (1024, 1024), (0, 1024)], desk_front)
    cv.polygon([(0, 712), (1024, 712), (1024, 762), (0, 762)], desk_top)
    cv.line(0, 712, 1024, 712, 5, (150, 102, 66))
    for gx in range(60, 1024, 150):                        # wood grain hints
        cv.line(gx, 730, gx + 84, 730, 3, (104, 66, 42), 0.7)

    # --- keyboard in perspective, cat territory ---
    cv.polygon([(196, 748), (872, 748), (962, 982), (106, 982)], (34, 36, 52))
    cv.polygon([(214, 762), (854, 762), (934, 962), (134, 962)], (48, 52, 74))
    rows = ['QWERTYUIOP', 'ASDFGHJKL;', 'ZXCVBNM,./']
    for r, row_text in enumerate(rows):
        y0 = 776 + r * 54
        inset = 236 - r * 22
        key_w = (1024 - 2 * inset) / 10 - 9
        for i, ch in enumerate(row_text):
            x0 = inset + i * (key_w + 9)
            cv.rrect(x0, y0 + 5, x0 + key_w, y0 + 44, 8, key_side)
            cv.rrect(x0, y0, x0 + key_w, y0 + 39, 8, key_face)
            cv.text_centered(x0 + key_w / 2, y0 + 11, ch, 2.6, (70, 66, 80), spacing=0)
    # bottom row: modifiers + long spacebar
    y0 = 938
    for x0, wdt, label in ((168, 84, 'CTRL'), (264, 72, 'ALT'),
                           (348, 372, ''), (732, 72, 'ALT'), (816, 84, 'CTRL')):
        cv.rrect(x0, y0 + 5, x0 + wdt, y0 + 40, 8, key_side)
        cv.rrect(x0, y0, x0 + wdt, y0 + 35, 8, key_face)
        if label:
            cv.text_centered(x0 + wdt / 2, y0 + 10, label, 2.2, (70, 66, 80), spacing=1.0)
    # one keycap has already fled the scene
    cv.polygon([(884, 700), (936, 684), (950, 726), (898, 744)], key_face)
    cv.text_centered(917, 700, 'ESC', 2.2, (70, 66, 80), spacing=0.8)
    for a in (0.5, 0.9, 1.3):                             # motion arcs
        cv.ring(838, 724, 52, 5, CREAM, 0.75, a0=math.pi + a, a1=math.pi + a + 0.32)

    # --- tail, curled possessively around the keyboard's right end ---
    for i in range(46):
        t = i / 45
        a = math.pi * (0.15 + 1.25 * t)
        x = 668 + 168 * math.cos(a)
        y = 846 + 92 * math.sin(a)
        cv.ellipse(x, y, 34 - 10 * t, 30 - 8 * t, fur if (i // 6) % 2 else fur_dark)
    cv.ellipse(700, 928, 40, 34, belly)                    # tail tip

    # --- body: a loaf with intent, squarely on the keys ---
    cv.ellipse(452, 716, 224, 196, fur)
    cv.ellipse(452, 748, 168, 148, fur)
    cv.ellipse(452, 792, 118, 104, belly)                  # cream belly
    for i, sx in enumerate((318, 368, 536, 586)):          # flank stripes
        cv.line(sx, 612 + (i % 2) * 26, sx - 14, 682 + (i % 2) * 26, 15, fur_dark)
    cv.ellipse(292, 884, 86, 52, fur)                      # haunches
    cv.ellipse(612, 884, 86, 52, fur)
    cv.ellipse(268, 916, 62, 34, belly)                    # back feet
    cv.ellipse(636, 916, 62, 34, belly)
    for fx in (238, 268, 298, 606, 636, 666):              # toe lines
        cv.line(fx, 900, fx, 926, 5, fur_deep)

    # --- raised paw: the universal sign for "wasn't me" ---
    cv.line(300, 700, 208, 606, 62, fur)
    cv.ellipse(196, 584, 54, 60, fur)
    cv.ellipse(196, 600, 27, 24, pink)                    # main pad
    for dx, dy in ((-34, -34), (-12, -46), (12, -46), (34, -34)):
        cv.ellipse(196 + dx, 584 + dy, 12, 15, pink)       # toe beans

    # --- head: maximum innocence ---
    cv.polygon([(300, 330), (322, 176), (430, 262)], fur)  # ears
    cv.polygon([(604, 330), (582, 176), (474, 262)], fur)
    cv.polygon([(326, 306), (338, 214), (404, 266)], pink)
    cv.polygon([(578, 306), (566, 214), (500, 266)], pink)
    cv.ellipse(452, 448, 196, 182, fur)
    cv.ellipse(452, 540, 128, 88, belly)                   # muzzle blaze
    for sx in (404, 452, 500):                             # forehead stripes
        cv.line(sx, 282, sx, 336, 16, fur_dark)
    for sx, sy, ex, ey in ((292, 452, 330, 470), (612, 452, 574, 470),
                           (300, 512, 336, 512), (604, 512, 568, 512)):
        cv.line(sx, sy, ex, ey, 13, fur_dark)              # cheek stripes
    # huge pleading eyes, pupils up toward the camera
    for ex in (378, 526):
        cv.ellipse(ex, 448, 47, 54, (255, 252, 244))
        cv.ellipse(ex, 438, 33, 40, (66, 160, 92))
        cv.ellipse(ex, 430, 17, 26, INK)
        cv.ellipse(ex - 11, 414, 9, 12, (255, 255, 255))
        cv.ellipse(ex + 13, 452, 5, 7, (255, 255, 255), 0.9)
        cv.ring(ex, 448, 47, 6, fur_deep, a0=math.pi * 1.05, a1=math.pi * 1.95)
    # raised brows: who, me?
    cv.line(336, 372, 414, 352, 11, fur_deep)
    cv.line(568, 372, 490, 352, 11, fur_deep)
    cv.polygon([(434, 522), (470, 522), (452, 544)], pink)  # nose
    cv.ellipse(452, 576, 15, 18, (120, 52, 44))            # tiny "o" mouth
    cv.ellipse(452, 582, 8, 9, pink)
    cv.ellipse(330, 540, 30, 18, pink, 0.55)               # blush
    cv.ellipse(574, 540, 30, 18, pink, 0.55)
    for side in (-1, 1):                                   # whiskers
        for i, dy in enumerate((-16, 4, 24)):
            cv.line(452 + side * 92, 532 + dy,
                    452 + side * 238, 512 + dy * 2.1, 4.5, CREAM, 0.92)

    # --- planted paw: still on the keys, caught red-handed ---
    cv.line(566, 720, 640, 838, 66, fur)
    cv.ellipse(652, 862, 66, 48, fur)
    cv.ellipse(652, 876, 44, 30, belly)
    for fx in (612, 640, 668, 696):
        cv.line(fx, 838, fx - 4, 878, 6, fur_deep)
    cv.ring(652, 862, 88, 6, GOLD, 0.85, a0=math.pi * 1.15, a1=math.pi * 1.55)
    cv.ring(652, 862, 108, 6, GOLD, 0.6, a0=math.pi * 1.2, a1=math.pi * 1.5)

    # --- speech bubble: the official statement ---
    cv.polygon([(252, 168), (330, 150), (286, 246)], CREAM)
    cv.rrect(44, 44, 372, 196, 34, CREAM)
    cv.rrect(44, 44, 372, 196, 34, CREAM)
    cv.text_centered(208, 74, "WASN'T ME.", 4.6, INK, spacing=1.4)
    cv.text_centered(208, 132, 'IT WAS THE KEYBOARD.', 2.4, (150, 70, 40), spacing=1.1)

    # --- desk props: mouse, and a mug that has seen things ---
    cv.ellipse(934, 902, 44, 58, (52, 56, 80))
    cv.ellipse(934, 884, 34, 40, (70, 76, 104))
    cv.line(934, 852, 934, 884, 5, (30, 32, 48))
    cv.ellipse(934, 876, 6, 12, RED)
    cv.rrect(56, 856, 124, 936, 10, TEAL)
    cv.ring(132, 896, 24, 9, TEAL, a0=-math.pi / 2, a1=math.pi / 2)
    cv.rect(56, 856, 124, 874, (30, 150, 140))
    cv.star(90, 902, 13, CREAM)


def main():
    cv = Canvas()
    draw_scene(cv)
    out_dir = os.environ.get('MAKEFUN_OUTPUT_DIR', '/output')
    try:
        os.makedirs(out_dir, exist_ok=True)
    except OSError:
        out_dir = 'output'
        os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, 'entry.png')
    size = cv.save_png(path)
    print(f'wrote {path}: {W}x{H}, {size} bytes')


if __name__ == '__main__':
    main()
