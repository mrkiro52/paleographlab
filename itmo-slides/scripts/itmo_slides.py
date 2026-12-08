# /// script
# requires-python = ">=3.9"
# dependencies = ["python-pptx>=1.0", "pillow", "pymupdf", "pygments"]
# ///
"""Light ITMO-style slide decks for lab reports: JSON spec -> editable PPTX (+ PDF, PNG previews).

CLI:  uv run itmo_slides.py deck.json -o out/lab3.pptx [--pdf] [--preview]
Lib:  from itmo_slides import Deck; d = Deck(meta); d.cover(...); d.save("x.pptx")
"""
import argparse
import copy
import json
import re
import subprocess
import sys
from pathlib import Path

from lxml import etree
from PIL import ImageFont
from pptx import Presentation
from pptx.chart.data import CategoryChartData, XyChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION, XL_LABEL_POSITION, XL_MARKER_STYLE
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Pt

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"

# ---- design tokens (see references/design-system.md) -------------------------------------------
C = {
    "bg": "FAF9F8", "white": "FFFFFF", "ink": "000000", "ink2": "212023", "muted": "6E6F7A",
    "faint": "B2B3C1", "line": "DBDBDB", "line2": "ECEBEA",
    "purple": "950CFF", "purple_l1": "F2E6FF", "purple_l2": "E5CCFF", "purple_l3": "CC99FF",
    "lime": "C3F168", "lime_l1": "EFFDB4", "lime_d": "8FB904",
    "orange": "FF9A00", "orange_d": "FF7A00", "orange_l1": "FFEAC1",
    "dark": "201F22", "dark2": "494A51",
}
SERIES = ["950CFF", "FF9A00", "201F22", "8FB904", "CC99FF", "B2B3C1"]
BLOCK = {  # fill, text, accent (markers / ==accent==)
    "white": ("FFFFFF", "000000", "950CFF"),
    "purple": ("950CFF", "FFFFFF", "C3F168"),
    "lime": ("C3F168", "000000", "950CFF"),
    "orange": ("FF9A00", "000000", "FFFFFF"),
    "dark": ("201F22", "FFFFFF", "C3F168"),
    "lilac": ("F2E6FF", "000000", "950CFF"),
}
H_FONT, H_FONT_M = "Unbounded SemiBold", "Unbounded Medium"
B_FONT, B_FONT_M, MONO = "Golos Text", "Golos Text Medium", "JetBrains Mono"
FONT_FILES = {
    (H_FONT, False): "Unbounded-SemiBold.ttf", (H_FONT, True): "Unbounded-SemiBold.ttf",
    (H_FONT_M, False): "Unbounded-Medium.ttf", (H_FONT_M, True): "Unbounded-Medium.ttf",
    (B_FONT, False): "GolosText-Regular.ttf", (B_FONT, True): "GolosText-Bold.ttf",
    (B_FONT_M, False): "GolosText-Medium.ttf", (B_FONT_M, True): "GolosText-Bold.ttf",
    (MONO, False): "JetBrainsMono-Regular.ttf", (MONO, True): "JetBrainsMono-Bold.ttf",
}
W, H = 960, 540          # slide size, pt (16:9, 13.333 x 7.5 in)
ML, MR = 50, 50          # side margins
TITLE_Y, TITLE_SIZE = 30, 34
CONTENT_BOTTOM = 505
GAP = 16
RADIUS = 14


def rgb(hex_):
    return RGBColor.from_string(hex_.lstrip("#").upper())


_font_cache = {}


def measure(text, font, size, bold=False):
    key = (font, bold, round(size * 4))
    if key not in _font_cache:
        _font_cache[key] = ImageFont.truetype(str(ASSETS / "fonts" / FONT_FILES[(font, bold)]), size * 4)
    return _font_cache[key].getlength(text) / 4


def wrap(text, font, size, width, bold=False):
    """Greedy word wrap with the real font metrics; returns list of lines."""
    lines = []
    for para in str(text).split("\n"):
        words, cur = para.split(" "), ""
        for w_ in words:
            trial = f"{cur} {w_}".strip()
            if cur and measure(trial, font, size, bold) > width:
                lines.append(cur)
                cur = w_
            else:
                cur = trial
        lines.append(cur)
    return lines


def strip_marks(s):
    return re.sub(r"\*\*|==", "", str(s))


def runs_of(text):
    """'a **b** ==c==' -> [(a, None), (b, 'bold'), (c, 'accent')]."""
    out = []
    for part in re.split(r"(\*\*.+?\*\*|==.+?==)", str(text)):
        if not part:
            continue
        if part.startswith("**"):
            out.append((part[2:-2], "bold"))
        elif part.startswith("=="):
            out.append((part[2:-2], "accent"))
        else:
            out.append((part, None))
    return out


class Deck:
    def __init__(self, meta=None):
        self.meta = meta or {}
        self.prs = Presentation()
        self.prs.slide_width, self.prs.slide_height = Pt(W), Pt(H)
        self.blank = self.prs.slide_layouts[6]
        self.warnings = []
        self.n = 0
        self.slide = None

    # ---- primitives --------------------------------------------------------------------------------
    def new_slide(self, chrome=True, logo="corner"):
        self.slide = self.prs.slides.add_slide(self.blank)
        self.n += 1
        fill = self.slide.background.fill
        fill.solid()
        fill.fore_color.rgb = rgb(C["bg"])
        self._chrome = (chrome, logo)
        return self.slide

    def finish_chrome(self):
        chrome, logo = self._chrome
        if logo == "corner":
            self.image(ASSETS / "brand/itmo-logo-black.png", W - 36 - 53, 32, w=53)
        if chrome:
            self.text(f"{self.n:02d}", W - 36 - 60, H - 26, 60, 14, size=9, color=C["faint"], align="r")

    def warn(self, msg):
        self.warnings.append(f"slide {self.n}: {msg}")

    def shape(self, kind, x, y, w, h, fill=None, line=None, line_w=1, radius=None, shadow=False):
        shp = self.slide.shapes.add_shape(kind, Pt(x), Pt(y), Pt(w), Pt(h))
        if fill:
            shp.fill.solid()
            shp.fill.fore_color.rgb = rgb(fill)
        else:
            shp.fill.background()
        if line:
            shp.line.color.rgb = rgb(line)
            shp.line.width = Pt(line_w)
        else:
            shp.line.fill.background()
        if radius is not None and kind == MSO_SHAPE.ROUNDED_RECTANGLE:
            shp.adjustments[0] = min(0.5, radius / max(1, min(w, h)))
        spPr = shp._element.spPr
        for old in spPr.findall(qn("a:effectLst")):
            spPr.remove(old)
        eff = etree.SubElement(spPr, qn("a:effectLst"))
        if shadow:
            sh = etree.SubElement(eff, qn("a:outerShdw"), blurRad=str(Pt(22)), dist=str(Pt(4)),
                                  dir="5400000", algn="t", rotWithShape="0")
            clr = etree.SubElement(sh, qn("a:srgbClr"), val="1B1F3B")
            etree.SubElement(clr, qn("a:alpha"), val="11000")
        shp.text_frame.text = ""
        return shp

    def box(self, x, y, w, h, fill="FFFFFF", radius=RADIUS, shadow=None, line=None):
        if shadow is None:
            shadow = fill.upper() == "FFFFFF"
        return self.shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, h, fill=fill, radius=radius,
                          shadow=shadow, line=line)

    def image(self, path, x, y, w=None, h=None):
        kw = {}
        if w:
            kw["width"] = Pt(w)
        if h:
            kw["height"] = Pt(h)
        return self.slide.shapes.add_picture(str(path), Pt(x), Pt(y), **kw)

    def text(self, value, x, y, w, h, size=14, font=B_FONT, color=C["ink"], bold=False,
             align="l", anchor="t", spacing=1.2, accent=C["purple"], fit=True, min_size=None,
             bullets=None, para_space=0):
        """Text box. value: str or list of paragraphs. Paragraph: str or {"text", "level"}.
        bullets: None | marker char applied to every paragraph (e.g. '›')."""
        paras = value if isinstance(value, list) else [value]
        paras = [p if isinstance(p, dict) else {"text": p, "level": 0} for p in paras]
        if fit:
            size = self._fit(paras, font, size, w, h, spacing, bold, bullets, min_size, para_space)
        tb = self.slide.shapes.add_textbox(Pt(x), Pt(y), Pt(w), Pt(h))
        tf = tb.text_frame
        tf.word_wrap = True
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        tf.vertical_anchor = {"t": MSO_ANCHOR.TOP, "m": MSO_ANCHOR.MIDDLE, "b": MSO_ANCHOR.BOTTOM}[anchor]
        for i, p in enumerate(paras):
            para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            para.alignment = {"l": PP_ALIGN.LEFT, "c": PP_ALIGN.CENTER, "r": PP_ALIGN.RIGHT}[align]
            para.line_spacing = spacing
            lvl = p.get("level", 0)
            psize = size * (0.88 if lvl else 1)
            if para_space and i:
                para.space_before = Pt(para_space)
            if bullets:
                self._bullet(para, "–" if lvl else bullets, psize, accent if not lvl else C["faint"], lvl)
            for chunk, mark in runs_of(p["text"]):
                r = para.add_run()
                r.text = chunk
                f = r.font
                f.size = Pt(psize)
                f.name = font
                f.bold = bold or mark == "bold"
                f.color.rgb = rgb(accent if mark == "accent" else color)
        return tb

    def _bullet(self, para, char, size, color, level):
        pPr = para._p.get_or_add_pPr()
        ind = size * 1.15
        pPr.set("marL", str(int(Pt(ind * (level + 1)))))
        pPr.set("indent", str(int(-Pt(ind))))
        bc = etree.SubElement(pPr, qn("a:buClr"))
        etree.SubElement(bc, qn("a:srgbClr"), val=color)
        etree.SubElement(pPr, qn("a:buFont"), typeface=B_FONT)
        etree.SubElement(pPr, qn("a:buChar"), char=char)

    def _height(self, paras, font, size, w, spacing, bold, bullets, para_space):
        total = 0
        for i, p in enumerate(paras):
            s = size * (0.88 if p.get("level") else 1)
            ind = s * 1.15 * (p.get("level", 0) + 1) if bullets else 0
            n = len(wrap(strip_marks(p["text"]), font, s, w - ind - 1, bold))
            total += n * s * spacing * 1.17 + (para_space if i else 0)
        return total

    def _fit(self, paras, font, size, w, h, spacing, bold, bullets, min_size, para_space):
        min_size = min_size or size * 0.75
        words = [wd for p in paras for wd in strip_marks(p["text"]).split()]
        widest = max((measure(wd, font, 100, bold) / 100 for wd in words), default=0)

        def bad(sz):
            return (self._height(paras, font, sz, w, spacing, bold, bullets, para_space) > h + 1
                    or widest * sz > w - (sz * 1.15 if bullets else 0))
        s = size
        while s > min_size and bad(s):
            s -= 0.5
        if bad(s):
            first = strip_marks(paras[0]["text"])[:40] if paras else ""
            self.warn(f"text overflows {w:.0f}x{h:.0f}pt box even at {s}pt: «{first}…» — shorten or split")
        return s

    def pill(self, label, x, y, fill=C["ink"], color=C["white"], size=13, font=H_FONT_M, h=None,
             outline=None):
        h = h or size * 1.75
        w = measure(strip_marks(label), font, size) + size * 1.5
        shp = self.shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, h, fill=fill, radius=h / 2,
                         line=outline, line_w=1.25)
        tf = shp.text_frame
        tf.margin_left = tf.margin_right = Pt(0)
        tf.margin_top = tf.margin_bottom = Pt(0)
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf.word_wrap = False
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text = strip_marks(label)
        r.font.size, r.font.name, r.font.color.rgb = Pt(size), font, rgb(color)
        return w, h

    def title(self, text, tag=None, tag_color="orange", size=TITLE_SIZE, width=None, y=TITLE_Y, x=ML):
        """Slide headline (H1). Returns bottom y. tag = small pill after the title (208 style)."""
        width = width or (W - x - 140)
        lines = wrap(strip_marks(text), H_FONT, size, width)
        if len(lines) > 2:
            self.warn(f"title wraps to {len(lines)} lines — keep it ≤ 2")
        lh = size * 1.12
        self.text(text, x, y, width, lh * len(lines) + 4, size=size, font=H_FONT, spacing=1.0, fit=False)
        bottom = y + lh * len(lines)
        if tag:
            fill, fg, _ = BLOCK.get(tag_color, BLOCK["orange"])
            tsize = 13
            tw = measure(strip_marks(tag), H_FONT_M, tsize) + tsize * 1.5
            last_w = measure(lines[-1], H_FONT, size)
            if x + last_w + 14 + tw <= W - 100:
                self.pill(tag, x + last_w + 14, bottom - lh / 2 - tsize * 0.95, fill=fill, color=fg, size=tsize)
            else:
                self.pill(tag, x, bottom + 6, fill=fill, color=fg, size=tsize)
                bottom += tsize * 1.75 + 6
        return bottom

    def decor(self, preset):
        """Background ornaments taken from the reference deck. Placed behind content."""
        P = {
            "ring-bl": [("ring-purple.png", -220, 210, 560)],
            "ring-br": [("ring-purple.png", 600, 230, 560)],
            "ring-right": [("ring-purple.png", 360, -70, 680)],
            "section": [("ring-purple.png", 520, 10, 560), ("sphere-pixel.png", 780, 330, 140)],
            "ring-orange-bl": [("ring-orange.png", -240, 210, 600)],
            "sphere": [("sphere-pixel.png", 800, 400, 150)],
            "cover": [("ring-purple.png", 560, 170, 520), ("sphere-orange.png", 610, 20, 380)],
            "end": [("ring-orange.png", 520, -40, 560), ("sphere-purple.png", 760, 300, 170)],
        }
        for f, x, y, size in P.get(preset, []):
            self.image(ASSETS / "decor" / f, x, y, w=size)

    def block(self, x, y, w, h=None, color="white", head=None, body=None, items=None, rows=None,
              head_size=17, body_size=13, foot=None, dry=False):
        """Colored or white card with heading, text, bullet list and/or label:value rows.
        h=None hugs the content. dry=True only returns the height the content needs."""
        fill, fg, acc = BLOCK[color]
        pad = 20 if w > 200 else 14
        iw = w - 2 * pad
        hh = len(wrap(strip_marks(head), H_FONT, head_size, iw)) * head_size * 1.15 + 10 if head else 0
        bh = self._height([{"text": strip_marks(body)}], B_FONT, body_size, iw, 1.25, False, None, 0) if body else 0
        paras = [p if isinstance(p, dict) else {"text": p} for p in (items or [])]
        ih = self._height(paras, B_FONT, body_size, iw, 1.2, False, "›", 4) if items else 0
        rhs = self._row_heights(rows, iw, body_size) if rows else []
        fh = body_size * 1.6 if foot else 0
        need = 2 * pad + hh + bh + (8 if body and (items or rows) else 0) + ih + sum(rhs) + fh
        if dry:
            return need
        h = h or need
        self.box(x, y, w, h, fill=fill)
        cy = y + pad
        if head:
            self.text(head, x + pad, cy, iw, hh, size=head_size, font=H_FONT,
                      color=C["purple"] if color == "white" else fg, spacing=1.05, accent=acc, fit=False)
            cy += hh
        bottom = y + h - pad - fh
        if body:
            room = bh if (items or rows) else bottom - cy
            self.text(body, x + pad, cy, iw, room, size=body_size, color=fg, accent=acc, spacing=1.25)
            cy += bh + 8
        if items:
            self.text(items, x + pad, cy, iw, max(bottom - cy, ih), size=body_size, color=fg, accent=acc,
                      bullets="›", spacing=1.2, para_space=4)
        if rows:
            self._rows(rows, rhs, x + pad, cy, iw, fg, acc, body_size)
        if foot:
            self.text(foot, x + pad, y + h - pad - body_size * 1.3, iw, body_size * 1.4, size=body_size * 0.85,
                      color=C["muted"] if color in ("white", "lilac") else fg, accent=acc)
        return h

    def _label_w(self, rows, size):
        return max(measure(strip_marks(r[0]) + ":", B_FONT, size * 0.9, True) for r in rows) + 10

    def _row_heights(self, rows, w, size):
        lw = self._label_w(rows, size)
        s = size * 0.9
        return [max(len(wrap(strip_marks(v), B_FONT, s, w - lw)), len(wrap(strip_marks(k) + ":", B_FONT, s, lw, True)))
                * s * 1.3 + 16 for k, v in rows]

    def _rows(self, rows, heights, x, y, w, fg, acc, size):
        lw = self._label_w(rows, size)
        s = size * 0.9
        for i, ((label, value), rh) in enumerate(zip(rows, heights)):
            if i:
                self.shape(MSO_SHAPE.RECTANGLE, x, y, w, 0.75, fill=C["line"] if fg == "000000" else C["dark2"])
            self.text(label + ":", x, y + 8, lw, rh - 12, size=s, bold=True, color=fg, fit=False)
            self.text(value, x + lw, y + 8, w - lw, rh - 12, size=s, color=acc if fg == "000000" else fg,
                      accent=acc, fit=False)
            y += rh

    def side(self, spec, x, top, w, default="lime", body_size=13):
        """Aside / takeaway / notes block hugging its content, capped by the content area."""
        kw = dict(color=spec.get("color", default), head=spec.get("title"), body=spec.get("text"),
                  items=spec.get("items"), body_size=body_size)
        need = self.block(x, top, w, dry=True, **kw)
        return self.block(x, top, w, min(CONTENT_BOTTOM - top, max(need, 110)), **kw)

    def content_top(self, title_bottom):
        return title_bottom + 22

    # ---- layouts -----------------------------------------------------------------------------------
    def cover(self, title, subtitle=None, tag=None, course=None, author=None, group=None, teacher=None,
              date=None, decor="cover", **_):
        m = self.meta
        self.new_slide(chrome=False, logo=None)
        self.decor(decor)
        self.image(ASSETS / "brand/itmo-logo-black.png", ML, 34, w=84)
        course = course or m.get("course")
        if course:
            self.text(course, ML + 100, 36, 420, 22, size=12, color=C["muted"], anchor="m")
        y = 150
        if tag or m.get("lab"):
            self.pill(tag or m.get("lab"), ML, y, fill=C["purple"], color=C["white"], size=14)
            y += 42
        tw = 560
        size = 40 if len(wrap(strip_marks(title), H_FONT, 40, tw)) <= 3 else 32
        lines = wrap(strip_marks(title), H_FONT, size, tw)
        th = len(lines) * size * 1.12
        self.text(title, ML, y, tw, th + 6, size=size, font=H_FONT, spacing=1.0, fit=False)
        y += th + 14
        if subtitle:
            self.text(subtitle, ML, y, 520, 60, size=16, color=C["ink2"], spacing=1.25)
        meta_rows = [(k, v) for k, v in (("Выполнил(а)", author or m.get("author")),
                                         ("Группа", group or m.get("group")),
                                         ("Преподаватель", teacher or m.get("teacher")))
                     if v]
        yy = 430
        for k, v in meta_rows:
            self.text(f"{k}:", ML, yy, 120, 18, size=12, color=C["muted"], fit=False)
            self.text(v, ML + 120, yy, 380, 18, size=12, bold=True, fit=False)
            yy += 20
        d = date or m.get("date")
        if d:
            self.text(d, ML, 505, 300, 16, size=11, color=C["muted"], fit=False)
        self.finish_chrome()

    def section(self, title, number=None, subtitle=None, decor="section", **_):
        self.new_slide()
        self.decor(decor)
        y = 150
        if number:
            self.text(str(number), ML, y, 200, 70, size=56, font=H_FONT, color=C["purple"], fit=False)
            y += 80
        lines = wrap(strip_marks(title), H_FONT, 40, 480)
        self.text(title, ML, y, 480, len(lines) * 45 + 6, size=40, font=H_FONT, spacing=1.0, fit=False)
        y += len(lines) * 45 + 16
        if subtitle:
            self.text(subtitle, ML, y, 440, 90, size=18, color=C["ink2"], font=B_FONT, spacing=1.25)
        self.finish_chrome()

    def goal(self, title="Цель и задачи", goal=None, tasks=(), note=None, tag=None, **_):
        self.new_slide()
        top = self.content_top(self.title(title, tag))
        avail = CONTENT_BOTTOM - top - (40 if note else 0)
        lw = 330
        rw = W - ML - MR - lw - GAP
        for size in (20, 19, 18, 17, 16, 15, 14, 13):
            a = dict(color="purple", head="Цель", body=goal, head_size=22, body_size=size)
            b = dict(color="lime", head="Задачи", items=list(tasks), head_size=22, body_size=size)
            need = max(self.block(ML, top, lw, dry=True, **a), self.block(0, top, rw, dry=True, **b))
            if need <= avail * 0.8:
                break
        h = min(avail, max(240, need))
        self.block(ML, top, lw, h, **a)
        self.block(ML + lw + GAP, top, rw, h, **b)
        if note:
            self.text(note, ML, top + h + 14, W - ML - MR, 24, size=12, color=C["muted"])
        self.finish_chrome()

    def bullets(self, title, items=(), tag=None, subtitle=None, aside=None, columns=1, decor=None, **_):
        self.new_slide()
        self.decor(decor)
        top = self.content_top(self.title(title, tag))
        x, right = ML, W - MR
        if aside:
            aw = 300
            self.side(aside, right - aw, top, aw)
            right -= aw + GAP + 10
        if subtitle:
            sl = wrap(strip_marks(subtitle), H_FONT, 20, right - x)
            self.text(subtitle, x, top, right - x, len(sl) * 24 + 4, size=20, font=H_FONT, color=C["purple"],
                      spacing=1.05, fit=False)
            top += len(sl) * 24 + 16
        items = list(items)
        cols = max(1, int(columns))
        per = -(-len(items) // cols)
        cw = (right - x - GAP * (cols - 1)) / cols
        for c in range(cols):
            chunk = items[c * per:(c + 1) * per]
            if chunk:
                self.text(chunk, x + c * (cw + GAP), top, cw, CONTENT_BOTTOM - top, size=17, bullets="›",
                          spacing=1.2, para_space=9)
        self.finish_chrome()

    def cards(self, title, cards=(), tag=None, decor="ring-bl", **_):
        self.new_slide()
        self.decor(decor)
        top = self.content_top(self.title(title, tag))
        n = len(cards)
        if not 1 <= n <= 4:
            self.warn(f"cards: {n} cards; use 2–4")
        cw = (W - ML - MR - GAP * (n - 1)) / max(n, 1)
        specs = [dict(color=c.get("color", "white"), head=c.get("title"), body=c.get("text"), items=c.get("items"),
                      rows=c.get("rows"), foot=c.get("foot"), head_size=c.get("head_size", 16 if n >= 3 else 18),
                      body_size=c.get("size", 13 if n >= 3 else 14)) for c in cards]
        need = max((self.block(0, top, cw, dry=True, **s) for s in specs), default=0)
        h = min(CONTENT_BOTTOM - top, max(need, 180))
        for i, s in enumerate(specs):
            self.block(ML + i * (cw + GAP), top, cw, h, **s)
        self.finish_chrome()

    def stats(self, title, stats=(), tag=None, note=None, decor="sphere", **_):
        """Big numbers on white tiles (215 'ИТМО в цифрах', made light)."""
        self.new_slide()
        self.decor(decor)
        top = self.content_top(self.title(title, tag))
        n = len(stats)
        cols = n if n <= 4 else -(-n // 2)
        rows = -(-n // cols)
        cw = (W - ML - MR - GAP * (cols - 1)) / cols
        bottom = CONTENT_BOTTOM - (34 if note else 0)
        vsize = 44 if rows == 1 else 36
        for s in stats:
            vsize = min(vsize, (cw - 40) * 100 / measure(strip_marks(s["value"]), H_FONT_M, 100))
        label_h = max(self._height([{"text": strip_marks(s.get("label", ""))}], B_FONT, 13.5, cw - 40, 1.2, False,
                                   None, 0) for s in stats)
        th = min((bottom - top - GAP * (rows - 1)) / rows, max(130, vsize * 1.2 + label_h + 56))
        y0 = top + max(0, (bottom - top - rows * th - GAP * (rows - 1)) / 3)
        for i, s in enumerate(stats):
            cx, cy = ML + (i % cols) * (cw + GAP), y0 + (i // cols) * (th + GAP)
            col = C.get(s.get("color", "purple"), s.get("color", C["purple"]))
            self.box(cx, cy, cw, th, fill=C["white"])
            self.text(s["value"], cx + 20, cy + 18, cw - 40, vsize * 1.2, size=vsize, font=H_FONT_M, color=col,
                      spacing=1.0, fit=False)
            self.text(s.get("label", ""), cx + 20, cy + 26 + vsize * 1.2, cw - 40, th - 44 - vsize * 1.2, size=13.5,
                      color=C["ink2"], spacing=1.2)
        if note:
            self.text(note, ML, CONTENT_BOTTOM - 24, W - ML - MR, 24, size=12, color=C["muted"])
        self.finish_chrome()

    def table(self, title, columns, rows, tag=None, highlight_col=None, highlight_row=None, aside=None,
              caption=None, col_widths=None, size=None, **_):
        self.new_slide()
        top = self.content_top(self.title(title, tag))
        right = W - MR
        if aside:
            aw = 280
            self.side(aside, right - aw, top, aw)
            right -= aw + GAP
        bottom = CONTENT_BOTTOM - (26 if caption else 0)
        x, w = ML, right - ML
        pad = 18
        nr, nc = len(rows) + 1, len(columns)
        size = size or (14 if nr <= 7 else 12 if nr <= 11 else 10)
        rh = min((bottom - top - 2 * pad) / nr, size * 2.7)
        tw = w - 2 * pad
        if col_widths:
            tot = sum(col_widths)
            widths = [tw * c / tot for c in col_widths]
        elif nc > 1:
            longest = max(measure(strip_marks(r[0]), B_FONT, size, True) for r in [columns] + list(rows)) + 24
            first = min(tw * 0.45, max(longest, tw / nc))
            widths = [first] + [(tw - first) / (nc - 1)] * (nc - 1)
        else:
            widths = [tw]
        for i, r in enumerate([columns] + list(rows)):
            for j, v in enumerate(r):
                if len(wrap(strip_marks(v), B_FONT, size, widths[j] - 12)) * size * 1.25 > rh:
                    self.warn(f"table cell r{i}c{j} «{strip_marks(v)[:30]}» wraps beyond the row — shorten")
        self.box(x, top, w, rh * nr + 2 * pad, fill=C["white"])
        gf = self.slide.shapes.add_table(nr, nc, Pt(x + pad), Pt(top + pad), Pt(tw), Pt(rh * nr))
        tbl = gf.table
        tblPr = gf._element.graphic.graphicData.tbl.tblPr
        for a in ("firstRow", "bandRow"):
            tblPr.set(a, "0")
        sid = tblPr.find(qn("a:tableStyleId"))
        if sid is None:
            sid = etree.SubElement(tblPr, qn("a:tableStyleId"))
        sid.text = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"
        for j, cw in enumerate(widths):
            tbl.columns[j].width = Pt(cw)
        for i in range(nr):
            tbl.rows[i].height = Pt(rh)
            for j in range(nc):
                val = columns[j] if i == 0 else rows[i - 1][j]
                hl_col = highlight_col is not None and j == highlight_col % nc
                hl_row = highlight_row is not None and i - 1 == highlight_row
                color = C["muted"] if i == 0 else (C["purple"] if hl_col else C["ink"])
                self._cell(tbl.cell(i, j), val, size * (0.85 if i == 0 else 1), color,
                           C["lime"] if hl_row else None, bold=(i == 0) or (hl_col and i > 0) or (j == 0 and i > 0),
                           align="l", bottom_line=C["line"] if i < nr - 1 else None)
        if caption:
            self.text(caption, ML, top + rh * nr + 2 * pad + 10, right - ML, 18, size=11, color=C["muted"])
        self.finish_chrome()

    def _cell(self, cell, value, size, color, fill, bold, align, bottom_line):
        cell.margin_left = cell.margin_right = Pt(6)
        cell.margin_top = cell.margin_bottom = Pt(2)
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf = cell.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.alignment = {"l": PP_ALIGN.LEFT, "c": PP_ALIGN.CENTER, "r": PP_ALIGN.RIGHT}[align]
        for chunk, mark in runs_of(value):
            r = p.add_run()
            r.text = chunk
            r.font.size, r.font.name = Pt(size), B_FONT
            r.font.bold = bold or mark == "bold"
            r.font.color.rgb = rgb(C["purple"] if mark == "accent" else color)
        tcPr = cell._tc.get_or_add_tcPr()
        for ch in list(tcPr):
            tcPr.remove(ch)
        for side in ("lnL", "lnR", "lnT", "lnB"):
            ln = etree.SubElement(tcPr, qn(f"a:{side}"), w=str(Pt(0.75) if side == "lnB" and bottom_line else 0))
            if side == "lnB" and bottom_line:
                sf = etree.SubElement(ln, qn("a:solidFill"))
                etree.SubElement(sf, qn("a:srgbClr"), val=bottom_line)
            else:
                etree.SubElement(ln, qn("a:noFill"))
        if fill:
            sf = etree.SubElement(tcPr, qn("a:solidFill"))
            etree.SubElement(sf, qn("a:srgbClr"), val=fill)
        else:
            etree.SubElement(tcPr, qn("a:noFill"))

    def chart(self, title, chart, tag=None, takeaway=None, caption=None, **_):
        self.new_slide()
        top = self.content_top(self.title(title, tag))
        right = W - MR
        if takeaway:
            aw = 290
            self.side({"title": "Вывод", **takeaway}, right - aw, top, aw, default="dark", body_size=13.5)
            right -= aw + GAP
        bottom = CONTENT_BOTTOM - (24 if caption else 0)
        self.box(ML, top, right - ML, bottom - top, fill=C["white"])
        self.add_chart(chart, ML + 14, top + 12, right - ML - 28, bottom - top - 22)
        if caption:
            self.text(caption, ML, CONTENT_BOTTOM - 18, right - ML, 18, size=11, color=C["muted"])
        self.finish_chrome()

    def add_chart(self, spec, x, y, w, h):
        kind = spec.get("type", "column")
        series = spec["series"]
        if kind == "scatter":
            data = XyChartData()
            for s in series:
                ser = data.add_series(s["name"])
                for px, py in zip(s["x"], s["y"]):
                    ser.add_data_point(px, py)
            ct = XL_CHART_TYPE.XY_SCATTER_LINES if spec.get("lines") else XL_CHART_TYPE.XY_SCATTER
        else:
            data = CategoryChartData()
            data.categories = spec["categories"]
            for s in series:
                data.add_series(s["name"], s["values"], number_format=spec.get("number_format"))
            ct = {"column": XL_CHART_TYPE.COLUMN_CLUSTERED, "bar": XL_CHART_TYPE.BAR_CLUSTERED,
                  "line": XL_CHART_TYPE.LINE_MARKERS, "pie": XL_CHART_TYPE.DOUGHNUT,
                  "stacked": XL_CHART_TYPE.COLUMN_STACKED, "area": XL_CHART_TYPE.AREA}[kind]
        ch = self.slide.shapes.add_chart(ct, Pt(x), Pt(y), Pt(w), Pt(h), data).chart
        ch.has_title = False
        ch.font.name, ch.font.size, ch.font.color.rgb = B_FONT, Pt(11), rgb(C["muted"])
        ch.has_legend = len(series) > 1 or kind == "pie"
        if ch.has_legend:
            ch.legend.position = XL_LEGEND_POSITION.TOP
            ch.legend.include_in_layout = False
            ch.legend.font.size, ch.legend.font.color.rgb = Pt(11), rgb(C["ink2"])
        plot = ch.plots[0]
        colors = [C.get(s.get("color"), s.get("color")) or SERIES[i % len(SERIES)] for i, s in enumerate(series)]
        if kind == "pie":
            ser = plot.series[0]
            for i, _pt in enumerate(spec["categories"]):
                pt = ser.points[i]
                pt.format.fill.solid()
                pt.format.fill.fore_color.rgb = rgb(SERIES[i % len(SERIES)])
            hole = plot._element.find(qn("c:holeSize"))
            if hole is not None:
                hole.set("val", "55")
        else:
            if kind in ("column", "bar", "stacked"):
                plot.gap_width = 70
                if kind != "stacked":
                    plot.overlap = -10
            for i, ser in enumerate(plot.series):
                col = rgb(colors[i])
                if kind in ("line", "scatter"):
                    ser.format.line.color.rgb = col
                    ser.format.line.width = Pt(2.5)
                    ser.smooth = False
                    ser.marker.style = XL_MARKER_STYLE.CIRCLE
                    ser.marker.size = 6
                    ser.marker.format.fill.solid()
                    ser.marker.format.fill.fore_color.rgb = col
                    ser.marker.format.line.color.rgb = col
                    if kind == "scatter" and not spec.get("lines"):
                        ser.format.line.fill.background()
                else:
                    ser.format.fill.solid()
                    ser.format.fill.fore_color.rgb = col
            hl = spec.get("highlight")  # index of category to emphasise (single-series bars)
            if hl is not None and len(series) == 1 and kind in ("column", "bar"):
                for i in range(len(spec["categories"])):
                    pt = plot.series[0].points[i]
                    pt.format.fill.solid()
                    pt.format.fill.fore_color.rgb = rgb(C["purple"] if i == hl else C["purple_l2"])
            va, ca = ch.value_axis, ch.category_axis
            va.has_major_gridlines = True
            va.major_gridlines.format.line.color.rgb = rgb(C["line2"])
            va.major_gridlines.format.line.width = Pt(0.75)
            va.format.line.fill.background()
            ca.format.line.color.rgb = rgb(C["line"])
            for ax in (va, ca):
                ax.tick_labels.font.size = Pt(11)
                ax.tick_labels.font.color.rgb = rgb(C["muted"])
            if spec.get("number_format"):
                va.tick_labels.number_format = spec["number_format"]
                va.tick_labels.number_format_is_linked = False
            for ax, key in ((ca, "x_title"), (va, "y_title")):
                if spec.get(key):
                    ax.has_title = True
                    tf = ax.axis_title.text_frame
                    tf.text = spec[key]
                    r = tf.paragraphs[0].runs[0]
                    r.font.size, r.font.bold, r.font.name = Pt(11), False, B_FONT
                    r.font.color.rgb = rgb(C["muted"])
            if spec.get("y_min") is not None:
                va.minimum_scale = spec["y_min"]
            if spec.get("y_max") is not None:
                va.maximum_scale = spec["y_max"]
        if spec.get("labels"):
            plot.has_data_labels = True
            dl = plot.data_labels
            dl.font.size, dl.font.color.rgb = Pt(10.5), rgb(C["ink"])
            if spec.get("number_format"):
                dl.number_format = spec["number_format"]
                dl.number_format_is_linked = False
            if kind in ("column", "bar"):
                dl.position = XL_LABEL_POSITION.OUTSIDE_END
        return ch

    def code_window(self, x, y, w, h, code, language=None, filename=None, size=None):
        self.box(x, y, w, h, fill=C["dark"], radius=12, shadow=True)
        for i in range(3):
            self.shape(MSO_SHAPE.OVAL, x + 16 + i * 15, y + 13, 8, 8, line=C["faint"], line_w=1)
        if filename:
            self.text(filename, x + 70, y + 9, w - 90, 16, size=10.5, font=MONO, color=C["faint"], fit=False)
        lines = code.rstrip("\n").split("\n")
        inner_h = h - 54
        size = size or max(8.5, min(13, inner_h / (len(lines) * 1.3)))
        longest = max(lines, key=len) if lines else ""
        while size > 8 and measure(longest, MONO, size) > w - 40:
            size -= 0.5
        if len(lines) * size * 1.3 > inner_h + 1 or measure(longest, MONO, size) > w - 40:
            self.warn(f"code does not fit ({len(lines)} lines, longest {len(longest)} chars) — trim the listing")
        tb = self.slide.shapes.add_textbox(Pt(x + 20), Pt(y + 38), Pt(w - 40), Pt(h - 50))
        tf = tb.text_frame
        tf.word_wrap = False
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        for i, toks in enumerate(_highlight(code.rstrip("\n"), language)):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.line_spacing = 1.15
            for txt, col in toks or [(" ", "EDEDED")]:
                r = p.add_run()
                r.text = txt
                r.font.name, r.font.size, r.font.color.rgb = MONO, Pt(size), rgb(col)

    def code(self, title, code, language=None, filename=None, tag=None, notes=None, size=None, **_):
        self.new_slide()
        top = self.content_top(self.title(title, tag))
        right = W - MR
        if notes:
            aw = 300
            self.side(notes, right - aw, top, aw, default="white")
            right -= aw + GAP
        n_lines = len(code.rstrip("\n").split("\n"))
        h = min(CONTENT_BOTTOM - top, max(200, n_lines * (size or 13) * 1.32 + 62))
        self.code_window(ML, top, right - ML, h, code, language, filename, size)
        self.finish_chrome()

    def image_slide(self, title, image, tag=None, caption=None, items=None, side_title=None, frame=True, **_):
        self.new_slide()
        top = self.content_top(self.title(title, tag))
        right = W - MR
        if items:
            aw = 280
            self.side({"title": side_title, "items": items}, right - aw, top, aw, default="white")
            right -= aw + GAP
        from PIL import Image
        iw, ih = Image.open(image).size
        pad, bar = (10, 26) if frame else (0, 0)
        max_w, max_h = right - ML - 2 * pad, CONTENT_BOTTOM - (24 if caption else 0) - top - bar - pad
        scale = min(max_w / iw, max_h / ih)
        dw, dh = iw * scale, ih * scale
        bw, bh = dw + 2 * pad, dh + bar + pad
        if frame:
            self.box(ML, top, bw, bh, fill=C["white"], radius=12)
            for i in range(3):
                self.shape(MSO_SHAPE.OVAL, ML + 14 + i * 13, top + 10, 7, 7, line=C["faint"])
        self.image(image, ML + pad, top + bar, w=dw, h=dh)
        if caption:
            self.text(caption, ML, top + bh + 8, bw, 18, size=11, color=C["muted"])
        self.finish_chrome()

    def diagram(self, title, image, cards=(), tag=None, caption=None, frame=False, **_):
        """Wide diagram across the full width, 2–4 cards underneath.
        frame=True puts a screenshot into a window card aligned to the left margin."""
        self.new_slide()
        top = self.content_top(self.title(title, tag))
        n = len(cards)
        cw = (W - ML - MR - GAP * (n - 1)) / max(n, 1)
        specs = [dict(color=c.get("color", "white"), head=c.get("title"), body=c.get("text"), items=c.get("items"),
                      head_size=15, body_size=12) for c in cards]
        ch = max((self.block(0, 0, cw, dry=True, **s) for s in specs), default=0)
        from PIL import Image
        iw, ih = Image.open(image).size
        pad, bar = (10, 26) if frame else (0, 0)
        max_h = CONTENT_BOTTOM - top - (ch + GAP if n else 0) - (22 if caption else 0) - bar - pad
        scale = min((W - ML - MR - 2 * pad) / iw, max_h / ih)
        dw, dh = iw * scale, ih * scale
        if frame:
            self.box(ML, top, dw + 2 * pad, dh + bar + pad, fill=C["white"], radius=12)
            for i in range(3):
                self.shape(MSO_SHAPE.OVAL, ML + 14 + i * 13, top + 10, 7, 7, line=C["faint"])
            self.image(image, ML + pad, top + bar, w=dw, h=dh)
        else:
            self.image(image, ML + (W - ML - MR - dw) / 2, top, w=dw, h=dh)
        y = top + dh + bar + pad + (8 if frame else 0)
        if caption:
            self.text(caption, ML, y + 4, W - ML - MR, 18, size=11, color=C["muted"])
            y += 22
        for i, s in enumerate(specs):
            self.block(ML + i * (cw + GAP), y + GAP, cw, ch, **s)
        self.finish_chrome()

    def process(self, title, steps=(), tag=None, note=None, decor=None, **_):
        self.new_slide()
        self.decor(decor)
        top = self.content_top(self.title(title, tag)) + 10
        n = len(steps)
        arrow = 26
        cw = (W - ML - MR - arrow * (n - 1)) / max(n, 1)
        text_h = max((self._height([{"text": strip_marks(s.get("text", ""))}], B_FONT, 12, cw - 28, 1.2, False,
                                   None, 0) for s in steps), default=0)
        title_h = max((len(wrap(strip_marks(s["title"]), H_FONT, 14, cw - 28)) * 14 * 1.15 for s in steps), default=0)
        h = min(CONTENT_BOTTOM - top - (70 if note else 0), max(150, 42 + title_h + 12 + text_h + 18))
        for i, s in enumerate(steps):
            x = ML + i * (cw + arrow)
            color = s.get("color", "orange" if i == 0 else "white")
            fill, fg, acc = BLOCK[color]
            self.box(x, top, cw, h, fill=fill)
            self.text(f"{i + 1:02d}", x + 14, top + 14, cw - 28, 22, size=13, font=H_FONT_M,
                      color=fg if color != "white" else C["purple"], fit=False)
            self.text(s["title"], x + 14, top + 42, cw - 28, title_h + 2, size=14, font=H_FONT, color=fg,
                      spacing=1.05, fit=False)
            if s.get("text"):
                ty = top + 42 + title_h + 12
                self.text(s["text"], x + 14, ty, cw - 28, top + h - ty - 12, size=12, color=fg, accent=acc,
                          spacing=1.2)
            if i < n - 1:
                a = self.shape(MSO_SHAPE.RIGHT_ARROW, x + cw + 5, top + h / 2 - 8, arrow - 10, 16, fill=C["orange"])
                a.adjustments[0], a.adjustments[1] = 0.35, 0.6
        if note:
            self.block(ML, top + h + GAP, W - ML - MR, color="lilac", body=note, body_size=13)
        self.finish_chrome()

    def conclusions(self, title="Выводы", items=(), subtitle=None, decor="ring-right", **_):
        self.new_slide()
        self.decor(decor)
        lines = wrap(strip_marks(title), H_FONT, 36, 330)
        self.text(title, ML, 110, 330, len(lines) * 41 + 6, size=36, font=H_FONT, spacing=1.0, fit=False)
        if subtitle:
            self.text(subtitle, ML, 110 + len(lines) * 41 + 20, 330, 200, size=17, color=C["ink2"], spacing=1.25)
        x, w = 430, W - MR - 430
        n = max(1, len(items))
        gap = 10
        top, bottom = 80, CONTENT_BOTTOM
        weights = [max(1, len(wrap(strip_marks(t), B_FONT_M, 16, w - 36))) for t in items]
        unit = (bottom - top - gap * (n - 1)) / sum(weights)
        unit = min(unit, 44)
        y = top + (bottom - top - gap * (n - 1) - unit * sum(weights)) / 2
        for t, k in zip(items, weights):
            h = unit * k
            self.box(x, y, w, h, fill=C["lime"], radius=10, shadow=True)
            self.text(t, x + 18, y + 4, w - 36, h - 8, size=16, font=B_FONT_M, anchor="m", spacing=1.1,
                      min_size=12)
            y += h + gap
        self.finish_chrome()

    def end(self, title="Спасибо за внимание!", subtitle="Готов(а) ответить на вопросы", contacts=(),
            decor="end", **_):
        m = self.meta
        self.new_slide(chrome=False, logo=None)
        self.decor(decor)
        self.image(ASSETS / "brand/itmo-logo-black.png", ML, 34, w=84)
        lines = wrap(strip_marks(title), H_FONT, 44, 520)
        self.text(title, ML, 170, 520, len(lines) * 50 + 6, size=44, font=H_FONT, spacing=1.0, fit=False)
        y = 170 + len(lines) * 50 + 18
        if subtitle:
            self.pill(subtitle, ML, y, fill=C["purple"], color=C["white"], size=14)
        contacts = list(contacts) or [v for v in (m.get("author"), m.get("group")) if v]
        if contacts:
            self.text("\n".join(contacts), ML, 430, 500, 70, size=13, color=C["ink2"], spacing=1.35)
        self.finish_chrome()

    def save(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.prs.save(path)
        return path


def _highlight(code, language):
    """Returns per-line list of (text, hex) for dark-theme code."""
    palette = {"Keyword": "CC99FF", "Name.Function": "C3F168", "Name.Class": "C3F168", "Name.Builtin": "FFB347",
               "Literal.String": "C3F168", "Literal.Number": "FFB347", "Comment": "8C8C96", "Operator": "EDEDED",
               "Name.Decorator": "FFB347"}
    plain = "EDEDED"
    try:
        from pygments import lex
        from pygments.lexers import get_lexer_by_name, guess_lexer
        lexer = get_lexer_by_name(language) if language else guess_lexer(code)
        toks = list(lex(code, lexer))
    except Exception:
        toks = [(None, code)]
    lines, cur = [], []
    for ttype, val in toks:
        col = plain
        if ttype is not None:
            t = str(ttype).replace("Token.", "")
            for key, hexc in palette.items():
                if t.startswith(key):
                    col = hexc
        parts = val.split("\n")
        for k, part in enumerate(parts):
            if k:
                lines.append(cur)
                cur = []
            if part:
                cur.append((part, col))
    lines.append(cur)
    if lines and not lines[-1]:
        lines.pop()
    return lines


LAYOUTS = {"cover": "cover", "section": "section", "goal": "goal", "bullets": "bullets", "cards": "cards",
           "stats": "stats", "table": "table", "chart": "chart", "code": "code", "image": "image_slide",
           "diagram": "diagram", "process": "process", "conclusions": "conclusions", "end": "end"}


def build(spec, base_dir="."):
    deck = Deck(spec.get("meta", {}))
    for s in spec["slides"]:
        s = copy.deepcopy(s)
        layout = s.pop("layout")
        if layout in ("image", "diagram"):
            s["image"] = str((Path(base_dir) / s["image"]).resolve())
        getattr(deck, LAYOUTS[layout])(**s)
        if s.get("notes_text"):
            deck.slide.notes_slide.notes_text_frame.text = s["notes_text"]
    return deck


def export_pdf(pptx):
    out = Path(pptx).with_suffix(".pdf")
    subprocess.run([str(ROOT / "scripts/export_pdf.sh"), str(pptx), str(out)], check=True)
    return out


def preview(pdf, dpi=80):
    import pymupdf
    doc = pymupdf.open(pdf)
    outdir = Path(pdf).with_suffix("")
    outdir = outdir.parent / (outdir.name + "_preview")
    outdir.mkdir(exist_ok=True)
    paths = []
    for i, page in enumerate(doc):
        p = outdir / f"slide-{i + 1:02d}.png"
        page.get_pixmap(dpi=dpi).save(p)
        paths.append(p)
    fonts = sorted({f[3].split("+")[-1] for page in doc for f in page.get_fonts()})
    return outdir, fonts


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("spec")
    ap.add_argument("-o", "--out")
    ap.add_argument("--pdf", action="store_true", help="also export PDF (PowerPoint or LibreOffice)")
    ap.add_argument("--preview", action="store_true", help="render PNG previews from the PDF")
    a = ap.parse_args()
    spec_path = Path(a.spec)
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    deck = build(spec, spec_path.parent)
    out = deck.save(a.out or spec_path.with_suffix(".pptx"))
    print(out)
    for w_ in deck.warnings:
        print("WARNING", w_, file=sys.stderr)
    if a.pdf or a.preview:
        pdf = export_pdf(out)
        if a.preview:
            d, fonts = preview(pdf)
            print("preview:", d)
            bad = [f for f in fonts if re.match(r"(Calibri|Arial|Helvetica|Times|Aptos)", f)]
            if bad:
                print("WARNING fonts substituted in PDF:", ", ".join(bad),
                      "— run scripts/install_fonts.sh and restart PowerPoint", file=sys.stderr)


if __name__ == "__main__":
    main()
