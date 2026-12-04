"""Pruebas de sesión, permisos, ajustes por cuenta y cuentas (criterios A4-A11)."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import numpy as np
from fastapi.testclient import TestClient

from laredaccion import accounts, models, storage, userdata
from laredaccion.api import create_app
from laredaccion.config import AISettings, Config, Settings, apply_overrides

UTC = timezone.utc
ADMIN_PASSWORD = "admin-secreto"
USER_PASSWORD = "lector-secreto"


class FakeAI:
    ready = True
    problem = None

    def chat_json(self, kind, system, user, max_tokens=8000):
        return {"match": [], "sections": []}

    def embed(self, kind, texts):
        return np.zeros((len(texts), 4), dtype=np.float32)


class FakePipeline:
    def __init__(self, config, db_path):
        self._config = config
        self._db_path = db_path
        self.triggered = 0
        self.last_report = None

    def settings(self):
        conn = storage.connect(self._db_path)
        try:
            return apply_overrides(
                self._config.settings, userdata.get_overrides(conn)
            )
        finally:
            conn.close()

    def trigger(self):
        self.triggered += 1


def _source():
    return models.SourceDef(
        id="uno",
        name="Uno",
        category="general",
        home_url="https://uno.example",
        rss_urls=(),
        scrape_home=True,
        selector=None,
    )


def _vector():
    return np.asarray([1.0, 0.0, 0.0, 0.0], dtype=np.float32)


def _make(tmp_path):
    db_path = tmp_path / "laredaccion.db"
    conn = storage.connect(db_path)
    storage.sync_sources(conn, [_source()])
    now = datetime.now(UTC)
    items = tuple(
        models.RawItem(
            source_id="uno",
            url=f"https://uno.example/{index}",
            title=f"Titular {index}",
            summary=None,
            section=None,
            image=None,
            published_at=now,
            position=index,
            heading_level=1,
        )
        for index in range(2)
    )
    article_ids = storage.record_fetch(
        conn,
        "uno",
        models.FetchOutcome(ok=True, error=None, items=items),
        now,
    )
    storage.save_enrichment(
        conn,
        [
            models.Enrichment(
                article_id=article_id,
                topic="deportes",
                subtopic=None,
                entities=(),
                kind="deportes",
                scope="espana",
                embedding=_vector(),
            )
            for article_id in article_ids
        ],
    )
    articles = storage.articles_by_ids(conn, article_ids)
    story_id = storage.create_story(conn, articles[0])
    storage.assign_story(conn, articles[1].id, story_id)

    admin = accounts.create_user(
        conn, "admin", "admin@example.com", is_admin=True
    )
    accounts.set_password(conn, admin.id, ADMIN_PASSWORD)
    lector = accounts.create_user(conn, "lector", "lector@example.com")
    accounts.set_password(conn, lector.id, USER_PASSWORD)
    admin_view = userdata.create_view(
        conn, admin.id, "Del admin", "x", _vector()
    )
    conn.close()

    config = Config(
        sources=(_source(),),
        settings=Settings(),
        ai=AISettings(),
        data_dir=tmp_path,
        frontend_dir=None,
        ai_disabled=True,
        port=8098,
    )
    pipeline = FakePipeline(config, db_path)
    app = create_app(config, db_path, pipeline, FakeAI())
    return SimpleNamespace(
        app=app,
        db_path=db_path,
        article_id=article_ids[0],
        story_id=story_id,
        admin_view_id=admin_view.id,
        admin_id=admin.id,
        lector_id=lector.id,
        pipeline=pipeline,
    )


def _client(context, login=None, password=None):
    client = TestClient(context.app)
    if login is not None:
        response = client.post(
            "/api/v1/auth/login",
            json={"login": login, "password": password},
        )
        assert response.status_code == 200, response.text
    return client


def test_login_por_usuario_o_correo_cookie_y_logout(tmp_path):
    context = _make(tmp_path)
    client = TestClient(context.app)

    by_user = client.post(
        "/api/v1/auth/login",
        json={"login": "ADMIN", "password": ADMIN_PASSWORD},
    )
    assert by_user.status_code == 200
    assert by_user.json()["user"] == {
        "id": context.admin_id,
        "username": "admin",
        "email": "admin@example.com",
        "is_admin": True,
    }
    cookie = by_user.headers["set-cookie"].lower()
    assert "lr_session=" in cookie
    assert "httponly" in cookie
    assert "samesite=lax" in cookie

    by_email = client.post(
        "/api/v1/auth/login",
        json={"login": "ADMIN@EXAMPLE.COM", "password": ADMIN_PASSWORD},
    )
    assert by_email.status_code == 200

    session = client.get("/api/v1/session")
    assert session.status_code == 200
    assert session.json()["user"]["id"] == context.admin_id

    out = client.post("/api/v1/auth/logout")
    assert out.status_code == 204
    assert client.get("/api/v1/session").json()["user"] is None
    assert client.post("/api/v1/auth/logout").status_code == 204


def test_login_error_unico_y_bloqueo_al_sexto_intento(tmp_path):
    context = _make(tmp_path)
    client = TestClient(context.app)

    missing = client.post(
        "/api/v1/auth/login",
        json={"login": "nadie", "password": "loquesea"},
    )
    wrong = client.post(
        "/api/v1/auth/login",
        json={"login": "admin", "password": "mala"},
    )
    assert missing.status_code == 401
    assert wrong.status_code == 401
    assert missing.json() == wrong.json() == {
        "error": "Usuario o contraseña incorrectos"
    }

    for _ in range(4):
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"login": "admin", "password": "mala"},
            ).status_code
            == 401
        )
    blocked = client.post(
        "/api/v1/auth/login",
        json={"login": "admin", "password": ADMIN_PASSWORD},
    )
    assert blocked.status_code == 429
    assert blocked.json() == {
        "error": "Demasiados intentos; espera 1 minuto"
    }


def test_bloqueo_por_login_crece_con_los_fallos(tmp_path, monkeypatch):
    context = _make(tmp_path)
    client = TestClient(context.app)
    now = [datetime(2026, 12, 4, 9, 0, tzinfo=UTC)]
    monkeypatch.setattr("laredaccion.api._now", lambda: now[0])
    monkeypatch.setattr(accounts, "authenticate", lambda *args: None)

    def fail():
        return client.post(
            "/api/v1/auth/login",
            json={"login": "admin", "password": "mala"},
        )

    def advance(seconds):
        now[0] += timedelta(seconds=seconds)

    for _ in range(5):
        assert fail().status_code == 401
    blocked = client.post(
        "/api/v1/auth/login", json={"login": "admin", "password": "mala"}
    )
    assert blocked.status_code == 429
    assert blocked.json() == {"error": "Demasiados intentos; espera 1 minuto"}

    # Sexto a noveno fallo: sigue el bloqueo corto.
    for _ in range(4):
        advance(61)
        assert fail().status_code == 401
    advance(61)
    assert fail().status_code == 401
    blocked = client.post(
        "/api/v1/auth/login", json={"login": "admin", "password": "mala"}
    )
    assert blocked.status_code == 429
    assert blocked.json() == {
        "error": "Demasiados intentos; espera 15 minutos"
    }

    # Del décimo al vigésimo: bloqueo de un cuarto de hora y luego una hora.
    for _ in range(10):
        advance(15 * 60 + 1)
        assert fail().status_code == 401
    blocked = client.post(
        "/api/v1/auth/login", json={"login": "admin", "password": "mala"}
    )
    assert blocked.status_code == 429
    assert blocked.json() == {"error": "Demasiados intentos; espera 1 hora"}


def test_limite_de_fallos_por_ip(tmp_path, monkeypatch):
    context = _make(tmp_path)
    client = TestClient(context.app)
    monkeypatch.setattr(accounts, "authenticate", lambda *args: None)

    for index in range(20):
        response = client.post(
            "/api/v1/auth/login",
            json={"login": f"nadie{index}", "password": "mala"},
        )
        assert response.status_code == 401

    blocked = client.post(
        "/api/v1/auth/login",
        json={"login": "nuevo", "password": "mala"},
    )
    assert blocked.status_code == 429
    assert blocked.json() == {
        "error": "Demasiados intentos; espera 15 minutos"
    }


def test_tope_de_entradas_en_fallos_de_login(tmp_path, monkeypatch):
    context = _make(tmp_path)
    client = TestClient(context.app)
    monkeypatch.setattr(accounts, "authenticate", lambda *args: None)
    monkeypatch.setattr("laredaccion.api._LOGIN_FAILURES_MAX_KEYS", 1)
    monkeypatch.setattr(
        "laredaccion.api._LOGIN_BLOCKS",
        ((1, timedelta(minutes=1), "1 minuto"),),
    )

    def fail(login):
        return client.post(
            "/api/v1/auth/login",
            json={"login": login, "password": "mala"},
        )

    assert fail("uno").status_code == 401
    assert fail("dos").status_code == 401
    # «uno» se descartó por el tope: no arrastra el bloqueo de un fallo.
    assert fail("uno").status_code == 401


def test_cambio_de_contrasena_valida_y_cierra_otras_sesiones(tmp_path):
    context = _make(tmp_path)
    first = _client(context, "lector", USER_PASSWORD)
    second = _client(context, "lector", USER_PASSWORD)

    bad = first.post(
        "/api/v1/auth/password",
        json={"current": "mala", "new": "una contraseña nueva"},
    )
    assert bad.status_code == 400
    assert bad.json() == {"error": "La contraseña actual no es correcta"}

    short = first.post(
        "/api/v1/auth/password",
        json={"current": USER_PASSWORD, "new": "corta"},
    )
    assert short.status_code == 400
    assert short.json() == {
        "error": "La contraseña nueva necesita al menos 10 caracteres"
    }

    changed = first.post(
        "/api/v1/auth/password",
        json={"current": USER_PASSWORD, "new": "lector-nuevo"},
    )
    assert changed.status_code == 204
    assert second.get("/api/v1/session").json()["user"] is None
    assert first.get("/api/v1/session").json()["user"]["id"] == context.lector_id


def test_invitacion_info_y_aceptacion(tmp_path):
    context = _make(tmp_path)
    conn = storage.connect(context.db_path)
    try:
        token = accounts.create_invite(conn, context.lector_id)
    finally:
        conn.close()
    client = TestClient(context.app)

    info = client.post("/api/v1/auth/invite/check", json={"token": token})
    assert info.status_code == 200
    assert info.json() == {
        "username": "lector",
        "email": "lector@example.com",
    }
    assert (
        client.post(
            "/api/v1/auth/invite/check", json={"token": "no"}
        ).status_code
        == 404
    )
    assert client.get("/api/v1/auth/invite", params={"token": token}).status_code in (
        404,
        405,
    )

    accepted = client.post(
        "/api/v1/auth/invite",
        json={"token": token, "password": "nueva contraseña"},
    )
    assert accepted.status_code == 200
    assert accepted.json()["user"]["id"] == context.lector_id
    assert client.get("/api/v1/session").json()["user"]["id"] == context.lector_id
    assert (
        client.post(
            "/api/v1/auth/invite",
            json={"token": token, "password": "otra contraseña"},
        ).status_code
        == 404
    )


def test_cabeceras_de_seguridad_y_docs_desactivados(tmp_path):
    context = _make(tmp_path)
    client = TestClient(context.app)

    response = client.get("/api/v1/session")
    assert response.headers["content-security-policy"] == (
        "default-src 'self'; script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' https: data:; "
        "font-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
        "base-uri 'none'; form-action 'self'; object-src 'none'"
    )
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["permissions-policy"] == (
        "camera=(), microphone=(), geolocation=()"
    )
    assert "strict-transport-security" not in response.headers
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    assert client.get("/openapi.json").status_code == 404

    secure = TestClient(context.app, base_url="https://testserver")
    hsts = secure.get("/api/v1/session")
    assert hsts.headers["strict-transport-security"] == (
        "max-age=31536000; includeSubDomains"
    )


def test_csrf_origin_y_content_type(tmp_path):
    context = _make(tmp_path)
    client = TestClient(context.app)

    forbidden = client.post(
        "/api/v1/auth/logout",
        headers={"Origin": "https://malo.example"},
    )
    assert forbidden.status_code == 403
    assert forbidden.json() == {"error": "Origen no permitido"}

    allowed = client.post(
        "/api/v1/auth/logout", headers={"Origin": "http://testserver"}
    )
    assert allowed.status_code == 204

    wrong_type = client.post(
        "/api/v1/auth/login",
        content='{"login": "admin", "password": "x"}',
        headers={"Content-Type": "text/plain"},
    )
    assert wrong_type.status_code == 415
    assert wrong_type.json() == {
        "error": "El cuerpo debe ser application/json"
    }

    # GET con Origin ajeno no se bloquea: es solo lectura.
    assert (
        client.get(
            "/api/v1/session", headers={"Origin": "https://malo.example"}
        ).status_code
        == 200
    )


def test_cookie_secure_si_la_peticion_llega_por_https(tmp_path):
    context = _make(tmp_path)
    client = TestClient(context.app, base_url="https://testserver")

    response = client.post(
        "/api/v1/auth/login",
        json={"login": "admin", "password": ADMIN_PASSWORD},
    )

    assert response.status_code == 200
    cookie = response.headers["set-cookie"].lower()
    assert "secure" in cookie
    assert "httponly" in cookie
    assert "samesite=lax" in cookie


def test_limites_de_vistas_y_texto_de_perfil(tmp_path):
    context = _make(tmp_path)
    lector = _client(context, "lector", USER_PASSWORD)
    vector = _vector()

    too_long_name = lector.post(
        "/api/v1/views", json={"name": "x" * 81, "description": "x"}
    )
    assert too_long_name.status_code == 400
    assert "80 caracteres" in too_long_name.json()["error"]

    too_long_description = lector.post(
        "/api/v1/views", json={"name": "Ciencia", "description": "x" * 501}
    )
    assert too_long_description.status_code == 400
    assert "500 caracteres" in too_long_description.json()["error"]

    conn = storage.connect(context.db_path)
    try:
        for index in range(20):
            userdata.create_view(
                conn,
                context.lector_id,
                f"Vista {index}",
                "x",
                vector,
            )
    finally:
        conn.close()

    too_many = lector.post(
        "/api/v1/views", json={"name": "Una más", "description": "x"}
    )
    assert too_many.status_code == 400
    assert "20 vistas" in too_many.json()["error"]

    profile = lector.patch(
        "/api/v1/settings", json={"profile_text": "x" * 2001}
    )
    assert profile.status_code == 400
    assert "2000 caracteres" in profile.json()["error"]
    assert (
        lector.patch(
            "/api/v1/settings", json={"profile_text": "x" * 2000}
        ).status_code
        == 200
    )


def test_permisos_de_lectura_y_escritura_por_rol(tmp_path):
    context = _make(tmp_path)
    public = TestClient(context.app)
    lector = _client(context, "lector", USER_PASSWORD)
    admin = _client(context, "admin", ADMIN_PASSWORD)

    assert public.get("/api/v1/stories", params={"view": "general"}).status_code == 200
    assert public.get("/api/v1/stories", params={"view": "para-mi"}).status_code == 401
    assert public.get("/api/v1/interest").status_code == 401
    assert public.get("/api/v1/settings").status_code == 401
    assert public.post("/api/v1/events", json={"events": []}).status_code == 401
    assert public.post("/api/v1/views", json={"name": "X"}).status_code == 401
    assert public.post("/api/v1/cycle").status_code == 401
    assert public.get("/api/v1/ai/usage").status_code == 401
    assert public.get("/api/v1/ai/account").status_code == 401
    assert public.delete(f"/api/v1/views/v{context.admin_view_id}").status_code == 401
    assert public.get("/api/v1/users").status_code == 401

    assert lector.get("/api/v1/interest").status_code == 200
    assert lector.get("/api/v1/settings").status_code == 200
    event = {
        "events": [
            {
                "article_id": context.article_id,
                "type": "open",
                "ms": 0,
                "ts": datetime.now(UTC).isoformat(),
            }
        ]
    }
    assert lector.post("/api/v1/events", json=event).status_code == 200

    assert lector.get("/api/v1/status").status_code == 403
    assert lector.get("/api/v1/ai/usage").status_code == 403
    assert lector.get("/api/v1/ai/account").status_code == 403
    assert lector.post("/api/v1/cycle").status_code == 403
    assert lector.get("/api/v1/users").status_code == 403
    assert lector.patch(
        "/api/v1/sources/uno", json={"enabled": False}
    ).status_code == 403
    assert admin.get("/api/v1/status").status_code == 200
    assert admin.get("/api/v1/users").status_code == 200
    assert admin.post("/api/v1/cycle").status_code == 200
    assert context.pipeline.triggered == 1


def test_settings_por_cuenta_y_403_sin_guardar(tmp_path):
    context = _make(tmp_path)
    lector = _client(context, "lector", USER_PASSWORD)
    admin = _client(context, "admin", ADMIN_PASSWORD)

    changed = lector.patch(
        "/api/v1/settings", json={"weights": {"interest": 0.8}}
    )
    assert changed.status_code == 200
    assert changed.json()["weights"]["interest"] == 0.8
    assert changed.json()["weights"]["editorial"] == Settings().weights.editorial

    other = admin.get("/api/v1/settings").json()
    assert other["weights"]["interest"] == Settings().weights.interest

    forbidden = lector.patch(
        "/api/v1/settings", json={"cadence_min": 15}
    )
    assert forbidden.status_code == 403
    assert forbidden.json() == {
        "error": "Solo el administrador puede hacer esto"
    }
    assert admin.get("/api/v1/settings").json()["cadence_min"] == 30

    allowed = admin.patch("/api/v1/settings", json={"cadence_min": 15})
    assert allowed.status_code == 200
    assert lector.get("/api/v1/settings").json()["cadence_min"] == 15


def test_views_sin_sesion_y_por_cuenta(tmp_path):
    context = _make(tmp_path)
    public = TestClient(context.app)
    lector = _client(context, "lector", USER_PASSWORD)
    admin = _client(context, "admin", ADMIN_PASSWORD)

    assert [item["key"] for item in public.get("/api/v1/views").json()["items"]] == [
        "general",
        "deportes",
    ]
    assert [item["key"] for item in admin.get("/api/v1/views").json()["items"]] == [
        "general",
        "deportes",
        "para-mi",
        f"v{context.admin_view_id}",
    ]

    own = admin.post("/api/v1/views", json={"name": "Ciencia", "description": "x"})
    assert own.status_code == 201
    own_key = own.json()["key"]
    repeated_other = lector.post(
        "/api/v1/views", json={"name": "Ciencia", "description": "otra"}
    )
    assert repeated_other.status_code == 201
    other_key = repeated_other.json()["key"]

    assert admin.get(
        "/api/v1/stories", params={"view": f"v{context.admin_view_id}"}
    ).status_code == 200
    assert lector.get(
        "/api/v1/stories", params={"view": f"v{context.admin_view_id}"}
    ).status_code == 404
    assert public.get(
        "/api/v1/stories", params={"view": f"v{context.admin_view_id}"}
    ).status_code == 401

    assert lector.delete(f"/api/v1/views/{own_key}").status_code == 404
    assert lector.delete(f"/api/v1/views/{other_key}").status_code == 204


def test_deportes_no_ensena_interes(tmp_path):
    context = _make(tmp_path)
    conn = storage.connect(context.db_path)
    try:
        userdata.save_profile(
            conn,
            context.admin_id,
            models.InterestProfile(
                weights={"topic:deportes": 1.0},
                vector=_vector(),
                text_hash="",
                text_vector=None,
                updated_at=datetime.now(UTC),
            ),
        )
    finally:
        conn.close()
    admin = _client(context, "admin", ADMIN_PASSWORD)

    body = admin.get("/api/v1/stories", params={"view": "deportes"}).json()

    labels = [
        item["label"]
        for story in body["items"]
        for item in story["explanation"]
    ]
    assert labels
    assert not any("deporte" in label.lower() for label in labels)


def test_crear_cuenta_envia_o_falla_el_correo(tmp_path, monkeypatch):
    context = _make(tmp_path)
    admin = _client(context, "admin", ADMIN_PASSWORD)
    sent = []

    def fake_send(smtp, to, username, link):
        sent.append((to, username, link))
        return None

    monkeypatch.setattr("laredaccion.api.mailer.send_invitation", fake_send)
    created = admin.post(
        "/api/v1/users",
        json={"username": "Nueva", "email": "nueva@example.com"},
    )
    assert created.status_code == 201
    body = created.json()
    assert body["user"]["username"] == "nueva"
    assert body["user"]["is_admin"] is False
    assert body["user"]["active"] is False
    assert body["email_sent"] is True
    assert body["email_error"] is None
    assert body["invite_url"].startswith("http://localhost:8098/#/invitacion/")
    assert sent and sent[0][0] == "nueva@example.com"

    renewed = admin.post(f"/api/v1/users/{body['user']['id']}/invite")
    assert renewed.status_code == 200
    assert set(renewed.json()) == {"invite_url", "email_sent", "email_error"}
    assert renewed.json()["email_sent"] is True

    def failing_send(smtp, to, username, link):
        return "smtp caído"

    monkeypatch.setattr(
        "laredaccion.api.mailer.send_invitation", failing_send
    )
    failed = admin.post(
        "/api/v1/users",
        json={"username": "otra", "email": "otra@example.com"},
    )
    assert failed.status_code == 201
    assert failed.json()["email_sent"] is False
    assert failed.json()["email_error"] == "smtp caído"
    assert failed.json()["invite_url"]

    assert (
        admin.post(
            "/api/v1/users",
            json={"username": "otra", "email": "x@example.com"},
        ).status_code
        == 400
    )


def test_resumen_guardado_y_status_ultimo_ciclo(tmp_path):
    context = _make(tmp_path)
    admin = _client(context, "admin", ADMIN_PASSWORD)
    conn = storage.connect(context.db_path)
    try:
        userdata.save_digest(
            conn, datetime(2026, 12, 3).date(), "hoy", []
        )
    finally:
        conn.close()
    context.pipeline.last_report = SimpleNamespace(
        finished=datetime(2026, 12, 3, 7, 1, tzinfo=UTC)
    )

    session = admin.get("/api/v1/session").json()
    assert session["ai_enabled"] is True
    assert session["last_update"] == "2026-12-03T07:01:00+00:00"

    listing = admin.get("/api/v1/digests").json()
    assert listing["items"][0]["day"] == "2026-12-03"
    assert admin.get("/api/v1/digests/2026-12-03").json()["text"] == "hoy"


def test_ya_no_se_puede_generar_el_resumen_a_mano(tmp_path):
    context = _make(tmp_path)
    admin = _client(context, "admin", ADMIN_PASSWORD)

    assert admin.post("/api/v1/digest").status_code in (404, 405)
