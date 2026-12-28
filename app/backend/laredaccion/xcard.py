"""Tarjeta del resumen diario para X, dibujada con Pillow.

Se dibuja sin IA y sin red, con las fuentes de `frontend/fonts` y las medidas
de la maqueta 1 (primera página). Expone `daily_card` y `long_date`; el resto
son piezas internas de composición y dibujo.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Sequence

from PIL import Image, ImageDraw, ImageFont

WIDTH = 1080
HEIGHT = 1350
MARGIN = 64
RIGHT = WIDTH - MARGIN
TITLE_MAX_WIDTH = 992
COLUMN_WIDTH = 448
COLUMN_X = (MARGIN, 568)
CENTER_X = 540

PAPER = (247, 244, 238)
INK = (28, 26, 23)
GRAY = (85, 80, 72)
RED = (158, 27, 31)
BORDER = (220, 213, 200)
# Entre la letra (0,533 em) y la tilde (0,599 em) de la «ó» de Playfair Display 900.
ACCENT_BOTTOM_EM = 0.565

_WEEKDAYS = (
    "lunes",
    "martes",
    "miércoles",
    "jueves",
    "viernes",
    "sábado",
    "domingo",
)
_MONTHS = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)
_FONT_FILES = {
    "pf": (
        "playfair-display-900-latin.woff2",
        "playfair-display-900-latin-ext.woff2",
    ),
    "ss": (
        "source-serif-4-latin.woff2",
        "source-serif-4-latin-ext.woff2",
    ),
    "ssi": (
        "source-serif-4-italic-latin.woff2",
        "source-serif-4-italic-latin-ext.woff2",
    ),
}
_MISSING_GLYPH = "\u0378"
_TITLE_MIN_SIZE = 46
_TITLE_MAX_SIZE = 70
_TITLE_MAX_LINES = 5
_TITLE_TRACKING_EM = -0.015
_MINOR_MAX = 6
_MINOR_LINE_HEIGHT = 39
_MINOR_GAP = 26
_MINOR_FIRST_OFFSET = 60
_COLUMN_RULE_OFFSET = 30
_COLUMN_BOTTOM = 1228
_MINOR_LAST_BASE_LIMIT = 1200


def long_date(day: date) -> str:
    """Fecha larga en español, con los nombres del módulo (sin locale)."""
    return (
        f"{_WEEKDAYS[day.weekday()]}, {day.day} de "
        f"{_MONTHS[day.month - 1]} de {day.year}"
    )


class _Face:
    """Fuente latina con su respaldo `latin-ext`, por tramos."""

    def __init__(
        self,
        latin: ImageFont.FreeTypeFont,
        ext: ImageFont.FreeTypeFont,
    ) -> None:
        self.latin = latin
        self.ext = ext
        self._supported: dict[str, bool] = {}
        self._notdef_latin = self._signature(latin, _MISSING_GLYPH)

    @staticmethod
    def _signature(font: ImageFont.FreeTypeFont, char: str):
        mask = font.getmask(char)
        return mask.size, bytes(mask)

    def supports(self, char: str) -> bool:
        if char.isspace():
            return True
        known = self._supported.get(char)
        if known is not None:
            return known
        supported = self._signature(self.latin, char) != self._notdef_latin
        self._supported[char] = supported
        return supported

    def font_for(self, char: str) -> ImageFont.FreeTypeFont:
        return self.latin if self.supports(char) else self.ext


class _FontBook:
    """Carga familias de `frontend/fonts` aplicando sus ejes variables."""

    def __init__(self, fonts_dir: Path) -> None:
        directory = Path(fonts_dir)
        self._paths: dict[str, tuple[Path, Path]] = {}
        for family, (latin_name, ext_name) in _FONT_FILES.items():
            latin = directory / latin_name
            ext = directory / ext_name
            for path in (latin, ext):
                if not path.is_file():
                    raise OSError(f"Falta la fuente {path}")
            self._paths[family] = (latin, ext)
        self._faces: dict[tuple[str, int, int | None], _Face] = {}

    def face(
        self,
        family: str,
        size: int,
        weight: int | None = None,
    ) -> _Face:
        key = (family, size, weight)
        cached = self._faces.get(key)
        if cached is not None:
            return cached
        latin_path, ext_path = self._paths[family]
        latin = ImageFont.truetype(
            str(latin_path),
            size,
            layout_engine=ImageFont.Layout.RAQM,
        )
        ext = ImageFont.truetype(
            str(ext_path),
            size,
            layout_engine=ImageFont.Layout.RAQM,
        )
        optical = min(60, size)
        if family == "ss":
            axes = [weight if weight is not None else 400, optical]
            latin.set_variation_by_axes(axes)
            ext.set_variation_by_axes(axes)
        elif family == "ssi":
            axes = [optical]
            latin.set_variation_by_axes(axes)
            ext.set_variation_by_axes(axes)
        face = _Face(latin, ext)
        self._faces[key] = face
        return face


def _runs(text: str, face: _Face):
    """Tramos de texto con la fuente adecuada (latina o `latin-ext`)."""
    runs: list[tuple[ImageFont.FreeTypeFont, str]] = []
    for char in text:
        font = face.font_for(char)
        if runs and runs[-1][0] is font:
            runs[-1] = (font, runs[-1][1] + char)
        else:
            runs.append((font, char))
    return runs


def _tracked_chars(
    chunk: str, font: ImageFont.FreeTypeFont, tracking: float
) -> list[tuple[str, float]]:
    """Cada letra y su avance con espaciado, sin perder el kerning del par."""
    advances = []
    for index, char in enumerate(chunk):
        following = chunk[index + 1 : index + 2]
        pair = font.getlength(char + following, features=["-liga"])
        advances.append(
            (char, pair - font.getlength(following) + tracking)
        )
    return advances


def _text_width(text: str, face: _Face, tracking: float = 0.0) -> float:
    if not text:
        return 0.0
    if tracking == 0:
        return sum(font.getlength(chunk) for font, chunk in _runs(text, face))
    total = sum(
        advance
        for font, chunk in _runs(text, face)
        for _, advance in _tracked_chars(chunk, font, tracking)
    )
    return total - tracking


def _draw_text(
    draw: ImageDraw.ImageDraw,
    x: float,
    baseline: float,
    text: str,
    face: _Face,
    fill: tuple[int, int, int],
    tracking: float = 0.0,
    anchor: str = "ls",
) -> None:
    width = _text_width(text, face, tracking)
    if anchor == "ms":
        x -= width / 2
    elif anchor == "rs":
        x -= width
    elif anchor != "ls":
        raise ValueError(f"Ancla de texto no soportada: {anchor}")
    cursor = x
    runs = _runs(text, face)
    if tracking == 0:
        for font, chunk in runs:
            draw.text((cursor, baseline), chunk, font=font, fill=fill, anchor="ls")
            cursor += font.getlength(chunk)
    else:
        for font, chunk in runs:
            for char, advance in _tracked_chars(chunk, font, tracking):
                draw.text(
                    (cursor, baseline), char, font=font, fill=fill, anchor="ls"
                )
                cursor += advance


def _redden_accent(
    image: Image.Image, x: float, baseline: float, face: _Face, tracking: float
) -> None:
    """Pinta en rojo la tilde de la cabecera, como en el logotipo."""
    font = face.font_for("ó")
    left = x + _text_width("La Redacci", face, tracking) + tracking
    mask = Image.new("L", image.size, 0)
    ImageDraw.Draw(mask).text((left, baseline), "ó", font=font, fill=255, anchor="ls")
    letter_top = round(baseline - ACCENT_BOTTOM_EM * font.size)
    mask.paste(0, (0, letter_top, image.width, image.height))
    image.paste(RED, (0, 0), mask)


@dataclass(frozen=True)
class _TextItem:
    role: str
    text: str
    face: _Face
    x: float
    baseline: float
    anchor: str
    fill: tuple[int, int, int]
    tracking: float
    width: float

    @property
    def left(self) -> float:
        if self.anchor == "ms":
            return self.x - self.width / 2
        if self.anchor == "rs":
            return self.x - self.width
        return self.x

    @property
    def right(self) -> float:
        return self.left + self.width


@dataclass(frozen=True)
class _Rule:
    role: str
    x0: float
    y0: float
    x1: float
    y1: float
    fill: tuple[int, int, int]


@dataclass(frozen=True)
class _CardLayout:
    texts: list[_TextItem]
    rules: list[_Rule]


def _clean_headline(text: str) -> str:
    cleaned = " ".join(str(text).split())
    if cleaned.endswith(".") and not cleaned.endswith(".."):
        cleaned = cleaned[:-1].rstrip()
    return cleaned


def _split_long_word(
    word: str,
    face: _Face,
    max_width: float,
    tracking: float,
) -> list[str]:
    chunks: list[str] = []
    buffer = ""
    for char in word:
        candidate = buffer + char
        if buffer and _text_width(candidate, face, tracking) > max_width:
            chunks.append(buffer)
            buffer = char
        else:
            buffer = candidate
    if buffer:
        chunks.append(buffer)
    return chunks


def _wrap(
    text: str,
    face: _Face,
    max_width: float,
    tracking: float = 0.0,
) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current = ""
    for word in words:
        if _text_width(word, face, tracking) <= max_width:
            candidate = f"{current} {word}" if current else word
            if _text_width(candidate, face, tracking) <= max_width:
                current = candidate
            else:
                if current:
                    lines.append(current)
                current = word
        else:
            if current:
                lines.append(current)
                current = ""
            chunks = _split_long_word(word, face, max_width, tracking)
            lines.extend(chunks[:-1])
            current = chunks[-1]
    if current:
        lines.append(current)
    return lines


def _fit_headline(text: str, book: _FontBook):
    """Mayor tamaño que cabe en las líneas previstas, con líneas equilibradas."""
    for size in range(_TITLE_MAX_SIZE, _TITLE_MIN_SIZE - 1, -2):
        face = book.face("pf", size)
        tracking = _TITLE_TRACKING_EM * size
        lines = _wrap(text, face, TITLE_MAX_WIDTH, tracking)
        if len(lines) <= _TITLE_MAX_LINES:
            break
    return face, _balance(lines, face, TITLE_MAX_WIDTH, tracking), size, tracking


def _balance(
    lines: list[str], face: _Face, max_width: float, tracking: float = 0.0
) -> list[str]:
    """Iguala el largo de las líneas sin cambiar cuántas son ni partir palabras."""
    text = " ".join(lines)
    widest = max(_text_width(word, face, tracking) for word in text.split())
    low = min(widest, max_width)
    high = float(max_width)
    while high - low > 1:
        mid = (low + high) / 2
        if len(_wrap(text, face, mid, tracking)) <= len(lines):
            high = mid
        else:
            low = mid
    return _wrap(text, face, high, tracking)


def _wrap_minor(text: str, face: _Face) -> list[str]:
    """Líneas de un titular menor, sin dejar una palabra sola al final."""
    lines = _wrap(text, face, COLUMN_WIDTH)
    if len(lines) > 1 and " " not in lines[-1]:
        return _balance(lines, face, COLUMN_WIDTH)
    return lines


def _column_extent(groups: list[list[str]]) -> float:
    if not groups:
        return 0.0
    return (
        sum((len(lines) - 1) * _MINOR_LINE_HEIGHT for lines in groups)
        + (len(groups) - 1) * (_MINOR_LINE_HEIGHT + _MINOR_GAP)
    )


def _best_split(
    groups: list[list[str]],
) -> tuple[list[list[str]], list[list[str]]]:
    best_k = len(groups)
    best_max = float("inf")
    for k in range(len(groups) + 1):
        left = groups[:k]
        right = groups[k:]
        tallest = max(_column_extent(left), _column_extent(right))
        if tallest < best_max - 1e-9 or (
            abs(tallest - best_max) <= 1e-9 and k > best_k
        ):
            best_k = k
            best_max = tallest
    return groups[:best_k], groups[best_k:]


def _item(
    role: str,
    text: str,
    face: _Face,
    x: float,
    baseline: float,
    anchor: str,
    fill: tuple[int, int, int],
    tracking: float = 0.0,
) -> _TextItem:
    width = _text_width(text, face, tracking)
    return _TextItem(role, text, face, x, baseline, anchor, fill, tracking, width)


def _header(day: date, book: _FontBook) -> _CardLayout:
    """Cabecera, fecha y sección, con sus dos filetes."""
    day_text = long_date(day)
    day_text = day_text[0].upper() + day_text[1:]
    return _CardLayout(
        texts=[
            _item("masthead", "La Redacción", book.face("pf", 104),
                  CENTER_X, 147, "ms", INK, -2),
            _item("date", day_text, book.face("ss", 27, 400),
                  MARGIN, 227, "ls", INK),
            _item("section", "Resumen del día", book.face("ss", 27, 700),
                  RIGHT, 227, "rs", RED),
        ],
        rules=[
            _Rule("top", MARGIN, 182, RIGHT, 186, INK),
            _Rule("header", MARGIN, 250, RIGHT, 251, INK),
        ],
    )


def _headline(text: str, book: _FontBook) -> tuple[_CardLayout, float]:
    """Titular principal y altura del filete que lo cierra."""
    face, lines, size, tracking = _fit_headline(text, book)
    baseline = 251 + 38 + size
    texts = []
    for line in lines:
        texts.append(
            _item("headline", line, face, CENTER_X, baseline, "ms", INK, tracking)
        )
        baseline += size * 1.1
    rule_y = texts[-1].baseline + 50
    rule = _Rule("title", MARGIN, rule_y, RIGHT, rule_y + 1, INK)
    return _CardLayout(texts, [rule]), rule_y


def _columns(
    minors: Sequence[str], rule_y: float, book: _FontBook
) -> tuple[_CardLayout, int]:
    """Titulares menores en dos columnas y cuántos han cabido."""
    face = book.face("ss", 31, 600)
    first_base = rule_y + _MINOR_FIRST_OFFSET
    groups = [_wrap_minor(text, face) for text in minors[:_MINOR_MAX]]
    while groups:
        columns = _best_split(groups)
        tallest = max(_column_extent(column) for column in columns)
        if first_base + tallest <= _MINOR_LAST_BASE_LIMIT:
            break
        groups.pop()
    if not groups:
        return _CardLayout([], []), 0
    texts = []
    for column, x in zip(columns, COLUMN_X):
        baseline = first_base
        for lines in column:
            for line in lines:
                texts.append(_item("minor", line, face, x, baseline, "ls", INK))
                baseline += _MINOR_LINE_HEIGHT
            baseline += _MINOR_GAP
    rule = _Rule("column", CENTER_X, rule_y + _COLUMN_RULE_OFFSET,
                 CENTER_X, _COLUMN_BOTTOM, BORDER)
    return _CardLayout(texts, [rule]), len(groups)


def _footer(hidden: int, book: _FontBook) -> _CardLayout:
    """Pie con la dirección y cuántas noticias quedan fuera."""
    texts = [
        _item("url", "laredaccion.org.es", book.face("ss", 34, 700),
              RIGHT, 1287, "rs", RED)
    ]
    if hidden > 0:
        noun = "noticia" if hidden == 1 else "noticias"
        texts.append(
            _item("more", f"Y {hidden} {noun} más", book.face("ssi", 29),
                  MARGIN, 1287, "ls", GRAY)
        )
    rule = _Rule("footer", MARGIN, _COLUMN_BOTTOM, RIGHT, _COLUMN_BOTTOM + 1, INK)
    return _CardLayout(texts, [rule])


def _layout(bullets: Sequence[str], day: date, fonts_dir: Path) -> _CardLayout:
    """Compone la tarjeta entera: qué se pinta y dónde."""
    if not bullets:
        raise ValueError("El resumen no tiene titulares")
    book = _FontBook(fonts_dir)
    cleaned = [_clean_headline(bullet) for bullet in bullets]
    headline, rule_y = _headline(cleaned[0], book)
    minors = cleaned[1:]
    columns, shown = _columns(minors, rule_y, book)
    footer = _footer(len(minors) - shown, book)
    parts = (_header(day, book), headline, columns, footer)
    return _CardLayout(
        texts=[item for part in parts for item in part.texts],
        rules=[rule for part in parts for rule in part.rules],
    )


def daily_card(bullets: Sequence[str], day: date, fonts_dir: Path) -> bytes:
    """PNG RGB de 1080 × 1350 con la primera página del día."""
    layout = _layout(bullets, day, fonts_dir)
    image = Image.new("RGB", (WIDTH, HEIGHT), PAPER)
    draw = ImageDraw.Draw(image)
    for rule in layout.rules:
        draw.rectangle(
            (rule.x0, rule.y0, rule.x1, rule.y1),
            fill=rule.fill,
        )
    for item in layout.texts:
        _draw_text(
            draw,
            item.x,
            item.baseline,
            item.text,
            item.face,
            item.fill,
            item.tracking,
            item.anchor,
        )
        if item.role == "masthead":
            _redden_accent(image, item.x - item.width / 2, item.baseline, item.face, item.tracking)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()
