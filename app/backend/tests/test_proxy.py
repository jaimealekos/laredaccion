"""Pruebas del proxy de descarga y del enrutado por medio, sin red."""

import gzip
import logging
import sqlite3
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from laredaccion import fetcher, netguard, proxy, storage
from laredaccion.config import ProxySettings
from laredaccion.models import FetchOutcome, RawItem, SourceRow

UTC = timezone.utc
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
PUBLIC = "93.184.216.34"

RSS_OK = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Medio</title>
<item>
  <title>Titular de prueba suficientemente largo</title>
  <link>https://medio.example/nota</link>
</item>
</channel></rss>
"""


def _client(handler):
    return netguard.SafeClient(
        resolver=lambda host: [PUBLIC],
        transport=httpx.MockTransport(handler),
    )


def _source(mode="auto"):
    return SourceRow(
        id="medio",
        name="Medio",
        category="general",
        home_url="https://medio.example/",
        rss_urls=("https://medio.example/rss",),
        scrape_home=False,
        selector=None,
        enabled=True,
        cadence_min=None,
        proxy_mode=mode,
    )


def _state(streak=0, until=None):
    return proxy.SourceProxyState("medio", streak, until)


def _db(tmp_path):
    conn = storage.connect(tmp_path / "proxy.db")
    storage.sync_sources(
        conn,
        [
            type(
                "Def",
                (),
                {
                    "id": "medio",
                    "name": "Medio",
                    "category": "general",
                    "home_url": "https://medio.example/",
                    "rss_urls": ("https://medio.example/rss",),
                    "scrape_home": False,
                    "selector": None,
                },
            )()
        ],
    )
    return conn


# --- A3: enrutado ----------------------------------------------------------


def test_auto_403_directo_reintenta_por_el_proxy_y_deja_nota():
    direct = _client(lambda request: httpx.Response(403))
    proxied = _client(lambda request: httpx.Response(200, content=RSS_OK))
    plan = proxy.ProxyPlan("auto", proxied)

    outcome = fetcher.fetch_source(_source(), direct, 15, plan)

    assert outcome.ok is True
    assert outcome.via_proxy is True
    assert outcome.direct_blocked is True
    assert outcome.direct_ok is False
    assert "directo: HTTP 403; por proxy" in (outcome.error or "")
    assert outcome.items


def test_auto_404_no_se_reintenta_por_el_proxy():
    calls = []

    def proxy_handler(request):
        calls.append(str(request.url))
        return httpx.Response(200, content=RSS_OK)

    direct = _client(lambda request: httpx.Response(404))
    proxied = _client(proxy_handler)
    plan = proxy.ProxyPlan("auto", proxied)

    outcome = fetcher.fetch_source(_source(), direct, 15, plan)

    assert outcome.ok is False
    assert outcome.via_proxy is False
    assert outcome.direct_blocked is False
    assert calls == []


def test_auto_500_no_se_reintenta_por_el_proxy():
    calls = []
    proxied = _client(
        lambda request: (calls.append(1), httpx.Response(200))[1]
    )
    direct = _client(lambda request: httpx.Response(500))

    outcome = fetcher.fetch_source(
        _source(), direct, 15, proxy.ProxyPlan("auto", proxied)
    )

    assert outcome.ok is False
    assert calls == []


def test_always_sin_proxy_da_su_error():
    direct = _client(lambda request: httpx.Response(200, content=RSS_OK))
    plan = proxy.plan_for("always", _state(), NOW, None)

    outcome = fetcher.fetch_source(_source("always"), direct, 15, plan)

    assert outcome.ok is False
    assert outcome.error == proxy.PROXY_REQUIRED_ERROR


def test_direct_nunca_usa_el_proxy():
    calls = []

    def proxy_handler(request):
        calls.append(str(request.url))
        return httpx.Response(200, content=RSS_OK)

    direct = _client(lambda request: httpx.Response(403))
    proxied = _client(proxy_handler)
    plan = proxy.plan_for("direct", _state(), NOW, proxied)

    outcome = fetcher.fetch_source(_source("direct"), direct, 15, plan)

    assert outcome.ok is False
    assert outcome.via_proxy is False
    assert calls == []


@pytest.mark.parametrize(
    "reason",
    [
        "HTTP 404",
        "HTTP 500",
        "la respuesta pasa de 5 MiB",
        "la cadena pasa de 5 redirecciones",
        "InvalidURL: URL inválida",
        f"{netguard.BLOCKED_PREFIX}: dirección privada",
    ],
)
def test_errores_que_no_reintentan_por_el_proxy(reason):
    assert proxy.is_blocking_or_network(reason) is False


@pytest.mark.parametrize(
    "reason",
    [
        "HTTP 401",
        "HTTP 403",
        "HTTP 407",
        "HTTP 429",
        "HTTP 451",
        "HTTP 503",
        "ConnectError: [Errno 111] Connection refused",
        "ReadTimeout: timed out",
    ],
)
def test_errores_de_bloqueo_o_red_que_reintentan_por_el_proxy(reason):
    assert proxy.is_blocking_or_network(reason) is True


# --- Memoria del automático -------------------------------------------------


def test_memoria_tras_dos_fallos_va_al_proxy_y_al_vencer_vuelve_a_directo(
    tmp_path,
):
    conn = _db(tmp_path)
    try:
        settings = ProxySettings(stick_after=2, stick_hours=6)
        assert proxy.register_direct_failure(
            conn, "medio", settings, NOW
        ).direct_fail_streak == 1
        state = proxy.register_direct_failure(
            conn, "medio", settings, NOW
        )
        assert state.direct_fail_streak == 2
        assert state.proxy_until == NOW + timedelta(hours=6)

        proxied = object()
        while_active = proxy.plan_for("auto", state, NOW, proxied)
        assert while_active.stick is True

        expired = proxy.plan_for(
            "auto", state, NOW + timedelta(hours=7), proxied
        )
        assert expired.stick is False

        reset = proxy.reset_direct_failures(conn, "medio")
        assert reset.direct_fail_streak == 0
        assert reset.proxy_until is None
    finally:
        conn.close()


def test_always_y_direct_no_escriben_memoria(tmp_path):
    conn = _db(tmp_path)
    try:
        settings = ProxySettings()
        assert proxy.source_state(conn, "medio").direct_fail_streak == 0
        # El pipeline solo llama a la memoria con modo `auto`; comprobamos que
        # los otros modos no la usan al construir su plan.
        plan = proxy.plan_for("always", _state(5, NOW), NOW, object())
        assert plan.stick is False
        plan = proxy.plan_for("direct", _state(5, NOW), NOW, object())
        assert plan.proxy_client is None
        assert settings.stick_after == 2
    finally:
        conn.close()


# --- Configuración y salud --------------------------------------------------


@pytest.mark.parametrize(
    "value,fragment",
    [
        ("", "Escribe la dirección"),
        ("proxy.example:8080", "http://"),
        ("ftp://proxy.example:8080", "http://"),
        ("https://proxy.example", "puerto"),
        ("https://user:pass@proxy.example:8080", "usuario ni contraseña"),
        ("https://proxy.example:8080/ruta", "esquema, host y puerto"),
    ],
)
def test_validate_url_rechaza_direcciones_invalidas(value, fragment):
    with pytest.raises(proxy.ProxyConfigError, match=fragment):
        proxy.validate_url(value)


def test_validate_url_normaliza():
    assert (
        proxy.validate_url("HTTPS://Proxy.Example:8443/")
        == "https://proxy.example:8443"
    )


def test_validate_url_rechaza_http_con_credenciales_en_la_url():
    with pytest.raises(proxy.ProxyConfigError, match="https://"):
        proxy.validate_url("http://usuario:clave@proxy.example:8080")


@pytest.mark.parametrize(
    "username,password", [("usuario", "clave"), ("usuario", None), (None, "clave")]
)
def test_save_config_rechaza_http_con_credenciales(
    tmp_path, username, password
):
    conn = _db(tmp_path)
    try:
        with pytest.raises(proxy.ProxyConfigError, match="https://"):
            proxy.save_config(
                conn,
                url="http://proxy.example:8080",
                username=username,
                password=password,
                enabled=True,
                now=NOW,
            )
        assert proxy.get_config(conn) is None
    finally:
        conn.close()


def test_save_config_admite_http_sin_credenciales(tmp_path):
    conn = _db(tmp_path)
    try:
        proxy.save_config(
            conn,
            url="http://proxy.example:8080",
            username=None,
            password=None,
            enabled=True,
            now=NOW,
        )
        assert proxy.get_config(conn).url == "http://proxy.example:8080"
    finally:
        conn.close()


def test_build_client_avisa_de_http_guardado_con_credenciales(caplog):
    config = proxy.ProxyConfig(
        "http://proxy.example:8080", "usuario", "secreto123", True
    )
    with caplog.at_level(logging.WARNING):
        client = proxy.build_client(config, ProxySettings(), 1024)
        client.close()

    assert "http:// con usuario o contraseña" in caplog.text
    assert "secreto123" not in caplog.text


def test_password_se_guarda_cifrada_y_se_devuelve_descifrada(tmp_path):
    conn = _db(tmp_path)
    try:
        proxy.save_config(
            conn,
            url="https://proxy.example:8080",
            username="usuario",
            password="secreto",
            enabled=True,
            now=NOW,
        )
        raw = conn.execute(
            "SELECT password FROM proxy_config WHERE id = 1"
        ).fetchone()["password"]
        assert raw.startswith("v1:")
        assert "secreto" not in raw

        saved = proxy.get_config(conn)
        assert saved.password == "secreto"
    finally:
        conn.close()


def test_health_cuenta_usos_por_proxy_en_24_horas(tmp_path):
    conn = _db(tmp_path)
    try:
        outcome = FetchOutcome(
            ok=True,
            error=None,
            items=(
                RawItem(
                    source_id="medio",
                    url="https://medio.example/a",
                    title="Titular",
                    summary=None,
                    section=None,
                    image=None,
                    published_at=None,
                    position=None,
                    heading_level=None,
                ),
            ),
            via_proxy=True,
        )
        storage.record_fetch(conn, "medio", outcome, NOW)
        proxy.record_health(conn, ok=True, now=NOW, latency_ms=80)

        health = proxy.health(conn, NOW)
        assert health.uses_24h == 1
        assert health.last_ok_at == NOW
        assert health.last_latency_ms == 80
    finally:
        conn.close()


def test_prueba_con_407_da_el_error_claro(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "laredaccion.netguard.default_resolver",
        lambda host: [PUBLIC],
    )
    conn = _db(tmp_path)
    try:
        config = proxy.ProxyConfig(
            "https://proxy.example:8080", "usuario", "clave", True
        )
        result = proxy.test_proxy(
            conn,
            config,
            "https://medio.example/",
            ProxySettings(),
            1024 * 1024,
            NOW,
            transport=httpx.MockTransport(
                lambda request: httpx.Response(407)
            ),
        )
        assert result["ok"] is False
        assert result["status"] == 407
        assert result["error"] == proxy.PROXY_AUTH_ERROR
        assert proxy.health(conn, NOW).last_error == proxy.PROXY_AUTH_ERROR
    finally:
        conn.close()


def test_la_pagina_del_articulo_sigue_el_modo_de_su_medio():
    def direct(request):
        return httpx.Response(403)

    def proxied(request):
        return httpx.Response(
            200,
            content=(
                b'<html><head><meta property="og:image" '
                b'content="https://medio.example/foto.jpg">'
                b'<meta name="author" content="Firma"></head></html>'
            ),
        )

    meta = fetcher.fetch_page_meta(
        _client(direct),
        "https://medio.example/nota",
        proxy.ProxyPlan("auto", _client(proxied)),
    )

    assert meta.via_proxy is True
    assert meta.author == "Firma"
    assert meta.image == "https://medio.example/foto.jpg"


# --- Seguridad SSRF con proxy -----------------------------------------------


@pytest.mark.parametrize(
    "address",
    ["10.0.0.5", "127.0.0.1", "169.254.10.20"],
)
def test_el_proxy_no_salta_la_proteccion_ssrf(address):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(200)

    client = netguard.SafeClient(
        resolver=lambda host: [address],
        proxy="https://proxy.example:8080",
        transport=httpx.MockTransport(handler),
    )
    try:
        with pytest.raises(netguard.BlockedURL):
            client.get("https://medio.example/rss")
    finally:
        client.close()

    assert calls == []


def test_el_proxy_valida_cada_redireccion():
    calls = []

    def resolver(host):
        return [PUBLIC] if host == "medio.example" else ["192.168.1.20"]

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(
            302, headers={"location": "https://interno.example/datos"}
        )

    client = netguard.SafeClient(
        resolver=resolver,
        proxy="https://proxy.example:8080",
        transport=httpx.MockTransport(handler),
    )
    try:
        with pytest.raises(netguard.BlockedURL):
            client.get("https://medio.example/rss")
    finally:
        client.close()

    assert calls == ["https://medio.example/rss"]
    assert all("interno.example" not in url for url in calls)


def test_get_proxied_valida_antes_de_pedir(monkeypatch):
    calls = []
    validated = []
    original = netguard._validate

    def spy(url, resolver, allow_private):
        validated.append(url)
        return original(url, resolver, allow_private)

    monkeypatch.setattr(netguard, "_validate", spy)
    client = netguard.SafeClient(
        resolver=lambda host: ["127.0.0.1"],
        proxy="https://proxy.example:8080",
        transport=httpx.MockTransport(
            lambda request: (
                calls.append(str(request.url)),
                httpx.Response(200),
            )[1]
        ),
    )
    try:
        with pytest.raises(netguard.BlockedURL):
            client.get("https://medio.example/rss")
    finally:
        client.close()

    # Si `SafeClient.get` dejara de llamar a `_validate`, esta prueba falla.
    assert validated == ["https://medio.example/rss"]
    assert calls == []


# --- Lectura acotada por el proxy -------------------------------------------

def test_cliente_por_proxy_usa_lectura_acotada_para_gzip_anidado(monkeypatch):
    monkeypatch.setattr(netguard, "default_resolver", lambda host: [PUBLIC])
    body = gzip.compress(gzip.compress(b"x" * 1024))
    config = proxy.ProxyConfig("https://proxy.example:8080", None, None, True)
    client = proxy.build_client(
        config,
        ProxySettings(),
        1024 * 1024,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                stream=httpx.ByteStream(body),
                headers={"content-encoding": "gzip, gzip"},
            )
        ),
    )
    try:
        with pytest.raises(netguard.FetchError, match="codificación de contenido"):
            client.get("https://medio.example/rss")
    finally:
        client.close()


def test_cliente_por_proxy_corta_gzip_que_pasa_del_tope(monkeypatch):
    monkeypatch.setattr(netguard, "default_resolver", lambda host: [PUBLIC])
    body = gzip.compress(b"\0" * (200 * 1024))
    config = proxy.ProxyConfig("https://proxy.example:8080", None, None, True)
    client = proxy.build_client(
        config,
        ProxySettings(),
        64 * 1024,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                stream=httpx.ByteStream(body),
                headers={"content-encoding": "gzip"},
            )
        ),
    )
    try:
        with pytest.raises(
            netguard.ResponseTooLarge, match="la respuesta pasa de"
        ):
            client.get("https://medio.example/rss")
    finally:
        client.close()


# --- Migración --------------------------------------------------------------


def test_migracion_pone_auto_y_via_proxy_cero_en_bases_existentes(tmp_path):
    path = tmp_path / "vieja.db"
    old = sqlite3.connect(path)
    old.executescript(
        """
        CREATE TABLE sources (
          id TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL,
          home_url TEXT NOT NULL, rss_urls TEXT NOT NULL,
          scrape_home INTEGER NOT NULL, selector TEXT,
          enabled INTEGER NOT NULL DEFAULT 1, cadence_min INTEGER,
          origin TEXT NOT NULL DEFAULT 'config',
          removed INTEGER NOT NULL DEFAULT 0
        );
        INSERT INTO sources
          (id, name, category, home_url, rss_urls, scrape_home)
        VALUES ('viejo', 'Viejo', 'general', 'https://viejo.example', '[]', 0);
        CREATE TABLE fetches (
          id INTEGER PRIMARY KEY, source_id TEXT NOT NULL, ts TEXT NOT NULL,
          ok INTEGER NOT NULL, error TEXT, n_items INTEGER NOT NULL
        );
        INSERT INTO fetches (source_id, ts, ok, n_items)
        VALUES ('viejo', '2026-12-05T10:00:00+00:00', 1, 0);
        PRAGMA user_version = 1;
        """
    )
    old.commit()
    old.close()

    conn = storage.connect(path)
    try:
        source = conn.execute(
            "SELECT proxy_mode FROM sources WHERE id = 'viejo'"
        ).fetchone()
        fetch = conn.execute(
            "SELECT via_proxy FROM fetches LIMIT 1"
        ).fetchone()
        assert source["proxy_mode"] == "auto"
        assert fetch["via_proxy"] == 0
    finally:
        conn.close()


def test_is_proxy_failure_distingue_transporte_de_respuesta_del_medio():
    assert proxy.is_proxy_failure(None) is False
    assert proxy.is_proxy_failure("HTTP 403") is False
    assert proxy.is_proxy_failure("HTTP 503") is False
    assert proxy.is_proxy_failure("El proxy no responde") is True
    assert proxy.is_proxy_failure("ConnectError: sin conexión") is True
