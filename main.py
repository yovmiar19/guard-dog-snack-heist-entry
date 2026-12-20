#!/usr/bin/env python3
"""World's Worst Guard Dog: The Snack Heist.

Generates one original, completely wordless comedy illustration using only
the Python standard library: a proud, dopey guard dog happily pulling a red
wagon full of stolen snacks while a smug little raccoon rides on top holding
a giant cookie like a trophy. No text, letters, numbers, captions, or
signage appear anywhere in the image.

The scene is rasterized by a small scanline renderer (shapes drawn at 2x
supersampling into a bytearray framebuffer, box-downscaled to 1024x1024)
and encoded as PNG with zlib + struct. No third-party packages are needed.

Usage:
    python3 main.py [output_path]

Default output: /output/entry.png when /output exists, otherwise ./entry.png.
"""

import binascii
import math
import os
import struct
import sys
import zlib

S = 2  # supersample factor; drawn at 2048x2048, downscaled to 1024x1024
W = H = 1024


def sc(v):
    return v * S


class Canvas:
    """Scanline shape rasterizer over a bytearray framebuffer.

    The main canvas is RGB; RGBA fills are alpha-blended over it. A layer
    canvas (rgba=True) instead stores RGBA pixels verbatim (replace, no
    blending) so it can later be rotated and composited with paste_rotated.
    Coordinates are in unscaled image units; shape bounding boxes are
    inclusive, and outline/arc widths grow inward from the bounding box.
    """

    def __init__(self, width=W, height=H, rgba=False):
        self.rgba = rgba
        self.ch = 4 if rgba else 3
        self.w = sc(width)
        self.h = sc(height)
        bg = (0, 0, 0, 0) if rgba else (255, 255, 255)
        self.fb = bytearray(bytes(bg) * (self.w * self.h))

    # -- low-level span filling -------------------------------------------
    def _span(self, y, x_lo, x_hi, color):
        """Fill pixels x_lo..x_hi (inclusive) on row y."""
        if y < 0 or y >= self.h:
            return
        if x_lo < 0:
            x_lo = 0
        if x_hi >= self.w:
            x_hi = self.w - 1
        if x_hi < x_lo:
            return
        n = x_hi - x_lo + 1
        base = (y * self.w + x_lo) * self.ch
        end = base + n * self.ch
        if self.rgba:
            c = color if len(color) == 4 else (color[0], color[1], color[2], 255)
            self.fb[base:end] = bytes(c) * n
            return
        if len(color) == 3 or color[3] >= 255:
            self.fb[base:end] = bytes(color[:3]) * n
            return
        a = color[3]
        if a <= 0:
            return
        inv = 255 - a
        r, g, b = color[0] * a, color[1] * a, color[2] * a
        fb = self.fb
        for i in range(base, end, 3):
            fb[i] = (r + fb[i] * inv + 127) // 255
            fb[i + 1] = (g + fb[i + 1] * inv + 127) // 255
            fb[i + 2] = (b + fb[i + 2] * inv + 127) // 255

    def _fill(self, spans, color):
        if color is None:
            return
        for y, lo, hi in spans:
            self._span(y, lo, hi, color)

    @staticmethod
    def _subtract(outer, inner):
        """Spans of outer with inner spans removed (for rings/arcs)."""
        inner_by_y = {}
        for y, lo, hi in inner:
            inner_by_y.setdefault(y, []).append((lo, hi))
        result = []
        for y, lo, hi in outer:
            segs = [(lo, hi)]
            for ilo, ihi in inner_by_y.get(y, ()):
                kept = []
                for a, b in segs:
                    if ihi < a or ilo > b:
                        kept.append((a, b))
                        continue
                    if ilo > a:
                        kept.append((a, ilo - 1))
                    if ihi < b:
                        kept.append((ihi + 1, b))
                segs = kept
            for a, b in segs:
                result.append((y, a, b))
        return result

    def _shape(self, outer, inner, fill, outline):
        if outline is not None and fill is None:
            self._fill(self._subtract(outer, inner), outline)
        else:
            if outline is not None:
                self._fill(outer, outline)
            if fill is not None:
                self._fill(inner if outline is not None else outer, fill)

    # -- span generators (one inclusive span per row for convex shapes) ---
    def _ellipse_spans(self, x0, y0, x1, y1):
        X0, Y0, X1, Y1 = sc(x0), sc(y0), sc(x1) + 1, sc(y1) + 1
        cx, cy = (X0 + X1) / 2, (Y0 + Y1) / 2
        rx, ry = (X1 - X0) / 2, (Y1 - Y0) / 2
        spans = []
        if rx <= 0 or ry <= 0:
            return spans
        y_lo = max(0, math.ceil(Y0 - 0.5))
        y_hi = min(self.h - 1, math.floor(Y1 - 0.5))
        for y in range(y_lo, y_hi + 1):
            dy = (y + 0.5 - cy) / ry
            if dy < -1 or dy > 1:
                continue
            dx = rx * math.sqrt(1 - dy * dy)
            spans.append((y, math.ceil(cx - dx - 0.5),
                          math.floor(cx + dx - 0.5)))
        return spans

    def _rect_spans(self, x0, y0, x1, y1):
        X0, Y0, X1, Y1 = sc(x0), sc(y0), sc(x1) + 1, sc(y1) + 1
        lo, hi = math.ceil(X0 - 0.5), math.floor(X1 - 0.5)
        y_lo = max(0, math.ceil(Y0 - 0.5))
        y_hi = min(self.h - 1, math.floor(Y1 - 0.5))
        return [(y, lo, hi) for y in range(y_lo, y_hi + 1)]

    def _rrect_spans(self, x0, y0, x1, y1, radius):
        X0, Y0, X1, Y1 = sc(x0), sc(y0), sc(x1) + 1, sc(y1) + 1
        r = min(sc(radius), (X1 - X0) / 2, (Y1 - Y0) / 2)
        spans = []
        y_lo = max(0, math.ceil(Y0 - 0.5))
        y_hi = min(self.h - 1, math.floor(Y1 - 0.5))
        for y in range(y_lo, y_hi + 1):
            cy = y + 0.5
            if r > 0 and cy < Y0 + r:
                dy = (Y0 + r) - cy
                inset = r - math.sqrt(max(0.0, r * r - dy * dy))
            elif r > 0 and cy > Y1 - r:
                dy = cy - (Y1 - r)
                inset = r - math.sqrt(max(0.0, r * r - dy * dy))
            else:
                inset = 0.0
            spans.append((y, math.ceil(X0 + inset - 0.5),
                          math.floor(X1 - inset - 0.5)))
        return spans

    def _poly_spans_px(self, pts):
        """Even-odd scanline spans for a polygon in framebuffer pixels."""
        ys = [p[1] for p in pts]
        spans = []
        y_lo = max(0, math.ceil(min(ys) - 0.5))
        y_hi = min(self.h - 1, math.floor(max(ys) - 0.5))
        n = len(pts)
        for y in range(y_lo, y_hi + 1):
            cy = y + 0.5
            xs = []
            for i in range(n):
                x1, y1 = pts[i]
                x2, y2 = pts[(i + 1) % n]
                if (y1 <= cy < y2) or (y2 <= cy < y1):
                    xs.append(x1 + (cy - y1) * (x2 - x1) / (y2 - y1))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                spans.append((y, math.ceil(xs[i] - 0.5),
                              math.floor(xs[i + 1] - 0.5)))
        return spans

    def _poly_spans(self, coords):
        return self._poly_spans_px([(sc(x) + 0.5, sc(y) + 0.5)
                                     for x, y in coords])

    @staticmethod
    def _inset_poly(coords, width):
        """Polygon offset inward by width (for polygon outlines)."""
        n = len(coords)
        area = 0.0
        for i in range(n):
            x1, y1 = coords[i]
            x2, y2 = coords[(i + 1) % n]
            area += x1 * y2 - x2 * y1
        sign = 1.0 if area > 0 else -1.0
        lines = []  # (point on offset edge, edge direction)
        for i in range(n):
            x1, y1 = coords[i]
            x2, y2 = coords[(i + 1) % n]
            dx, dy = x2 - x1, y2 - y1
            length = math.hypot(dx, dy) or 1.0
            nx, ny = sign * -dy / length, sign * dx / length
            lines.append(((x1 + nx * width, y1 + ny * width), (dx, dy)))
        inset = []
        for i in range(n):
            (px, py), (dx, dy) = lines[i - 1]
            (qx, qy), (ex, ey) = lines[i]
            denom = dx * ey - dy * ex
            if abs(denom) < 1e-12:
                inset.append((qx, qy))
                continue
            t = ((qx - px) * ey - (qy - py) * ex) / denom
            inset.append((px + t * dx, py + t * dy))
        return inset

    # -- public shape API ---------------------------------------------------
    def ellipse(self, x0, y0, x1, y1, fill, outline=None, width=1):
        outer = self._ellipse_spans(x0, y0, x1, y1)
        inner = (self._ellipse_spans(x0 + width, y0 + width,
                                     x1 - width, y1 - width)
                 if outline is not None else outer)
        self._shape(outer, inner, fill, outline)

    def circle(self, cx, cy, r, fill, outline=None, width=1):
        self.ellipse(cx - r, cy - r, cx + r, cy + r, fill, outline, width)

    def rect(self, x0, y0, x1, y1, fill, outline=None, width=1):
        outer = self._rect_spans(x0, y0, x1, y1)
        inner = (self._rect_spans(x0 + width, y0 + width,
                                  x1 - width, y1 - width)
                 if outline is not None else outer)
        self._shape(outer, inner, fill, outline)

    def rrect(self, x0, y0, x1, y1, radius, fill, outline=None, width=1):
        outer = self._rrect_spans(x0, y0, x1, y1, radius)
        inner = (self._rrect_spans(x0 + width, y0 + width,
                                   x1 - width, y1 - width,
                                   max(0, radius - width))
                 if outline is not None else outer)
        self._shape(outer, inner, fill, outline)

    def poly(self, coords, fill, outline=None, width=1):
        outer = self._poly_spans(coords)
        inner = (self._poly_spans(self._inset_poly(coords, width))
                 if outline is not None else outer)
        self._shape(outer, inner, fill, outline)

    def line(self, coords, fill, width=4, joint="curve"):
        # Width is a pixel count, so the quad half-width is (scaled-1)/2;
        # round caps/joints come from circles at every vertex.
        half = max(0.0, (sc(width) - 1) / 2)
        for (x1, y1), (x2, y2) in zip(coords, coords[1:]):
            ax, ay = sc(x1) + 0.5, sc(y1) + 0.5
            bx, by = sc(x2) + 0.5, sc(y2) + 0.5
            dx, dy = bx - ax, by - ay
            length = math.hypot(dx, dy)
            if length == 0:
                continue
            nx, ny = -dy / length * half, dx / length * half
            quad = [(ax + nx, ay + ny), (bx + nx, by + ny),
                    (bx - nx, by - ny), (ax - nx, ay - ny)]
            self._fill(self._poly_spans_px(quad), fill)
        for x, y in coords:
            self.circle(x, y, width / 2, fill)

    def _angle_fill(self, spans, x0, y0, x1, y1, start, end, color):
        """Fill spans where the ellipse-normalized angle is in [start, end].

        Angles are degrees, 0 at 3 o'clock, increasing clockwise.
        """
        X0, Y0, X1, Y1 = sc(x0), sc(y0), sc(x1) + 1, sc(y1) + 1
        cx, cy = (X0 + X1) / 2, (Y0 + Y1) / 2
        rx, ry = (X1 - X0) / 2, (Y1 - Y0) / 2
        sweep = (end - start) % 360
        if sweep == 0 and end != start:
            sweep = 360
        dsx = math.cos(math.radians(start))
        dsy = math.sin(math.radians(start))
        dex = math.cos(math.radians(end))
        dey = math.sin(math.radians(end))
        for y, lo, hi in spans:
            v = (y + 0.5 - cy) / ry
            lo = max(lo, 0)
            hi = min(hi, self.w - 1)
            run_lo = None
            for x in range(lo, hi + 2):  # hi+1 is a flush sentinel
                inside = False
                if x <= hi:
                    if sweep >= 360:
                        inside = True
                    else:
                        u = (x + 0.5 - cx) / rx
                        c1 = dsx * v - dsy * u  # sin(angle - start)
                        c2 = u * dey - v * dex  # sin(end - angle)
                        if sweep <= 180:
                            inside = c1 >= -1e-12 and c2 >= -1e-12
                        else:
                            inside = c1 >= -1e-12 or c2 >= -1e-12
                if inside and run_lo is None:
                    run_lo = x
                elif not inside and run_lo is not None:
                    self._span(y, run_lo, x - 1, color)
                    run_lo = None

    def arc(self, x0, y0, x1, y1, start, end, fill, width=4):
        outer = self._ellipse_spans(x0, y0, x1, y1)
        inner = self._ellipse_spans(x0 + width, y0 + width,
                                    x1 - width, y1 - width)
        self._angle_fill(self._subtract(outer, inner),
                         x0, y0, x1, y1, start, end, fill)

    def pieslice(self, x0, y0, x1, y1, start, end, fill):
        self._angle_fill(self._ellipse_spans(x0, y0, x1, y1),
                         x0, y0, x1, y1, start, end, fill)

    def paste_rotated(self, layer, center, angle):
        """Composite an RGBA layer rotated about its own center.

        Positive angles rotate counter-clockwise; sampling is bilinear.
        """
        a = math.radians(angle)
        cos_a, sin_a = math.cos(a), math.sin(a)
        dcx, dcy = sc(center[0]) + 0.5, sc(center[1]) + 0.5
        scx, scy = layer.w / 2, layer.h / 2
        corners = []
        for sx, sy in ((0, 0), (layer.w, 0), (0, layer.h), (layer.w, layer.h)):
            rx_, ry_ = sx - scx, sy - scy
            corners.append((dcx + cos_a * rx_ + sin_a * ry_,
                            dcy - sin_a * rx_ + cos_a * ry_))
        x_lo = max(0, math.floor(min(c[0] for c in corners) - 0.5))
        x_hi = min(self.w - 1, math.ceil(max(c[0] for c in corners) - 0.5))
        y_lo = max(0, math.floor(min(c[1] for c in corners) - 0.5))
        y_hi = min(self.h - 1, math.ceil(max(c[1] for c in corners) - 0.5))
        src, sw, sh, fb = layer.fb, layer.w, layer.h, self.fb
        for y in range(y_lo, y_hi + 1):
            dy = (y + 0.5) - dcy
            dx = (x_lo + 0.5) - dcx
            # Inverse rotation (dest -> source), stepped incrementally.
            srx = cos_a * dx - sin_a * dy
            sry = sin_a * dx + cos_a * dy
            base = (y * self.w + x_lo) * 3
            for x in range(x_lo, x_hi + 1):
                fx, fy = scx + srx - 0.5, scy + sry - 0.5
                ix, iy = math.floor(fx), math.floor(fy)
                tx, ty = fx - ix, fy - iy
                r = g = b = al = 0.0
                for px, py, wgt in ((ix, iy, (1 - tx) * (1 - ty)),
                                    (ix + 1, iy, tx * (1 - ty)),
                                    (ix, iy + 1, (1 - tx) * ty),
                                    (ix + 1, iy + 1, tx * ty)):
                    if 0 <= px < sw and 0 <= py < sh and wgt:
                        i = (py * sw + px) * 4
                        if src[i + 3]:
                            r += src[i] * wgt
                            g += src[i + 1] * wgt
                            b += src[i + 2] * wgt
                            al += src[i + 3] * wgt
                if al > 0.5:
                    alpha = al / 255.0
                    inv = 1.0 - alpha
                    j = base + (x - x_lo) * 3
                    fb[j] = int(r * alpha + fb[j] * inv + 0.5)
                    fb[j + 1] = int(g * alpha + fb[j + 1] * inv + 0.5)
                    fb[j + 2] = int(b * alpha + fb[j + 2] * inv + 0.5)
                srx += cos_a
                sry += sin_a


# Palette -----------------------------------------------------------------
TEAL = (47, 168, 156)
TEAL_DARK = (32, 128, 120)
CREAM = (252, 238, 205)
FLOOR = (244, 205, 145)
FLOOR_LINE = (222, 176, 110)
WOOD = (168, 106, 58)
WOOD_DARK = (122, 72, 36)
CABINET = (255, 183, 92)
CABINET_DARK = (226, 143, 58)
DOG = (176, 113, 58)
DOG_DARK = (122, 72, 36)
DOG_CREAM = (250, 226, 184)
NAVY = (38, 62, 110)
NAVY_DARK = (26, 42, 78)
GOLD = (255, 196, 0)
RED = (222, 52, 52)
RED_DARK = (172, 32, 38)
PINK = (255, 122, 150)
PINK_DARK = (232, 84, 118)
BLACK = (35, 28, 26)
WHITE = (255, 255, 255)
GRAY = (140, 148, 158)
GRAY_DARK = (84, 90, 100)
GRAY_LIGHT = (222, 226, 230)
COOKIE = (199, 132, 66)
COOKIE_DARK = (150, 92, 40)
CHOCO = (84, 48, 28)
SACK = (232, 201, 152)
SACK_DARK = (196, 162, 108)


def star(cx, cy, r_outer, r_inner, rot=-90):
    coords = []
    for i in range(10):
        r = r_outer if i % 2 == 0 else r_inner
        a = math.radians(rot + i * 36)
        coords.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return coords


def draw_cookie(c, cx, cy, r, chips):
    c.circle(cx, cy, r, COOKIE, COOKIE_DARK, 5)
    c.circle(cx - r * 0.12, cy - r * 0.14, r * 0.82, (214, 150, 82))
    for dx, dy, cr in chips:
        c.circle(cx + dx * r, cy + dy * r, cr * r, CHOCO)


def draw_background(c):
    # Wall and floor
    c.rect(0, 0, W, 700, TEAL)
    c.rect(0, 700, W, H, FLOOR)
    c.rect(0, 688, W, 706, CREAM)
    for x in range(-200, 1200, 170):
        c.line([(x, 706), (x - 90, H)], FLOOR_LINE, 5)
    c.line([(0, 820), (W, 820)], FLOOR_LINE, 4)
    c.line([(0, 940), (W, 940)], FLOOR_LINE, 4)
    # Soft wall dots (plain pattern, no symbols)
    for x, y in [(70, 60), (300, 44), (540, 66), (790, 46), (970, 80),
                 (180, 150), (660, 140), (920, 190)]:
        c.circle(x, y, 9, (255, 255, 255, 70))

    # Open wall cabinet (left), shelves bare, door swung wide
    c.rrect(52, 96, 300, 330, 14, WOOD_DARK)
    c.rrect(68, 112, 284, 314, 10, (255, 244, 214))
    c.rect(68, 196, 284, 210, WOOD)
    c.rect(68, 262, 284, 276, WOOD)
    # One lonely crumb + a fallen cup on the shelf
    c.circle(120, 188, 7, COOKIE)
    c.poly([(222, 262), (258, 262), (250, 226), (230, 226)], (90, 170, 220))
    # Swung-open door
    c.poly([(300, 96), (404, 140), (404, 368), (300, 330)], CABINET, CABINET_DARK, 5)
    c.poly([(318, 130), (386, 162), (386, 332), (318, 306)], (255, 205, 130))
    c.circle(384, 252, 9, WOOD_DARK)

    # Kitchen counter (left background); the countertop slab runs on
    # behind the wagon so its surface stays visible past the raccoon
    c.rrect(18, 486, 452, 726, 10, CABINET)
    c.rrect(4, 452, 612, 494, 12, WOOD, WOOD_DARK, 4)
    c.rrect(10, 454, 606, 468, 7, (196, 138, 80))
    for x0 in (44, 196):
        c.rrect(x0, 522, x0 + 128, 690, 12, (255, 205, 130), CABINET_DARK, 5)
        c.circle(x0 + 108, 606, 9, WOOD_DARK)
    c.rrect(348, 522, 428, 690, 12, (255, 205, 130), CABINET_DARK, 5)
    c.circle(366, 606, 9, WOOD_DARK)


def draw_tipped_jar(c):
    """Glass cookie jar knocked on its side on the counter, lid beside it.

    Drawn lying down (long cylinder, mouth to the right) and tilted a few
    degrees so the bright elliptical rim, dark mouth, glass highlights and
    the cookies spilling out of the mouth all read at a glance.
    """
    layer = Canvas(300, 190, rgba=True)
    # Cylindrical glass body lying on its side
    layer.rrect(26, 42, 234, 148, 44, (188, 230, 240, 235),
                (96, 160, 184, 255), 6)
    # Rounded base end (left), slightly deeper glass
    layer.ellipse(26, 42, 84, 148, (164, 214, 230, 255),
                  (96, 160, 184, 255), 5)
    layer.ellipse(42, 60, 70, 130, (205, 238, 246, 255))
    # One last cookie still visible through the glass
    layer.ellipse(94, 66, 152, 126, (199, 132, 66, 210),
                  (150, 92, 40, 255), 4)
    for cx, cy in [(112, 86), (134, 104), (118, 112)]:
        layer.ellipse(cx - 6, cy - 6, cx + 6, cy + 6, (84, 48, 28, 255))
    # Long glass highlights along the cylinder
    layer.rrect(62, 56, 192, 76, 10, (255, 255, 255, 175))
    layer.rrect(78, 122, 172, 134, 6, (255, 255, 255, 95))
    # Red neck ring matching the lost lid, then the open mouth:
    # bright elliptical rim around a dark interior
    layer.ellipse(192, 40, 224, 150, None, (222, 52, 52, 255), 7)
    layer.ellipse(208, 34, 264, 156, (232, 250, 252, 255),
                  (96, 160, 184, 255), 6)
    layer.ellipse(222, 50, 252, 140, (52, 92, 110, 255))
    layer.ellipse(230, 62, 246, 128, (34, 64, 80, 255))
    layer.arc(214, 42, 258, 148, 110, 250, (255, 255, 255, 255), 6)
    c.paste_rotated(layer, (126, 398), -4)
    # Lid rolled next to it
    c.ellipse(52, 918, 140, 958, RED, RED_DARK, 4)
    c.ellipse(72, 904, 120, 932, RED_DARK)
    c.circle(96, 912, 9, GOLD)
    # Cookies spilling out of the mouth onto the countertop, kept clear
    # of the raccoon's arm and tail so the spill stays visible
    draw_cookie(c, 186, 456, 16, [(-0.35, -0.2, 0.18), (0.3, 0.3, 0.16)])
    draw_cookie(c, 222, 450, 22, [(-0.4, -0.2, 0.16), (0.3, 0.25, 0.18),
                                  (0.35, -0.4, 0.13)])


def draw_crumb_trail(c):
    crumbs = [(452, 470, 8), (486, 520, 7), (470, 578, 9), (516, 626, 7),
              (556, 700, 8), (600, 780, 7), (660, 850, 9), (748, 896, 7),
              (420, 760, 8), (360, 830, 7), (300, 888, 9),
              (196, 800, 9), (150, 862, 8), (560, 934, 9), (864, 952, 8)]
    for x, y, r in crumbs:
        c.circle(x, y, r, COOKIE)
        c.circle(x + r, y - r // 2, max(3, r // 2), COOKIE_DARK)


def draw_wagon(c):
    # Shadow
    c.ellipse(120, 858, 610, 926, (0, 0, 0, 55))
    # Sacks of snacks overflowing (behind raccoon, drawn first)
    for cx, cy, rx, ry in [(218, 606, 96, 92), (492, 600, 90, 88)]:
        c.ellipse(cx - rx, cy - ry, cx + rx, cy + ry, SACK, SACK_DARK, 5)
        c.poly([(cx - 34, cy - ry + 6), (cx + 34, cy - ry + 6),
                (cx + 16, cy - ry - 34), (cx - 16, cy - ry - 34)], SACK_DARK)
        c.line([(cx - 30, cy - ry + 2), (cx + 30, cy - ry + 2)], WOOD_DARK, 7)
    # Snacks poking out of the sacks: cookies, a pretzel, a candy swirl
    draw_cookie(c, 172, 532, 42, [(-0.4, 0.1, 0.17), (0.3, -0.3, 0.18), (0.25, 0.4, 0.14)])
    draw_cookie(c, 258, 516, 34, [(-0.3, -0.3, 0.18), (0.35, 0.3, 0.16)])
    c.poly([(492, 566), (556, 566), (546, 472), (502, 472)], (255, 170, 0), (214, 128, 0), 4)
    c.line([(502, 486), (546, 486)], (214, 128, 0), 6)
    c.circle(524, 524, 21, RED)
    c.circle(524, 524, 11, (255, 214, 90))
    c.circle(448, 500, 34, (214, 150, 82), COOKIE_DARK, 6)
    c.circle(436, 490, 13, CREAM)
    c.circle(462, 490, 13, CREAM)
    c.circle(449, 514, 13, CREAM)
    c.circle(446, 534, 30, PINK, PINK_DARK, 5)
    c.arc(428, 516, 464, 552, 20, 300, WHITE, 7)
    c.arc(438, 526, 454, 542, 200, 480, WHITE, 6)

    # Wagon bed
    c.poly([(150, 664), (566, 664), (532, 806), (184, 806)], RED, RED_DARK, 6)
    c.rrect(138, 640, 578, 682, 14, RED_DARK)
    for x in (238, 330, 422):
        c.line([(x, 682), (x - 8, 800)], RED_DARK, 7)
    draw_cookie(c, 196, 648, 34, [(-0.4, -0.1, 0.17), (0.3, 0.3, 0.18), (0.35, -0.4, 0.13)])
    draw_cookie(c, 522, 644, 32, [(-0.3, 0.25, 0.18), (0.4, -0.25, 0.15)])
    # Plain gold star painted on the wagon side (no lettering)
    c.poly(star(358, 742, 34, 15), GOLD, (214, 150, 0), 3)
    # Axle + big wheels
    c.line([(214, 836), (502, 836)], WOOD_DARK, 12)
    for cx in (214, 502):
        c.circle(cx, 836, 62, BLACK)
        c.circle(cx, 836, 44, (70, 62, 60))
        for a in range(0, 360, 60):
            x2 = cx + 40 * math.cos(math.radians(a))
            y2 = 836 + 40 * math.sin(math.radians(a))
            c.line([(cx, 836), (x2, y2)], (150, 140, 132), 8)
        c.circle(cx, 836, 17, GOLD, (214, 150, 0), 3)


def draw_raccoon(c):
    # Striped tail curling out to the left of the wagon
    tail = [(300, 640), (232, 646), (186, 606), (178, 540), (206, 492), (248, 470)]
    c.line(tail, GRAY, 42)
    for i in range(1, len(tail) - 1):
        x, y = tail[i]
        c.line([(x - 16, y - 11), (x + 16, y + 11)], GRAY_DARK, 15)
    c.circle(248, 470, 22, GRAY_DARK)

    # Body standing in the wagon
    c.ellipse(306, 520, 428, 692, GRAY, GRAY_DARK, 5)
    c.ellipse(334, 566, 400, 676, GRAY_LIGHT)
    # Feet planted on the wagon rim
    c.ellipse(300, 664, 356, 694, GRAY_DARK)
    c.ellipse(380, 664, 436, 694, GRAY_DARK)

    # Giant trophy cookie held high in the left paw
    draw_cookie(c, 238, 300, 104,
                [(-0.45, -0.35, 0.15), (0.1, -0.55, 0.17), (0.5, -0.2, 0.14),
                 (-0.2, 0.05, 0.18), (0.35, 0.35, 0.16), (-0.5, 0.45, 0.13),
                 (0.05, 0.62, 0.14)])
    # Sparkles around the trophy
    for x, y, r in [(368, 196, 15), (398, 318, 12), (104, 168, 12)]:
        c.poly(star(x, y, r, r * 0.32, rot=-90), GOLD)

    # Left arm up gripping the cookie
    c.line([(322, 556), (272, 452), (258, 398)], GRAY, 34)
    c.circle(258, 396, 21, GRAY_DARK)
    for dx in (-14, 0, 14):
        c.line([(258 + dx, 384), (258 + dx, 362)], GRAY_DARK, 9)

    # Right arm: paw thumbs-up. The thumb is a short, chunky, slightly
    # tilted capsule (dark underlay = outline) and the pink paw pads on
    # the fist face the viewer, so it reads as a paw, never a finger gun.
    c.line([(414, 560), (484, 528)], GRAY, 34)
    c.line([(508, 512), (532, 454)], GRAY_DARK, 54)       # thumb outline
    c.line([(508, 512), (532, 454)], GRAY, 43)            # thumb
    c.rrect(460, 492, 534, 562, 26, GRAY, GRAY_DARK, 5)   # fist / paw
    # Pink pads: three toe beans over one big central pad
    for cx in (480, 498, 516):
        c.ellipse(cx - 8, 500, cx + 8, 514, PINK, PINK_DARK, 3)
    c.ellipse(478, 518, 518, 554, PINK, PINK_DARK, 3)
    # Pink pad on the front of the thumb itself
    c.ellipse(518, 452, 544, 484, PINK, PINK_DARK, 3)

    # Head: big, round, unmistakable mask
    c.ellipse(292, 378, 356, 452, GRAY, GRAY_DARK, 5)   # left ear
    c.ellipse(378, 378, 442, 452, GRAY, GRAY_DARK, 5)   # right ear
    c.ellipse(308, 396, 340, 438, PINK)
    c.ellipse(394, 396, 426, 438, PINK)
    c.ellipse(292, 398, 442, 548, GRAY, GRAY_DARK, 5)
    # Cheek fluff
    c.poly([(292, 486), (262, 512), (298, 528)], GRAY)
    c.poly([(442, 486), (472, 512), (436, 528)], GRAY)
    # Mask band across the eyes
    c.poly([(296, 452), (438, 452), (428, 502), (367, 486), (306, 502)], BLACK)
    # Muzzle
    c.ellipse(328, 486, 406, 546, GRAY_LIGHT)
    c.ellipse(352, 490, 382, 514, BLACK)           # nose
    # Smug grin: lopsided, one fang showing
    c.arc(338, 500, 402, 548, 15, 150, BLACK, 6)
    c.poly([(388, 528), (400, 528), (394, 546)], WHITE)
    # Eyes: left wide and gleeful, right winking
    c.circle(334, 474, 17, WHITE)
    c.circle(336, 476, 9, BLACK)
    c.circle(340, 470, 3.5, WHITE)
    c.arc(382, 458, 420, 490, 200, 340, WHITE, 7)  # wink
    # Raised smug brow over the open eye
    c.arc(310, 428, 360, 462, 205, 320, GRAY_DARK, 7)
    # Blush
    c.ellipse(306, 508, 338, 528, (255, 150, 160, 160))
    c.ellipse(398, 508, 430, 528, (255, 150, 160, 160))


def draw_dog(c):
    # Ground shadow
    c.ellipse(560, 884, 972, 944, (0, 0, 0, 55))

    # Wagging tail with motion arcs (right side)
    c.arc(876, 520, 996, 700, 300, 80, DOG_DARK, 8)
    c.arc(852, 496, 1002, 724, 305, 75, DOG_DARK, 6)
    c.line([(884, 700), (952, 612), (966, 540)], DOG, 46)
    c.circle(966, 536, 27, DOG_CREAM)

    # Back leg stepping forward, front leg planted
    c.line([(838, 764), (884, 856)], DOG, 54)
    c.ellipse(842, 846, 936, 892, DOG)
    for dx in (866, 892, 918):
        c.line([(dx, 862), (dx, 884)], DOG_DARK, 6)
    c.line([(664, 770), (640, 858)], DOG, 54)
    c.ellipse(596, 848, 692, 894, DOG)
    for dx in (622, 648, 674):
        c.line([(dx, 864), (dx, 886)], DOG_DARK, 6)

    # Big proud chest / body
    c.ellipse(586, 520, 916, 826, DOG, DOG_DARK, 5)
    c.ellipse(664, 580, 848, 800, DOG_CREAM)
    # Spot on the hip
    c.ellipse(816, 596, 900, 688, DOG_DARK)

    # Harness strap + rope running to the wagon
    c.line([(612, 596), (884, 716)], RED, 30)
    c.line([(612, 596), (884, 716)], RED_DARK, 6)
    c.circle(612, 596, 17, GOLD, (214, 150, 0), 3)
    # Rope from the harness ring to the wagon handle, gripped by the paw
    c.line([(606, 604), (556, 664)], WOOD_DARK, 14)
    c.line([(556, 664), (572, 676)], WOOD_DARK, 14)

    # Front paw reaching back to grip the rope: he is pulling the wagon
    c.line([(626, 652), (566, 668)], DOG, 48)
    c.circle(558, 670, 34, DOG)
    c.ellipse(534, 646, 582, 694, DOG_CREAM)
    for dx in (-18, 0, 18):
        c.line([(558 + dx, 652), (558 + dx, 674)], DOG_DARK, 6)

    # Floppy ears behind the head
    c.ellipse(540, 238, 650, 500, DOG_DARK)
    c.ellipse(852, 238, 962, 500, DOG_DARK)
    c.ellipse(566, 286, 626, 452, (150, 94, 48))
    c.ellipse(876, 286, 936, 452, (150, 94, 48))

    # Huge head
    c.ellipse(576, 168, 926, 552, DOG, DOG_DARK, 5)
    # Forehead patch
    c.ellipse(686, 168, 818, 300, DOG_CREAM)

    # Guard cap: plain navy, gold star badge, no lettering
    c.pieslice(612, 66, 890, 300, 180, 360, NAVY)
    c.rrect(600, 196, 902, 238, 20, NAVY_DARK)
    c.ellipse(646, 222, 856, 268, NAVY_DARK)       # brim
    c.poly(star(751, 150, 34, 15), GOLD, (214, 150, 0), 3)
    c.circle(751, 88, 13, GOLD)

    # Eyes: huge, sparkling, staring proudly at the viewer
    for cx in (682, 820):
        c.ellipse(cx - 42, 272, cx + 42, 368, WHITE, DOG_DARK, 4)
        c.circle(cx, 326, 25, BLACK)
        c.circle(cx - 9, 314, 9, WHITE)
        c.circle(cx + 10, 338, 5, WHITE)
    # Raised dopey brows
    c.arc(632, 232, 732, 292, 200, 335, DOG_DARK, 10)
    c.arc(770, 232, 870, 292, 205, 340, DOG_DARK, 10)

    # Muzzle, big nose, lolling tongue, dopey grin
    c.ellipse(648, 376, 854, 540, DOG_CREAM, DOG_DARK, 4)
    c.ellipse(706, 384, 796, 446, BLACK)
    c.ellipse(722, 392, 756, 412, (110, 100, 98))
    c.line([(751, 446), (751, 478)], DOG_DARK, 7)
    c.arc(664, 430, 751, 520, 20, 160, DOG_DARK, 8)
    c.arc(751, 430, 838, 520, 20, 160, DOG_DARK, 8)
    # Tongue flopping out to one side
    c.rrect(762, 472, 838, 584, 36, PINK, PINK_DARK, 4)
    c.line([(800, 492), (800, 556)], PINK_DARK, 6)
    # Blush
    c.ellipse(606, 408, 664, 442, (255, 150, 160, 170))
    c.ellipse(840, 408, 898, 442, (255, 150, 160, 170))
    # Collar with plain round tag
    c.arc(640, 500, 862, 620, 25, 155, RED, 22)
    c.circle(751, 588, 20, GOLD, (214, 150, 0), 3)


def draw_motion(c):
    # Short speed lines on the open wall/floor behind the wagon
    for y, x0, x1 in [(812, 24, 108), (868, 40, 124)]:
        c.line([(x0, y), (x1, y)], (255, 255, 255, 200), 10)
    # Happy sparkles near the dog
    for x, y, r in [(540, 150, 15), (958, 300, 13), (520, 330, 11)]:
        c.poly(star(x, y, r, r * 0.32), GOLD)


def downscale(canvas):
    """Box-downscale the supersampled RGB framebuffer to W x H bytes."""
    fb = canvas.fb
    row = canvas.w * 3
    out = bytearray(W * H * 3)
    for oy in range(H):
        r0 = 2 * oy * row
        top = fb[r0:r0 + row]
        bot = fb[r0 + row:r0 + 2 * row]
        o = oy * W * 3
        for ch in range(3):
            out[o + ch:o + W * 3:3] = bytes(
                (a + b + c + d + 2) // 4
                for a, b, c, d in zip(top[ch::6], top[ch + 3::6],
                                      bot[ch::6], bot[ch + 3::6]))
    return bytes(out)


def write_png(path, rgb):
    """Write W x H RGB bytes as a PNG using only zlib/struct/binascii."""
    raw = b"".join(b"\x00" + rgb[y * W * 3:(y + 1) * W * 3]
                   for y in range(H))

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", binascii.crc32(tag + data) & 0xFFFFFFFF))

    png = (b"\x89PNG\r\n\x1a\n" +
           chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)) +
           chunk(b"IDAT", zlib.compress(raw, 9)) +
           chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)


def render():
    c = Canvas()
    draw_background(c)
    draw_tipped_jar(c)
    draw_crumb_trail(c)
    draw_wagon(c)
    draw_raccoon(c)
    draw_dog(c)
    draw_motion(c)
    return downscale(c)


def main(argv):
    if len(argv) > 1:
        out = argv[1]
    elif os.path.isdir("/output"):
        out = "/output/entry.png"
    else:
        out = "./entry.png"
    rgb = render()
    parent = os.path.dirname(os.path.abspath(out))
    os.makedirs(parent, exist_ok=True)
    write_png(out, rgb)
    os.chmod(out, 0o644)
    print(f"wrote {out} ({W}x{H})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
