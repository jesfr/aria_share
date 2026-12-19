"""Dessin des touches (144x144) et des zones du bandeau des molettes (176x112).

Chaque image est décrite par un tuple (nom, arguments...) : deux tuples égaux
donnent la même image, on ne redessine que quand il change.
"""
import base64
import io
import math
import os
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

SIZE = 144
DIAL_W, DIAL_H = 176, 112      # zone du bandeau d'un Mirabox N4
BG = (10, 16, 24, 255)
TRACK = (32, 42, 54, 255)
COLORS = {"text": (235, 240, 248, 255), "dim": (120, 135, 150, 255), "ok": (0, 232, 190, 255),
          "warn": (240, 180, 40, 255), "crit": (255, 70, 60, 255), "off": (70, 80, 92, 255),
          "blue": (80, 160, 255, 255), "green": (80, 220, 100, 255), "orange": (255, 140, 40, 255),
          "yellow": (245, 220, 60, 255), "red": (255, 70, 60, 255)}
_FONTS = (r"C:\Windows\Fonts\bahnschrift.ttf", r"C:\Windows\Fonts\segoeuib.ttf")


@lru_cache(maxsize=64)
def _font(size):
    for path in _FONTS:
        if os.path.exists(path):
            font = ImageFont.truetype(path, size)
            try:
                font.set_variation_by_name("SemiBold Condensed")
            except (OSError, ValueError, AttributeError):
                pass
            return font
    return ImageFont.load_default()


def _color(key):
    return COLORS.get(key, COLORS["off"])


def _text(d, x, y, text, size, color="text", width=SIZE - 10, anchor="mm"):
    text, size = str(text), max(11, int(size))
    while size > 12 and d.textlength(text, font=_font(size)) > width:
        size -= 1
    if d.textlength(text, font=_font(size)) > width:
        while text and d.textlength(text + "…", font=_font(size)) > width:
            text = text[:-1]
        text += "…"
    d.text((x, y), text, font=_font(size), fill=_color(color), anchor=anchor)


def wrap(text, size, width=SIZE - 14):
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    lines = []
    for part in str(text).split("\n"):
        line = ""
        for word in part.split():
            trial = (line + " " + word).strip()
            if line and probe.textlength(trial, font=_font(size)) > width:
                lines.append(line)
                line = word
            else:
                line = trial
        if line:
            lines.append(line)
    return lines


def _bar(d, x0, y, x1, pct, level, height=9):
    d.rounded_rectangle((x0, y, x1, y + height), height // 2, fill=TRACK)
    if pct is not None and pct > 0:
        end = x0 + max(height, (x1 - x0) * min(100, pct) / 100)
        d.rounded_rectangle((x0, y, end, y + height), height // 2, fill=_color(level))


def _arcs(d, box, faces, width):
    """faces : ((nom, niveau), ...) dans l'ordre du jeu."""
    spans = {"avant": (228, 312), "droit": (318, 402), "arrière": (48, 132), "gauche": (138, 222),
             "bulle": (0, 360)}
    if {n for n, _ in faces} == {"avant", "arrière"}:
        spans = {"avant": (183, 357), "arrière": (3, 177)}
    if not faces:
        d.arc(box, 0, 360, fill=_color("off"), width=width - 2)
    for name, level in faces:
        d.arc(box, *spans[name], fill=_color(level), width=width)


def _ship(d, cx, cy, s):
    pts = [(0, -32), (12, 0), (28, 16), (12, 14), (8, 26), (-8, 26), (-12, 14), (-28, 16), (-12, 0)]
    d.polygon([(cx + x * s, cy + y * s) for x, y in pts], fill=(70, 86, 104, 255))


# --- corps réutilisés par les touches et les molettes ------------------------
# box = (x0, y0, x1, y1) : la place disponible, carrée (touche) ou large (molette)

def _body_value(d, box, label, text, level, pct):
    x0, y0, x1, y1 = box
    cx, w, h = (x0 + x1) / 2, x1 - x0, y1 - y0
    bar = pct is not None
    _text(d, cx, y0 + h * (0.34 if bar else 0.4), text or "—", h * 0.44,
          "text" if text else "dim", w - 4)
    _text(d, cx, y0 + h * (0.68 if bar else 0.78), label, max(15, h * 0.18), "dim", w - 4)
    if bar:
        _bar(d, x0 + 8, y1 - 10, x1 - 8, pct, level)


def _body_arc(d, box, label, text, level, pct):
    x0, y0, x1, y1 = box
    cx = (x0 + x1) / 2
    r = min(x1 - x0, y1 - y0 - 16) / 2 - 1
    cy = y0 + r + 2
    ring = (cx - r, cy - r, cx + r, cy + r)
    thick = max(7, int(r / 5))
    d.arc(ring, 135, 405, fill=TRACK, width=thick)
    if pct:
        d.arc(ring, 135, 135 + 270 * min(100, pct) / 100, fill=_color(level), width=thick)
    _text(d, cx, cy, text or "—", r * 0.62, "text" if text else "dim", r * 2 - thick * 2)
    _text(d, cx, y1 - 8, label, 16, "dim", x1 - x0)


def _body_rows(d, box, rows):
    """rows : ((étiquette, texte, niveau, %), ...)"""
    x0, y0, x1, y1 = box
    wide = x1 - x0 > (y1 - y0) * 1.4
    columns = 2 if wide and len(rows) > 4 else 1
    per_column = -(-len(rows) // columns) or 1
    step = (y1 - y0) / per_column
    cell = (x1 - x0) / columns
    for i, (label, text, level, pct) in enumerate(rows):
        left = x0 + (i // per_column) * cell + 2
        right = left + cell - 6
        y = y0 + (i % per_column) * step
        value_color = level if pct is None and level in COLORS else "text"
        if wide:                       # tout sur une ligne
            mid = y + step / 2
            size = min(19, step - 3)
            label_w = 34 if columns == 2 else 54
            value_w = cell - label_w - 8 if columns == 2 or pct is None else 46
            _text(d, left, mid, label, size - 2, "dim", label_w, "lm")
            _text(d, right, mid, text or "—", size, value_color, value_w, "rm")
            if pct is not None and columns == 1:
                _bar(d, int(left + 58), int(mid - 3), int(right - 50), pct, level, 7)
        else:
            _text(d, left + 2, y + 10, label, 17, "dim", 74, "lm")
            _text(d, right, y + 10, text or "—", 19, value_color, 64, "rm")
            if pct is not None:
                _bar(d, int(left + 2), int(y + 21), int(right), pct, level, 6)


def _body_lines(d, box, lines):
    """lines : ((texte, couleur, taille), ...), centrées, réduites si besoin."""
    x0, y0, x1, y1 = box
    total = sum(size + 5 for _, _, size in lines) or 1
    scale = min(1.0, (y1 - y0) / total)
    y = y0 + max(0, (y1 - y0 - total * scale) / 2)
    for text, color, size in lines:
        h = (size + 5) * scale
        _text(d, (x0 + x1) / 2, y + h / 2, text, size * scale, color, x1 - x0 - 4)
        y += h


def _body_shields(d, box, faces, average, bottom):
    x0, y0, x1, y1 = box
    wide = x1 - x0 > (y1 - y0) * 1.4
    r = min(x1 - x0, y1 - y0 - (0 if wide else 18)) / 2 - 2
    cx = x0 + r + 6 if wide else (x0 + x1) / 2
    cy = y0 + r + 2
    _arcs(d, (cx - r, cy - r, cx + r, cy + r), faces, max(7, int(r / 5)))
    _ship(d, cx, cy - r * 0.12, r / 70)
    if wide:
        left = cx + r + 8
        mid, room = (left + x1) / 2, x1 - left
        _text(d, mid, cy - (12 if bottom else 0), average or "—", 34, "text" if average else "dim", room)
        if bottom:
            _text(d, mid, cy + 22, bottom, 17, "dim", room)
    else:
        _text(d, cx, cy + r * 0.42, average or "—", 22, "text" if average else "dim", r * 2 - 12)
        if bottom:
            _text(d, cx, y1 - 9, bottom, 18, "dim", x1 - x0)


def _body_compass(d, box, heading):
    x0, y0, x1, y1 = box
    cx = (x0 + x1) / 2
    r = min(x1 - x0, y1 - y0) / 2 - 3
    cy = (y0 + y1) / 2 + 1
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=TRACK, width=4)
    for angle, name in ((0, "N"), (90, "E"), (180, "S"), (270, "O")):
        a = math.radians(angle - (heading or 0) - 90)
        _text(d, cx + math.cos(a) * (r - 12), cy + math.sin(a) * (r - 12), name, 15,
              "crit" if name == "N" else "dim")
    d.polygon([(cx, cy - r + 4), (cx - 5, cy - r - 4), (cx + 5, cy - r - 4)], fill=_color("ok"))
    _text(d, cx, cy, "—" if heading is None else f"{round(heading) % 360:03d}°", r * 0.45, width=r * 1.3)


def _body_trace(d, box, values, text, unit, window):
    x0, y0, x1, y1 = box
    cx, h = (x0 + x1) / 2, y1 - y0
    _text(d, cx, y0 + h * 0.13, f"{text} {unit}".strip(), h * 0.26, width=x1 - x0)
    top, bottom = y0 + h * 0.28, y1 - 16
    d.rectangle((x0 + 6, top, x1 - 6, bottom), outline=TRACK)
    if len(values) > 1:
        high = max(values) or 1
        width = x1 - x0 - 12
        d.line([(x0 + 6 + width * i / (len(values) - 1), bottom - (bottom - top - 2) * v / high)
                for i, v in enumerate(values)], fill=_color("ok"), width=3)
    _text(d, cx, y1 - 7, window, 14, "dim", x1 - x0)


def _crime_color(crime):
    return "off" if crime is None else "green" if crime == 0 else "yellow" if crime == 1 \
        else "orange" if crime == 2 else "red"


def _body_emblem(d, box, crime, name, armistice):
    x0, y0, x1, y1 = box
    wide = x1 - x0 > (y1 - y0) * 1.4
    color = _crime_color(crime)
    r = (y1 - y0) / 2 - 3 if wide else (y1 - y0 - 30) / 2
    cx = x0 + r + 10 if wide else (x0 + x1) / 2
    cy = y0 + r + 3
    d.polygon([(cx, cy - r), (cx + r, cy - r * .55), (cx + r * .8, cy + r * .45), (cx, cy + r),
               (cx - r * .8, cy + r * .45), (cx - r, cy - r * .55)], outline=_color(color), width=5)
    _text(d, cx, cy - 2, "—" if crime is None else f"CS{crime}", r * 0.6, color, r * 1.6)
    if wide:
        left = cx + r + 6
        mid, room = (left + x1) / 2, x1 - left
        if name:
            _text(d, mid, cy - (13 if armistice else 0), name, 20, "text", room)
        if armistice:
            _text(d, mid, cy + (13 if name else 0), "ARMISTICE", 17, "blue", room)
        return
    if name:
        _text(d, cx, cy + r + 14, name, 19, width=x1 - x0)
    if armistice:
        d.ellipse((x1 - 34, y0, x1 - 6, y0 + 28), fill=_color("blue"))
        _text(d, x1 - 20, y0 + 14, "A", 20)


def _body_ladder(d, box, crime):
    x0, y0, x1, y1 = box
    step = (y1 - y0) / 6
    for i in range(6):
        level = 5 - i
        color = _crime_color(level) if crime is not None and level <= crime else "off"
        y = y0 + i * step
        d.rounded_rectangle((x0 + 34, y + 1, x1 - 34, y + step - 1), 3, fill=_color(color))
        _text(d, x0 + 20, y + step / 2, str(level), min(16, step), "dim")


_BODIES = {"value": _body_value, "arc": _body_arc, "rows": _body_rows, "lines": _body_lines,
           "shields": _body_shields, "compass": _body_compass, "trace": _body_trace,
           "emblem": _body_emblem, "ladder": _body_ladder}


def body(d, box, part):
    _BODIES[part[0]](d, box, *part[1:])


class Icons:
    """Icônes copiées depuis le StarDeck installé ; texte si absentes."""

    def __init__(self, folder):
        self.folder = folder

    @lru_cache(maxsize=256)
    def load(self, group, name):
        path = os.path.join(self.folder, group, name + ".png")
        if not os.path.exists(path):
            return None
        with Image.open(path) as img:
            return img.convert("RGBA").resize((SIZE, SIZE))


def draw(spec, icons):
    kind = spec[0]
    if kind == "badge":
        img = draw(spec[1], icons).copy()
        d = ImageDraw.Draw(img)
        d.rectangle((0, 0, img.width, 28), fill=(20, 6, 8, 240))
        left = 4
        if spec[3] == "crit":       # triangle d'avertissement
            d.polygon([(14, 4), (25, 24), (3, 24)], fill=_color("warn"))
            d.rectangle((13, 10, 15, 17), fill=BG)
            d.rectangle((13, 19, 15, 21), fill=BG)
            left = 28
        _text(d, (left + img.width - 4) / 2, 14, spec[2], 19, spec[3], img.width - left - 6)
        return img
    if kind == "dim":
        img = draw(spec[1], icons)
        return Image.blend(img, Image.new("RGBA", img.size, BG), 0.6)
    if kind == "wide":            # image de touche posée sur une zone de molette
        img = Image.new("RGBA", (DIAL_W, DIAL_H), BG)
        key = draw(spec[1], icons).resize((DIAL_H, DIAL_H))
        img.alpha_composite(key, ((DIAL_W - DIAL_H) // 2, 0))
        return img
    if kind == "icon":
        _, group, name, fallback = spec
        img = icons.load(group, name)
        if img is not None:
            return img
        text = tuple((t, "text", 24) for t in wrap(fallback, 24)[:4])
        return draw(("card", "", (("lines", text),)), icons)
    if kind == "dial":            # ("dial", onglet, rang, nombre, corps, alerte)
        _, title, index, count, part, alert = spec
        img = Image.new("RGBA", (DIAL_W, DIAL_H), BG)
        d = ImageDraw.Draw(img)
        _text(d, 6, 11, title, 17, "crit" if alert else "ok", DIAL_W - 16 - count * 10, "lm")
        for i in range(count):
            x = DIAL_W - 9 - (count - 1 - i) * 10
            d.ellipse((x - 3, 8, x + 3, 14), fill=_color("text" if i == index else "off"))
        d.line((4, 21, DIAL_W - 4, 21), fill=_color("crit") if alert else TRACK, width=2)
        body(d, (4, 24, DIAL_W - 4, DIAL_H - 2), part)
        return img
    # ("card", titre, (corps,), niveau du liseré)
    _, title, parts = spec[:3]
    img = Image.new("RGBA", (SIZE, SIZE), BG)
    d = ImageDraw.Draw(img)
    top = 4
    if title:
        _text(d, SIZE / 2, 16, title, 19, "dim")
        top = 32
    if len(spec) > 3 and spec[3]:
        d.rectangle((0, 0, SIZE, 4), fill=_color(spec[3]))
    for part in parts:
        body(d, (0, top, SIZE, SIZE - 4), part)
    return img


def data_uri(img):
    out = io.BytesIO()
    img.save(out, "PNG")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode("ascii")
