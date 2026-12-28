"""Pruebas de las rutas del bot de X y del resumen semanal, sin red."""

from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

from laredaccion import accounts, storage, xbot
from laredaccion.api import create_app
from laredaccion.config import AISettings, Config, Settings

ADMIN_PASSWORD = "admin-secreto"
USER_PASSWORD = "usuario-secreto"
NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
SECRETS = {
    "api_key": "clave-api-AAAA",
    "api_secret": "secreto-api-BBBB",
    "access_token": "token-acceso-CCCC",
    "access_secret": "secreto-acceso-DDDD",
}


class FakePipeline:
    def __init__(self, config):
        self._config = config

    def settings(self):
        return self._config.settings

    def trigger(self):
        pass


def _login(app, login, password):
    client = TestClient(app)
    response = client.post(
        "/api/v1/auth/login", json={"login": login, "password": password}
    )
    assert response.status_code == 200
    return client


def _make(tmp_path, settings=None, x_mode="api"):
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
    config = Config(
        sources=(),
        settings=settings or Settings(),
        ai=AISettings(),
        data_dir=tmp_path,
        frontend_dir=None,
        ai_disabled=True,
        port=8098,
        x_mode=x_mode,
        x_username="cuenta" if x_mode == "twikit" else None,
        x_password="secreto" if x_mode == "twikit" else None,
    )
    app = create_app(config, db_path, FakePipeline(config), None)
    return (
        db_path,
        _login(app, "admin", ADMIN_PASSWORD),
        _login(app, "usuario", USER_PASSWORD),
        TestClient(app),
    )


def test_las_rutas_del_bot_son_solo_de_administrador(tmp_path):
    _, _, user, anonymous = _make(tmp_path)

    assert user.get("/api/v1/x").status_code == 403
    assert user.put("/api/v1/x", json=SECRETS).status_code == 403
    assert anonymous.get("/api/v1/x").status_code == 401


def test_los_secretos_del_bot_no_salen_en_ninguna_respuesta(tmp_path):
    _, admin, _, _ = _make(tmp_path)

    saved = admin.put("/api/v1/x", json={**SECRETS, "daily_limit": 5})
    read = admin.get("/api/v1/x")

    assert saved.status_code == 200 and read.status_code == 200
    for response in (saved, read):
        for secret in SECRETS.values():
            assert secret not in response.text
    body = read.json()
    assert body["active"] is True
    assert body["daily_limit"] == 5
    assert body["hints"]["api_key"] == "AAAA"
    assert body["reports"] == {
        "daily": False,
        "weekly": False,
        "stories": False,
    }
    assert body["story_min_sources"] == 1


def test_el_limite_diario_fuera_de_rango_da_400(tmp_path):
    _, admin, _, _ = _make(tmp_path)

    response = admin.put("/api/v1/x", json={"daily_limit": 5000})

    assert response.status_code == 400


def test_resumen_semanal_por_la_api(tmp_path):
    db_path, _, _, anonymous = _make(tmp_path)
    assert anonymous.get("/api/v1/weekly/latest").status_code == 404
    assert anonymous.get("/api/v1/weekly/no-es-fecha").status_code == 400

    conn = storage.connect(db_path)
    try:
        storage.save_weekly_digest(conn, date(2026, 12, 13), NOW, [])
    finally:
        conn.close()

    latest = anonymous.get("/api/v1/weekly/latest")
    listing = anonymous.get("/api/v1/weekly")

    assert latest.status_code == 200
    assert latest.json()["day"] == "2026-12-13"
    assert [item["day"] for item in listing.json()["items"]] == ["2026-12-13"]


def test_sin_credenciales_el_bot_inactivo_muestra_la_cola(tmp_path):
    db_path, admin, _, _ = _make(tmp_path)
    conn = storage.connect(db_path)
    try:
        xbot.enqueue(conn, "Pendiente", None, "prueba", NOW)
    finally:
        conn.close()

    response = admin.get("/api/v1/x")

    assert response.status_code == 200
    assert response.json()["active"] is False
    assert [item["text"] for item in response.json()["queue"]] == ["Pendiente"]


@pytest.mark.parametrize("mode", ["api", "twikit"])
def test_las_noticias_en_x_salen_en_los_dos_modos(tmp_path, mode):
    _, admin, _, _ = _make(
        tmp_path,
        settings=Settings(
            x_post_digest=True,
            x_post_stories=True,
            x_story_min_sources=12,
        ),
        x_mode=mode,
    )

    response = admin.get("/api/v1/x")

    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == mode
    assert body["reports"] == {
        "daily": True,
        "weekly": False,
        "stories": True,
    }
    assert body["story_min_sources"] == 12
