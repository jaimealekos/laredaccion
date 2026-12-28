"""Pruebas de la API pública, sus solicitudes y el RSS, sin red."""

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import numpy as np
from fastapi.testclient import TestClient

from laredaccion import accounts, mailer, models, public_api, storage
from laredaccion.api import create_app
from laredaccion.config import AISettings, Config, Settings, apply_overrides
from laredaccion.readcache import ReadCache

UTC = timezone.utc
_DIMS = 1024
ADMIN_PASSWORD = "admin-secreto"


class FakePipeline:
    def __init__(self, config, db_path):
        self._config = config
        self._db_path = db_path
        self.last_report = None

    def settings(self):
        conn = storage.connect(self._db_path)
        try:
            return apply_overrides(
                self._config.settings, storage_overrides(conn)
            )
        finally:
            conn.close()

    def trigger(self):
        pass


def storage_overrides(conn):
    from laredaccion import userdata

    return userdata.get_overrides(conn)


def _source_def(source_id):
    return models.SourceDef(
        id=source_id,
        name=source_id.title(),
        category="general",
        home_url=f"https://{source_id}.example",
        rss_urls=(),
        scrape_home=True,
        selector=None,
    )


def _item(source_id, index, title, now, summary="Resumen de prueba"):
    return models.RawItem(
        source_id=source_id,
        url=f"https://{source_id}.example/{index}",
        title=title,
        summary=summary,
        section=None,
        image=None,
        published_at=now,
        position=index,
        heading_level=1,
    )


def _vector():
    return np.full(_DIMS, 0.0, dtype=np.float32)


def _enrich(conn, article_ids, topic="sociedad"):
    storage.save_enrichment(
        conn,
        [
            models.Enrichment(
                article_id=article_id,
                topic=topic,
                subtopic=None,
                entities=(),
                kind="noticia",
                scope="espana",
                embedding=_vector(),
            )
            for article_id in article_ids
        ],
    )


def _build_db(tmp_path):
    db_path = tmp_path / "laredaccion.db"
    conn = storage.connect(db_path)
    sources = [
        _source_def("elpais"),
        _source_def("elmundo"),
        _source_def("tercero"),
    ]
    storage.sync_sources(conn, sources)
    admin = accounts.create_user(
        conn, "admin", "admin@example.com", is_admin=True
    )
    accounts.set_password(conn, admin.id, ADMIN_PASSWORD)
    now = datetime.now(UTC)
    ids = []
    for source_id in ("elpais", "elmundo"):
        ids += storage.record_fetch(
            conn,
            source_id,
            models.FetchOutcome(
                ok=True,
                error=None,
                items=(_item(source_id, 0, f"Titular de {source_id}", now),),
            ),
            now,
        )
    solo_id = storage.record_fetch(
        conn,
        "tercero",
        models.FetchOutcome(
            ok=True,
            error=None,
            items=(_item("tercero", 0, "Titular en solitario", now),),
        ),
        now,
    )[0]
    _enrich(conn, ids + [solo_id])
    articles = storage.articles_by_ids(conn, ids)
    story_id = storage.create_story(conn, articles[0])
    storage.assign_story(conn, articles[1].id, story_id)
    storage.save_generated_title(
        conn,
        story_id,
        "El Barcelona gana 0-6 al Málaga",
        now,
        2,
        [],
    )
    solo_story_id = storage.create_story(
        conn, storage.articles_by_ids(conn, [solo_id])[0]
    )
    conn.close()
    return db_path, admin.id, story_id, solo_story_id


def _build_client(tmp_path):
    db_path, admin_id, story_id, solo_story_id = _build_db(tmp_path)
    config = Config(
        sources=(),
        settings=Settings(),
        ai=AISettings(),
        data_dir=tmp_path,
        frontend_dir=None,
        ai_disabled=True,
        port=8098,
        public_url="http://redaccion.example",
    )
    pipeline = FakePipeline(config, db_path)
    app = create_app(config, db_path, pipeline, None)
    client = TestClient(app)
    login = client.post(
        "/api/v1/auth/login",
        json={"login": "admin", "password": ADMIN_PASSWORD},
    )
    assert login.status_code == 200, login.text
    return SimpleNamespace(
        client=client,
        db_path=db_path,
        admin_id=admin_id,
        story_id=story_id,
        solo_story_id=solo_story_id,
        config=config,
        app=app,
    )


def _request(client, name="Ana", email="ana@example.com", purpose="Quiero leer el RSS en mi lector."):
    return client.post(
        "/api/v1/api-requests",
        json={"name": name, "email": email, "purpose": purpose},
    )


def _approved_key(client):
    created = _request(client)
    assert created.status_code == 201, created.text
    listed = client.get("/api/v1/api-clients").json()["items"]
    client_id = listed[0]["id"]
    approved = client.post(f"/api/v1/api-clients/{client_id}/approve")
    assert approved.status_code == 200, approved.text
    return client_id, approved.json()["key"]


# --- módulo -----------------------------------------------------------------


def test_create_approve_authenticate_y_revoke(tmp_path):
    db_path, _, _, _ = _build_db(tmp_path)
    conn = storage.connect(db_path)
    now = datetime.now(UTC)
    try:
        created = public_api.create_request(
            conn, "Ana", "ana@example.com", "Quiero el RSS", now
        )
        assert created.status == "pending"
        assert created.key_hint is None
        assert [item.id for item in public_api.list_clients(conn)] == [created.id]

        key = public_api.approve(conn, created.id, now)
        assert key
        assert len(key) >= 32
        approved = public_api.get_client(conn, created.id)
        assert approved.status == "approved"
        assert approved.key_hint == key[-4:]
        assert approved.requests == 0

        used = public_api.authenticate(conn, key, now + timedelta(minutes=1))
        assert used is not None
        assert used.requests == 1
        assert used.last_used_at is not None
        assert public_api.authenticate(conn, "inventada", now) is None

        public_api.revoke(conn, created.id, now)
        assert public_api.authenticate(conn, key, now) is None
        assert public_api.get_client(conn, created.id).status == "revoked"
    finally:
        conn.close()


def test_reject_solo_admite_pendientes(tmp_path):
    db_path, _, _, _ = _build_db(tmp_path)
    conn = storage.connect(db_path)
    now = datetime.now(UTC)
    try:
        created = public_api.create_request(
            conn, "Ana", "ana@example.com", "Quiero el RSS", now
        )
        public_api.reject(conn, created.id, now)
        assert public_api.get_client(conn, created.id).status == "rejected"
        try:
            public_api.reject(conn, created.id, now)
        except ValueError as exc:
            assert "estado" in str(exc)
        else:  # pragma: no cover - la prueba debe fallar si no lanza
            raise AssertionError("reject debía rechazar una solicitud no pendiente")
    finally:
        conn.close()


# --- API HTTP ---------------------------------------------------------------


def test_solicitud_publica_valida_y_queda_pendiente(tmp_path):
    context = _build_client(tmp_path)
    client = context.client

    response = _request(client)

    assert response.status_code == 201
    assert response.json() == {"status": "pending"}
    assert response.headers["cache-control"] == "no-store"
    items = client.get("/api/v1/api-clients").json()["items"]
    assert items[0]["status"] == "pending"
    assert "key_hash" not in items[0]


def test_solicitud_rechaza_nombre_correo_y_proposito(tmp_path):
    client = _build_client(tmp_path).client

    assert _request(client, name="A").status_code == 400
    assert _request(client, email="ana.example.com").status_code == 400
    assert _request(client, purpose="corta").status_code == 400


def test_tres_solicitudes_por_ip_y_hora(tmp_path):
    client = _build_client(tmp_path).client

    assert _request(client, email="a@example.com").status_code == 201
    assert _request(client, email="b@example.com").status_code == 201
    assert _request(client, email="c@example.com").status_code == 201
    blocked = _request(client, email="d@example.com")

    assert blocked.status_code == 429
    assert "3 solicitudes" in blocked.json()["error"]


def test_aprobar_envia_la_clave_una_vez_y_autentica(tmp_path):
    context = _build_client(tmp_path)
    client = context.client
    client_id, key = _approved_key(client)

    approved = client.get("/api/v1/api-clients").json()["items"][0]
    assert approved["id"] == client_id
    assert approved["status"] == "approved"
    assert approved["key_hint"] == key[-4:]
    assert approved["requests"] == 0

    header = client.get(
        "/api/public/v1/stories",
        headers={"X-API-Key": key},
    )
    assert header.status_code == 200, header.text
    assert header.headers["cache-control"] == "no-store"
    assert client.get("/api/public/v1/stories").status_code == 401
    assert (
        client.get("/api/public/v1/stories", headers={"X-API-Key": "otra"}).status_code
        == 401
    )
    query = client.get("/api/public/v1/stories", params={"key": key})
    assert query.status_code == 200
    assert client.get("/api/v1/api-clients").json()["items"][0]["requests"] == 2


def test_rechazar_y_revocar_segun_estado(tmp_path):
    context = _build_client(tmp_path)
    client = context.client
    client_id, key = _approved_key(client)

    assert client.post(f"/api/v1/api-clients/{client_id}/reject").status_code == 409
    assert client.post(f"/api/v1/api-clients/{client_id}/revoke").status_code == 200
    assert client.get("/api/public/v1/stories", params={"key": key}).status_code == 401
    assert client.post(f"/api/v1/api-clients/{client_id}/revoke").status_code == 409
    assert client.post("/api/v1/api-clients/9999/approve").status_code == 404


def test_historias_publicas_solo_grupos_y_con_url(tmp_path):
    context = _build_client(tmp_path)
    client = context.client
    _, key = _approved_key(client)

    response = client.get("/api/public/v1/stories", params={"key": key})

    assert response.status_code == 200
    items = response.json()["items"]
    assert [item["id"] for item in items] == [context.story_id]
    story = items[0]
    assert story["title"] == "El Barcelona gana 0-6 al Málaga"
    assert story["generated"] is True
    assert story["n_sources"] == 2
    assert story["url"] == (
        f"http://redaccion.example/#/historia/{context.story_id}"
    )
    assert {article["source_name"] for article in story["articles"]} == {
        "Elpais",
        "Elmundo",
    }


def test_historias_publicas_filtra_por_palabra_y_fecha(tmp_path):
    context = _build_client(tmp_path)
    client = context.client
    _, key = _approved_key(client)
    today = datetime.now(UTC).astimezone(models.TZ).date().isoformat()

    generated = client.get(
        "/api/public/v1/stories", params={"key": key, "q": "Barcelona"}
    )
    assert len(generated.json()["items"]) == 1
    headline = client.get(
        "/api/public/v1/stories", params={"key": key, "q": "Titular"}
    )
    assert len(headline.json()["items"]) == 1
    summary = client.get(
        "/api/public/v1/stories", params={"key": key, "q": "Resumen"}
    )
    assert summary.json()["items"] == []

    inverted = client.get(
        "/api/public/v1/stories",
        params={"key": key, "from": today, "to": "2020-01-01"},
    )
    assert inverted.status_code == 400
    too_long = client.get(
        "/api/public/v1/stories",
        params={"key": key, "from": "2020-01-01", "to": "2020-03-01"},
    )
    assert too_long.status_code == 400


def test_limite_por_clave_es_configurable(tmp_path):
    context = _build_client(tmp_path)
    client = context.client
    ctx, key = _approved_key(client)

    patched = client.patch(
        "/api/v1/settings", json={"public_api_rate_per_hour": 2}
    )
    assert patched.status_code == 200, patched.text

    assert client.get("/api/public/v1/stories", params={"key": key}).status_code == 200
    assert client.get("/api/public/v1/stories", params={"key": key}).status_code == 200
    blocked = client.get("/api/public/v1/stories", params={"key": key})
    assert blocked.status_code == 429
    assert "2 peticiones" in blocked.json()["error"]


def test_rss_devuelve_xml_con_guid_y_escapado(tmp_path):
    context = _build_client(tmp_path)
    client = context.client
    _, key = _approved_key(client)

    response = client.get("/api/public/v1/rss", params={"key": key})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/rss+xml")
    assert response.headers["cache-control"] == "no-store"
    body = response.text
    assert "<rss version=\"2.0\">" in body
    assert f"laredaccion-story-{context.story_id}" in body
    assert "<guid isPermaLink=\"false\">" in body
    assert "El Barcelona gana 0-6 al Málaga" in body
    assert client.get("/api/public/v1/rss").status_code == 401


def test_avisa_al_administrador_y_manda_la_clave(tmp_path, monkeypatch):
    context = _build_client(tmp_path)
    client = context.client
    calls = []

    def fake_send(smtp, recipients, subject, body):
        calls.append((recipients, subject, body))
        return None

    monkeypatch.setattr(mailer, "send_alert", fake_send)
    monkeypatch.setattr(
        mailer,
        "effective_smtp",
        lambda conn, env: (mailer.SmtpSettings(host="smtp.example"), "web"),
    )
    created = _request(client)
    assert created.status_code == 201
    assert calls[0][0] == ["admin@example.com"]
    assert calls[0][1] == "Nueva solicitud de acceso a la API"

    client_id = client.get("/api/v1/api-clients").json()["items"][0]["id"]
    approved = client.post(f"/api/v1/api-clients/{client_id}/approve")
    assert approved.status_code == 200
    assert approved.json()["emailed"] is True
    assert calls[1][0] == ["ana@example.com"]
    assert approved.json()["key"] in calls[1][2]


def test_el_registro_de_accesos_no_guarda_la_clave():
    import logging

    from laredaccion.main import HideApiKey

    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, '%s - "%s %s"', (
            "1.2.3.4", "GET", "/api/public/v1/rss?key=SECRETO&q=paro",
        ), None,
    )
    HideApiKey().filter(record)
    assert "SECRETO" not in record.getMessage()
    assert "q=paro" in record.getMessage()


def test_rss_enlaza_cada_historia_una_sola_vez_y_escapa_comillas():
    items = [{
        "id": 7, "title": "Titular", "url": "/#/historia/7",
        "first_seen": "2026-12-13T10:00:00+00:00",
        "articles": [{
            "source_name": "Uno", "title": "T\x01", "url": 'https://u.example/a"b',
        }],
    }]
    xml = public_api.rss(items, "https://redaccion.example/")
    assert "<link>https://redaccion.example/#/historia/7</link>" in xml
    assert "\x01" not in xml
    assert '"b' not in xml.split("<description>", 2)[2]


def test_historias_publicas_usan_titular_y_entradilla_de_la_redaccion(tmp_path):
    context = _build_client(tmp_path)
    conn = storage.connect(context.db_path)
    try:
        storage.save_story_redaction(
            conn,
            context.story_id,
            "Titular propio de La Redacción",
            "Entradilla propia de la historia.",
            ["Párrafo uno.", "Párrafo dos."],
            "modelo",
            "prompt",
            "input",
            [],
            datetime.now(UTC),
        )
    finally:
        conn.close()
    _, key = _approved_key(context.client)

    story = context.client.get(
        "/api/public/v1/stories", params={"key": key}
    ).json()["items"][0]
    assert story["title"] == "Titular propio de La Redacción"
    assert story["summary"] == "Entradilla propia de la historia."
    found = context.client.get(
        "/api/public/v1/stories", params={"key": key, "q": "La Redacción"}
    ).json()["items"]
    assert [item["id"] for item in found] == [context.story_id]
    rss = context.client.get(
        "/api/public/v1/rss", params={"key": key}
    ).text
    assert "Titular propio de La Redacción" in rss
    assert "Entradilla propia de la historia." in rss


def test_public_stories_excluye_resultados_de_sorteo(tmp_path):
    db_path, _, story_id, _ = _build_db(tmp_path)
    conn = storage.connect(db_path)
    now = datetime.now(UTC)
    try:
        ids = []
        for source_id in ("elpais", "elmundo"):
            ids += storage.record_fetch(
                conn,
                source_id,
                models.FetchOutcome(
                    ok=True,
                    error=None,
                    items=(
                        _item(
                            source_id,
                            9,
                            "Bonoloto: 28, 30, 36, 42, 44 y 47, números premiados",
                            now,
                        ),
                    ),
                ),
                now,
            )
        _enrich(conn, ids)
        articles = storage.articles_by_ids(conn, ids)
        lottery_story = storage.create_story(conn, articles[0])
        storage.assign_story(conn, articles[1].id, lottery_story)

        front_ids = []
        for source_id in ("elpais", "elmundo"):
            front_ids += storage.record_fetch(
                conn,
                source_id,
                models.FetchOutcome(
                    ok=True,
                    error=None,
                    items=(
                        _item(
                            source_id,
                            8,
                            "Portada del domingo 20 de diciembre",
                            now,
                        ),
                    ),
                ),
                now,
            )
        _enrich(conn, front_ids)
        front_articles = storage.articles_by_ids(conn, front_ids)
        front_story = storage.create_story(conn, front_articles[0])
        storage.assign_story(conn, front_articles[1].id, front_story)

        day = now.astimezone(models.TZ).date()
        items = public_api.public_stories(
            conn, Settings(), day, day, None, 10, 0
        )

        found = [item["id"] for item in items]
        assert story_id in found
        assert lottery_story not in found
        assert front_story not in found
    finally:
        conn.close()
