"""Pruebas de la tarjeta del resumen diario, sin red."""

import hashlib
from datetime import date
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from laredaccion import xcard

FONTS = Path(__file__).resolve().parents[2] / "frontend" / "fonts"
DAY = date(2026, 12, 24)


DAYS = (
    [
        "España afronta tres semanas decisivas para la investidura de Feijóo "
        "y la formación del nuevo Gobierno.",
        "Muere Clint Eastwood a los 96 años, con reacciones y seguimiento de "
        "última hora del fallecimiento del actor",
        "La Audiencia Nacional absuelve a Ignacio González por la construcción "
        "del campo de golf del Canal",
        "La ciberamenaza de la IA ya está aquí, según los análisis sobre "
        "riesgos y seguridad digital",
        "El Gobierno desoyó las alertas del Centro Criptológico para evitar "
        "la ola de ciberataques",
        "El juez del ‘caso Plus Ultra’ desvela maniobras de Anticorrupción "
        "para quitarle el sumario",
    ],
    [
        "El Congreso aprueba la reforma fiscal con el rechazo de la oposición",
        "Los embalses de la cuenca del Tajo recuperan nivel tras las lluvias",
        "El Atlético remonta en el último minuto y pasa a octavos",
    ],
    [
        "Solo una noticia en un día tranquilo para probar la tarjeta",
    ],
)


def test_png_1080x1350_y_error_sin_titulares():
    for bullets in DAYS:
        data = xcard.daily_card(bullets, DAY, FONTS)
        assert data.startswith(b"\x89PNG")
        image = Image.open(BytesIO(data))
        assert image.size == (1080, 1350)
        assert image.mode == "RGB"

    with pytest.raises(ValueError):
        xcard.daily_card([], DAY, FONTS)


def test_falta_una_fuente_da_oserror(tmp_path):
    with pytest.raises(OSError):
        xcard.daily_card(["Una noticia"], DAY, tmp_path)


def test_titular_y_menores_largos_no_pasan_de_margenes_ni_del_pie():
    title = ("España afronta una negociación decisiva sobre el Gobierno " * 5)[:190]
    minor = ("Menor con un titular muy largo para comprobar el corte y las "
             "columnas del sumario " * 4)[:150]
    bullets = [title] + [f"{minor} {i}"[:150] for i in range(8)]

    layout = xcard._layout(bullets, DAY, FONTS)
    headline = [item for item in layout.texts if item.role == "headline"]
    minors = [item for item in layout.texts if item.role == "minor"]
    assert len(headline) > 1
    assert minors

    for item in layout.texts:
        if item.role == "headline":
            assert item.left >= 43.5
            assert item.right <= 1036.5
        else:
            assert item.left >= 63.5
            assert item.right <= 1016.5
        assert item.baseline <= 1287
    for item in minors:
        assert item.baseline <= 1200
    title_rule = next(rule for rule in layout.rules if rule.role == "title")
    assert max(item.baseline for item in headline) < title_rule.y0
    assert min(item.baseline for item in minors) > title_rule.y1


def test_columnas_maximo_seis_y_cuenta_de_noticias_mas():
    def bullets(minors):
        return ["Titular principal"] + [f"Menor {i}" for i in range(minors)]

    layout = xcard._layout(bullets(6), DAY, FONTS)
    minors = [item for item in layout.texts if item.role == "minor"]
    assert len(minors) == 6
    assert sum(item.x == 64 for item in minors) == 3
    assert sum(item.x == 568 for item in minors) == 3
    assert not any(item.role == "more" for item in layout.texts)

    layout = xcard._layout(bullets(5), DAY, FONTS)
    minors = [item for item in layout.texts if item.role == "minor"]
    assert sum(item.x == 64 for item in minors) == 3
    assert sum(item.x == 568 for item in minors) == 2

    layout = xcard._layout(bullets(8), DAY, FONTS)
    minors = [item for item in layout.texts if item.role == "minor"]
    assert len(minors) == 6
    more = next(item for item in layout.texts if item.role == "more")
    assert more.text == "Y 2 noticias más"

    layout = xcard._layout(bullets(7), DAY, FONTS)
    more = next(item for item in layout.texts if item.role == "more")
    assert more.text == "Y 1 noticia más"

    layout = xcard._layout(bullets(0), DAY, FONTS)
    assert not any(item.role == "minor" for item in layout.texts)
    assert not any(item.role == "more" for item in layout.texts)
    assert not any(rule.role == "column" for rule in layout.rules)


def test_caracter_de_latin_ext_usa_la_fuente_extendida():
    face = xcard._FontBook(FONTS).face("ss", 31, 600)
    assert face.supports("ł") is False
    runs = xcard._runs("Polonia łódź, Turquía ş", face)
    assert any(font is face.ext and "ł" in chunk for font, chunk in runs)
    assert any(font is face.ext and "ş" in chunk for font, chunk in runs)
    assert xcard._Face._signature(face.ext, "ł") != (
        xcard._Face._signature(face.ext, xcard._MISSING_GLYPH)
    )
    assert xcard._text_width("ł", face) > 0


def test_long_date_en_espanol_con_meses_extremos_y_dia_correcto():
    assert xcard.long_date(date(2026, 12, 24)) == (
        "jueves, 24 de diciembre de 2026"
    )
    assert xcard.long_date(date(2026, 1, 1)) == (
        "jueves, 1 de enero de 2026"
    )
    assert xcard.long_date(date(2026, 1, 31)) == (
        "sábado, 31 de enero de 2026"
    )
    assert xcard.long_date(date(2026, 12, 31)) == (
        "jueves, 31 de diciembre de 2026"
    )
    assert xcard.long_date(date(2026, 2, 1)) == (
        "domingo, 1 de febrero de 2026"
    )


def test_el_titular_espaciado_conserva_el_kerning():
    face = xcard._FontBook(FONTS).face("pf", 70)
    loose = sum(face.latin.getlength(char) for char in "AVAV")
    assert xcard._text_width("AVAV", face, -1) < loose - 3


def test_equilibrar_no_parte_palabras_ni_deja_una_sola_al_final():
    book = xcard._FontBook(FONTS)
    text = "Una extraordinariamente investigación"
    _, lines, _, _ = xcard._fit_headline(text, book)
    assert " ".join(lines) == text

    minor = "El PSOE pide prisión provisional para los cinco condenados por el caso Kitchen por riesgo de fuga"
    lines = xcard._wrap_minor(minor, book.face("ss", 31, 600))
    assert " ".join(lines) == minor
    assert " " in lines[-1]


def test_se_quita_el_punto_final_pero_no_los_suspensivos():
    assert xcard._clean_headline(" Una  noticia. ") == "Una noticia"
    assert xcard._clean_headline("Y entonces...") == "Y entonces..."


def test_daily_card_bytes_identicos_a_la_tarjeta_aprobada():
    bullets = [
        "España afronta tres semanas decisivas para la investidura de Feijóo "
        "y la formación del nuevo Gobierno.",
        "Muere Clint Eastwood a los 96 años, con reacciones y seguimiento de "
        "última hora del fallecimiento del actor",
        "La Audiencia Nacional absuelve a Ignacio González por la construcción "
        "del campo de golf del Canal",
        "El Gobierno desoyó las alertas del Centro Criptológico para evitar "
        "la ola de ciberataques",
        "Solo una noticia",
    ]
    data = xcard.daily_card(bullets, DAY, FONTS)
    assert hashlib.sha256(data).hexdigest() == (
        "93cc7e8c38addb2b498fbfe0ef40ee081f3e3bf0ca44e4038925249ec2990c15"
    )


def test_la_tilde_de_la_cabecera_va_en_rojo_y_el_resto_en_tinta():
    image = Image.open(BytesIO(xcard.daily_card(["Una noticia"], DAY, FONTS)))
    masthead = image.crop((0, 0, xcard.WIDTH, 170))
    red = [
        (x, y)
        for y in range(masthead.height)
        for x in range(masthead.width)
        if masthead.getpixel((x, y)) == xcard.RED
    ]
    assert red, "la tilde no está en rojo"
    # Una sola mancha pequeña sobre la «ó», en la mitad derecha del nombre.
    xs, ys = [x for x, _ in red], [y for _, y in red]
    assert min(xs) > xcard.CENTER_X
    assert max(xs) - min(xs) < 30
    assert max(ys) < 147 - 0.533 * 104
