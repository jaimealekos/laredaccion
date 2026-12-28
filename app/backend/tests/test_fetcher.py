"""Pruebas del módulo de descarga y normalización de titulares."""

import json
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest

from laredaccion import fetcher
from laredaccion.config import EditorialPage
from laredaccion.models import FetchOutcome, RawItem, SourceRow

FIXTURES = Path(__file__).parent / "fixtures"
PORTADAS = FIXTURES / "portadas"
ARTICULOS = FIXTURES / "articulos"
RSS = FIXTURES / "rss"

RSS_MINIMO = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
  <channel>
    <title>Canal de prueba</title>
    <item>
      <title><![CDATA[Titular <b>con</b>  etiquetas &amp; espacios]]></title>
      <link>https://example.test/a?utm_source=x&amp;id=1#frag</link>
      <description><![CDATA[<p>Resumen <b>con</b> HTML</p>]]></description>
      <category>Politica</category>
      <category>Otra</category>
      <media:content url="https://example.test/img.jpg" type="image/jpeg" />
      <pubDate>Thu, 26 Nov 2026 10:00:00 +0100</pubDate>
    </item>
    <item>
      <title>Sin enlace</title>
    </item>
    <item>
      <title>   </title>
      <link>https://example.test/sin-titulo</link>
    </item>
    <item>
      <title>Titular B</title>
      <link>https://example.test/b?fbclid=1</link>
      <description>   </description>
    </item>
  </channel>
</rss>
"""

HTML_HOME = b"""<html><body>
<h1><a href="https://ejemplo.es/">Portada</a></h1>
<h2><a href="/corto">Corto</a></h2>
<h2><a href="/noticia-1">Un titular suficientemente largo</a></h2>
<h3><a href="https://otro.example/noticia">Titular externo suficientemente largo</a></h3>
<h2><a href="/noticia-1?utm_source=x">Otro titular distinto suficientemente largo</a></h2>
<h2><a href="/noticia-2">Titular dos suficientemente largo</a></h2>
<a href="/noticia-3"><h4>Titular dentro de un enlace suficientemente largo</h4></a>
</body></html>
"""


def _raw(url, **overrides):
    values = {
        "source_id": "fuente",
        "url": url,
        "title": "Titular",
        "summary": None,
        "section": None,
        "image": None,
        "published_at": None,
        "position": None,
        "heading_level": None,
    }
    values.update(overrides)
    return RawItem(**values)


def _source(**overrides):
    values = {
        "id": "fuente",
        "name": "Fuente",
        "category": "general",
        "home_url": "https://example.test/",
        "rss_urls": ("https://example.test/rss",),
        "scrape_home": True,
        "selector": None,
        "enabled": True,
        "cadence_min": None,
    }
    values.update(overrides)
    return SourceRow(**values)


def _home_items(name, min_title_len=15, selector=None):
    html = (PORTADAS / f"{name}.html").read_bytes()
    return fetcher.parse_home(
        html, f"https://{name}", "fuente", selector, min_title_len
    )


def _dominio_registrado(host):
    return ".".join(host.split(".")[-2:])


# --- canonical_url ---------------------------------------------------------


def test_canonical_url_quita_esquema_fragmento_y_seguimiento():
    assert (
        fetcher.canonical_url("http://WWW.abc.es/a/b/?utm_source=x&id=3#c")
        == "https://www.abc.es/a/b?id=3"
    )


@pytest.mark.parametrize(
    "parametro",
    [
        "utm_campaign=1",
        "utm_medium=1",
        "utm_term=1",
        "utm_content=1",
        "fbclid=1",
        "gclid=1",
        "ref=1",
        "int=1",
        "ns_campaign=1",
        "ns_mchannel=1",
        "ns_source=1",
        "ns_linkname=1",
        "ns_fee=1",
        "mc_cid=1",
        "mc_eid=1",
    ],
)
def test_canonical_url_quita_parametros_de_seguimiento(parametro):
    assert (
        fetcher.canonical_url(f"https://abc.es/noticia?{parametro}&id=7")
        == "https://abc.es/noticia?id=7"
    )


def test_canonical_url_ordena_parametros_y_quita_barra_final():
    assert (
        fetcher.canonical_url("https://abc.es/a/b/?b=2&a=1")
        == "https://abc.es/a/b?a=1&b=2"
    )


def test_canonical_url_conserva_la_barra_de_la_raiz():
    assert fetcher.canonical_url("http://abc.es") == "https://abc.es/"
    assert fetcher.canonical_url("https://abc.es/") == "https://abc.es/"


def test_canonical_url_con_puerto_invalido_no_lanza():
    assert (
        fetcher.canonical_url("https://abc.es:abc/noticia")
        == "https://abc.es:abc/noticia"
    )


# --- normalize_image -------------------------------------------------------


def test_normalize_image_resuelve_relativas_y_descarta_no_http():
    base = "https://example.test/noticias/una"

    assert (
        fetcher.normalize_image("/img/foto.jpg", base)
        == "https://example.test/img/foto.jpg"
    )
    assert (
        fetcher.normalize_image("//cdn.example/foto.jpg", base)
        == "https://cdn.example/foto.jpg"
    )
    assert (
        fetcher.normalize_image("https://cdn.example/foto.jpg", base)
        == "https://cdn.example/foto.jpg"
    )
    assert fetcher.normalize_image("data:image/png;base64,xx", base) is None
    assert fetcher.normalize_image("", base) is None
    assert fetcher.normalize_image("   ", base) is None
    assert fetcher.normalize_image(None, base) is None
    assert fetcher.normalize_image("ftp://example.test/foto.jpg", base) is None


# --- parse_rss -------------------------------------------------------------


def test_parse_rss_elpais_mas_de_cien_items_normalizados():
    items = fetcher.parse_rss((RSS / "elpais.xml").read_bytes(), "elpais")

    assert len(items) > 100
    for item in items:
        assert item.source_id == "elpais"
        assert item.title
        assert item.url.startswith("https://")
        assert item.summary is None or "<" not in item.summary
        assert item.position is None
        assert item.heading_level is None
        if item.published_at is not None:
            assert item.published_at.tzinfo == timezone.utc


def test_parse_rss_elconfidencial_atom_al_menos_diez_items():
    items = fetcher.parse_rss(
        (RSS / "elconfidencial.xml").read_bytes(), "elconfidencial"
    )

    assert len(items) >= 10


def test_parse_rss_normaliza_campos_y_omite_entradas_incompletas():
    items = fetcher.parse_rss(RSS_MINIMO, "fuente")

    assert [item.url for item in items] == [
        "https://example.test/a?id=1",
        "https://example.test/b",
    ]
    primero, segundo = items
    assert primero.title == "Titular con etiquetas & espacios"
    assert primero.summary == "Resumen con HTML"
    assert primero.section == "Politica"
    assert primero.image == "https://example.test/img.jpg"
    assert primero.published_at == datetime(2026, 11, 26, 9, 0, tzinfo=timezone.utc)
    assert primero.position is None
    assert primero.heading_level is None
    assert segundo.summary is None


def test_parse_rss_recorta_el_resumen_en_frases_completas():
    frase = "Una frase completa de prueba con suficiente texto. "
    xml = (
        b"<rss version=\"2.0\"><channel><item>"
        b"<title>Titular</title><link>https://example.test/t</link>"
        b"<description>"
        + (frase * 15).encode("utf-8")
        + b"</description></item></channel></rss>"
    )

    items = fetcher.parse_rss(xml, "fuente")

    assert len(items) == 1
    summary = items[0].summary
    assert summary is not None
    assert len(summary) <= 500
    assert summary.endswith(".")
    assert (frase * 15).strip().startswith(summary)


def test_parse_rss_descarta_resumen_largo_sin_frase_completa():
    xml = (
        b"<rss version=\"2.0\"><channel><item>"
        b"<title>Titular</title><link>https://example.test/t</link>"
        b"<description>"
        + b"a" * 600
        + b"</description></item></channel></rss>"
    )

    items = fetcher.parse_rss(xml, "fuente")

    assert len(items) == 1
    assert items[0].summary is None


def test_parse_rss_omite_enlace_no_normalizable():
    xml = (
        b"<rss version=\"2.0\"><channel>"
        b"<item><title>Valido</title><link>https://example.test/ok</link></item>"
        b"<item><title>Invalido</title><link>http://[::1</link></item>"
        b"</channel></rss>"
    )

    items = fetcher.parse_rss(xml, "fuente")

    assert [item.url for item in items] == ["https://example.test/ok"]


def test_parse_rss_descarta_enlaces_de_otro_dominio():
    xml = (
        b"<rss version=\"2.0\"><channel>"
        b"<link>https://www.ejemplo.es/</link>"
        b"<item><title>Propio</title>"
        b"<link>https://ejemplo.es/nota</link></item>"
        b"<item><title>Subdominio</title>"
        b"<link>https://www.ejemplo.es/otra</link></item>"
        b"<item><title>Ajeno</title>"
        b"<link>https://otro.example/nota</link></item>"
        b"</channel></rss>"
    )

    items = fetcher.parse_rss(xml, "ejemplo")

    assert [item.url for item in items] == [
        "https://ejemplo.es/nota",
        "https://www.ejemplo.es/otra",
    ]


def test_parse_rss_usa_la_url_del_medio_si_se_indica():
    xml = (
        b"<rss version=\"2.0\"><channel>"
        b"<item><title>Propio</title>"
        b"<link>https://ejemplo.es/nota</link></item>"
        b"<item><title>Ajeno</title>"
        b"<link>https://otro.example/nota</link></item>"
        b"</channel></rss>"
    )

    items = fetcher.parse_rss(xml, "ejemplo", "https://www.ejemplo.es/rss")

    assert [item.url for item in items] == ["https://ejemplo.es/nota"]


def test_parse_rss_normaliza_la_imagen_con_la_url_del_articulo():
    xml = (
        b'<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">'
        b"<channel><item>"
        b"<title>Titular</title><link>https://example.test/nota/una</link>"
        b'<media:content url="/img/foto.jpg" medium="image" />'
        b"</item></channel></rss>"
    )

    items = fetcher.parse_rss(xml, "fuente")

    assert items[0].image == "https://example.test/img/foto.jpg"


def test_parse_rss_descarta_imagenes_vacias_y_data():
    xml = (
        b'<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">'
        b"<channel><item>"
        b"<title>Titular</title><link>https://example.test/nota</link>"
        b'<media:content url="data:image/png;base64,xx" medium="image" />'
        b'<media:content url="  " medium="image" />'
        b"</item></channel></rss>"
    )

    items = fetcher.parse_rss(xml, "fuente")

    assert items[0].image is None


# --- parse_home ------------------------------------------------------------


@pytest.mark.parametrize(
    "nombre,minimo",
    [
        ("okdiario.com", 20),
        ("theobjective.com", 20),
        ("www.abc.es", 20),
        ("www.elconfidencial.com", 15),
        ("www.eldebate.com", 20),
        ("www.eldiario.es", 20),
        ("www.elespanol.com", 20),
        ("www.elmundo.es", 20),
        ("www.elplural.com", 20),
        ("www.madridiario.es", 20),
        ("www.marca.com", 20),
        ("www.publico.es", 20),
        ("www.telemadrid.es", 20),
        ("www.vozpopuli.com", 20),
    ],
)
def test_parse_home_fixture_real(nombre, minimo):
    items = _home_items(nombre)

    assert len(items) >= minimo
    assert [item.position for item in items] == list(range(len(items)))
    assert len({item.url for item in items}) == len(items)
    dominio = _dominio_registrado(nombre)
    for item in items:
        assert _dominio_registrado(urlsplit(item.url).hostname) == dominio
        assert item.heading_level in (1, 2, 3, 4)


@pytest.mark.parametrize("nombre", ["www.madridiario.es", "www.elplural.com"])
def test_parse_home_descarta_el_h1_que_enlaza_a_la_portada(nombre):
    items = _home_items(nombre)
    portada = fetcher.canonical_url(f"https://{nombre}/")

    assert items
    assert all(item.url != portada for item in items)


def test_parse_home_con_selector_devuelve_nivel_none():
    items = _home_items("www.elconfidencial.com", selector="h4 a")

    assert len(items) >= 10
    assert all(item.heading_level is None for item in items)
    assert [item.position for item in items] == list(range(len(items)))


def test_parse_home_filtra_corto_externo_repetido_y_enlace_antepasado():
    items = fetcher.parse_home(HTML_HOME, "https://ejemplo.es", "fuente", None, 15)

    assert [item.url for item in items] == [
        "https://ejemplo.es/noticia-1",
        "https://ejemplo.es/noticia-2",
        "https://ejemplo.es/noticia-3",
    ]
    assert [item.position for item in items] == [0, 1, 2]
    assert [item.heading_level for item in items] == [2, 2, 4]


# --- merge_items -----------------------------------------------------------


def test_merge_items_prioriza_portada_y_completa_con_rss():
    fecha = datetime(2026, 11, 26, 10, 0, tzinfo=timezone.utc)
    portada = [
        _raw(
            "https://ejemplo.es/a",
            title="Titular de portada",
            summary="Resumen de portada",
            position=0,
            heading_level=2,
        ),
        _raw(
            "https://ejemplo.es/b",
            title="Solo portada",
            position=1,
            heading_level=3,
        ),
    ]
    rss = [
        _raw(
            "https://ejemplo.es/a",
            title="Titular de RSS",
            summary="Resumen RSS",
            section="Política",
            image="https://ejemplo.es/i.jpg",
            published_at=fecha,
        ),
        _raw(
            "https://ejemplo.es/c",
            title="Solo RSS",
            summary="Resumen C",
            section="Economía",
        ),
    ]

    merged = fetcher.merge_items(portada, rss)

    assert [item.url for item in merged] == [
        "https://ejemplo.es/a",
        "https://ejemplo.es/b",
        "https://ejemplo.es/c",
    ]
    assert merged[0].title == "Titular de portada"
    assert merged[0].summary == "Resumen RSS"
    assert merged[0].section == "Política"
    assert merged[0].image == "https://ejemplo.es/i.jpg"
    assert merged[0].published_at == fecha
    assert merged[0].position == 0
    assert merged[0].heading_level == 2
    assert merged[1].title == "Solo portada"
    assert merged[2].title == "Solo RSS"


# --- fetch_source ----------------------------------------------------------


def test_fetch_source_rss_ok_y_portada_403_da_ok_con_aviso():
    def handler(request):
        if request.url.path == "/rss":
            return httpx.Response(200, content=RSS_MINIMO)
        return httpx.Response(403)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        outcome = fetcher.fetch_source(_source(), client, 15)

    assert isinstance(outcome, FetchOutcome)
    assert outcome.ok is True
    assert outcome.items
    assert outcome.error is not None
    assert "403" in outcome.error


def test_fetch_source_si_todas_las_vias_fallan_no_es_ok():
    def handler(request):
        return httpx.Response(500 if request.url.path == "/rss" else 403)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        outcome = fetcher.fetch_source(_source(), client, 15)

    assert outcome.ok is False
    assert outcome.items == ()
    assert outcome.error is not None
    assert "500" in outcome.error
    assert "403" in outcome.error


def test_fetch_source_excepcion_de_conexion_no_se_propaga():
    def handler(request):
        raise httpx.ConnectError("sin conexión")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        outcome = fetcher.fetch_source(_source(), client, 15)

    assert outcome.ok is False
    assert outcome.items == ()
    assert outcome.error is not None
    assert "sin conexión" in outcome.error


def test_fetch_envia_cabeceras_de_navegador():
    seen = {}

    def handler(request):
        seen["user-agent"] = request.headers["User-Agent"]
        seen["accept-language"] = request.headers["Accept-Language"]
        return httpx.Response(200, content=RSS_MINIMO)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        response, reason = fetcher._fetch(client, "https://example.test/rss")

    assert response is not None
    assert reason is None
    assert seen["user-agent"] == fetcher.BROWSER_UA
    assert seen["accept-language"] == fetcher.ACCEPT_LANGUAGE


def test_fetch_captura_invalid_url():
    def handler(request):
        raise httpx.InvalidURL("URL inválida")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        response, reason = fetcher._fetch(client, "https://example.test/rss")

    assert response is None
    assert "URL inválida" in reason


def test_fetch_source_une_los_avisos_con_punto_y_coma():
    def handler(request):
        return httpx.Response(503)

    source = _source(
        rss_urls=("https://example.test/rss1", "https://example.test/rss2"),
        home_url="https://example.test/",
    )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        outcome = fetcher.fetch_source(source, client, 15)

    assert outcome.ok is False
    assert outcome.error.count("; ") == 2
    for url in (
        "https://example.test/rss1",
        "https://example.test/rss2",
        "https://example.test/",
    ):
        assert f"{url}: HTTP 503" in outcome.error


def test_fetch_source_sin_avisos_y_sin_items_devuelve_sin_titulares():
    def handler(request):
        return httpx.Response(200, content=b"esto no es un RSS")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        outcome = fetcher.fetch_source(
            _source(rss_urls=("https://example.test/rss",), scrape_home=False),
            client,
            15,
        )

    assert outcome.ok is False
    assert outcome.items == ()
    assert outcome.error == "Sin titulares"



# --- autoría ---------------------------------------------------------------


def test_parse_rss_saca_autor_de_dc_creator():
    items = fetcher.parse_rss((RSS / "elpais.xml").read_bytes(), "elpais")

    assert items[0].author == "Kiko Llaneras, Borja Andrino"


def test_parse_rss_author_con_correo_entre_parentesis():
    xml = (
        b"<rss version=\"2.0\"><channel><item>"
        b"<title>Titular</title><link>https://example.test/a</link>"
        b"<author>redaccion@example.test (Ana P\xc3\xa9rez)</author>"
        b"</item></channel></rss>"
    )

    items = fetcher.parse_rss(xml, "fuente")

    assert items[0].author == "Ana Pérez"


def test_merge_items_conserva_el_author_del_rss():
    portada = [_raw("https://ejemplo.es/a", title="Portada")]
    rss = [_raw("https://ejemplo.es/a", title="RSS", author="Ana")]

    merged = fetcher.merge_items(portada, rss)

    assert merged[0].author == "Ana"


@pytest.mark.parametrize(
    "fixture,author,image",
    [
        (
            "abc.html",
            "Juan Casillas Bayo",
            "https://s1.abcstatics.com/abc/www/multimedia/espana/2026/11/26/"
            "1520858187-U85166360416kyW-1200x630@diario_abc.jpg",
        ),
        (
            "okdiario.html",
            "Rosalina Moreno",
            "https://okdiario.com/img/2026/11/26/pedro-sanchez-1.jpg",
        ),
        (
            "vozpopuli.html",
            "Libreros",
            "https://cdn.vozpopuli.com/cdn/posts/4243485/"
            "candidato-del-pp-alberto-nunez-feijoo-su-jefa-gabinete-"
            "marta-varela-2905632-1200-700.jpg",
        ),
    ],
)
def test_fetch_page_meta_con_fixtures_reales(fixture, author, image):
    content = (ARTICULOS / fixture).read_bytes()

    def handler(request):
        return httpx.Response(200, content=content)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        meta = fetcher.fetch_page_meta(client, "https://example.test/noticia")

    assert meta.author is not None
    assert author in meta.author
    assert meta.image == image


def test_fetch_page_meta_sin_datos_y_error_de_red_devuelven_vacios():
    def sin_datos(request):
        return httpx.Response(200, content=b"<html><body>Sin firma</body></html>")

    def sin_conexion(request):
        raise httpx.ConnectError("sin conexión")

    for handler in (sin_datos, sin_conexion):
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            meta = fetcher.fetch_page_meta(client, "https://example.test/a")
            assert meta == fetcher.PageMeta(author=None, image=None)


def test_fetch_page_meta_hace_una_sola_descarga():
    calls = []

    def handler(request):
        calls.append(request.url)
        return httpx.Response(200, content=b"<html></html>")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        fetcher.fetch_page_meta(client, "https://example.test/a")

    assert len(calls) == 1


def test_fetch_page_meta_usa_meta_si_no_hay_json_ld():
    html = (
        b'<html><head><meta name="author" content="Ana P\xc3\xa9rez">'
        b"</head><body></body></html>"
    )

    def handler(request):
        return httpx.Response(200, content=html)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        meta = fetcher.fetch_page_meta(client, "https://example.test/a")

    assert meta.author == "Ana Pérez"


def test_fetch_page_meta_ignora_meta_que_es_url_y_usa_article_author():
    html = (
        b'<html><head>'
        b'<meta name="author" content="https://example.test/autor">'
        b'<meta property="article:author" content="Luis G\xc3\xb3mez">'
        b"</head><body></body></html>"
    )

    def handler(request):
        return httpx.Response(200, content=html)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        meta = fetcher.fetch_page_meta(client, "https://example.test/a")

    assert meta.author == "Luis Gómez"


def test_fetch_page_meta_json_ld_graph_lista_y_limite_de_tres():
    payload = (
        b'{"@graph":[{"@type":"Organization","name":"Medio"},'
        b'{"@type":"NewsArticle","author":['
        b'{"name":"Ana"},{"name":"Ana"},{"name":"Luis"},'
        b'{"name":"Marta"},{"name":"Pedro"}]}]}'
    )
    html = (
        b'<html><head><script type="application/ld+json">'
        + payload
        + b"</script></head><body></body></html>"
    )

    def handler(request):
        return httpx.Response(200, content=html)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        meta = fetcher.fetch_page_meta(client, "https://example.test/a")

    assert meta.author == "Ana, Luis, Marta"


def test_fetch_page_meta_resuelve_la_referencia_id_del_json_ld():
    payload = (
        b'{"@graph":['
        b'{"@id":"#autor","@type":"Person","name":"Ana"},'
        b'{"@type":"NewsArticle","author":{"@id":"#autor"}}'
        b"]}"
    )
    html = (
        b'<html><head><script type="application/ld+json">'
        + payload
        + b"</script></head><body></body></html>"
    )

    def handler(request):
        return httpx.Response(200, content=html)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        meta = fetcher.fetch_page_meta(client, "https://example.test/a")

    assert meta.author == "Ana"


def test_fetch_page_meta_html_que_rompe_el_analisis_devuelve_vacio(
    monkeypatch, caplog
):
    def roto(_soup):
        raise ValueError("HTML imposible")

    monkeypatch.setattr(fetcher, "_html_authors", roto)
    handler = lambda request: httpx.Response(200, content=b"<html></html>")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        meta = fetcher.fetch_page_meta(client, "https://example.test/a")
    assert meta == fetcher.PageMeta(author=None, image=None)
    assert "No se pudieron extraer firma e imagen" in caplog.text


# --- imagen de la página del artículo --------------------------------------


def _meta_html(*metas, extra=b""):
    tags = b"".join(metas)
    return b"<html><head>" + tags + extra + b"</head><body></body></html>"


def test_fetch_page_meta_convierte_la_imagen_relativa_en_absoluta():
    html = _meta_html(b'<meta property="og:image" content="/img/foto.jpg">')

    def handler(request):
        return httpx.Response(200, content=html)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        meta = fetcher.fetch_page_meta(
            client, "https://example.test/noticias/una"
        )

    assert meta.image == "https://example.test/img/foto.jpg"


def test_fetch_page_meta_prioriza_og_sobre_twitter_y_json_ld():
    payload = (
        b'{"@type":"NewsArticle","image":"https://example.test/json.jpg"}'
    )
    html = _meta_html(
        b'<meta property="og:image" content="https://example.test/og.jpg">',
        b'<meta name="twitter:image" content="https://example.test/tw.jpg">',
        b'<script type="application/ld+json">' + payload + b"</script>",
    )

    def handler(request):
        return httpx.Response(200, content=html)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        meta = fetcher.fetch_page_meta(client, "https://example.test/a")

    assert meta.image == "https://example.test/og.jpg"


def test_fetch_page_meta_usa_twitter_si_falta_og():
    payload = (
        b'{"@type":"NewsArticle","image":"https://example.test/json.jpg"}'
    )
    html = _meta_html(
        b'<meta name="twitter:image" content="https://example.test/tw.jpg">',
        b'<script type="application/ld+json">' + payload + b"</script>",
    )

    def handler(request):
        return httpx.Response(200, content=html)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        meta = fetcher.fetch_page_meta(client, "https://example.test/a")

    assert meta.image == "https://example.test/tw.jpg"


def test_fetch_page_meta_json_ld_con_objeto_y_lista():
    objeto = (
        b'{"@type":"NewsArticle","image":'
        b'{"@type":"ImageObject","url":"https://example.test/objeto.jpg"}}'
    )
    lista = (
        b'{"@type":"NewsArticle","image":['
        b'{"@type":"ImageObject","url":"data:image/png;base64,xx"},'
        b'{"@type":"ImageObject",'
        b'"contentUrl":"https://example.test/lista.jpg"}]}'
    )

    for payload, esperado in (
        (objeto, "https://example.test/objeto.jpg"),
        (lista, "https://example.test/lista.jpg"),
    ):
        html = _meta_html(
            b'<script type="application/ld+json">' + payload + b"</script>"
        )

        def handler(request, content=html):
            return httpx.Response(200, content=content)

        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            meta = fetcher.fetch_page_meta(client, "https://example.test/a")

        assert meta.image == esperado


def test_fetch_page_meta_usa_link_image_src_como_ultimo_recurso():
    html = _meta_html(
        b'<link rel="image_src" href="https://example.test/link.jpg">'
    )

    def handler(request):
        return httpx.Response(200, content=html)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        meta = fetcher.fetch_page_meta(client, "https://example.test/a")

    assert meta.image == "https://example.test/link.jpg"


def test_fetch_page_meta_descarta_imagenes_data_y_vacias():
    html = _meta_html(
        b'<meta property="og:image" content="data:image/png;base64,xx">',
        b'<meta property="og:image:secure_url" content="">',
        b'<meta name="twitter:image" content="  ">',
        b'<meta name="twitter:image:src" content="javascript:alert(1)">',
        b'<link rel="image_src" href="data:image/gif;base64,yy">',
    )

    def handler(request):
        return httpx.Response(200, content=html)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        meta = fetcher.fetch_page_meta(client, "https://example.test/a")

    assert meta.image is None


@pytest.mark.parametrize(
    "fixture,image",
    [
        (
            "theobjective.html",
            "https://theobjective.com/wp-content/uploads/2026/11/"
            "lee-gratis-89-1.jpg",
        ),
        (
            "eldebate.html",
            "https://www.eldebate.com/uploads/2022/02/23/621666787acbf.jpeg",
        ),
    ],
)
def test_fetch_page_meta_lee_la_imagen_de_los_fixtures_nuevos(fixture, image):
    content = (ARTICULOS / fixture).read_bytes()

    def handler(request):
        return httpx.Response(200, content=content)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        meta = fetcher.fetch_page_meta(client, "https://example.test/noticia")

    assert meta.image == image


def test_caso_theobjective_la_pagina_corrige_el_logo_del_rss():
    url = (
        "https://theobjective.com/espana/politica/2026-11-30/"
        "pp-vox-fin-sanchez-mayoria-absoluta"
    )
    items = fetcher.parse_rss(
        (RSS / "theobjective-20261130.xml").read_bytes(), "theobjective"
    )
    item = next(item for item in items if item.url == url)
    assert item.image is not None
    assert "theobjective.com/theobjective.com" in item.image

    content = (ARTICULOS / "theobjective.html").read_bytes()

    def handler(request):
        return httpx.Response(200, content=content)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        meta = fetcher.fetch_page_meta(client, url)

    assert (
        meta.image
        == "https://theobjective.com/wp-content/uploads/2026/11/"
        "lee-gratis-89-1.jpg"
    )
    assert meta.image != item.image


# --- Antetítulo de portada (casos reales del 03/12) --------------------------

from bs4 import BeautifulSoup as _Soup

from laredaccion.fetcher import split_kicker


def _kicker_of(html: str):
    return split_kicker(_Soup(html, "html.parser").find(["h2", "h3"]))


def test_split_kicker_debate_en_span_propio():
    kicker, title = _kicker_of(
        '<h2><a href="/x"><span class="kicker">Previa 29-N, A Debate</span>'
        " Vox se querella ante el Supremo contra Sánchez</a></h2>"
    )
    assert kicker == "Previa 29-N, A Debate"
    assert title == "Vox se querella ante el Supremo contra Sánchez"


def test_split_kicker_video_y_punto_final():
    assert _kicker_of(
        '<h2><a href="/x"><span>Vídeo</span> Tezanos abandona el CIS</a></h2>'
    ) == ("Vídeo", "Tezanos abandona el CIS")
    assert _kicker_of(
        '<h2><a href="/x"><span class="text-primary">Asamblea.</span>'
        " Ayuso presenta sus presupuestos</a></h2>"
    ) == ("Asamblea", "Ayuso presenta sus presupuestos")


def test_split_kicker_no_toca_titulares_sin_antetitulo():
    # Texto suelto, enlace entero y primer bloque largo: titular intacto.
    for html, full in [
        ("<h2>Sánchez comparece hoy</h2>", "Sánchez comparece hoy"),
        ('<h2><a href="/x">Sánchez comparece hoy</a></h2>', "Sánchez comparece hoy"),
        (
            '<h2><a href="/x"><span>El Gobierno aprueba hoy una subida de las'
            " pensiones del tres por ciento</span> para 2027</a></h2>",
            "El Gobierno aprueba hoy una subida de las pensiones del tres por"
            " ciento para 2027",
        ),
    ]:
        assert _kicker_of(html) == (None, full)


def test_split_kicker_negrita_inicial_es_parte_del_titular():
    # 20minutos, 03/12: el arranque del titular va en <b>.
    html = (
        '<h2><a href="/x"><b>Anticorrupción pide interrogar</b> a Santos Cerdán'
        " antes de decidir</a></h2>"
    )
    assert _kicker_of(html) == (
        None,
        "Anticorrupción pide interrogar a Santos Cerdán antes de decidir",
    )
    # Resto en minúscula tras un span: tampoco es antetítulo.
    assert _kicker_of(
        '<h2><a href="/x"><span>Nadal</span> se pronuncia sobre sus hijos</a></h2>'
    )[0] is None


def test_parse_rss_marca_el_origen_rss():
    items = fetcher.parse_rss(RSS_MINIMO, "fuente")
    assert items
    assert all(item.origin == "rss" for item in items)


def test_parse_home_marca_el_origen_home():
    items = _home_items("www.elmundo.es")
    assert items
    assert all(item.origin == "home" for item in items)


def test_merge_items_conserva_titular_y_origen_de_portada():
    portada = [
        _raw("https://ejemplo.es/a", title="Titular de portada", origin="home")
    ]
    rss = [
        _raw(
            "https://ejemplo.es/a",
            title="Titular de RSS",
            summary="Resumen RSS",
            origin="rss",
        )
    ]

    merged = fetcher.merge_items(portada, rss)

    assert merged[0].title == "Titular de portada"
    assert merged[0].origin == "home"
    assert merged[0].summary == "Resumen RSS"


def test_parse_wp_posts_normaliza_titulo_resumen_fecha_y_seccion():
    raw = json.dumps(
        [
            {
                "link": "https://efe.com/economia/2026-12-16/noticia?utm_source=x#frag",
                "date_gmt": "2026-12-16T10:30:00",
                "title": {"rendered": "Titular <b>con</b> &amp; etiquetas"},
                "excerpt": {"rendered": "<p>Resumen <b>de prueba</b></p>"},
            },
            {"link": "", "title": {"rendered": "Sin enlace"}},
        ]
    ).encode("utf-8")

    items = fetcher.parse_wp_posts(raw, "efe")

    assert len(items) == 1
    item = items[0]
    assert item.source_id == "efe"
    assert item.title == "Titular con & etiquetas"
    assert item.summary == "Resumen de prueba"
    assert item.url == "https://efe.com/economia/2026-12-16/noticia"
    assert item.section == "economia"
    assert item.published_at == datetime(2026, 12, 16, 10, 30, tzinfo=timezone.utc)
    assert item.origin == "wp_json"


def test_parse_wp_posts_descarta_enlaces_de_otro_dominio():
    raw = json.dumps(
        [
            {
                "link": "https://efe.com/mundo/2026-12-16/propia",
                "title": {"rendered": "Propia"},
            },
            {
                "link": "https://otro.example/mundo/2026-12-16/ajena",
                "title": {"rendered": "Ajena"},
            },
        ]
    ).encode("utf-8")

    items = fetcher.parse_wp_posts(raw, "efe", "https://www.efe.com/")

    assert [item.url for item in items] == [
        "https://efe.com/mundo/2026-12-16/propia"
    ]


def test_fetch_source_descarta_titulares_de_otro_dominio():
    payload = (
        b"<rss version=\"2.0\"><channel>"
        b"<item><title>Propio</title>"
        b"<link>https://example.test/propia</link></item>"
        b"<item><title>Ajeno</title>"
        b"<link>https://otro.example/ajena</link></item>"
        b"</channel></rss>"
    )

    def handler(request):
        return httpx.Response(200, content=payload)

    source = _source(rss_urls=("https://example.test/rss",), scrape_home=False)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        outcome = fetcher.fetch_source(source, client, 15)

    assert [item.url for item in outcome.items] == [
        "https://example.test/propia"
    ]


def test_fetch_source_lee_el_feed_json_de_wordpress():
    payload = json.dumps(
        [
            {
                "link": "https://example.test/mundo/2026-12-16/noticia",
                "date_gmt": "2026-12-16T10:30:00",
                "title": {"rendered": "Titular de EFE"},
                "excerpt": {"rendered": "<p>Entradilla</p>"},
            }
        ]
    ).encode("utf-8")

    seen = {}

    def handler(request):
        if request.url.path == "/wp-json/wp/v2/posts":
            seen["user-agent"] = request.headers["user-agent"]
            return httpx.Response(200, content=payload)
        return httpx.Response(404)

    source = _source(
        rss_urls=(),
        wp_json_urls=("https://example.test/wp-json/wp/v2/posts",),
        scrape_home=False,
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        outcome = fetcher.fetch_source(source, client, 15)

    assert outcome.ok is True
    assert [item.title for item in outcome.items] == ["Titular de EFE"]
    assert seen["user-agent"] == fetcher.API_UA


def test_parse_home_la_codificacion_http_manda_sobre_la_del_html():
    html = (
        '<html><head><meta charset="utf-8"></head><body>'
        '<h2><a href="/a">La investigación llegará mañana al Congreso</a></h2>'
        "</body></html>"
    ).encode("iso-8859-1")

    items = fetcher.parse_home(
        html, "https://example.test", "x", None, 25, "iso-8859-1"
    )

    assert [i.title for i in items] == ["La investigación llegará mañana al Congreso"]


def test_fetch_page_meta_respeta_la_codificacion_de_la_cabecera():
    html = (
        '<html><head><meta charset="utf-8">'
        '<meta name="author" content="Ana Pérez"></head><body></body></html>'
    ).encode("iso-8859-1")

    def handler(request):
        return httpx.Response(
            200, content=html, headers={"Content-Type": "text/html; charset=ISO-8859-1"}
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        meta = fetcher.fetch_page_meta(client, "https://example.test/a")

    assert meta.author == "Ana Pérez"


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://www.eleconomista.es/rss/x.php", fetcher.API_UA),
        ("https://cincodias.elpais.com/a.html", fetcher.API_UA),
        ("https://elpais.com/a.html", fetcher.BROWSER_UA),
        ("https://example.test/wp-json/wp/v2/posts", fetcher.API_UA),
        ("https://example.test/portada", fetcher.BROWSER_UA),
    ],
)
def test_identificacion_segun_el_medio(url, expected):
    seen = []

    def handler(request):
        seen.append(request.headers["User-Agent"])
        return httpx.Response(200, content=b"ok")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        fetcher._fetch(client, url)

    assert seen == [expected]


def test_without_foreign_items_quita_solo_lo_de_otro_medio_recogido():
    def item(url):
        return RawItem(
            source_id="cincodias",
            url=url,
            title="Titular de prueba",
            summary=None,
            section=None,
            image=None,
            published_at=None,
            position=None,
            heading_level=None,
        )

    own = item("https://cincodias.elpais.com/a")
    foreign = item("https://elpais.com/b")
    unknown = item("https://otro.test/c")
    outcome = FetchOutcome(ok=True, error=None, items=(own, foreign, unknown))

    result = fetcher.without_foreign_items(
        outcome, "cincodias", {"elpais.com": "elpais", "cincodias.elpais.com": "cincodias"}
    )

    assert result.items == (own, unknown)


def test_foto_incrustada_en_el_resumen_del_rss():
    rss = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Canal</title><item>
<title>Un titular suficientemente largo para la prueba</title>
<link>https://example.test/a</link>
<description><![CDATA[<img width="1" src="https://example.test/pixel.gif">
<img width="1200" src="https://example.test/foto.jpg"> Resumen.]]></description>
</item></channel></rss>"""

    items = fetcher.parse_rss(rss, "x", "https://example.test/feed")

    assert [i.image for i in items] == ["https://example.test/foto.jpg"]


def test_no_se_piden_las_paginas_de_los_medios_de_solo_rss():
    def handler(request):
        raise AssertionError(f"petición inesperada: {request.url}")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        meta = fetcher.fetch_page_meta(client, "https://gaceta.es/espana/a")

    assert (meta.author, meta.image) == (None, None)


# --- editoriales -----------------------------------------------------------


@pytest.mark.parametrize(
    "url,expected",
    [
        (
            "https://www.elmundo.es/opinion/2026/12/27/editorial.html",
            date(2026, 12, 27),
        ),
        (
            "https://www.elespanol.com/opinion/editoriales/2026-12-27/editorial-x",
            date(2026, 12, 27),
        ),
        (
            "https://www.lavanguardia.com/opinion/editorial/20261227/editorial-x.html",
            date(2026, 12, 27),
        ),
        (
            "https://www.larazon.es/editoriales/202612276b30/el-tema.html",
            date(2026, 12, 27),
        ),
        (
            "https://www.larazon.es/editoriales/x_202612276b30.html",
            date(2026, 12, 27),
        ),
        ("https://www.elmundo.es/opinion/2026/02/30/editorial.html", None),
        ("https://www.elmundo.es/opinion/20261301/editorial.html", None),
        ("https://www.elmundo.es/opinion/columna-sin-fecha.html", None),
        ("https://www.elmundo.es/opinion/x2026/12/27/editorial.html", None),
    ],
)
def test_url_date_formatos_larazon_e_imposible(url, expected):
    assert fetcher.url_date(url) == expected


NOW = datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc)


def _editorial_source(source_id="cope", name="COPE", home_url="https://www.cope.es"):
    return _source(
        id=source_id,
        name=name,
        home_url=home_url,
        rss_urls=(),
        scrape_home=False,
    )


def _html_page(*links):
    body = "".join(
        f'<h2><a href="{href}">{title}</a></h2>' for href, title in links
    )
    return f"<html><body>{body}</body></html>".encode()


def test_fetch_editorials_html_filtra_regla_y_fecha_mediodia_madrid():
    html = _html_page(
        (
            "/actualidad/linea-editorial/la-crisis/20261227_1.html",
            "La crisis del agua",
        ),
        ("/opinion/columna-de-ana/20261227_2.html", "Columna de Ana"),
        ("/actualidad/linea-editorial/ok", "Otra sin fecha alguna"),
    )
    page = EditorialPage(
        source_id="cope",
        url="https://www.cope.es/actualidad/linea-editorial",
    )

    def handler(request):
        assert request.url.path == "/actualidad/linea-editorial"
        return httpx.Response(200, content=html)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        items, warning = fetcher.fetch_editorials(
            _editorial_source(), page, client, NOW, 7
        )

    assert warning is None
    assert len(items) == 1
    item = items[0]
    assert item.url == (
        "https://www.cope.es/actualidad/linea-editorial/la-crisis/20261227_1.html"
    )
    assert item.position is None
    assert item.heading_level is None
    assert item.origin == "rss"
    assert item.author is None
    assert item.published_at == datetime(
        2026, 12, 27, 11, 0, tzinfo=timezone.utc
    )


def test_fetch_editorials_all_editorial_pone_autor_y_no_filtra():
    html = _html_page(
        ("/opinion/20261227/columna-cualquiera", "Columna cualquiera"),
    )
    page = EditorialPage(
        source_id="expansion",
        url="https://www.expansion.com/opinion/editorial.html",
        all_editorial=True,
    )
    source = _editorial_source(
        "expansion", "Expansión", "https://www.expansion.com"
    )

    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=html)
        )
    ) as client:
        items, warning = fetcher.fetch_editorials(source, page, client, NOW, 7)

    assert warning is None
    assert len(items) == 1
    assert items[0].author == "Editorial"
    assert items[0].published_at == datetime(
        2026, 12, 27, 11, 0, tzinfo=timezone.utc
    )


def test_fetch_editorials_plazo_y_sin_fecha_quedan_fuera():
    html = _html_page(
        ("/opinion/20261201/viejo", "Editorial demasiado viejo"),
        ("/opinion/editorial-sin-fecha", "Editorial sin fecha en la ruta"),
        ("/opinion/20261227/ok", "Editorial dentro del plazo"),
    )
    page = EditorialPage(
        source_id="expansion",
        url="https://www.expansion.com/opinion/editorial.html",
        all_editorial=True,
    )
    source = _editorial_source(
        "expansion", "Expansión", "https://www.expansion.com"
    )

    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=html)
        )
    ) as client:
        items, warning = fetcher.fetch_editorials(source, page, client, NOW, 7)

    assert warning is None
    assert [item.url for item in items] == [
        "https://www.expansion.com/opinion/20261227/ok"
    ]


def test_fetch_editorials_fecha_futura_se_recorta_a_now():
    html = _html_page(
        ("/opinion/20270105/futuro", "Editorial con fecha futura"),
    )
    page = EditorialPage(
        source_id="expansion",
        url="https://www.expansion.com/opinion/editorial.html",
        all_editorial=True,
    )
    source = _editorial_source(
        "expansion", "Expansión", "https://www.expansion.com"
    )

    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=html)
        )
    ) as client:
        items, warning = fetcher.fetch_editorials(source, page, client, NOW, 7)

    assert warning is None
    assert items[0].published_at == NOW


def test_fetch_editorials_rss_lee_fecha_y_rechaza_lo_viejo():
    feed = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Editoriales</title>
  <item>
    <title>Editorial del dia en el feed</title>
    <link>https://okdiario.com/opinion/editoriales/20261227/editorial-x</link>
    <pubDate>Sun, 27 Dec 2026 10:00:00 +0000</pubDate>
  </item>
  <item>
    <title>Editorial antiguo del feed</title>
    <link>https://okdiario.com/opinion/editoriales/20261101/editorial-viejo</link>
    <pubDate>Sun, 01 Nov 2026 10:00:00 +0000</pubDate>
  </item>
</channel></rss>"""
    page = EditorialPage(
        source_id="okdiario",
        url="https://okdiario.com/opinion/editoriales/feed",
        kind="rss",
    )
    source = _editorial_source(
        "okdiario", "OKDIARIO", "https://okdiario.com"
    )

    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=feed)
        )
    ) as client:
        items, warning = fetcher.fetch_editorials(source, page, client, NOW, 7)

    assert warning is None
    assert len(items) == 1
    item = items[0]
    assert item.origin == "rss"
    assert item.position is None
    assert item.heading_level is None
    assert item.published_at == datetime(
        2026, 12, 27, 10, 0, tzinfo=timezone.utc
    )


def test_fetch_editorials_fallo_de_pagina_devuelve_aviso():
    page = EditorialPage(
        source_id="cope",
        url="https://www.cope.es/actualidad/linea-editorial",
    )
    with httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(500))
    ) as client:
        items, warning = fetcher.fetch_editorials(
            _editorial_source(), page, client, NOW, 7
        )

    assert items == []
    assert warning is not None
    assert "https://www.cope.es/actualidad/linea-editorial" in warning
    assert "HTTP 500" in warning


def test_fetch_source_anade_pagina_y_completa_fecha_y_firma_sin_pisar_datos():
    rss = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Feed</title>
  <item>
    <title>Titular original del RSS</title>
    <link>https://okdiario.com/opinion/20261227/editorial-existente-1</link>
    <description>Resumen original</description>
  </item>
</channel></rss>"""
    html = _html_page(
        ("/opinion/20261227/editorial-existente-1", "Titular distinto en la pagina"),
        ("/opinion/20261227/editorial-nueva-2", "Editorial nuevo de la pagina"),
    )

    def handler(request):
        if request.url.path == "/rss":
            return httpx.Response(200, content=rss)
        return httpx.Response(200, content=html)

    source = _source(
        id="okdiario",
        name="OKDIARIO",
        home_url="https://okdiario.com",
        rss_urls=("https://okdiario.com/rss",),
        scrape_home=False,
    )
    page = EditorialPage(
        source_id="okdiario",
        url="https://okdiario.com/opinion/editoriales/",
        all_editorial=True,
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        outcome = fetcher.fetch_source(
            source,
            client,
            15,
            editorial_page=page,
            now=NOW,
            max_age_days=7,
        )

    assert [item.url for item in outcome.items] == [
        "https://okdiario.com/opinion/20261227/editorial-existente-1",
        "https://okdiario.com/opinion/20261227/editorial-nueva-2",
    ]
    existing, new = outcome.items
    assert existing.title == "Titular original del RSS"
    assert existing.summary == "Resumen original"
    assert existing.author == "Editorial"
    assert existing.published_at is not None
    assert new.position is None
    assert new.heading_level is None
    assert new.origin == "rss"
    assert new.author == "Editorial"


def test_fallo_de_la_pagina_no_toca_la_salud_del_medio():
    def handler(request):
        if request.url.path == "/rss":
            return httpx.Response(200, content=RSS_MINIMO)
        return httpx.Response(500)

    source = _source(
        rss_urls=("https://example.test/rss",),
        scrape_home=False,
    )
    page = EditorialPage(
        source_id="fuente",
        url="https://example.test/opinion/editorial",
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        outcome = fetcher.fetch_source(
            source,
            client,
            15,
            editorial_page=page,
            now=NOW,
            max_age_days=7,
        )

    assert outcome.ok is True
    assert outcome.via_proxy is False
    assert outcome.direct_ok is True
    assert outcome.direct_blocked is False
    assert outcome.error is not None
    assert "https://example.test/opinion/editorial" in outcome.error
    assert "HTTP 500" in outcome.error


def test_portada_caida_con_pagina_buena_sigue_en_fallo():
    html = _html_page(
        ("/opinion/editorial/20261227/la-crisis", "Editorial sobre la crisis"),
    )

    def handler(request):
        if request.url.path == "/opinion/editorial":
            return httpx.Response(200, content=html)
        return httpx.Response(500)

    source = _source(
        home_url="https://example.test/",
        rss_urls=(),
        scrape_home=True,
    )
    page = EditorialPage(
        source_id="fuente",
        url="https://example.test/opinion/editorial",
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        outcome = fetcher.fetch_source(
            source,
            client,
            15,
            editorial_page=page,
            now=NOW,
            max_age_days=7,
        )

    assert outcome.ok is False
    assert outcome.via_proxy is False
    assert outcome.direct_ok is False
    assert outcome.direct_blocked is False
    assert [item.url for item in outcome.items] == [
        "https://example.test/opinion/editorial/20261227/la-crisis"
    ]
