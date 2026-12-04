"""Pruebas de las rutas de configuración de IA, sin red."""

from datetime import datetime, timezone
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from laredaccion import account, accounts, models, storage
from laredaccion.ai_client import AIConfigStore
from laredaccion.ai_providers import ModelInfo
from laredaccion.api import create_app
from laredaccion.config import AISettings, Config, Settings

UTC = timezone.utc
ADMIN_PASSWORD = "admin-secreto"
USER_PASSWORD = "lector-secreto"


class FakeAI:
    def __init__(self, problem=None):
        self.problem = problem
        self.ready = problem is None

    def chat_json(self, kind, system, user, max_tokens=8000):
        return {"ok": True}

    def embed(self, kind, texts):
        return np.zeros((len(texts), 2), dtype=np.float32)


class FakePipeline:
    def __init__(self, config):
        self._config = config
        self.last_report = None

    def settings(self):
        return self._config.settings

    def trigger(self):
        pass


def _make(tmp_path, *, problem=None, env_keys=None):
    db_path = tmp_path / "laredaccion.db"
    conn = storage.connect(db_path)
    admin = accounts.create_user(
        conn, "admin", "admin@example.com", is_admin=True
    )
    accounts.set_password(conn, admin.id, ADMIN_PASSWORD)
    lector = accounts.create_user(conn, "lector", "lector@example.com")
    accounts.set_password(conn, lector.id, USER_PASSWORD)
    conn.close()

    config = Config(
        sources=(),
        settings=Settings(),
        ai=AISettings(),
        data_dir=tmp_path,
        frontend_dir=None,
        ai_disabled=False,
        port=8098,
    )
    store = AIConfigStore(db_path, config.ai, env_keys or {})
    ai = FakeAI(problem=problem)
    app = create_app(
        config,
        db_path,
        FakePipeline(config),
        ai,
        ai_store=store,
    )
    return TestClient(app), SimpleNamespace(db_path=db_path, ai=ai, store=store)


def _login(client, login, password):
    response = client.post(
        "/api/v1/auth/login",
        json={"login": login, "password": password},
    )
    assert response.status_code == 200


def _models(*items):
    return list(items)


def test_config_solo_administrador(tmp_path):
    client, _ = _make(tmp_path)
    _login(client, "lector", USER_PASSWORD)

    response = client.get("/api/v1/ai/config")

    assert response.status_code == 403


def test_config_devuelve_proveedores_en_orden_y_sin_claves(tmp_path):
    client, _ = _make(
        tmp_path,
        problem="Falta la clave de OpenCode Go",
        env_keys={"opencode_go": "secreto-env-a1b2"},
    )
    _login(client, "admin", ADMIN_PASSWORD)

    response = client.get("/api/v1/ai/config")

    assert response.status_code == 200
    body = response.json()
    assert body["chat"] == {
        "provider": "opencode_go",
        "model": "deepseek-v4.1-flash",
    }
    assert body["embed"] == {
        "provider": "opencode_go",
        "model": "qwen3-embedding-8b",
    }
    assert [item["id"] for item in body["providers"]] == [
        "opencode_go",
        "anthropic",
        "deepseek",
        "openrouter",
    ]
    assert body["providers"][0]["label"] == "OpenCode Go"
    assert body["providers"][0]["key"] == {
        "configured": True,
        "source": "env",
        "hint": "a1b2",
    }
    assert body["ready"] is False
    assert body["problem"] == "Falta la clave de OpenCode Go"
    assert body["disabled"] is False
    assert "secreto-env-a1b2" not in response.text


def test_guardar_clave_valida_y_no_la_devuelve(tmp_path, monkeypatch):
    client, context = _make(tmp_path)
    _login(client, "admin", ADMIN_PASSWORD)
    monkeypatch.setattr(
        "laredaccion.api.list_models",
        lambda provider, key, http, prices, **kwargs: _models(
            ModelInfo("m1", "Modelo", None, None, None)
        ),
    )

    response = client.put(
        "/api/v1/ai/keys/deepseek", json={"api_key": "secreta-1234"}
    )

    assert response.status_code == 200
    assert response.json()["key"] == {
        "configured": True,
        "source": "web",
        "hint": "1234",
    }
    assert "secreta-1234" not in response.text
    conn = storage.connect(context.db_path)
    try:
        assert storage.get_ai_key(conn, "deepseek") == "secreta-1234"
    finally:
        conn.close()


def test_hint_solo_si_la_clave_es_larga(tmp_path):
    client, _ = _make(tmp_path, env_keys={"deepseek": "corta"})
    _login(client, "admin", ADMIN_PASSWORD)

    body = client.get("/api/v1/ai/config").json()
    deepseek = next(
        item for item in body["providers"] if item["id"] == "deepseek"
    )

    assert deepseek["key"] == {
        "configured": True,
        "source": "env",
        "hint": None,
    }


def test_todas_las_rutas_de_ia_exigen_administrador(tmp_path):
    client, _ = _make(tmp_path)
    _login(client, "lector", USER_PASSWORD)

    requests = [
        client.get("/api/v1/ai/config"),
        client.get("/api/v1/ai/usage"),
        client.get("/api/v1/ai/account"),
        client.get("/api/v1/ai/providers/opencode_go/models"),
        client.put("/api/v1/ai/keys/opencode_go", json={"api_key": "x"}),
        client.delete("/api/v1/ai/keys/opencode_go"),
        client.put(
            "/api/v1/ai/config",
            json={
                "chat_provider": "opencode_go",
                "chat_model": "deepseek-v4.1-flash",
                "embed_provider": "opencode_go",
                "monthly_budget_usd": None,
            },
        ),
    ]

    assert [response.status_code for response in requests] == [403] * len(
        requests
    )


def test_guardar_clave_vacia_o_rechazada_400(tmp_path, monkeypatch):
    client, _ = _make(tmp_path)
    _login(client, "admin", ADMIN_PASSWORD)

    empty = client.put("/api/v1/ai/keys/deepseek", json={"api_key": "  "})
    assert empty.status_code == 400
    assert "Pega la clave" in empty.json()["error"]

    def rejects(provider, key, http, prices, **kwargs):
        from laredaccion.ai_providers import AIError

        raise AIError("DeepSeek rechazó la clave (HTTP 401)")

    monkeypatch.setattr("laredaccion.api.list_models", rejects)
    bad = client.put("/api/v1/ai/keys/deepseek", json={"api_key": "mala"})
    assert bad.status_code == 400
    assert "rechazó la clave" in bad.json()["error"]


def test_borrar_clave_web_vuelve_a_la_del_entorno(tmp_path):
    client, context = _make(
        tmp_path, env_keys={"deepseek": "env-key-wxyz"}
    )
    _login(client, "admin", ADMIN_PASSWORD)
    conn = storage.connect(context.db_path)
    try:
        storage.save_ai_key(conn, "deepseek", "web-key-9999", datetime.now(UTC))
    finally:
        conn.close()
    context.store.refresh()

    deleted = client.delete("/api/v1/ai/keys/deepseek")
    assert deleted.status_code == 204

    body = client.get("/api/v1/ai/config").json()
    deepseek = next(
        item for item in body["providers"] if item["id"] == "deepseek"
    )
    assert deepseek["key"] == {
        "configured": True,
        "source": "env",
        "hint": "wxyz",
    }

    missing = client.delete("/api/v1/ai/keys/deepseek")
    assert missing.status_code == 404


def test_proveedor_desconocido_en_ruta_404(tmp_path):
    client, _ = _make(tmp_path)
    _login(client, "admin", ADMIN_PASSWORD)

    assert client.get("/api/v1/ai/providers/nadie/models").status_code == 404
    assert (
        client.put("/api/v1/ai/keys/nadie", json={"api_key": "x"}).status_code
        == 404
    )
    assert client.delete("/api/v1/ai/keys/nadie").status_code == 404


def test_modelos_sin_clave_400_y_con_clave_items(tmp_path, monkeypatch):
    client, _ = _make(tmp_path)
    _login(client, "admin", ADMIN_PASSWORD)

    missing = client.get("/api/v1/ai/providers/deepseek/models")
    assert missing.status_code == 400
    assert "Falta la clave de DeepSeek" in missing.json()["error"]

    monkeypatch.setattr(
        "laredaccion.api.list_models",
        lambda provider, key, http, prices, **kwargs: _models(
            ModelInfo("m1", "Modelo", 1.5, 2.5, 8000)
        ),
    )

    saved = client.put(
        "/api/v1/ai/keys/deepseek", json={"api_key": "clave-1234"}
    )
    assert saved.status_code == 200
    models_response = client.get("/api/v1/ai/providers/deepseek/models")
    assert models_response.status_code == 200
    assert models_response.json()["items"] == [
        {
            "id": "m1",
            "name": "Modelo",
            "input_usd_m": 1.5,
            "output_usd_m": 2.5,
            "context": 8000,
        }
    ]


def test_guardar_config_valida_y_cambia_en_caliente(tmp_path, monkeypatch):
    client, context = _make(
        tmp_path, env_keys={"opencode_go": "go-key"}
    )
    _login(client, "admin", ADMIN_PASSWORD)
    monkeypatch.setattr(
        "laredaccion.api.list_models",
        lambda provider, key, http, prices, **kwargs: _models(
            ModelInfo("deepseek-flash", "Flash", None, None, None),
            ModelInfo("deepseek-v4-pro", "Pro", None, None, None),
        ),
    )

    unknown = client.put(
        "/api/v1/ai/config",
        json={
            "chat_provider": "nadie",
            "chat_model": "x",
            "embed_provider": "opencode_go",
            "monthly_budget_usd": None,
        },
    )
    assert unknown.status_code == 400

    missing_key = client.put(
        "/api/v1/ai/config",
        json={
            "chat_provider": "deepseek",
            "chat_model": "deepseek-flash",
            "embed_provider": "opencode_go",
            "monthly_budget_usd": None,
        },
    )
    assert missing_key.status_code == 400
    assert "Falta la clave de DeepSeek" in missing_key.json()["error"]

    client.put("/api/v1/ai/keys/deepseek", json={"api_key": "ds-key-1234"})

    bad_model = client.put(
        "/api/v1/ai/config",
        json={
            "chat_provider": "deepseek",
            "chat_model": "no-existe",
            "embed_provider": "opencode_go",
            "monthly_budget_usd": None,
        },
    )
    assert bad_model.status_code == 400
    assert "no está en la lista" in bad_model.json()["error"]

    bad_budget = client.put(
        "/api/v1/ai/config",
        json={
            "chat_provider": "deepseek",
            "chat_model": "deepseek-flash",
            "embed_provider": "opencode_go",
            "monthly_budget_usd": 0,
        },
    )
    assert bad_budget.status_code == 400

    saved = client.put(
        "/api/v1/ai/config",
        json={
            "chat_provider": "deepseek",
            "chat_model": "deepseek-flash",
            "embed_provider": "opencode_go",
            "monthly_budget_usd": 10,
        },
    )
    assert saved.status_code == 200
    assert saved.json()["chat"] == {
        "provider": "deepseek",
        "model": "deepseek-flash",
    }
    assert saved.json()["monthly_budget_usd"] == 10
    assert context.store.effective().chat_provider == "deepseek"
    assert "ds-key-1234" not in saved.text


def test_account_devuelve_cada_proveedor_y_cachea(tmp_path, monkeypatch):
    client, context = _make(
        tmp_path, env_keys={"opencode_go": "go-key"}
    )
    _login(client, "admin", ADMIN_PASSWORD)
    conn = storage.connect(context.db_path)
    try:
        storage.save_ai_config(
            conn,
            "deepseek",
            "deepseek-flash",
            "openrouter",
            20,
            datetime.now(UTC),
        )
        storage.save_ai_key(conn, "deepseek", "ds-key", datetime.now(UTC))
        storage.save_ai_key(conn, "openrouter", "or-key", datetime.now(UTC))
    finally:
        conn.close()
    context.store.refresh()
    calls = []

    def fake_meters(provider, key, http, now, spent, budget, **kwargs):
        calls.append(provider)
        return models.ProviderMeters(
            provider=provider,
            label=provider,
            checked_at=now,
            windows=(
                models.MeterWindow(
                    key="x", label="X", status="ok", percent=1,
                    resets_at=None,
                ),
            ),
            figures=(models.MeterFigure("Gasto", "1,00 $"),),
            error=None,
        )

    monkeypatch.setattr(account, "fetch_meters", fake_meters)

    first = client.get("/api/v1/ai/account")
    second = client.get("/api/v1/ai/account")

    assert first.status_code == 200
    assert [item["provider"] for item in first.json()["providers"]] == [
        "deepseek",
        "openrouter",
    ]
    assert first.json()["providers"][0]["windows"][0]["label"] == "X"
    assert calls == ["deepseek", "openrouter"]
    assert second.json() == first.json()
    assert "ds-key" not in first.text
    assert "or-key" not in first.text


def test_guardar_clave_o_config_limpia_la_cache_de_medidores(
    tmp_path, monkeypatch
):
    client, _ = _make(tmp_path, env_keys={"opencode_go": "go-key"})
    _login(client, "admin", ADMIN_PASSWORD)
    calls = []

    monkeypatch.setattr(
        "laredaccion.api.list_models",
        lambda provider, key, http, prices, **kwargs: _models(
            ModelInfo("deepseek-v4.1-flash", "Flash", None, None, None),
            ModelInfo("deepseek-flash", "DeepSeek Flash", None, None, None),
        ),
    )

    def fake_meters(provider, key, http, now, spent, budget, **kwargs):
        calls.append(provider)
        return models.ProviderMeters(
            provider=provider,
            label=provider,
            checked_at=now,
            windows=(),
            figures=(),
            error=None,
        )

    monkeypatch.setattr(account, "fetch_meters", fake_meters)

    assert client.get("/api/v1/ai/account").status_code == 200
    assert client.get("/api/v1/ai/account").status_code == 200
    assert calls == ["opencode_go"]

    assert (
        client.put(
            "/api/v1/ai/keys/deepseek", json={"api_key": "ds-key-1234"}
        ).status_code
        == 200
    )
    assert client.get("/api/v1/ai/account").status_code == 200
    assert calls == ["opencode_go", "opencode_go"]

    assert client.delete("/api/v1/ai/keys/deepseek").status_code == 204
    assert client.get("/api/v1/ai/account").status_code == 200
    assert calls == ["opencode_go", "opencode_go", "opencode_go"]

    assert (
        client.put(
            "/api/v1/ai/config",
            json={
                "chat_provider": "opencode_go",
                "chat_model": "deepseek-v4.1-flash",
                "embed_provider": "opencode_go",
                "monthly_budget_usd": 10,
            },
        ).status_code
        == 200
    )
    assert client.get("/api/v1/ai/account").status_code == 200
    assert calls == ["opencode_go"] * 4


def test_usage_incluye_by_provider(tmp_path):
    client, context = _make(tmp_path)
    _login(client, "admin", ADMIN_PASSWORD)
    conn = storage.connect(context.db_path)
    try:
        from laredaccion import userdata

        userdata.record_ai_usage(
            conn,
            models.UsageRecord(
                ts=datetime.now(UTC),
                kind="digest",
                model="deepseek-flash",
                prompt_tokens=1,
                completion_tokens=1,
                allowance_usd=0.5,
                request_id="r1",
                provider="deepseek",
            ),
        )
    finally:
        conn.close()

    body = client.get("/api/v1/ai/usage").json()

    assert body["by_provider"][0]["key"] == "deepseek"
    assert body["by_provider"][0]["usd"] == pytest.approx(0.5)
