"""Pruebas del bot de X, con la firma del ejemplo y HTTP simulado."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest

from laredaccion import models, storage, xbot

UTC = timezone.utc
NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
CREDENTIALS = {
    "api_key": "xvz1evFS4wEEPTGEFPHBog",
    "api_secret": "kAcSOqF21Fu85e7zjz7ZN2U4ZRhfV3WpwPAoE3Z7kBw",
    "access_token": "370773112-GmHxMAgYyLbNEtIKZeRNFsMKPR9EyMZeS9weJAEb",
    "access_secret": "LswwdoUaIvS8ltyTt5jkRh4J50vUPVVHtR2YPi5kE",
}


def _database(tmp_path):
    return storage.connect(tmp_path / "xbot.db")


def _save(conn, daily_limit=10):
    xbot.save_config(
        conn,
        **CREDENTIALS,
        daily_limit=daily_limit,
        now=NOW,
    )


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_oauth_signature_reproduce_el_ejemplo_documentado():
    params = {
        "include_entities": "true",
        "oauth_consumer_key": CREDENTIALS["api_key"],
        "oauth_nonce": "kYjzVBB8Y0ZFabxSWbWovY3uYSQ2pTgmZeNu2VS4cg",
        "oauth_signature_method": "HMAC-SHA1",
        "oauth_timestamp": "1318622958",
        "oauth_token": CREDENTIALS["access_token"],
        "oauth_version": "1.0",
        "status": "Hello Ladies + Gentlemen, a signed OAuth request!",
    }

    signature = xbot.oauth_signature(
        "POST",
        "https://api.twitter.com/1.1/statuses/update.json",
        params,
        CREDENTIALS["api_secret"],
        CREDENTIALS["access_secret"],
    )

    # Valor que da la documentación de Twitter («Creating a signature»).
    assert signature == "hCtSmYh+iHYCEqBWrE7C7hYmtUk="


def test_oauth_signature_reproduce_el_ejemplo_de_la_especificacion():
    # OAuth Core 1.0, apéndice A.5: GET con parámetros de consulta.
    params = {
        "file": "vacation.jpg",
        "size": "original",
        "oauth_consumer_key": "dpf43f3p2l4k3l03",
        "oauth_token": "nnch734d00sl2jdk",
        "oauth_signature_method": "HMAC-SHA1",
        "oauth_timestamp": "1191242096",
        "oauth_nonce": "kllo9940pd9333jh",
        "oauth_version": "1.0",
    }

    signature = xbot.oauth_signature(
        "GET",
        "http://photos.example.net/photos",
        params,
        "kd94hf93k423kf44",
        "pfkkdhi9sl3r4s00",
    )

    assert signature == "tR3+Ty81lMeYAr/Fid0kMTYa/WM="


def test_enqueue_valida_la_longitud_y_guarda_pendiente(tmp_path):
    conn = _database(tmp_path)
    try:
        item_id = xbot.enqueue(
            conn, "Hola a todos", "https://example.com/noticia", "prueba", NOW
        )
        item = xbot.queue(conn)[0]

        assert item["id"] == item_id
        assert item["status"] == "pending"
        assert item["attempts"] == 0
        assert item["url"] == "https://example.com/noticia"

        with pytest.raises(ValueError, match="280"):
            xbot.enqueue(conn, "x" * 258, "https://example.com", "prueba", NOW)

        # Sin URL cuentan los caracteres literales.
        assert xbot.enqueue(conn, "x" * 280, None, "prueba", NOW)
        with pytest.raises(ValueError, match="280"):
            xbot.enqueue(conn, "x" * 281, None, "prueba", NOW)
    finally:
        conn.close()


def test_sin_credenciales_no_publica(tmp_path):
    conn = _database(tmp_path)
    try:
        xbot.enqueue(conn, "Hola", None, "prueba", NOW)
        calls = []

        def handler(request):
            calls.append(request)
            return httpx.Response(201, json={"data": {"id": "1"}})

        assert xbot.post_due(conn, _client(handler), NOW) == 0
        assert calls == []
        assert xbot.queue(conn)[0]["status"] == "pending"
    finally:
        conn.close()


def test_post_due_publica_firma_y_marca_enviado(tmp_path):
    conn = _database(tmp_path)
    try:
        _save(conn)
        xbot.enqueue(conn, "Hola", "https://example.com/a", "prueba", NOW)
        seen = {}

        def handler(request):
            seen["url"] = str(request.url)
            seen["auth"] = request.headers["Authorization"]
            seen["body"] = request.read()
            return httpx.Response(201, json={"data": {"id": "12345"}})

        assert xbot.post_due(conn, _client(handler), NOW) == 1

        item = xbot.queue(conn)[0]
        assert seen["url"] == xbot.TWEET_URL
        assert seen["auth"].startswith("OAuth ")
        assert 'oauth_signature="' in seen["auth"]
        assert b'"text": "Hola https://example.com/a"' in seen["body"]
        assert item["status"] == "sent"
        assert item["tweet_id"] == "12345"
        assert item["sent_at"] is not None
    finally:
        conn.close()


def test_post_due_reintenta_429_y_5xx_y_falla_al_tercer_intento(tmp_path):
    conn = _database(tmp_path)
    try:
        _save(conn)
        item_id = xbot.enqueue(conn, "Hola", None, "prueba", NOW)
        responses = [httpx.Response(429), httpx.Response(503), httpx.Response(500)]

        def handler(request):
            return responses.pop(0)

        client = _client(handler)
        assert xbot.post_due(conn, client, NOW) == 0
        assert xbot.queue(conn)[0]["status"] == "pending"
        assert xbot.queue(conn)[0]["attempts"] == 1

        assert xbot.post_due(conn, client, NOW) == 0
        assert xbot.queue(conn)[0]["status"] == "pending"
        assert xbot.queue(conn)[0]["attempts"] == 2

        assert xbot.post_due(conn, client, NOW) == 0
        item = next(row for row in xbot.queue(conn) if row["id"] == item_id)
        assert item["status"] == "failed"
        assert item["attempts"] == 3
        assert "HTTP 500" in item["error"]
    finally:
        conn.close()


def test_post_due_marca_fallido_un_4xx_sin_reintentar(tmp_path):
    conn = _database(tmp_path)
    try:
        _save(conn)
        xbot.enqueue(conn, "Hola", None, "prueba", NOW)

        def handler(request):
            return httpx.Response(400, json={"detail": "Texto no válido"})

        assert xbot.post_due(conn, _client(handler), NOW) == 0
        item = xbot.queue(conn)[0]
        assert item["status"] == "failed"
        assert "HTTP 400" in item["error"]
    finally:
        conn.close()


def test_post_due_cuenta_el_limite_diario_de_madrid(tmp_path):
    conn = _database(tmp_path)
    try:
        _save(conn, daily_limit=1)
        xbot.enqueue(conn, "Primero", None, "prueba", NOW)
        xbot.enqueue(conn, "Segundo", None, "prueba", NOW)

        def handler(request):
            return httpx.Response(201, json={"data": {"id": "1"}})

        assert xbot.post_due(conn, _client(handler), NOW) == 1
        assert xbot.sent_today(conn, NOW) == 1
        pending = [item for item in xbot.queue(conn) if item["status"] == "pending"]
        assert [item["text"] for item in pending] == ["Segundo"]
    finally:
        conn.close()


def test_credenciales_cifradas_pistas_y_descarte(tmp_path):
    conn = _database(tmp_path)
    try:
        _save(conn)
        raw = conn.execute(
            "SELECT api_key, api_secret, access_token, access_secret FROM x_config"
        ).fetchone()
        assert raw["api_key"].startswith("v1:")
        assert raw["access_secret"].startswith("v1:")

        config = xbot.get_config(conn)
        assert config is not None
        assert xbot.is_active(config) is True
        assert xbot.hints(config) == {
            "api_key": "HBog",
            "api_secret": "7kBw",
            "access_token": "JAEb",
            "access_secret": "i5kE",
        }

        item_id = xbot.enqueue(conn, "Hola", None, "prueba", NOW)
        assert xbot.discard(conn, item_id)["status"] == "discarded"
        with pytest.raises(ValueError, match="pendiente"):
            xbot.discard(conn, item_id)
        with pytest.raises(KeyError, match="no existe"):
            xbot.discard(conn, 999)

        xbot.delete_config(conn)
        assert xbot.get_config(conn) is None
    finally:
        conn.close()


def test_un_201_con_cuerpo_raro_queda_enviado_y_no_se_repite(tmp_path):
    conn = _database(tmp_path)
    try:
        _save(conn)
        xbot.enqueue(conn, "Hola", None, "prueba", NOW)
        calls = []

        def handler(request):
            calls.append(request)
            return httpx.Response(201, content=b"no es json")

        assert xbot.post_due(conn, _client(handler), NOW) == 1
        assert xbot.post_due(conn, _client(handler), NOW) == 0

        item = xbot.queue(conn)[0]
        assert item["status"] == "sent"
        assert item["tweet_id"] == ""
        assert len(calls) == 1
    finally:
        conn.close()


def test_un_fallo_definitivo_no_guarda_hora_de_envio(tmp_path):
    conn = _database(tmp_path)
    try:
        _save(conn)
        xbot.enqueue(conn, "Hola", None, "prueba", NOW)

        def handler(request):
            return httpx.Response(503)

        for _ in range(xbot.MAX_ATTEMPTS):
            xbot.post_due(conn, _client(handler), NOW)

        item = xbot.queue(conn)[0]
        assert item["status"] == "failed"
        assert item["sent_at"] is None
    finally:
        conn.close()


def test_el_limite_diario_se_reinicia_a_medianoche_de_madrid(tmp_path):
    conn = _database(tmp_path)
    try:
        _save(conn, daily_limit=1)
        xbot.enqueue(conn, "Primero", None, "prueba", NOW)
        xbot.enqueue(conn, "Segundo", None, "prueba", NOW)
        # 22:50 UTC del 13/12 son las 23:50 en Madrid; 23:10 UTC, las 00:10 del 14.
        before = datetime(2026, 12, 13, 22, 50, tzinfo=UTC)
        after = datetime(2026, 12, 13, 23, 10, tzinfo=UTC)

        def handler(request):
            return httpx.Response(201, json={"data": {"id": "1"}})

        assert xbot.post_due(conn, _client(handler), before) == 1
        assert xbot.post_due(conn, _client(handler), before) == 0
        assert xbot.post_due(conn, _client(handler), after) == 1
        assert xbot.sent_today(conn, after) == 1
    finally:
        conn.close()
