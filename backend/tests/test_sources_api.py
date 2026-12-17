"""Pruebas de los endpoints de fuentes (descubrir, alta, baja y cambios)."""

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
            return apply_overrides(
                self._config.settings, {}
            )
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


def _discover_client():
    routes = {
        ("www.elmundo.es", "/"): (
            PORTADAS / "www.elmundo.es.html"
        ).read_bytes(),
        ("www.elmundo.es", "/rss/googlenews/portada.xml"): (
            RSS / "elmundo.xml"
        ).read_bytes(),
    }

    def handler(request):
        content = routes.get((request.url.host, request.url.path or "/"))
        if content is None:
            return httpx.Response(404)
        return httpx.Response(200, content=content)

    return netguard.SafeClient(
        resolver=lambda host: ["93.184.216.34"],
        transport=httpx.MockTransport(handler),
    )


def _make(tmp_path):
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
    http = _discover_client()
    app = create_app(
        config,
        db_path,
        FakePipeline(config, db_path),
        None,
        discover_http=http,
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
        http=http,
        db_path=db_path,
    )


def _source_body(source_id="nuevo"):
    return {
        "id": source_id,
        "name": "Nuevo medio",
        "category": "general",
        "home_url": "https://nuevo.example",
        "rss_urls": ["https://nuevo.example/rss"],
        "scrape_home": True,
    }


def test_endpoints_nuevos_sin_sesion_devuelven_401(tmp_path):
    context = _make(tmp_path)
    anonymous = TestClient(context.app)

    assert anonymous.post(
        "/api/v1/sources/discover", json={"url": "www.elmundo.es"}
    ).status_code == 401
    assert anonymous.post(
        "/api/v1/sources", json=_source_body()
    ).status_code == 401
    assert anonymous.delete("/api/v1/sources/nuevo").status_code == 401


def test_endpoints_nuevos_sin_administrador_devuelven_403(tmp_path):
    context = _make(tmp_path)

    assert context.user.post(
        "/api/v1/sources/discover", json={"url": "www.elmundo.es"}
    ).status_code == 403
    assert context.user.post(
        "/api/v1/sources", json=_source_body()
    ).status_code == 403
    assert context.user.delete("/api/v1/sources/nuevo").status_code == 403


def test_discover_devuelve_la_definicion_sin_guardar(tmp_path):
    context = _make(tmp_path)

    response = context.admin.post(
        "/api/v1/sources/discover", json={"url": "www.elmundo.es"}
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {
        "id",
        "name",
        "home_url",
        "rss_urls",
        "scrape_home",
        "selector",
        "home_items",
        "rss_items",
        "sample",
        "notes",
        "needs_proxy",
    }
    assert body["id"] == "elmundo"
    assert body["rss_urls"] == [
        "https://www.elmundo.es/rss/googlenews/portada.xml"
    ]
    assert body["sample"]
    assert context.admin.get("/api/v1/sources").json()["items"] == []


def test_discover_sin_titulares_devuelve_400(tmp_path):
    context = _make(tmp_path)

    response = context.admin.post(
        "/api/v1/sources/discover", json={"url": "caido.test"}
    )

    assert response.status_code == 400
    assert response.json()["error"] == "No se pudo leer esa dirección"


def test_discover_por_defecto_usa_el_cliente_protegido(tmp_path, monkeypatch):
    """Sin cliente inyectado, una dirección privada se bloquea antes de salir."""
    db_path = tmp_path / "protegido.db"
    conn = storage.connect(db_path)
    try:
        admin = accounts.create_user(
            conn, "admin", "admin@example.com", is_admin=True
        )
        accounts.set_password(conn, admin.id, ADMIN_PASSWORD)
    finally:
        conn.close()
    config = _config(tmp_path)
    app = create_app(
        config, db_path, FakePipeline(config, db_path), None
    )
    client = TestClient(app)
    assert client.post(
        "/api/v1/auth/login",
        json={"login": "admin", "password": ADMIN_PASSWORD},
    ).status_code == 200
    monkeypatch.setattr(
        "laredaccion.netguard.default_resolver", lambda host: ["10.0.0.1"]
    )

    response = client.post(
        "/api/v1/sources/discover", json={"url": "http://interno.example"}
    )

    assert response.status_code == 400
    assert response.json()["error"] == "Esa dirección no está permitida"


def test_post_sources_guarda_y_aparece_en_la_lista(tmp_path):
    context = _make(tmp_path)

    created = context.admin.post("/api/v1/sources", json=_source_body())

    assert created.status_code == 201, created.text
    body = created.json()
    assert body["id"] == "nuevo"
    assert body["origin"] == "panel"
    assert body["enabled"] is True
    assert body["rss_urls"] == ["https://nuevo.example/rss"]
    assert body["scrape_home"] is True

    items = context.admin.get("/api/v1/sources").json()["items"]
    assert [item["id"] for item in items] == ["nuevo"]
    assert items[0]["origin"] == "panel"
    assert items[0]["rss_urls"] == ["https://nuevo.example/rss"]
    assert items[0]["wp_json_urls"] == []
    assert items[0]["scrape_home"] is True

    repeated = context.admin.post("/api/v1/sources", json=_source_body())
    assert repeated.status_code == 409


@pytest.mark.parametrize(
    "overrides",
    [
        {"id": "Con Mayúsculas"},
        {"category": "otra"},
        {"home_url": "ftp://nuevo.example"},
        {"rss_urls": [], "scrape_home": False},
    ],
)
def test_post_sources_valida_los_campos(tmp_path, overrides):
    context = _make(tmp_path)
    body = {**_source_body(), **overrides}

    response = context.admin.post("/api/v1/sources", json=body)

    assert response.status_code == 400, response.text
    assert "error" in response.json()


def test_delete_source_204_y_404(tmp_path):
    context = _make(tmp_path)
    assert context.admin.post(
        "/api/v1/sources", json=_source_body()
    ).status_code == 201

    deleted = context.admin.delete("/api/v1/sources/nuevo")
    assert deleted.status_code == 204
    assert context.admin.get("/api/v1/sources").json()["items"] == []

    assert context.admin.delete("/api/v1/sources/nuevo").status_code == 404
    assert context.admin.delete("/api/v1/sources/otro").status_code == 404


def test_patch_acepta_name_y_category(tmp_path):
    context = _make(tmp_path)
    assert context.admin.post(
        "/api/v1/sources", json=_source_body()
    ).status_code == 201

    response = context.admin.patch(
        "/api/v1/sources/nuevo",
        json={"name": "Otro nombre", "category": "deportes"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["name"] == "Otro nombre"
    assert response.json()["category"] == "deportes"

    empty = context.admin.patch(
        "/api/v1/sources/nuevo", json={"name": "   "}
    )
    assert empty.status_code == 400


def test_post_sources_admite_solo_feed_json_de_wordpress(tmp_path):
    context = _make(tmp_path)
    body = {
        **_source_body("efe"),
        "rss_urls": [],
        "wp_json_urls": ["https://efe.com/wp-json/wp/v2/posts"],
        "scrape_home": False,
    }

    response = context.admin.post("/api/v1/sources", json=body)

    assert response.status_code == 201, response.text
    assert response.json()["wp_json_urls"] == [
        "https://efe.com/wp-json/wp/v2/posts"
    ]
    assert response.json()["rss_urls"] == []
    assert context.admin.get("/api/v1/sources").json()["items"][0][
        "wp_json_urls"
    ] == ["https://efe.com/wp-json/wp/v2/posts"]
