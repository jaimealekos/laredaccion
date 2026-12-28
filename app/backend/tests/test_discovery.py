"""Pruebas del descubrimiento de fuentes, sin red."""

from pathlib import Path
from xml.etree import ElementTree

import httpx
import pytest

from laredaccion import discovery

FIXTURES = Path(__file__).parent / "fixtures"
PORTADAS = FIXTURES / "portadas"
RSS = FIXTURES / "rss"


def _transport(routes):
    """Cliente con respuestas fijas; cualquier otra URL devuelve 404."""

    def handler(request):
        path = request.url.path or "/"
        content = routes.get((request.url.host, path))
        if content is None:
            return httpx.Response(404)
        return httpx.Response(200, content=content)

    return httpx.Client(transport=httpx.MockTransport(handler))


def _feed_without_extra_items(name, keep):
    """Recorta un RSS real a sus primeros `keep` artículos."""
    root = ElementTree.fromstring((RSS / name).read_bytes())
    channel = root.find("channel")
    items = channel.findall("item")
    for item in items[keep:]:
        channel.remove(item)
    return ElementTree.tostring(root, encoding="utf-8", xml_declaration=True)


def _home(host):
    return (PORTADAS / f"{host}.html").read_bytes()


def test_descubre_medio_con_link_alternate():
    routes = {
        ("www.elmundo.es", "/"): _home("www.elmundo.es"),
        ("www.elmundo.es", "/rss/googlenews/portada.xml"): (
            RSS / "elmundo.xml"
        ).read_bytes(),
    }
    with _transport(routes) as client:
        result = discovery.discover(client, "www.elmundo.es", set())

    assert result.id == "elmundo"
    assert result.name == "El Mundo"
    assert result.home_url == "https://www.elmundo.es"
    assert result.rss_urls == (
        "https://www.elmundo.es/rss/googlenews/portada.xml",
    )
    assert result.scrape_home is True
    assert result.home_items >= discovery.DISCOVERY_MIN_HOME_ITEMS
    assert result.rss_items == 26
    assert 0 < len(result.sample) <= discovery.DISCOVERY_MAX_SAMPLE
    assert any(note.startswith("RSS:") for note in result.notes)
    assert any(note.startswith("Portada:") for note in result.notes)


def test_encuentra_el_feed_por_ruta_habitual_sin_link():
    routes = {
        ("www.elconfidencial.com", "/"): _home("www.elconfidencial.com"),
        ("www.elconfidencial.com", "/feed"): (
            RSS / "elconfidencial.xml"
        ).read_bytes(),
    }
    with _transport(routes) as client:
        result = discovery.discover(
            client, "https://www.elconfidencial.com/", set()
        )

    assert result.rss_urls == ("https://www.elconfidencial.com/feed",)
    assert result.scrape_home is True
    assert result.id == "elconfidencial"


def test_medio_sin_rss_usa_solo_la_portada():
    routes = {
        ("www.vozpopuli.com", "/"): _home("www.vozpopuli.com"),
    }
    with _transport(routes) as client:
        result = discovery.discover(client, "www.vozpopuli.com", set())

    assert result.rss_urls == ()
    assert result.rss_items == 0
    assert result.scrape_home is True
    assert result.sample
    assert "Sin RSS: solo portada" in result.notes


def test_elige_el_feed_con_mas_enlaces_en_portada():
    routes = {
        ("www.elmundo.es", "/"): _home("www.elmundo.es"),
        # El declarado en la portada trae solo 5 artículos.
        ("www.elmundo.es", "/rss/googlenews/portada.xml"): (
            _feed_without_extra_items("elmundo.xml", 5)
        ),
        # La ruta habitual trae el feed completo y puntúa más.
        ("www.elmundo.es", "/rss"): (RSS / "elmundo.xml").read_bytes(),
    }
    with _transport(routes) as client:
        result = discovery.discover(client, "www.elmundo.es", set())

    assert result.rss_urls == ("https://www.elmundo.es/rss",)
    assert result.rss_items == 26


def test_id_que_choca_lleva_sufijo_dos():
    routes = {
        ("www.elmundo.es", "/"): _home("www.elmundo.es"),
        ("www.elmundo.es", "/rss/googlenews/portada.xml"): (
            RSS / "elmundo.xml"
        ).read_bytes(),
    }
    with _transport(routes) as client:
        result = discovery.discover(client, "www.elmundo.es", {"elmundo"})

    assert result.id == "elmundo2"


def test_pagina_que_no_carga_da_un_error_generico():
    with _transport({}) as client:
        with pytest.raises(
            discovery.DiscoveryError, match="No se pudo leer esa dirección"
        ):
            discovery.discover(client, "caido.test", set())


def test_direccion_bloqueada_da_un_error_generico():
    from laredaccion import netguard

    client = netguard.SafeClient(
        resolver=lambda host: {"example.test": ["93.184.216.34"]}.get(
            host, ["10.0.0.1"]
        ),
        transport=httpx.MockTransport(lambda request: httpx.Response(200)),
    )
    with client:
        with pytest.raises(
            discovery.DiscoveryError, match="Esa dirección no está permitida"
        ):
            discovery.discover(client, "http://127.0.0.1/", set())


def test_pagina_sin_titulares_ni_rss_es_error():
    routes = {
        ("vacio.test", "/"): b"<html><body><p>Nada</p></body></html>",
    }
    with _transport(routes) as client:
        with pytest.raises(
            discovery.DiscoveryError, match="ni RSS ni portada legible"
        ):
            discovery.discover(client, "vacio.test", set())


def _h5_home():
    """Portada sintética como la de El Salto (03/12): titulares en <h5>."""
    cards = "".join(
        f'<div class="card"><h5 class="card-title"><a href="/seccion/noticia-{n}">'
        f"Titular número {n} de una portada que usa encabezados de quinto nivel</a></h5></div>"
        for n in range(12)
    )
    return (
        '<html><head><title>www.elsalto.example - Últimas noticias</title></head>'
        f"<body><h2>Recomendadas</h2>{cards}</body></html>"
    ).encode()


def test_titulares_en_h5_usan_selector_de_reserva_y_ruta_y_nombre_limpio():
    client = _transport({("www.elsalto.example", "/mundo/"): _h5_home()})
    with client:
        found = discovery.discover(client, "www.elsalto.example/mundo/", set())
    assert found.scrape_home is True
    assert found.selector == "h1, h2, h3, h4, h5, h6"
    assert found.home_items == 12
    assert found.home_url == "https://www.elsalto.example/mundo"
    assert found.name == "elsalto"
    assert found.sample[0].startswith("Titular número 0")
