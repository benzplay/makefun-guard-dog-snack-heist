#!/usr/bin/env python3
"""Wordless cartoon: a proud guard dog helps a raccoon raid the snacks.

Pure standard library. Renders a 1024x1024 PNG to $OUTPUT_DIR/entry.png
(default /output/entry.png) with a small supersampling rasteriser.
"""
import math
import os
import struct
import zlib

W = H = 1024
SS = 2                      # supersample factor for smooth edges
SW, SH = W * SS, H * SS
OUTLINE = (59, 36, 22)


def C(hexstr):
    return tuple(int(hexstr[i:i + 2], 16) for i in (0, 2, 4))


class Canvas:
    def __init__(self):
        self.px = bytearray(SW * SH * 3)

    # -- low level -----------------------------------------------------
    def span(self, y, x0, x1, color):
        if y < 0 or y >= SH:
            return
        x0 = max(0, int(x0)); x1 = min(SW - 1, int(x1))
        if x1 < x0:
            return
        i = (y * SW + x0) * 3
        self.px[i:i + (x1 - x0 + 1) * 3] = bytes(color) * (x1 - x0 + 1)

    def blend_span(self, y, x0, x1, color, alpha):
        if y < 0 or y >= SH:
            return
        x0 = max(0, int(x0)); x1 = min(SW - 1, int(x1))
        px = self.px
        for x in range(x0, x1 + 1):
            i = (y * SW + x) * 3
            px[i] += int((color[0] - px[i]) * alpha)
            px[i + 1] += int((color[1] - px[i + 1]) * alpha)
            px[i + 2] += int((color[2] - px[i + 2]) * alpha)

    # -- shapes (coordinates in final-image space) ---------------------
    def rect(self, x, y, w, h, color):
        for yy in range(int(y * SS), int((y + h) * SS)):
            self.span(yy, x * SS, (x + w) * SS - 1, color)

    def gradient(self, top, bottom, y0=0, y1=H):
        for yy in range(int(y0 * SS), int(y1 * SS)):
            t = (yy / SS - y0) / max(1, (y1 - y0))
            col = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
            self.span(yy, 0, SW - 1, col)

    def ellipse(self, cx, cy, rx, ry, color, outline=None, ow=5):
        if outline is not None:
            self.ellipse(cx, cy, rx + ow, ry + ow, outline)
        for yy in range(int((cy - ry) * SS), int((cy + ry) * SS) + 1):
            dy = (yy / SS - cy) / ry
            if abs(dy) >= 1:
                continue
            dx = rx * math.sqrt(1 - dy * dy)
            self.span(yy, (cx - dx) * SS, (cx + dx) * SS, color)

    def blend_ellipse(self, cx, cy, rx, ry, color, alpha):
        for yy in range(int((cy - ry) * SS), int((cy + ry) * SS) + 1):
            dy = (yy / SS - cy) / ry
            if abs(dy) >= 1:
                continue
            dx = rx * math.sqrt(1 - dy * dy)
            self.blend_span(yy, (cx - dx) * SS, (cx + dx) * SS, color, alpha)

    def circle(self, cx, cy, r, color, outline=None, ow=5):
        self.ellipse(cx, cy, r, r, color, outline, ow)

    def rrect(self, x, y, w, h, r, color, outline=None, ow=5):
        if outline is not None:
            self.rrect(x - ow, y - ow, w + 2 * ow, h + 2 * ow, r + ow, outline)
        for yy in range(int(y * SS), int((y + h) * SS)):
            fy = yy / SS
            inset = 0.0
            if fy < y + r:
                d = (y + r - fy) / r
                inset = r * (1 - math.sqrt(max(0.0, 1 - d * d)))
            elif fy > y + h - r:
                d = (fy - (y + h - r)) / r
                inset = r * (1 - math.sqrt(max(0.0, 1 - d * d)))
            self.span(yy, (x + inset) * SS, (x + w - inset) * SS - 1, color)

    def poly(self, pts, color, outline=None, ow=5):
        if outline is not None:
            # fatten by stroking every edge, then fill
            n = len(pts)
            for i in range(n):
                self.line(pts[i], pts[(i + 1) % n], ow * 2, outline)
        ys = [p[1] for p in pts]
        n = len(pts)
        for yy in range(int(min(ys) * SS), int(max(ys) * SS) + 1):
            fy = yy / SS + 0.25
            xs = []
            for i in range(n):
                x1, y1 = pts[i]; x2, y2 = pts[(i + 1) % n]
                if (y1 <= fy < y2) or (y2 <= fy < y1):
                    xs.append(x1 + (fy - y1) * (x2 - x1) / (y2 - y1))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self.span(yy, xs[i] * SS, xs[i + 1] * SS, color)

    def blend_poly(self, pts, color, alpha):
        ys = [p[1] for p in pts]
        n = len(pts)
        for yy in range(int(min(ys) * SS), int(max(ys) * SS) + 1):
            fy = yy / SS + 0.25
            xs = []
            for i in range(n):
                x1, y1 = pts[i]; x2, y2 = pts[(i + 1) % n]
                if (y1 <= fy < y2) or (y2 <= fy < y1):
                    xs.append(x1 + (fy - y1) * (x2 - x1) / (y2 - y1))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self.blend_span(yy, xs[i] * SS, xs[i + 1] * SS, color, alpha)

    def line(self, a, b, width, color):
        # capsule: offset quad + round caps
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / length * width / 2, dx / length * width / 2
        self.poly([(a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny),
                   (b[0] - nx, b[1] - ny), (a[0] - nx, a[1] - ny)], color)
        self.circle(a[0], a[1], width / 2, color)
        self.circle(b[0], b[1], width / 2, color)

    def limb(self, a, b, width, color, outline=OUTLINE):
        self.line(a, b, width + 10, outline)
        self.line(a, b, width, color)

    def arc(self, cx, cy, rx, ry, a0, a1, width, color):
        steps = 48
        prev = None
        for i in range(steps + 1):
            t = a0 + (a1 - a0) * i / steps
            p = (cx + rx * math.cos(t), cy + ry * math.sin(t))
            if prev is not None:
                self.line(prev, p, width, color)
            prev = p

    def star(self, cx, cy, r, color, outline=None):
        pts = []
        for i in range(10):
            ang = -math.pi / 2 + i * math.pi / 5
            rad = r if i % 2 == 0 else r * 0.45
            pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
        self.poly(pts, color, outline, 3)

    def heart(self, cx, cy, s, color):
        self.circle(cx - s * 0.45, cy - s * 0.25, s * 0.55, color)
        self.circle(cx + s * 0.45, cy - s * 0.25, s * 0.55, color)
        self.poly([(cx - s * 0.95, cy), (cx + s * 0.95, cy), (cx, cy + s * 1.15)], color)

    def sparkle(self, cx, cy, r, color):
        self.poly([(cx, cy - r), (cx + r * 0.28, cy - r * 0.28), (cx + r, cy),
                   (cx + r * 0.28, cy + r * 0.28), (cx, cy + r),
                   (cx - r * 0.28, cy + r * 0.28), (cx - r, cy),
                   (cx - r * 0.28, cy - r * 0.28)], color)

    def cookie(self, cx, cy, r):
        self.circle(cx, cy, r, C("d99a4e"), OUTLINE, 4)
        self.circle(cx - r * 0.2, cy - r * 0.25, r * 0.55, C("eab36a"))
        for dx, dy in ((-0.4, -0.3), (0.35, -0.45), (0.05, 0.1), (-0.45, 0.4), (0.45, 0.35)):
            self.circle(cx + dx * r, cy + dy * r, max(3, r * 0.14), C("5a3418"))

    def donut(self, cx, cy, r, icing):
        self.circle(cx, cy, r, C("e0aa62"), OUTLINE, 4)
        self.ellipse(cx, cy - r * 0.12, r * 0.82, r * 0.72, icing)
        for dx, dy, col in ((-0.4, -0.3, "ffffff"), (0.2, -0.5, "ffe45e"),
                            (0.45, 0.05, "7ee0d2"), (-0.15, 0.25, "ffffff")):
            self.ellipse(cx + dx * r, cy + dy * r, r * 0.16, r * 0.07, C(col))
        self.circle(cx, cy, r * 0.34, C("f7e3bd"), OUTLINE, 3)

    # -- output --------------------------------------------------------
    def save_png(self, path):
        # box downsample SS x SS
        raw = bytearray()
        px = self.px
        for y in range(H):
            raw.append(0)
            for x in range(W):
                r = g = b = 0
                for dy in range(SS):
                    base = ((y * SS + dy) * SW + x * SS) * 3
                    for dx in range(SS):
                        i = base + dx * 3
                        r += px[i]; g += px[i + 1]; b += px[i + 2]
                n = SS * SS
                raw += bytes((r // n, g // n, b // n))

        def chunk(kind, data):
            c = struct.pack(">I", len(data)) + kind + data
            return c + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

        png = (b"\x89PNG\r\n\x1a\n"
               + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
               + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
               + chunk(b"IEND", b""))
        with open(path, "wb") as fh:
            fh.write(png)
        return len(png)


def draw(cv):
    # ---------- kitchen backdrop ----------
    cv.gradient(C("ffe9c4"), C("ffd9a0"))
    # tiled backsplash, right side
    cv.rect(500, 120, 524, 500, C("a8dcd2"))
    for x in range(500, 1025, 72):
        cv.rect(x, 120, 5, 500, C("7fbdb0"))
    for y in range(120, 621, 72):
        cv.rect(500, y, 524, 5, C("7fbdb0"))
    cv.rect(492, 112, 532, 12, C("7fbdb0"))

    # night window, top left
    cv.rrect(52, 58, 318, 300, 26, C("27406e"), OUTLINE, 6)
    cv.rrect(72, 78, 278, 260, 18, C("1b2c52"))
    cv.circle(282, 150, 42, C("ffeeb0"))
    cv.circle(262, 138, 38, C("1b2c52"))
    for sx, sy, sr in ((120, 120, 7), (180, 210, 6), (110, 280, 6),
                       (300, 260, 7), (210, 110, 5), (150, 170, 5)):
        cv.sparkle(sx, sy, sr, C("fff6cf"))
    cv.rect(202, 58, 12, 300, C("8a5a33"))
    cv.rect(52, 198, 318, 12, C("8a5a33"))
    # curtains
    cv.poly([(52, 58), (128, 58), (104, 250), (66, 360), (52, 360)], C("e4574d"), OUTLINE, 4)
    cv.poly([(370, 58), (300, 58), (326, 250), (356, 360), (370, 360)], C("e4574d"), OUTLINE, 4)
    cv.rrect(44, 354, 334, 24, 10, C("c98a4b"), OUTLINE, 4)   # sill

    # shelf with jars (no labels, just shapes)
    cv.rrect(560, 196, 420, 22, 8, C("a06a38"), OUTLINE, 4)
    for jx, body, lid in ((610, "f2b8c6", "c94f6d"), (712, "bfe3ff", "4d7fb8"),
                          (812, "ffe29a", "d98a2b"), (912, "cdeac0", "5da24d")):
        cv.rrect(jx - 34, 112, 68, 86, 16, C(body), OUTLINE, 4)
        cv.rrect(jx - 38, 92, 76, 26, 10, C(lid), OUTLINE, 4)
        cv.ellipse(jx - 14, 140, 10, 26, C("ffffff"))

    # small wall clock (hands only, no numerals)
    cv.circle(448, 128, 46, C("fff6e0"), OUTLINE, 6)
    cv.line((448, 128), (448, 96), 8, OUTLINE)
    cv.line((448, 128), (474, 142), 8, OUTLINE)
    cv.circle(448, 128, 7, C("d64541"))

    # floor
    cv.rect(0, 884, 1024, 140, C("b97e46"))
    for i in range(6):
        cv.line((-40, 910 + i * 24), (1064, 884 + i * 24), 5, C("9a6535"))
    for x in (140, 420, 700):
        cv.line((x, 884), (x - 60, 1024), 5, C("9a6535"))
    cv.blend_ellipse(330, 968, 250, 42, C("6e421c"), 0.35)   # dog shadow

    # ---------- counter & cabinets ----------
    cv.rrect(478, 604, 560, 58, 14, C("8a5a33"), OUTLINE, 5)
    cv.rrect(478, 604, 560, 22, 10, C("b57f47"))
    cv.rect(502, 662, 522, 362, C("2e7f86"))
    cv.rect(502, 662, 522, 14, C("25676e"))
    for dx in (530, 712, 884):
        cv.rrect(dx, 696, 140, 250, 14, C("35969e"), OUTLINE, 4)
        cv.circle(dx + 70, 724, 11, C("ffd76e"), OUTLINE, 3)
    cv.rect(502, 662, 10, 362, C("25676e"))

    # ---------- ladder the dog is holding steady ----------
    rail = C("d9a05b")
    cv.limb((548, 946), (648, 618), 30, rail)
    cv.limb((688, 946), (772, 618), 30, rail)
    for t in (0.18, 0.42, 0.66, 0.88):
        ax = 548 + (648 - 548) * t; ay = 946 + (618 - 946) * t
        bx = 688 + (772 - 688) * t; by = 946 + (618 - 946) * t
        cv.limb((ax, ay), (bx, by), 22, C("b57f47"))

    # ---------- the guard dog ----------
    fur, fur_dark, cream = C("e8a84c"), C("c97f2e"), C("fff1d6")
    # wagging tail with motion arcs
    cv.arc(218, 748, 128, 138, math.radians(138), math.radians(228), 60, OUTLINE)
    cv.arc(218, 748, 128, 138, math.radians(138), math.radians(228), 48, fur_dark)
    cv.arc(92, 736, 88, 116, math.radians(150), math.radians(212), 9, C("b57f47"))
    cv.arc(76, 722, 118, 146, math.radians(155), math.radians(205), 9, C("b57f47"))
    # legs & big feet
    cv.limb((262, 842), (248, 938), 64, fur)
    cv.limb((404, 842), (424, 938), 64, fur)
    cv.ellipse(238, 952, 72, 30, fur, OUTLINE, 5)
    cv.ellipse(446, 952, 72, 30, fur, OUTLINE, 5)
    for tx in (196, 238, 280, 404, 446, 488):
        cv.arc(tx, 946, 16, 20, math.radians(200), math.radians(340), 6, OUTLINE)
    # body + guard vest
    cv.ellipse(336, 700, 168, 196, fur, OUTLINE, 6)
    cv.ellipse(336, 736, 104, 142, cream)
    cv.poly([(196, 574), (300, 548), (316, 856), (232, 856), (182, 700)],
            C("2c4a7c"), OUTLINE, 5)
    cv.poly([(476, 574), (372, 548), (356, 856), (440, 856), (490, 700)],
            C("2c4a7c"), OUTLINE, 5)
    cv.star(252, 660, 30, C("ffd76e"), OUTLINE)          # badge, no lettering
    cv.circle(428, 780, 13, C("ffd76e"), OUTLINE, 3)
    cv.circle(424, 700, 13, C("ffd76e"), OUTLINE, 3)
    # left arm: enthusiastic thumbs-up
    cv.limb((212, 640), (112, 574), 58, fur)
    cv.circle(112, 566, 46, fur, OUTLINE, 5)
    cv.limb((128, 540), (160, 482), 34, fur)             # thumb up, drawn over fist
    for fx in (86, 112, 138):
        cv.arc(fx, 554, 15, 18, math.radians(180), math.radians(360), 6, OUTLINE)
    # right arm: gripping the ladder rail, helping!
    cv.limb((462, 636), (596, 724), 58, fur)
    cv.circle(606, 730, 44, fur, OUTLINE, 5)
    for fy in (700, 730, 760):
        cv.arc(622, fy, 20, 15, math.radians(-80), math.radians(90), 7, OUTLINE)
    # floppy ears
    cv.ellipse(196, 392, 58, 132, fur_dark, OUTLINE, 6)
    cv.ellipse(482, 392, 58, 132, fur_dark, OUTLINE, 6)
    cv.ellipse(200, 410, 30, 92, C("a86424"))
    cv.ellipse(478, 410, 30, 92, C("a86424"))
    # head
    cv.ellipse(339, 372, 168, 156, fur, OUTLINE, 6)
    cv.ellipse(339, 300, 120, 74, C("f4bc66"))
    # guard cap, worn at a jaunty angle
    cv.poly([(216, 268), (262, 168), (428, 150), (474, 248), (420, 282), (262, 292)],
            C("2c4a7c"), OUTLINE, 6)
    cv.ellipse(452, 262, 96, 26, C("1f3860"), OUTLINE, 5)   # brim
    cv.star(344, 214, 34, C("ffd76e"), OUTLINE)
    cv.ellipse(292, 192, 42, 14, C("3d629c"))
    # dopey proud face: eyes squeezed upward toward the raccoon
    for ex in (272, 406):
        cv.ellipse(ex, 366, 40, 46, C("ffffff"), OUTLINE, 5)
        cv.circle(ex + 14, 344, 19, C("2b1a10"))
        cv.circle(ex + 20, 336, 7, C("ffffff"))
    cv.arc(262, 306, 44, 26, math.radians(200), math.radians(330), 11, OUTLINE)
    cv.arc(402, 300, 44, 26, math.radians(210), math.radians(340), 11, OUTLINE)
    # muzzle, huge grin, tongue lolling
    cv.ellipse(345, 466, 108, 74, cream, OUTLINE, 5)
    cv.ellipse(345, 424, 46, 32, C("2b1a10"))
    cv.ellipse(330, 414, 16, 10, C("6b4a3a"))
    cv.arc(345, 452, 84, 62, math.radians(15), math.radians(165), 10, OUTLINE)
    cv.poly([(306, 508), (384, 508), (372, 584), (322, 584)], C("f28ba8"), OUTLINE, 5)
    cv.line((345, 520), (345, 572), 6, C("d96a8c"))
    for tx in (286, 404):                                # two goofy fangs
        cv.poly([(tx - 16, 496), (tx + 16, 496), (tx, 534)], C("ffffff"), OUTLINE, 3)
    cv.circle(238, 452, 26, C("f6b17a"))                 # blush
    cv.circle(452, 452, 26, C("f6b17a"))
    # collar with bell
    cv.arc(339, 520, 118, 66, math.radians(25), math.radians(155), 30, C("d64541"))
    cv.circle(339, 592, 24, C("ffd76e"), OUTLINE, 4)
    cv.circle(339, 600, 6, OUTLINE)
    cv.heart(146, 392, 24, C("f28ba8"))
    cv.heart(540, 380, 18, C("f6a8bf"))

    # ---------- snacks on the counter ----------
    # open cookie jar, lid flung aside
    cv.rrect(560, 470, 128, 140, 26, C("bfe3ff"), OUTLINE, 5)
    cv.ellipse(624, 472, 64, 20, C("8fc3e8"), OUTLINE, 4)
    cv.cookie(596, 512, 30); cv.cookie(652, 540, 30); cv.cookie(606, 568, 28)
    cv.cookie(624, 452, 34); cv.cookie(578, 472, 28)
    cv.ellipse(716, 596, 52, 16, C("4d7fb8"), OUTLINE, 4)   # lid
    cv.circle(716, 586, 12, C("ffd76e"), OUTLINE, 3)
    # cupcake waiting its turn beside the jar
    cv.poly([(492, 606), (560, 606), (548, 548), (504, 548)], C("e4574d"), OUTLINE, 4)
    for sx in (512, 526, 540):
        cv.line((sx, 556), (sx - 3, 600), 6, C("b83a34"))
    cv.ellipse(526, 540, 44, 28, C("f6a8bf"), OUTLINE, 4)
    cv.ellipse(526, 518, 28, 20, C("f6a8bf"), OUTLINE, 4)
    cv.circle(526, 494, 14, C("d64541"), OUTLINE, 3)
    # cookie trail across the counter
    cv.cookie(742, 596, 22); cv.cookie(700, 618, 18)

    # ---------- the raccoon thief ----------
    grey, grey_dark = C("9aa3ad"), C("5d6670")
    # big striped tail curling up behind
    cv.arc(916, 470, 92, 130, math.radians(-70), math.radians(120), 62, grey)
    for ang in (-50, -18, 14, 46, 78):
        t = math.radians(ang)
        cx, cy = 916 + 92 * math.cos(t), 470 + 130 * math.sin(t)
        cv.circle(cx, cy, 30, grey_dark)
    cv.arc(916, 470, 92, 130, math.radians(-70), math.radians(120), 62, grey)
    for ang in (-34, -2, 30, 62):
        t = math.radians(ang)
        cx, cy = 916 + 92 * math.cos(t), 470 + 130 * math.sin(t)
        cv.ellipse(cx, cy, 34, 20, grey_dark)
    # loot sack, bulging
    cv.ellipse(918, 552, 88, 76, C("b08954"), OUTLINE, 5)
    cv.ellipse(918, 488, 46, 27, C("96703f"), OUTLINE, 4)
    cv.cookie(886, 472, 26); cv.cookie(940, 464, 28); cv.donut(916, 438, 27, C("f28ba8"))
    cv.arc(918, 502, 48, 22, math.radians(0), math.radians(180), 9, C("7a5a30"))
    cv.ellipse(892, 560, 34, 44, C("c49a63"))
    # body perched on the counter
    cv.ellipse(792, 520, 86, 92, grey, OUTLINE, 6)
    cv.ellipse(792, 548, 52, 62, C("e8edf1"))
    cv.ellipse(738, 604, 44, 20, grey_dark, OUTLINE, 4)     # feet
    cv.ellipse(848, 604, 44, 20, grey_dark, OUTLINE, 4)
    # one paw stuffing the sack, other waving thanks
    cv.limb((848, 500), (900, 470), 40, grey)
    cv.circle(904, 466, 24, grey_dark, OUTLINE, 4)
    cv.limb((736, 496), (668, 428), 40, grey)
    cv.cookie(638, 374, 36)
    cv.circle(656, 412, 24, grey_dark, OUTLINE, 4)
    # ears + head
    for ex, tilt in ((724, -1), (856, 1)):
        cv.poly([(ex - 34, 372), (ex + tilt * 6, 300), (ex + 40, 366)], grey, OUTLINE, 5)
        cv.poly([(ex - 16, 358), (ex + tilt * 4, 320), (ex + 20, 354)], C("f2b8c6"))
    cv.ellipse(790, 408, 96, 84, grey, OUTLINE, 6)
    cv.ellipse(790, 452, 58, 42, C("e8edf1"))               # muzzle
    # bandit mask
    cv.ellipse(748, 398, 44, 34, grey_dark)
    cv.ellipse(832, 398, 44, 34, grey_dark)
    cv.rrect(742, 386, 96, 26, 12, grey_dark)
    # blissfully pleased closed eyes
    cv.arc(748, 402, 24, 16, math.radians(15), math.radians(165), 9, C("ffffff"))
    cv.arc(832, 402, 24, 16, math.radians(15), math.radians(165), 9, C("ffffff"))
    cv.ellipse(790, 440, 20, 14, C("2b1a10"))               # nose
    # cookie clamped in a smug grin
    cv.cookie(790, 492, 30)
    cv.arc(790, 458, 40, 30, math.radians(25), math.radians(155), 8, OUTLINE)
    cv.circle(716, 446, 18, C("f6b17a"))
    cv.circle(864, 446, 18, C("f6b17a"))

    # sparkles of a job (badly) done
    for sx, sy, sr in ((640, 330, 22), (700, 250, 16), (560, 420, 16),
                       (980, 330, 18), (566, 286, 14)):
        cv.sparkle(sx, sy, sr, C("ffd76e"))
    # crumbs
    for cx, cy in ((660, 640), (760, 650), (860, 638), (600, 880), (680, 920)):
        cv.circle(cx, cy, 7, C("c98a4b"))


def main():
    out_dir = os.environ.get("OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    cv = Canvas()
    draw(cv)
    path = os.path.join(out_dir, "entry.png")
    size = cv.save_png(path)
    print(f"wrote {path} {W}x{H} {size} bytes")


if __name__ == "__main__":
    main()
