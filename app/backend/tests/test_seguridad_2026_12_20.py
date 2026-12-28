"""Pruebas de los arreglos de seguridad del 2026-12-20, sin red."""

import hashlib
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from laredaccion import (
    accounts,
    config,
    mailer,
    models,
    public_api,
    storage,
)
from laredaccion.api import NotFound, _failure_key, create_app
from laredaccion.config import AISettings, Config, Settings
from laredaccion.readcache import ReadCache

UTC = timezone.utc
ADMIN_PASSWORD = "admin-secreto"


class FakePipeline:
    def __init__(self, config):
        self._config = config
        self.last_report = None

    def settings(self):
        return self._config.settings

    def trigger(self):
        pass


class FakeAI:
    def __init__(self, embed_error=None):
        self.ready = True
        self.problem = None
        self._embed_error = embed_error

    def chat_json(self, kind, system, user, max_tokens=8000):
        return {"match": []}

    def embed(self, kind, texts):
        if self._embed_error is not None:
            raise self._embed_error
        return np.zeros((len(texts), 4), dtype=np.float32)


def _source(source_id):
    return models.SourceDef(
        id=source_id,
        name=source_id.title(),
        category="general",
        home_url=f"https://{source_id}.example",
        rss_urls=(),
        scrape_home=True,
        selector=None,
    )


def _make(tmp_path, settings=None, ai=True, cache=None):
    db_path = tmp_path / "laredaccion.db"
    sources = (_source("uno"), _source("dos"))
    conn = storage.connect(db_path)
    try:
        storage.sync_sources(conn, sources)
        admin = accounts.create_user(
            conn, "admin", "admin@example.com", is_admin=True
        )
        accounts.set_password(conn, admin.id, ADMIN_PASSWORD)
    finally:
        conn.close()
    cfg = Config(
        sources=sources,
        settings=settings or Settings(),
        ai=AISettings(),
        data_dir=tmp_path,
        frontend_dir=None,
        ai_disabled=True,
        port=8098,
    )
    pipeline = FakePipeline(cfg)
    fake_ai = FakeAI() if ai is True else (ai if ai else None)
    app = create_app(
        cfg, db_path, pipeline, fake_ai, read_cache=cache
    )
    return SimpleNamespace(
        app=app,
        db_path=db_path,
        config=cfg,
        pipeline=pipeline,
        admin_id=admin.id,
        cache=cache or app.state,
    )


def _login(client, login="admin", password=ADMIN_PASSWORD):
    response = client.post(
        "/api/v1/auth/login",
        json={"login": login, "password": password},
    )
    assert response.status_code == 200, response.text
    return response


def _session_client(context):
    conn = storage.connect(context.db_path)
    try:
        token = accounts.create_session(conn, context.admin_id)
    finally:
        conn.close()
    client = TestClient(context.app)
    client.cookies.set(accounts.SESSION_COOKIE, token)
    return client


def _seed_story(conn, source_ids, title, when, key, embedding=True):
    ids = []
    for source_id in source_ids:
        item = models.RawItem(
            source_id=source_id,
            url=f"https://{source_id}.example/{key}",
            title=f"{title} {source_id}",
            summary=f"Resumen de {title}",
            section=None,
            image=None,
            published_at=when,
            position=0,
            heading_level=1,
        )
        ids += storage.record_fetch(
            conn,
            source_id,
            models.FetchOutcome(ok=True, error=None, items=(item,)),
            when,
        )
    storage.save_enrichment(
        conn,
        [
            models.Enrichment(
                article_id=article_id,
                topic="sociedad",
                subtopic=None,
                entities=(),
                kind="noticia",
                scope="espana",
                embedding=np.asarray(
                    [1.0, 0.0, 0.0, 0.0], dtype=np.float32
                ),
            )
            for article_id in ids
        ],
    )
    articles = storage.articles_by_ids(conn, ids)
    story_id = storage.create_story(conn, articles[0])
    for article in articles[1:]:
        storage.assign_story(conn, article.id, story_id)
    return story_id


# 1. semáforo de scrypt y fallo anotado antes del hash
def test_semaforo_de_hash_limita_y_responde_429(tmp_path, monkeypatch):
    context = _make(
        tmp_path, Settings(password_hash_concurrency=1)
    )
    monkeypatch.setattr(accounts, "HASH_SLOT_TIMEOUT_S", 0.05)
    entered = threading.Event()
    release = threading.Event()

    def blocking_verify(password, stored):
        entered.set()
        release.wait(5)
        return False

    monkeypatch.setattr(accounts, "verify_password", blocking_verify)

    def first():
        client = TestClient(context.app)
        client.post(
            "/api/v1/auth/login",
            json={"login": "admin", "password": "mala"},
        )

    thread = threading.Thread(target=first)
    thread.start()
    try:
        assert entered.wait(5)
        client = TestClient(context.app)
        busy = client.post(
            "/api/v1/auth/login",
            json={"login": "admin", "password": "mala"},
        )
        assert busy.status_code == 429
        assert busy.json() == {
            "error": "Demasiados intentos a la vez; prueba en unos segundos"
        }

        # Aceptar invitación también pasa por el semáforo.
        invite = client.post(
            "/api/v1/auth/invite",
            json={"token": "x", "password": "una contraseña larga"},
        )
        assert invite.status_code == 429
        assert invite.json()["error"] == (
            "Demasiados intentos a la vez; prueba en unos segundos"
        )

        # Cambiar contraseña también.
        with_session = _session_client(context)
        changed = with_session.post(
            "/api/v1/auth/password",
            json={"current": "mala", "new": "otra contraseña larga"},
        )
        assert changed.status_code == 429
        assert changed.json()["error"] == (
            "Demasiados intentos a la vez; prueba en unos segundos"
        )
    finally:
        release.set()
        thread.join(timeout=5)


def test_login_anota_el_fallo_antes_del_hash(tmp_path, monkeypatch):
    context = _make(
        tmp_path, Settings(password_hash_concurrency=4)
    )
    entered = threading.Event()
    release = threading.Event()
    calls = []
    lock = threading.Lock()

    def fake_authenticate(conn, login, password):
        with lock:
            calls.append(login)
            position = len(calls)
        if position == 1:
            entered.set()
            release.wait(5)
        return None

    monkeypatch.setattr(accounts, "authenticate", fake_authenticate)

    def first():
        client = TestClient(context.app)
        client.post(
            "/api/v1/auth/login",
            json={"login": "admin", "password": "mala"},
        )

    thread = threading.Thread(target=first)
    thread.start()
    try:
        assert entered.wait(5)
        client = TestClient(context.app)
        for _ in range(4):
            response = client.post(
                "/api/v1/auth/login",
                json={"login": "admin", "password": "mala"},
            )
            assert response.status_code == 401
        blocked = client.post(
            "/api/v1/auth/login",
            json={"login": "admin", "password": "mala"},
        )
        assert blocked.status_code == 429
        assert blocked.json() == {
            "error": "Demasiados intentos; espera 1 minuto"
        }
        assert len(calls) == 5
    finally:
        release.set()
        thread.join(timeout=5)


# 2. bloqueo por cuenta e IP (usuario y correo normalizados al id)
def test_bloqueo_por_pareja_usuario_ip_no_afecta_a_otra_ip(tmp_path):
    context = _make(tmp_path)
    atacante = TestClient(context.app, client=("1.1.1.1", 123))
    dueno = TestClient(context.app, client=("2.2.2.2", 123))

    for _ in range(5):
        response = atacante.post(
            "/api/v1/auth/login",
            json={"login": "admin", "password": "mala"},
        )
        assert response.status_code == 401

    # El correo de la misma cuenta comparte el contador de esa pareja.
    by_email = atacante.post(
        "/api/v1/auth/login",
        json={"login": "admin@example.com", "password": "mala"},
    )
    assert by_email.status_code == 429

    # Otra IP no queda bloqueada por los fallos del atacante.
    _login(dueno)


# 3. max_length en login/contraseña y claves de fallos con sha256
def test_max_length_en_modelos_de_login_y_contrasena(tmp_path):
    context = _make(tmp_path)
    client = TestClient(context.app)

    too_long_login = client.post(
        "/api/v1/auth/login",
        json={"login": "a" * 255, "password": "x" * 10},
    )
    assert too_long_login.status_code == 400

    too_long_password = client.post(
        "/api/v1/auth/login",
        json={"login": "admin", "password": "x" * 1025},
    )
    assert too_long_password.status_code == 400

    invite = client.post(
        "/api/v1/auth/invite",
        json={"token": "x", "password": "x" * 1025},
    )
    assert invite.status_code == 400

    session = _session_client(context)
    changed = session.post(
        "/api/v1/auth/password",
        json={"current": ADMIN_PASSWORD, "new": "x" * 1025},
    )
    assert changed.status_code == 400

    assert _failure_key("Admin") == hashlib.sha256(
        b"Admin"
    ).hexdigest()


# 4. cambio de contraseña usa el mismo contador que el login
def test_cambio_de_contrasena_cuenta_fallos_con_el_contador_del_login(
    tmp_path, monkeypatch
):
    context = _make(tmp_path)
    session = _session_client(context)
    monkeypatch.setattr(accounts, "verify_password", lambda p, s: False)

    for _ in range(5):
        wrong = session.post(
            "/api/v1/auth/password",
            json={"current": "mala", "new": "nueva contraseña larga"},
        )
        assert wrong.status_code == 400

    blocked = session.post(
        "/api/v1/auth/password",
        json={"current": "mala", "new": "nueva contraseña larga"},
    )
    assert blocked.status_code == 429

    login = TestClient(context.app).post(
        "/api/v1/auth/login",
        json={"login": "admin", "password": ADMIN_PASSWORD},
    )
    assert login.status_code == 429


# 5. tope de cuerpo en middleware
def test_middleware_rechaza_cuerpo_mayor_que_el_tope(tmp_path):
    context = _make(tmp_path, Settings(max_body_bytes=1024))
    client = TestClient(context.app)

    with_length = client.post(
        "/api/v1/auth/login",
        json={"login": "a" * 2000, "password": "x"},
    )
    assert with_length.status_code == 413
    assert with_length.json() == {
        "error": "El cuerpo de la petición es demasiado grande"
    }
    assert set(with_length.json()) == {"error"}

    # Sin Content-Length: se corta al leer el cuerpo.
    without_length = client.post(
        "/api/v1/auth/login",
        content=iter([b"{", b" " * 2048, b"}"]),
        headers={"Content-Type": "application/json"},
    )
    assert without_length.status_code == 413
    assert without_length.json()["error"] == (
        "El cuerpo de la petición es demasiado grande"
    )


# 6. búsqueda sin embeddings y términos de menos de 3 caracteres
def test_busqueda_ignora_terminos_cortos_y_no_trae_embeddings(tmp_path):
    context = _make(tmp_path)
    now = datetime.now(UTC)
    conn = storage.connect(context.db_path)
    try:
        ids = storage.record_fetch(
            conn,
            "uno",
            models.FetchOutcome(
                ok=True,
                error=None,
                items=(
                    models.RawItem(
                        source_id="uno",
                        url="https://uno.example/debate",
                        title="El debate de la ley",
                        summary=None,
                        section=None,
                        image=None,
                        published_at=now,
                        position=0,
                        heading_level=1,
                    ),
                ),
            ),
            now,
        )
        storage.save_enrichment(
            conn,
            [
                models.Enrichment(
                    article_id=ids[0],
                    topic="sociedad",
                    subtopic=None,
                    entities=(),
                    kind="noticia",
                    scope="espana",
                    embedding=np.asarray(
                        [3.0, 4.0, 0.0, 0.0], dtype=np.float32
                    ),
                )
            ],
        )
        assert storage.search(conn, "de", 10) == []
        found = storage.search(conn, "de debate", 10)
        assert len(found) == 1
        assert found[0].title == "El debate de la ley"
        assert found[0].embedding is None
    finally:
        conn.close()

    client = TestClient(context.app)
    assert client.get(
        "/api/v1/search", params={"q": "de"}
    ).json() == {"items": [], "ignored_terms": True}
    assert len(
        client.get("/api/v1/search", params={"q": "debate"}).json()["items"]
    ) == 1


# 7. restricciones de limit/offset en la portada
def test_restricciones_de_limit_y_offset_en_stories(tmp_path):
    context = _make(tmp_path)
    anonymous = TestClient(context.app)

    for limit, offset in ((10, 0), (40, 20), (41, 0)):
        response = anonymous.get(
            "/api/v1/stories",
            params={"view": "general", "limit": limit, "offset": offset},
        )
        assert response.status_code == 400, (limit, offset)

    for offset in (0, 40, 360):
        response = anonymous.get(
            "/api/v1/stories",
            params={"view": "general", "limit": 40, "offset": offset},
        )
        assert response.status_code == 200

    # Pasado el tope, la página vacía permite terminar «Cargar más».
    for offset in (400, 440):
        over = anonymous.get(
            "/api/v1/stories",
            params={"view": "general", "limit": 40, "offset": offset},
        )
        assert over.status_code == 200
        assert over.json()["items"] == []
        assert over.json()["view"]["key"] == "general"

    user = _session_client(context)
    for offset in (2000, 2040):
        over = user.get(
            "/api/v1/stories",
            params={"view": "general", "limit": 40, "offset": offset},
        )
        assert over.status_code == 200
        assert over.json()["items"] == []
        assert over.json()["view"]["key"] == "general"
    assert user.get(
        "/api/v1/stories",
        params={"view": "general", "limit": 40, "offset": 40},
    ).status_code == 200


# 8. ficha de historia sin embeddings y sin caché (anónimos y con sesión)
def test_ficha_sin_embeddings_y_sin_cache_por_historia_y_alcance(
    tmp_path, monkeypatch
):
    cache = ReadCache(executor=lambda task: task())
    context = _make(tmp_path, cache=cache)
    now = datetime.now(UTC)
    conn = storage.connect(context.db_path)
    try:
        story_id = _seed_story(
            conn, ("uno", "dos"), "Historia", now, "historia"
        )
        bundle = storage.story_detail(conn, story_id)
        assert bundle.articles
        assert all(article.embedding is None for article in bundle.articles)
    finally:
        conn.close()

    calls = []
    original = storage.story_detail

    def counting(*args, **kwargs):
        calls.append(args[1])
        return original(*args, **kwargs)

    monkeypatch.setattr(storage, "story_detail", counting)

    anonymous = TestClient(context.app)
    first = anonymous.get(f"/api/v1/stories/{story_id}")
    second = anonymous.get(f"/api/v1/stories/{story_id}")
    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    assert len(calls) == 2

    user = _session_client(context)
    as_user = user.get(f"/api/v1/stories/{story_id}")
    assert as_user.status_code == 200
    assert len(calls) == 3


# 10. tope de solicitudes pendientes y aviso por correo en segundo plano
def test_tope_de_solicitudes_pendientes_y_correo_en_una_linea(
    tmp_path, monkeypatch
):
    context = _make(
        tmp_path, Settings(api_requests_pending_max=1)
    )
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
    client = TestClient(context.app)

    created = client.post(
        "/api/v1/api-requests",
        json={
            "name": "Ana\nBcc: malo",
            "email": "ana@example.com",
            "purpose": "Quiero leer el RSS\nsegunda linea",
        },
    )
    assert created.status_code == 201
    assert calls, "el aviso debe enviarse como tarea de fondo"
    body = calls[0][2]
    assert "Nombre: Ana Bcc: malo\n" in body
    assert "Para qué: Quiero leer el RSS segunda linea\n" in body
    assert "\nBcc: malo" not in body

    blocked = client.post(
        "/api/v1/api-requests",
        json={
            "name": "Bea",
            "email": "bea@example.com",
            "purpose": "También quiero leer el RSS",
        },
    )
    assert blocked.status_code == 429
    assert "solicitudes pendientes" in blocked.json()["error"]


# 11. RSS solo mira los últimos 30 días
def test_rss_solo_ultimos_30_dias(tmp_path):
    context = _make(tmp_path, Settings(public_rss_days=30))
    now = datetime.now(UTC)
    conn = storage.connect(context.db_path)
    try:
        old_id = _seed_story(
            conn,
            ("uno", "dos"),
            "Vieja",
            now - timedelta(days=45),
            "vieja",
        )
        new_id = _seed_story(
            conn, ("uno", "dos"), "Nueva", now, "nueva"
        )
        client = public_api.create_request(
            conn, "Ana", "ana@example.com", "Quiero el RSS", now
        )
        key = public_api.approve(conn, client.id, now)
    finally:
        conn.close()

    response = TestClient(context.app).get(
        "/api/public/v1/rss", params={"key": key}
    )
    assert response.status_code == 200
    assert f"laredaccion-story-{new_id}" in response.text
    assert f"laredaccion-story-{old_id}" not in response.text


# 12. NotFound, error de IA genérico y prefijo __Host-
def test_notfound_y_keyerror_generico_no_es_404(tmp_path, monkeypatch):
    context = _make(tmp_path)
    client = TestClient(context.app)

    missing = client.get("/api/v1/digest/latest")
    assert missing.status_code == 404
    assert "error" in missing.json()
    assert NotFound

    def boom(*args, **kwargs):
        raise KeyError("detalle interno que no debe salir")

    monkeypatch.setattr(storage, "search", boom)
    strict = TestClient(context.app, raise_server_exceptions=False)
    response = strict.get("/api/v1/search", params={"q": "debate"})
    assert response.status_code == 500
    assert response.json() == {"error": "Error interno del servidor"}
    assert "detalle interno" not in response.text


def test_cookie_con_prefijo_host_solo_en_https(tmp_path):
    context = _make(tmp_path)

    https = TestClient(context.app, base_url="https://testserver")
    secure_login = _login(https)
    secure_cookie = secure_login.headers["set-cookie"].lower()
    assert "__host-lr_session=" in secure_cookie
    assert "secure" in secure_cookie
    assert https.get("/api/v1/session").json()["user"]["id"] == context.admin_id

    http = TestClient(context.app)
    plain_login = _login(http)
    plain_cookie = plain_login.headers["set-cookie"].lower()
    assert plain_cookie.startswith("lr_session=")
    assert "__host-" not in plain_cookie


# Ajustes nuevos de configuración
def test_nuevos_ajustes_en_config_por_defecto_y_rango(tmp_path):
    repo = Path(__file__).resolve().parents[2]
    cfg = config.load_config(repo / "config", {"LAREDACCION_AI_KEY": "x"})
    assert cfg.settings.password_hash_concurrency == 2
    assert cfg.settings.max_body_bytes == 1024 * 1024
    assert cfg.settings.api_requests_pending_max == 20
    assert cfg.settings.public_rss_days == 30

    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "sources.yaml").write_text(
        "sources:\n"
        "  - {id: abc, name: ABC, category: general, "
        "home_url: 'https://abc.example', "
        "rss_urls: ['https://abc.example/rss'], scrape_home: false}\n",
        encoding="utf-8",
    )
    for key, value, expected in (
        ("password_hash_concurrency", 0, "1..16"),
        ("max_body_bytes", 10, "1024.."),
        ("api_requests_pending_max", 0, "1..1000"),
        ("public_rss_days", 366, "1..365"),
    ):
        (config_dir / "settings.yaml").write_text(
            f"settings:\n  {key}: {value}\n", encoding="utf-8"
        )
        with pytest.raises(config.ConfigError, match=expected):
            config.load_config(config_dir, {"LAREDACCION_AI_KEY": "x"})


# 13. el semáforo de hash rechaza sin esperar 2 s (espera máxima breve)
def test_semaforo_hash_rechaza_al_momento_por_defecto():
    assert accounts.HASH_SLOT_TIMEOUT_S <= 0.2
    entered = threading.Event()
    release = threading.Event()

    def hold():
        with accounts.password_hash_slot(1):
            entered.set()
            release.wait(5)

    thread = threading.Thread(target=hold)
    thread.start()
    try:
        assert entered.wait(5)
        started = time.monotonic()
        with pytest.raises(accounts.PasswordHashBusy):
            with accounts.password_hash_slot(1):
                pass
        elapsed = time.monotonic() - started
        assert elapsed < 1.0
    finally:
        release.set()
        thread.join(timeout=5)


# 14. búsqueda: siglas en mayúsculas, palabras vacías y aviso ignored_terms
def test_busqueda_siglas_mayusculas_palabras_vacias_y_aviso(tmp_path):
    context = _make(tmp_path)
    now = datetime.now(UTC)
    conn = storage.connect(context.db_path)
    try:
        ids = storage.record_fetch(
            conn,
            "uno",
            models.FetchOutcome(
                ok=True,
                error=None,
                items=(
                    models.RawItem(
                        source_id="uno",
                        url="https://uno.example/siglas",
                        title="El PP y la UE debaten la IA para que la ley avance",
                        summary=None,
                        section=None,
                        image=None,
                        published_at=now,
                        position=0,
                        heading_level=1,
                    ),
                ),
            ),
            now,
        )
        assert ids
        for term in ("PP", "UE", "IA"):
            found = storage.search(conn, term, 10)
            assert len(found) == 1, term
        assert storage.search(conn, "pp", 10) == []
        assert storage.search(conn, "de", 10) == []
        assert storage.search(conn, "que", 10) == []
        assert storage.search(conn, "para", 10) == []
        assert len(storage.search(conn, "PP que", 10)) == 1
    finally:
        conn.close()

    client = TestClient(context.app)
    ignored = client.get(
        "/api/v1/search", params={"q": "que para de"}
    )
    assert ignored.status_code == 200
    assert ignored.json() == {"items": [], "ignored_terms": True}

    found = client.get("/api/v1/search", params={"q": "PP"})
    assert found.status_code == 200
    assert len(found.json()["items"]) == 1
    assert "ignored_terms" not in found.json()


# 15. búsqueda limitada por IP y minuto
def test_busqueda_limita_por_ip_y_minuto(tmp_path):
    context = _make(tmp_path)
    client = TestClient(context.app, client=("3.3.3.3", 123))

    for _ in range(30):
        response = client.get("/api/v1/search", params={"q": "debate"})
        assert response.status_code == 200

    blocked = client.get("/api/v1/search", params={"q": "debate"})
    assert blocked.status_code == 429
    assert "30" in blocked.json()["error"]

    other = TestClient(context.app, client=("4.4.4.4", 123))
    assert other.get(
        "/api/v1/search", params={"q": "debate"}
    ).status_code == 200


# 16. logout borra la cookie __Host- con Secure, Path=/ y SameSite=Lax
def test_logout_borra_la_cookie_host_secure(tmp_path):
    context = _make(tmp_path)
    https = TestClient(context.app, base_url="https://testserver")
    _login(https)

    out = https.post("/api/v1/auth/logout")
    assert out.status_code == 204
    headers = out.headers.get_list("set-cookie")
    host = next(
        header for header in headers
        if header.lower().startswith("__host-lr_session=")
    ).lower()
    assert "secure" in host
    assert "path=/" in host
    assert "samesite=lax" in host
