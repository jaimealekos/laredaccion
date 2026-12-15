"""Pruebas de las rutas del proxy y del modo por medio, sin red."""

import sqlite3
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from laredaccion import accounts, netguard, storage
from laredaccion.api import create_app
from laredaccion.config import AISettings, Config, Settings, apply_overrides

FIXTURES = Path(__file__).parent / "fixtures"
PORTADAS = FIXTURES / "portadas"
RSS = FIXTURES / "rss"
ADMIN_PASSWORD = "admin-secreto"
USER_PASSWORD = "usuario-secreto"
PROXY_URL = "https://proxy.example:8080"


class FakePipeline:
    """Ciclo de fondo falso que lee los ajustes de la base real."""

    def __init__(self, config, db_path):
        self._config = config
        self._db_path = db_path
        self.triggered = 0
        self.last_report = None

    def settings(self):
        conn = storage.connect(self._db_path)
        try:
            return apply_overrides(self._config.settings, {})
        finally:
            conn.close()

    def trigger(self):
        self.triggered += 1


def _config(tmp_path):
    return Config(
        sources=(),
        settings=Settings(),
        ai=AISettings(),
        data_dir=tmp_path,
        frontend_dir=None,
        ai_disabled=True,
        port=8098,
    )


def _discover_routes():
    return {
        ("www.elmundo.es", "/"): (PORTADAS / "www.elmundo.es.html").read_bytes(),
        ("www.elmundo.es", "/rss/googlenews/portada.xml"): (
            RSS / "elmundo.xml"
        ).read_bytes(),
    }


def _safe_client(handler):
    return netguard.SafeClient(
        resolver=lambda host: ["93.184.216.34"],
        transport=httpx.MockTransport(handler),
    )


def _make(tmp_path, *, proxy_handler=None, direct_handler=None):
    db_path = tmp_path / "lar.db"
    conn = storage.connect(db_path)
    try:
        admin = accounts.create_user(
            conn, "admin", "admin@example.com", is_admin=True
        )
        accounts.set_password(conn, admin.id, ADMIN_PASSWORD)
        user = accounts.create_user(
            conn, "usuario", "usuario@example.com", is_admin=False
        )
        accounts.set_password(conn, user.id, USER_PASSWORD)
    finally:
        conn.close()

    config = _config(tmp_path)
    direct = _safe_client(direct_handler or (lambda request: httpx.Response(403)))
    proxy_handler = proxy_handler or (
        lambda request: httpx.Response(200, content=b"ok")
    )
    app = create_app(
        config,
        db_path,
        FakePipeline(config, db_path),
        None,
        discover_http=direct,
        proxy_transport=httpx.MockTransport(proxy_handler),
    )
    admin_client = TestClient(app)
    assert admin_client.post(
        "/api/v1/auth/login",
        json={"login": "admin", "password": ADMIN_PASSWORD},
    ).status_code == 200
    user_client = TestClient(app)
    assert user_client.post(
        "/api/v1/auth/login",
        json={"login": "usuario", "password": USER_PASSWORD},
    ).status_code == 200
    return SimpleNamespace(
        app=app,
        admin=admin_client,
        user=user_client,
        db_path=db_path,
        direct=direct,
    )


def _put_proxy(client, **overrides):
    body = {
        "url": PROXY_URL,
        "username": "usuario",
        "password": "clave",
        "enabled": True,
    }
    body.update(overrides)
    return client.put("/api/v1/proxy", json=body)


def test_rutas_del_proxy_dan_403_a_un_usuario_normal(tmp_path):
    context = _make(tmp_path)

    assert context.user.get("/api/v1/proxy").status_code == 403
    assert _put_proxy(context.user).status_code == 403
    assert context.user.delete("/api/v1/proxy").status_code == 403
    assert context.user.post(
        "/api/v1/proxy/test", json={"url": "https://medio.example/"}
    ).status_code == 403


def test_la_contrasena_cifrada_no_aparece_en_ninguna_respuesta(tmp_path):
    context = _make(tmp_path)

    saved = _put_proxy(context.admin, password="muysecreta")
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["url"] == PROXY_URL
    assert body["username"] == "usuario"
    assert body["has_password"] is True
    assert body["password_hint"] == "ta"
    assert "muysecreta" not in saved.text

    fetched = context.admin.get("/api/v1/proxy")
    assert fetched.status_code == 200
    assert "muysecreta" not in fetched.text
    assert fetched.json()["password_hint"] == "ta"

    conn = sqlite3.connect(context.db_path)
    try:
        raw = conn.execute(
            "SELECT password FROM proxy_config WHERE id = 1"
        ).fetchone()[0]
    finally:
        conn.close()
    assert raw.startswith("v1:")
    assert "muysecreta" not in raw


@pytest.mark.parametrize(
    "url",
    [
        "",
        "proxy.example:8080",
        "ftp://proxy.example:8080",
        "https://proxy.example",
        "https://usuario:clave@proxy.example:8080",
    ],
)
def test_put_proxy_valida_la_direccion(tmp_path, url):
    context = _make(tmp_path)

    response = _put_proxy(context.admin, url=url)

    assert response.status_code == 400, response.text
    assert "error" in response.json()


def test_put_sin_password_conserva_y_password_vacia_borra(tmp_path):
    context = _make(tmp_path)
    assert _put_proxy(context.admin, password="clave1").status_code == 200

    kept = context.admin.put(
        "/api/v1/proxy",
        json={
            "url": PROXY_URL,
            "username": "usuario",
            "enabled": True,
        },
    )
    assert kept.status_code == 200
    assert kept.json()["has_password"] is True

    cleared = _put_proxy(context.admin, password="")
    assert cleared.status_code == 200
    assert cleared.json()["has_password"] is False
    assert cleared.json()["password_hint"] is None


def test_delete_proxy_lo_quita(tmp_path):
    context = _make(tmp_path)
    assert _put_proxy(context.admin).status_code == 200

    assert context.admin.delete("/api/v1/proxy").status_code == 204
    body = context.admin.get("/api/v1/proxy").json()
    assert body["url"] is None
    assert body["enabled"] is False


def test_get_sources_incluye_proxy_mode_solo_al_administrador(tmp_path):
    context = _make(tmp_path)
    conn = storage.connect(context.db_path)
    try:
        from laredaccion import models

        storage.sync_sources(
            conn,
            [
                models.SourceDef(
                    id="medio",
                    name="Medio",
                    category="general",
                    home_url="https://medio.example/",
                    rss_urls=(),
                    scrape_home=True,
                    selector=None,
                )
            ],
        )
    finally:
        conn.close()

    admin_item = context.admin.get("/api/v1/sources").json()["items"][0]
    assert admin_item["proxy_mode"] == "auto"
    assert admin_item["proxy_until"] is None
    user_item = context.user.get("/api/v1/sources").json()["items"][0]
    assert "proxy_mode" not in user_item


def test_patch_sources_acepta_y_valida_proxy_mode(tmp_path):
    context = _make(tmp_path)
    conn = storage.connect(context.db_path)
    try:
        from laredaccion import models

        storage.sync_sources(
            conn,
            [
                models.SourceDef(
                    id="medio",
                    name="Medio",
                    category="general",
                    home_url="https://medio.example/",
                    rss_urls=(),
                    scrape_home=True,
                    selector=None,
                )
            ],
        )
    finally:
        conn.close()

    changed = context.admin.patch(
        "/api/v1/sources/medio", json={"proxy_mode": "always"}
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["proxy_mode"] == "always"

    invalid = context.admin.patch(
        "/api/v1/sources/medio", json={"proxy_mode": "otro"}
    )
    assert invalid.status_code == 400


def test_discover_reintenta_por_el_proxy_y_devuelve_needs_proxy(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        "laredaccion.netguard.default_resolver",
        lambda host: ["93.184.216.34"],
    )
    routes = _discover_routes()

    def proxy_handler(request):
        content = routes.get((request.url.host, request.url.path or "/"))
        if content is None:
            return httpx.Response(404)
        return httpx.Response(200, content=content)

    context = _make(tmp_path, proxy_handler=proxy_handler)
    assert _put_proxy(context.admin).status_code == 200

    response = context.admin.post(
        "/api/v1/sources/discover", json={"url": "www.elmundo.es"}
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["needs_proxy"] is True
    assert body["id"] == "elmundo"


def test_discover_sin_proxy_no_reintenta(tmp_path):
    context = _make(tmp_path)

    response = context.admin.post(
        "/api/v1/sources/discover", json={"url": "www.elmundo.es"}
    )

    assert response.status_code == 400
    assert response.json()["error"] == "No se pudo leer esa dirección"


def test_test_proxy_con_407(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "laredaccion.netguard.default_resolver",
        lambda host: ["93.184.216.34"],
    )
    context = _make(
        tmp_path,
        proxy_handler=lambda request: httpx.Response(407),
    )
    assert _put_proxy(context.admin).status_code == 200

    response = context.admin.post(
        "/api/v1/proxy/test", json={"url": "https://medio.example/"}
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is False
    assert body["status"] == 407
    assert body["error"] == "Usuario o contraseña del proxy incorrectos (407)"


def test_test_proxy_sin_proxy_configurado(tmp_path):
    context = _make(tmp_path)

    response = context.admin.post("/api/v1/proxy/test", json={})

    assert response.status_code == 200
    assert response.json()["error"] == "No hay proxy configurado"


def test_un_secreto_ilegible_da_el_error_real_y_no_filtra_la_contrasena(
    tmp_path, monkeypatch
):
    context = _make(tmp_path)
    assert _put_proxy(context.admin, password="muysecreta").status_code == 200

    def boom(_conn):
        raise storage.SecretBoxError(
            "No se pudo descifrar el secreto guardado"
        )

    monkeypatch.setattr("laredaccion.api.proxy.get_config", boom)

    tested = context.admin.post("/api/v1/proxy/test", json={})
    assert tested.status_code == 200, tested.text
    assert tested.json()["ok"] is False
    assert tested.json()["error"] == "No se pudo descifrar el secreto guardado"

    fetched = context.admin.get("/api/v1/proxy")
    assert fetched.status_code == 200, fetched.text
    assert "muysecreta" not in fetched.text
    body = fetched.json()
    assert body["url"] == PROXY_URL
    assert body["has_password"] is True
    assert body["password_hint"] is None
    assert body.get("error") == "No se pudo descifrar el secreto guardado"
