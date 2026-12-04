"""Pruebas de la red saliente protegida (SSRF, tamaños y TLS)."""

import httpx
import pytest

from laredaccion import netguard

PUBLIC = "93.184.216.34"
PRIVATE = "10.0.0.1"


def _client(handler, addresses=None, **kwargs):
    """Cliente con transporte falso y resolvedor DNS inyectable."""
    mapping = addresses or {}

    def resolver(host):
        return mapping.get(host, [PUBLIC])

    return netguard.SafeClient(
        resolver=resolver,
        transport=httpx.MockTransport(handler),
        **kwargs,
    )


def _ok(request):
    return httpx.Response(200, content=b"ok")


def test_rechaza_esquema_file():
    with _client(_ok) as client:
        with pytest.raises(netguard.BlockedURL, match="esquema"):
            client.get("file:///etc/passwd")


def test_rechaza_puerto_no_permitido():
    with _client(_ok) as client:
        with pytest.raises(netguard.BlockedURL, match="puerto 22"):
            client.get("https://example.test:22/")


@pytest.mark.parametrize(
    "address,motivo",
    [
        ("10.1.2.3", "privada"),
        ("127.0.0.1", "bucle local"),
        ("169.254.169.254", "link-local"),
        ("::1", "bucle local"),
        ("::ffff:10.0.0.1", "privada"),
        ("100.64.0.1", ""),
        ("0.0.0.0", "no especificada"),
    ],
)
def test_bloquea_direcciones_no_publicas(address, motivo):
    with _client(_ok, {"example.test": [address]}) as client:
        with pytest.raises(netguard.BlockedURL) as error:
            client.get("https://example.test/")

    assert "destino no permitido" in str(error.value)
    assert motivo in str(error.value)


def test_bloquea_si_alguna_direccion_resuelta_es_privada():
    def resolver(host):
        return [PUBLIC, PRIVATE]

    client = netguard.SafeClient(
        resolver=resolver,
        transport=httpx.MockTransport(_ok),
    )
    with client:
        with pytest.raises(netguard.BlockedURL, match="privada"):
            client.get("https://example.test/")


def test_redireccion_a_ip_privada_se_bloquea():
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(
            302, headers={"location": "https://privado.test/dentro"}
        )

    with _client(handler, {"privado.test": [PRIVATE]}) as client:
        with pytest.raises(netguard.BlockedURL, match="privada"):
            client.get("https://example.test/empieza")

    assert calls == ["https://example.test/empieza"]


def test_sigue_redirecciones_publicas():
    def handler(request):
        if request.url.path == "/empieza":
            return httpx.Response(302, headers={"location": "/final"})
        return httpx.Response(200, content=b"final")

    with _client(handler) as client:
        response = client.get("https://example.test/empieza")

    assert response.status_code == 200
    assert response.content == b"final"
    assert str(response.url) == "https://example.test/final"


def test_cadena_de_redirecciones_tiene_tope():
    def handler(request):
        return httpx.Response(302, headers={"location": "/siguiente"})

    with _client(handler) as client:
        with pytest.raises(netguard.TooManyRedirects, match="redirecciones"):
            client.get("https://example.test/primera")


def test_cuerpo_de_seis_mib_se_corta():
    body = b"a" * (6 * 1024 * 1024)

    with _client(lambda request: httpx.Response(200, content=body)) as client:
        with pytest.raises(
            netguard.ResponseTooLarge,
            match="la respuesta pasa de 5 MiB",
        ):
            client.get("https://example.test/grande")


def test_rebinding_conecta_a_la_primera_direccion_validada():
    resolutions = []

    def resolver(host):
        resolutions.append(host)
        return [PUBLIC] if len(resolutions) == 1 else [PRIVATE]

    def handler(request):
        return httpx.Response(200, content=b"contenido")

    client = netguard.SafeClient(
        resolver=resolver,
        transport=httpx.MockTransport(handler),
    )
    with client:
        response = client.get("https://example.test/nota")

    assert response.status_code == 200
    assert len(resolutions) == 1


def test_conserva_host_en_la_peticion():
    seen = {}

    def handler(request):
        seen["host"] = request.headers["host"]
        seen["url"] = str(request.url)
        return httpx.Response(200, content=b"ok")

    with _client(handler) as client:
        client.get("https://example.test/ruta")

    assert seen["host"] == "example.test"
    assert seen["url"] == "https://example.test/ruta"


def test_el_transporte_conecta_a_la_ip_fijada():
    class FakeBackend:
        def __init__(self):
            self.calls = []

        def connect_tcp(
            self, host, port, timeout=None, local_address=None, socket_options=None
        ):
            self.calls.append((host, port))
            return object()

        def connect_unix_socket(self, path, timeout=None, socket_options=None):
            return object()

        def sleep(self, seconds):
            pass

    inner = FakeBackend()
    backend = netguard._PinnedBackend(inner)
    netguard._pin("example.test", PUBLIC)

    backend.connect_tcp("example.test", 443)

    assert inner.calls == [(PUBLIC, 443)]


def test_allow_private_permite_destinos_locales():
    with _client(
        _ok, {"example.test": [PRIVATE]}, allow_private=True
    ) as client:
        response = client.get("https://example.test/")

    assert response.status_code == 200


def test_allow_private_por_defecto_apagado(monkeypatch):
    monkeypatch.delenv(netguard.ALLOW_PRIVATE_ENV, raising=False)

    with _client(_ok, {"example.test": [PRIVATE]}) as client:
        with pytest.raises(netguard.BlockedURL):
            client.get("https://example.test/")


def test_respuesta_comprimida_se_lee_una_sola_vez():
    import gzip

    body = "<html>Portada con tildes: áéíóú</html>".encode("utf-8")

    def handler(request):
        return httpx.Response(
            200,
            content=gzip.compress(body),
            headers={"content-encoding": "gzip", "content-type": "text/html; charset=utf-8"},
        )

    with _client(handler) as client:
        response = client.get("https://example.test/")

    assert response.content == body
    assert "áéíóú" in response.text


def test_corta_la_lectura_si_pasa_del_plazo_total(monkeypatch):
    def handler(request):
        return httpx.Response(
            200, content=(chunk for chunk in (b"uno", b"dos"))
        )

    calls = {"n": 0}

    def fake_monotonic():
        calls["n"] += 1
        return 0.0 if calls["n"] < 4 else 100.0

    monkeypatch.setattr(netguard.time, "monotonic", fake_monotonic)

    with _client(handler, total_timeout_s=1.0) as client:
        with pytest.raises(netguard.FetchError, match="plazo"):
            client.get("https://example.test/goteo")


def test_falta_el_pin_lanza_blocked_url():
    class FakeBackend:
        def __init__(self):
            self.calls = []

        def connect_tcp(
            self, host, port, timeout=None, local_address=None, socket_options=None
        ):
            self.calls.append((host, port))
            return object()

        def connect_unix_socket(self, path, timeout=None, socket_options=None):
            return object()

        def sleep(self, seconds):
            pass

    inner = FakeBackend()
    backend = netguard._PinnedBackend(inner)
    netguard._PINS.by_host = {}

    with pytest.raises(netguard.BlockedURL, match="falta la dirección validada"):
        backend.connect_tcp("example.test", 443)

    assert inner.calls == []
