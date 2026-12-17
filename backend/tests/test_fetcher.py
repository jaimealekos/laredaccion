"""Pruebas del módulo de descarga y normalización de titulares."""

import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest

from laredaccion import fetcher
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


def test_parse_rss_recorta_el_resumen_a_500_caracteres():
    xml = (
        b"<rss version=\"2.0\"><channel><item>"
        b"<title>Titular</title><link>https://example.test/t</link>"
        b"<description>"
        + b"a" * 600
        + b"</description></item></channel></rss>"
    )

    items = fetcher.parse_rss(xml, "fuente")

    assert len(items) == 1
    assert items[0].summary is not None
    assert len(items[0].summary) == 500


def test_parse_rss_omite_enlace_no_normalizable():
    xml = (
        b"<rss version=\"2.0\"><channel>"
        b"<item><title>Valido</title><link>https://example.test/ok</link></item>"
        b"<item><title>Invalido</title><link>http://[::1</link></item>"
        b"</channel></rss>"
    )

    items = fetcher.parse_rss(xml, "fuente")

    assert [item.url for item in items] == ["https://example.test/ok"]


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


def test_fetch_source_lee_el_feed_json_de_wordpress():
    payload = json.dumps(
        [
            {
                "link": "https://efe.com/mundo/2026-12-16/noticia",
                "date_gmt": "2026-12-16T10:30:00",
                "title": {"rendered": "Titular de EFE"},
                "excerpt": {"rendered": "<p>Entradilla</p>"},
            }
        ]
    ).encode("utf-8")

    def handler(request):
        if request.url.path == "/wp-json/wp/v2/posts":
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
