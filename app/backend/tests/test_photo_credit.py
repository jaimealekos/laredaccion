"""Crédito de la foto: los marcados reales de los medios y los casos dudosos."""

import pytest
from bs4 import BeautifulSoup

from laredaccion import photo_credit

IMAGE = "https://medio.test/2026/foto-del-pleno-1200x675.jpg"


def credit(caption: str, src: str = "/x/foto-del-pleno-800x600.jpg") -> str | None:
    html = f'<article><figure><img src="{src}">{caption}</figure></article>'
    return photo_credit.extract(BeautifulSoup(html, "lxml"), IMAGE)


@pytest.mark.parametrize(
    ("caption", "expected"),
    [
        ('<figcaption><span class="c-detail__media__credit">El pleno.</span>'
         '<span class="c-detail__media__signature">IGN</span></figcaption>', "IGN"),
        ('<figcaption><span>Sede.</span><span class="a_m_m">Luis Sander (EFE)</span>'
         "</figcaption>", "Luis Sander (EFE)"),
        ("<figcaption>El pleno.EFE/ L. Rico</figcaption>", "EFE/ L. Rico"),
        ("<figcaption>El tiempo: nuboso. (iStock)</figcaption>", "iStock"),
        ("<figcaption>El pleno | Ana Gil / Europa Press</figcaption>",
         "Ana Gil / Europa Press"),
        ("<figcaption>El pleno. (Foto: Ayuntamiento de Madrid)</figcaption>",
         "Ayuntamiento de Madrid"),
        ("<figcaption>El hospital. Foto Presidencia de México.</figcaption>",
         "Presidencia de México"),
        ("<figcaption><b>El pleno</b> <span>Europa Press</span></figcaption>",
         "Europa Press"),
    ],
)
def test_lee_el_credito_de_los_marcados_reales(caption, expected):
    assert credit(caption) == expected


@pytest.mark.parametrize(
    "caption",
    [
        "",
        "<figcaption>Aspecto del modelo (199 euros)</figcaption>",
        "<figcaption>El alcalde, Juan Pérez (PP)</figcaption>",
        "<figcaption>A pie de calle | ¿Qué comprarían?</figcaption>",
        '<figcaption><span class="x__author">Author</span></figcaption>',
    ],
)
def test_sin_credito_claro_no_inventa(caption):
    assert credit(caption) is None


def test_no_toma_el_credito_de_otra_foto():
    caption = "<figcaption>Otra cosa | EFE</figcaption>"
    assert credit(caption, src="/x/otra-foto-distinta.jpg") is None


def test_source_anidados_y_nombre_corto_identificado_por_su_carpeta():
    folder = "feeb8307-2213-4d54-acab-55c5e02fd241"
    html = (
        f'<figure><picture><source srcset="/{folder}/50.jpg 500w">'
        f'<source srcset="/{folder}/60.jpg 600w"><img src="/{folder}/98.jpg">'
        "</picture><figcaption><b>El pleno</b><span>EFE</span></figcaption></figure>"
    )
    soup = BeautifulSoup(html, "lxml")
    assert photo_credit.extract(soup, f"https://m.test/{folder}/97.jpg") == "EFE"
    assert photo_credit.extract(soup, None) is None
