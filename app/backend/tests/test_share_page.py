"""Pruebas de la tarjeta para redes y del render de la página, sin red."""

import html

import pytest

from laredaccion import share_page
from laredaccion.share_page import Card

PUBLIC = "https://www.laredaccion.org.es"
INDEX = """<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <title>La Redacción</title>
  <link rel="manifest" href="manifest.webmanifest">
  <link rel="stylesheet" href="css/app.css">
  <link rel="icon" href="/favicon.ico">
  <script type="module" src="js/app.js"></script>
</head>
<body>
  <a class="skip" href="#main">Saltar</a>
  <a href="https://example.com/externo">Externo</a>
</body>
</html>
"""


def _payload(**extra):
    payload = {
        "id": 42,
        "title": "Titular del medio",
        "summary": "Entradilla del medio",
        "photos": [{"url": "https://img.example/foto.jpg"}],
        "lead": {"title": "Titular del lead", "summary": "Resumen del lead"},
        "generated_title": None,
        "redaccion": None,
    }
    payload.update(extra)
    return payload


def test_story_card_usa_redaccion_propia_como_la_ficha():
    payload = _payload(
        redaccion={
            "headline": "Titular redactado",
            "standfirst": "Entradilla redactada",
            "paragraphs": ["Párrafo"],
        }
    )

    card = share_page.story_card(payload, PUBLIC)

    assert card == Card(
        title="Titular redactado",
        description="Entradilla redactada",
        url=f"{PUBLIC}/historia/42",
        image="https://img.example/foto.jpg",
        kind="article",
    )


def test_story_card_cae_a_titular_generado_y_luego_al_del_medio():
    generated = _payload(
        generated_title={"text": "Titular de la IA"},
        summary=None,
        lead={"title": "Titular del lead", "summary": "Resumen del lead"},
    )
    assert share_page.story_card(generated, PUBLIC).title == "Titular de la IA"
    assert share_page.story_card(generated, PUBLIC).description == "Resumen del lead"

    plain = _payload(generated_title={"text": "  "}, summary=None, lead=None)
    card = share_page.story_card(plain, PUBLIC)
    assert card.title == "Titular del medio"
    assert card.description == "Las noticias del día, en todos los medios"


def test_story_card_sin_foto_usa_la_imagen_de_la_casa():
    card = share_page.story_card(_payload(photos=[]), PUBLIC)

    assert card.image == f"{PUBLIC}/icons/compartir.png"
    assert share_page.story_card(_payload(photos=None), PUBLIC).image == (
        f"{PUBLIC}/icons/compartir.png"
    )


def test_story_card_colapsa_espacios_y_corta_la_descripcion_por_palabra():
    long_summary = "  " + " ".join(["palabra"] * 40) + "  "

    card = share_page.story_card(_payload(summary=long_summary), PUBLIC)

    assert "\n" not in card.description
    assert "  " not in card.description
    assert card.description.endswith("…")
    assert len(card.description) <= 201
    assert card.description[:-1] == " ".join(["palabra"] * 25)
    assert share_page.story_card(_payload(summary="  Corta   entradilla "), PUBLIC).description == "Corta entradilla"


def test_site_card_es_la_tarjeta_general():
    assert share_page.site_card(PUBLIC + "/") == Card(
        title="La Redacción",
        description="Las noticias del día, en todos los medios",
        url=f"{PUBLIC}/",
        image=f"{PUBLIC}/icons/compartir.png",
        kind="website",
    )


def test_render_pone_titulo_metadatos_y_convierte_enlaces_relativos():
    card = share_page.story_card(_payload(), PUBLIC)

    page = share_page.render(INDEX, card)

    assert f"<title>Titular del medio — La Redacción</title>" in page
    assert f'<meta name="description" content="Entradilla del medio">' in page
    assert f'<link rel="canonical" href="{PUBLIC}/historia/42">' in page
    assert '<meta property="og:site_name" content="La Redacción">' in page
    assert '<meta property="og:locale" content="es_ES">' in page
    assert '<meta property="og:type" content="article">' in page
    assert '<meta property="og:title" content="Titular del medio">' in page
    assert '<meta property="og:description" content="Entradilla del medio">' in page
    assert f'<meta property="og:url" content="{PUBLIC}/historia/42">' in page
    assert '<meta property="og:image" content="https://img.example/foto.jpg">' in page
    assert "og:image:width" not in page
    assert "og:image:height" not in page
    assert '<meta name="twitter:card" content="summary_large_image">' in page
    assert '<meta name="twitter:title" content="Titular del medio">' in page
    assert '<meta name="twitter:description" content="Entradilla del medio">' in page
    assert '<meta name="twitter:image" content="https://img.example/foto.jpg">' in page
    assert 'href="/manifest.webmanifest"' in page
    assert 'href="/css/app.css"' in page
    assert 'src="/js/app.js"' in page
    assert 'href="/favicon.ico"' in page
    assert 'href="#main"' in page
    assert 'href="https://example.com/externo"' in page
    assert "<base" not in page


def test_render_general_usa_imagen_de_casa_y_sus_dimensiones():
    page = share_page.render(INDEX, share_page.site_card(PUBLIC))

    assert "<title>La Redacción</title>" in page
    assert '<meta property="og:type" content="website">' in page
    assert f'<meta property="og:url" content="{PUBLIC}/">' in page
    assert f'<meta property="og:image" content="{PUBLIC}/icons/compartir.png">' in page
    assert '<meta property="og:image:width" content="1200">' in page
    assert '<meta property="og:image:height" content="630">' in page
    assert f'<link rel="canonical" href="{PUBLIC}/">' in page


def test_render_escapa_todo_y_no_interpreta_barras_ni_ampersands():
    title = 'Titular con "comillas", <b>etiqueta</b>, & y \\1'
    description = 'Entradilla con "comillas" & <script>alert(1)</script> \\1'
    card = Card(
        title=title,
        description=description,
        url=f"{PUBLIC}/historia/7?x=1&y=2",
        image="https://img.example/foto.jpg?a=1&b=2",
        kind="article",
    )

    page = share_page.render(INDEX, card)

    escaped_title = html.escape(title, quote=True)
    escaped_description = html.escape(description, quote=True)
    assert f"<title>{escaped_title} — La Redacción</title>" in page
    assert f'content="{escaped_title}"' in page
    assert f'content="{escaped_description}"' in page
    assert 'content="' + html.escape(f"{PUBLIC}/historia/7?x=1&y=2", quote=True) + '"' in page
    assert "\\1" in page
    assert "<script>alert(1)</script>" not in page


def test_render_falla_sin_title_o_sin_cierre_de_head():
    card = share_page.site_card(PUBLIC)

    with pytest.raises(ValueError, match="<title>"):
        share_page.render("<html><head></head><body></body></html>", card)
    with pytest.raises(ValueError, match="</head>"):
        share_page.render("<html><head><title>La Redacción</title></head", card)
