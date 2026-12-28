"""Pruebas de las reglas puras de viñetas, editoriales e imagen entera."""

from types import SimpleNamespace

import pytest

from laredaccion import opinion_kinds


def _article(
    *,
    url="https://medio.example/opinion/columna",
    title="Un titular",
    author=None,
    source_id="medio",
    section=None,
):
    return SimpleNamespace(
        url=url,
        title=title,
        author=author,
        source_id=source_id,
        section=section,
    )


# --- is_cartoon -----------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "https://medio.example/vinetas/el-roto-1",
        "https://medio.example/vineta-hoy",
        "https://www.eldiario.es/_131_opinion_1.html",
        "https://www.infolibre.es/_131_vineta_2.html",
    ],
)
def test_is_cartoon_por_url_positiva(url):
    assert opinion_kinds.is_cartoon(_article(url=url), ())


@pytest.mark.parametrize(
    "title",
    [
        "El Roto: la crisis",
        "Peridis: el Gobierno",
        "Riki Blanco: los presupuestos",
        "Flavita Banana: la política",
        "Sciammarella: el país",
        "Hoy en Barrio Sauna: la cena",
    ],
)
def test_is_cartoon_por_titular_positiva(title):
    assert opinion_kinds.is_cartoon(_article(title=title), ())


def test_is_cartoon_titular_sin_tildes_ni_mayusculas():
    assert opinion_kinds.is_cartoon(
        _article(title="FLAVITA BANANÁ: la viñeta"), ()
    )


@pytest.mark.parametrize(
    "url,title",
    [
        ("https://www.20minutos.es/humor/tuitometro/1", "Tuitómetro"),
        ("https://www.20minutos.es/mejores-vinetas/2", "Viñetas viejas"),
        ("https://medio.example/opinion/columna", "Eco y Manara: las viñetas de…"),
    ],
)
def test_is_cartoon_rechaza_galerias_y_titulo_suelto(url, title):
    assert not opinion_kinds.is_cartoon(_article(url=url, title=title), ())


def test_is_cartoon_por_firma_del_dibujante_con_normalizacion():
    cartoonists = (
        {"source_id": "eldiario", "author": "Manel Fontdevila"},
        {"source_id": "okdiario", "author": "Puebla"},
    )
    assert opinion_kinds.is_cartoon(
        _article(
            source_id="eldiario",
            author="  manel fontdévila . ",
            title="Sin prefijo raro",
        ),
        cartoonists,
    )
    assert not opinion_kinds.is_cartoon(
        _article(source_id="otro", author="Puebla"),
        cartoonists,
    )
    assert not opinion_kinds.is_cartoon(
        _article(source_id="okdiario", author="Otra Pluma"),
        cartoonists,
    )


# --- is_editorial ---------------------------------------------------------


def test_is_editorial_por_firma_editorial():
    assert opinion_kinds.is_editorial(
        _article(author="Editorial"), "El País"
    )
    assert opinion_kinds.is_editorial(
        _article(author="Editorial ."), "El País"
    )


@pytest.mark.parametrize(
    "url",
    [
        "https://medio.example/editorial/la-crisis",
        "https://medio.example/editoriales/la-crisis",
        "https://medio.example/opinion/editorial-la-crisis",
    ],
)
def test_is_editorial_por_url_positiva(url):
    assert opinion_kinds.is_editorial(_article(url=url), "Medio")


@pytest.mark.parametrize(
    "domain",
    [
        "elpais.com",
        "okdiario.com",
        "expansion.com",
        "esdiario.com",
        "elplural.com",
    ],
)
def test_is_editorial_firma_igual_al_medio_en_su_seccion(domain):
    article = _article(
        url=f"https://www.{domain}/opinion/firma",
        author="El País .",
    )
    assert opinion_kinds.is_editorial(article, "El País")


def test_is_editorial_rechaza_otros_dominios_y_titulos():
    article = _article(
        url="https://www.elmundo.es/opinion/firma",
        author="El País",
    )
    assert not opinion_kinds.is_editorial(article, "El País")
    for title in (
        "Una lectora: sobre la ley",
        "Un lector: sobre el artículo",
        "Las claves: lo que viene",
    ):
        assert not opinion_kinds.is_editorial(
            _article(title=title, author="Editorial"), "El País"
        )


@pytest.mark.parametrize(
    "url",
    [
        "https://www.esradio.com/opinion/editorial-x",
        "https://elpais.com/libros/opinion/editorial-x",
    ],
)
def test_is_editorial_rechaza_esradio_y_libros(url):
    assert not opinion_kinds.is_editorial(
        _article(url=url, author="Editorial"), "El País"
    )


@pytest.mark.parametrize(
    "section",
    [
        "Línea editorial",
        "línea editorial",
        "LÍNEA EDITORIAL: la crisis",
        "Linea editorial del día",
    ],
)
def test_is_editorial_por_seccion_linea_editorial(section):
    assert opinion_kinds.is_editorial(
        _article(
            section=section,
            author="Ana Pérez",
            url="https://www.cope.es/noticias/actualidad",
        ),
        "COPE",
    )


def test_is_editorial_rechaza_seccion_generica_editorial():
    assert not opinion_kinds.is_editorial(
        _article(
            section="Editorial",
            author="Ana Pérez",
            url="https://www.elmundo.es/cultura/2026/12/23/editorial.html",
        ),
        "El Mundo",
    )


def test_is_editorial_una_vineta_nunca_es_editorial():
    article = _article(
        url="https://www.eldiario.es/vinetas/el-roto-1",
        title="El Roto: la crisis",
        author="Editorial",
    )
    assert not opinion_kinds.is_editorial(article, "elDiario.es")


def test_is_editorial_linea_editorial_solo_fuera_del_ultimo_tramo():
    assert opinion_kinds.is_editorial(
        _article(
            url="https://www.cope.es/actualidad/linea-editorial/la-crisis/20261227_1.html",
            title="La crisis del agua",
        ),
        "COPE",
    )
    assert not opinion_kinds.is_editorial(
        _article(
            url="https://www.cope.es/actualidad/linea-editorial",
            title="Línea editorial",
        ),
        "COPE",
    )
    assert not opinion_kinds.is_editorial(
        _article(
            url="https://www.cope.es/actualidad/linea-editorial/",
            title="Línea editorial",
        ),
        "COPE",
    )


def test_is_editorial_libertad_digital_editorial_en_el_ultimo_tramo():
    assert opinion_kinds.is_editorial(
        _article(
            url="https://www.libertaddigital.com/2026-12-27/editorial-el-gobierno-128.html",
            title="El Gobierno y las cuentas",
        ),
        "Libertad Digital",
    )
    assert not opinion_kinds.is_editorial(
        _article(
            url="https://www.libertaddigital.com/2026-12-27/columna-de-ana-128.html",
            title="Una columna cualquiera",
        ),
        "Libertad Digital",
    )
    assert not opinion_kinds.is_editorial(
        _article(
            url="https://otro.example/2026-12-27/editorial-el-gobierno-128.html",
            title="El Gobierno y las cuentas",
        ),
        "Otro",
    )


def test_is_editorial_el_submarino_queda_fuera_aunque_vaya_en_editoriales():
    assert not opinion_kinds.is_editorial(
        _article(
            url="https://www.larazon.es/editoriales/el-submarino-de-la-semana-20261227.html",
            title="El Submarino: los chismes de la semana",
        ),
        "La Razón",
    )


@pytest.mark.parametrize(
    "url,source_name",
    [
        (
            "https://www.elmundo.es/opinion/editorial/2026/12/27/editorial.html",
            "El Mundo",
        ),
        (
            "https://www.elespanol.com/opinion/editoriales/20261227/editorial-x/100.html",
            "El Español",
        ),
        (
            "https://www.eldebate.com/opinion/editoriales/20261227/editorial-x.html",
            "El Debate",
        ),
        (
            "https://www.lavanguardia.com/opinion/editorial/20261227/editorial-x.html",
            "La Vanguardia",
        ),
        (
            "https://www.larazon.es/editoriales/20261227/el-tema-del-dia-6b30.html",
            "La Razón",
        ),
        (
            "https://www.cope.es/actualidad/linea-editorial/la-crisis/20261227_1.html",
            "COPE",
        ),
        (
            "https://okdiario.com/opinion/editorial-la-crisis-123.htm",
            "OKDIARIO",
        ),
        (
            "https://www.libertaddigital.com/2026-12-27/editorial-el-gobierno-128.html",
            "Libertad Digital",
        ),
    ],
)
def test_is_editorial_reglas_de_cada_medio(url, source_name):
    assert opinion_kinds.is_editorial(
        _article(url=url, title="Titular de la postura del diario"),
        source_name,
    )


# --- full_cartoon_image ---------------------------------------------------


def test_full_cartoon_image_eldiario_e_infolibre():
    uuid = "12345678-1234-1234-1234-123456789abc"
    assert opinion_kinds.full_cartoon_image(
        f"https://static.eldiario.es/clip/{uuid}_variant_web.jpg"
    ) == (
        f"https://static.eldiario.es/clip/{uuid}"
        "_source-aspect-ratio_default_0.jpg"
    )
    assert opinion_kinds.full_cartoon_image(
        f"https://static.infolibre.es/clip/{uuid}_recorte.png"
    ) == (
        f"https://static.infolibre.es/clip/{uuid}"
        "_source-aspect-ratio_default_0.jpg"
    )


def test_full_cartoon_image_publico():
    assert opinion_kinds.full_cartoon_image(
        "https://www.publico.es/files/square/uploads/2026/01/vineta.jpg"
    ) == "https://www.publico.es/uploads/2026/01/vineta.jpg"


def test_full_cartoon_image_eldebate():
    assert opinion_kinds.full_cartoon_image(
        "https://www.eldebate.com/files/article_social/uploads/2026/01/vineta.jpg"
    ) == "https://imagenes.eldebate.com/uploads/2026/01/vineta.jpg"


def test_full_cartoon_image_resto_sin_cambios():
    url = "https://medio.example/vinetas/una.jpg"
    assert opinion_kinds.full_cartoon_image(url) == url
    rara = "https://static.eldiario.es/otra/ruta.jpg"
    assert opinion_kinds.full_cartoon_image(rara) == rara


def test_el_roto_sin_dos_puntos_no_es_una_vineta():
    article = SimpleNamespace(
        url="https://elpais.com/opinion/2026-12-23/x.html",
        title="El roto consenso sobre las pensiones",
        author="Ana Pérez",
        source_id="elpais",
    )
    assert opinion_kinds.is_cartoon(article, ()) is False
