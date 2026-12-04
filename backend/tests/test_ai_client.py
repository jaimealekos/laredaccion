"""Pruebas del cliente de IA que enruta a los proveedores, sin red."""

import json
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import httpx
import httpx2
import numpy as np
import pytest
import yaml

from laredaccion import models, storage, userdata
from laredaccion.ai_client import (
    AIClient,
    AIConfigStore,
    AIError,
    EffectiveAIConfig,
)
from laredaccion.ai_providers import clear_model_cache
from laredaccion.config import AISettings

UTC = timezone.utc
_NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
_REPO = Path(__file__).resolve().parents[2]
_PRICES = yaml.safe_load(
    (_REPO / "config" / "settings.yaml").read_text(encoding="utf-8")
)["ai"]["prices"]


def _settings(**overrides):
    return replace(
        AISettings(
            retries=2,
            timeout_s=5.0,
            user_agent="laredaccion-test/1.0",
            embed_dims=2,
            prices=_PRICES,
        ),
        **overrides,
    )


def _store(tmp_path, *, config=None, keys=None, env_keys=None, settings=None):
    db_path = tmp_path / "laredaccion.db"
    conn = storage.connect(db_path)
    try:
        if config is not None:
            storage.save_ai_config(conn, *config, None, _NOW)
        for provider, api_key in (keys or {}).items():
            storage.save_ai_key(conn, provider, api_key, _NOW)
    finally:
        conn.close()
    return AIConfigStore(db_path, settings or _settings(), env_keys or {})


def _client(tmp_path, handler, *, settings=None, env_keys=None, config=None,
            keys=None, anthropic_handler=None):
    clear_model_cache()
    store = _store(
        tmp_path,
        config=config,
        keys=keys,
        env_keys=env_keys if env_keys is not None else {"opencode_go": "go-key"},
        settings=settings,
    )
    records = []
    sleeps = []
    client = AIClient(
        settings or _settings(),
        store,
        records.append,
        transport=httpx.MockTransport(handler),
        sleep=sleeps.append,
        clock=lambda: _NOW,
        anthropic_transport=(
            httpx2_mock(anthropic_handler) if anthropic_handler else None
        ),
    )
    return client, records, sleeps


def httpx2_mock(handler):
    return httpx2.MockTransport(handler)


def _chat_response(content='{"ok": true}', *, finish_reason="stop",
                   request_id="req-1", usage=None):
    return httpx.Response(
        200,
        json={
            "id": request_id,
            "choices": [
                {
                    "message": {"content": content},
                    "finish_reason": finish_reason,
                }
            ],
            "usage": usage or {
                "prompt_tokens": 10,
                "completion_tokens": 5,
                "opencode": {"allowance": 0.01},
            },
        },
    )


def test_opencode_go_lleva_cabeceras_y_cuerpo_esperado(tmp_path):
    requests = []

    def handler(request):
        requests.append(request)
        return _chat_response()

    client, _, _ = _client(tmp_path, handler)
    assert client.chat_json("tag", "sistema", "usuario") == {"ok": True}

    request = requests[0]
    assert request.url == "https://opencode.ai/zen/go/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer go-key"
    assert request.headers["user-agent"] == "laredaccion-test/1.0"
    assert request.headers["x-opencode-session"]
    body = json.loads(request.content)
    assert body["model"] == "deepseek-v4.1-flash"
    assert body["thinking"] == {"type": "disabled"}
    assert body["response_format"] == {"type": "json_object"}
    client.close()


def test_opencode_go_reutiliza_la_sesion_entre_llamadas(tmp_path):
    sessions = []

    def handler(request):
        sessions.append(request.headers["x-opencode-session"])
        return _chat_response()

    client, _, _ = _client(tmp_path, handler)
    client.chat_json("tag", "sistema", "usuario")
    client.chat_json("tag", "sistema", "usuario")

    assert len(set(sessions)) == 1
    client.close()


def test_opencode_go_registra_allowance_y_proveedor(tmp_path):
    def handler(request):
        return _chat_response(
            request_id="req-abc",
            usage={
                "prompt_tokens": 10,
                "completion_tokens": 5,
                "opencode": {"allowance": 0.025},
            },
        )

    client, records, _ = _client(tmp_path, handler)
    client.chat_json("cluster", "sistema", "usuario")

    record = records[0]
    assert record.provider == "opencode_go"
    assert record.model == "deepseek-v4.1-flash"
    assert record.allowance_usd == pytest.approx(0.025)
    assert record.request_id == "req-abc"
    client.close()


def test_deepseek_hora_valle_calcula_el_coste(tmp_path):
    def handler(request):
        body = json.loads(request.content)
        assert body["thinking"] == {"type": "disabled"}
        return _chat_response(
            usage={
                "prompt_cache_hit_tokens": 100,
                "prompt_cache_miss_tokens": 1000,
                "completion_tokens": 500,
            }
        )

    client, records, _ = _client(
        tmp_path,
        handler,
        config=("deepseek", "deepseek-flash", "opencode_go"),
        keys={"deepseek": "ds-key"},
    )
    client.chat_json("tag", "sistema", "usuario")

    assert records[0].provider == "deepseek"
    assert records[0].prompt_tokens == 1100
    assert records[0].allowance_usd == pytest.approx(0.0004503)
    client.close()


def test_deepseek_si_solo_llega_el_acierto_calcula_el_fallo(tmp_path):
    def handler(request):
        return _chat_response(
            usage={
                "prompt_tokens": 1100,
                "prompt_cache_hit_tokens": 100,
                "completion_tokens": 500,
            }
        )

    client, records, _ = _client(
        tmp_path,
        handler,
        config=("deepseek", "deepseek-flash", "opencode_go"),
        keys={"deepseek": "ds-key"},
    )
    client.chat_json("tag", "sistema", "usuario")

    assert records[0].prompt_tokens == 1100
    assert records[0].allowance_usd == pytest.approx(0.0004503)
    client.close()


def test_deepseek_hora_punta_duplica_el_coste(tmp_path):
    peak = datetime(2026, 12, 3, 2, 0, tzinfo=UTC)

    def handler(request):
        return _chat_response(
            usage={
                "prompt_cache_hit_tokens": 100,
                "prompt_cache_miss_tokens": 1000,
                "completion_tokens": 500,
            }
        )

    store = _store(
        tmp_path,
        config=("deepseek", "deepseek-flash", "opencode_go"),
        keys={"deepseek": "ds-key"},
        env_keys={"opencode_go": "go-key"},
    )
    records = []
    client = AIClient(
        _settings(),
        store,
        records.append,
        transport=httpx.MockTransport(handler),
        sleep=lambda _: None,
        clock=lambda: peak,
    )
    client.chat_json("tag", "sistema", "usuario")

    assert records[0].allowance_usd == pytest.approx(0.0009006)
    client.close()


def test_openrouter_usa_usage_cost_y_reasoning_false(tmp_path):
    def handler(request):
        body = json.loads(request.content)
        assert body["reasoning"] == {"enabled": False}
        return _chat_response(
            usage={"prompt_tokens": 3, "completion_tokens": 2, "cost": 0.012}
        )

    client, records, _ = _client(
        tmp_path,
        handler,
        config=("openrouter", "openai/gpt", "opencode_go"),
        keys={"openrouter": "or-key"},
    )
    client.chat_json("tag", "sistema", "usuario")

    assert records[0].provider == "openrouter"
    assert records[0].allowance_usd == pytest.approx(0.012)
    client.close()


def test_anthropic_chat_usa_el_sdk_y_la_tabla_de_precios(tmp_path):
    message = {
        "id": "msg-1",
        "type": "message",
        "role": "assistant",
        "model": "claude-sonnet-5-5",
        "content": [{"type": "text", "text": '```json\n{"ok": true}\n```'}],
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {"input_tokens": 1000, "output_tokens": 500},
    }

    def anthropic_handler(request):
        assert request.headers["authorization"] == "Bearer an-key"
        body = json.loads(request.content)
        assert body["model"] == "claude-sonnet-5-5"
        assert "Responde solo con un objeto JSON válido" in body["system"]
        return httpx2.Response(200, json=message)

    def models_handler(request):
        return httpx.Response(200, json={"data": []})

    client, records, _ = _client(
        tmp_path,
        models_handler,
        config=("anthropic", "claude-sonnet-5-5", "opencode_go"),
        keys={"anthropic": "an-key"},
        anthropic_handler=anthropic_handler,
    )
    assert client.chat_json("tag", "sistema", "usuario") == {"ok": True}

    assert records[0].provider == "anthropic"
    assert records[0].allowance_usd == pytest.approx(0.007)
    client.close()


def test_anthropic_reutiliza_el_cliente_sdk_por_clave(tmp_path):
    def anthropic_handler(request):
        return httpx2.Response(
            200,
            json={
                "id": "msg-1",
                "type": "message",
                "role": "assistant",
                "model": "claude-sonnet-5-5",
                "content": [{"type": "text", "text": '{"ok": true}'}],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 1, "output_tokens": 1},
            },
        )

    def models_handler(request):
        return httpx.Response(200, json={"data": []})

    client, _, _ = _client(
        tmp_path,
        models_handler,
        config=("anthropic", "claude-sonnet-5-5", "opencode_go"),
        keys={"anthropic": "an-key"},
        anthropic_handler=anthropic_handler,
    )
    client.chat_json("tag", "sistema", "usuario")
    sdk = next(iter(client._anthropic_clients.values()))
    client.chat_json("tag", "sistema", "usuario")

    assert len(client._anthropic_clients) == 1
    assert next(iter(client._anthropic_clients.values())) is sdk
    client.close()


def test_anthropic_pide_effort_low_si_el_modelo_lo_admite(tmp_path):
    def anthropic_handler(request):
        body = json.loads(request.content)
        assert body["output_config"] == {"effort": "low"}
        return httpx2.Response(
            200,
            json={
                "id": "msg-1",
                "type": "message",
                "role": "assistant",
                "model": "claude-sonnet-5-5",
                "content": [{"type": "text", "text": '{"ok": true}'}],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 1, "output_tokens": 1},
            },
        )

    def models_handler(request):
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "claude-sonnet-5-5",
                        "display_name": "Sonnet",
                        "capabilities": {"effort": {"supported": True}},
                    }
                ]
            },
        )

    client, _, _ = _client(
        tmp_path,
        models_handler,
        config=("anthropic", "claude-sonnet-5-5", "opencode_go"),
        keys={"anthropic": "an-key"},
        anthropic_handler=anthropic_handler,
    )
    assert client.chat_json("tag", "sistema", "usuario") == {"ok": True}
    client.close()


@pytest.mark.parametrize("stop_reason", ["max_tokens", "refusal"])
def test_anthropic_reintenta_si_max_tokens_o_refusal(tmp_path, stop_reason):
    calls = []

    def anthropic_handler(request):
        calls.append(request)
        reason = stop_reason if len(calls) == 1 else "end_turn"
        return httpx2.Response(
            200,
            json={
                "id": f"msg-{len(calls)}",
                "type": "message",
                "role": "assistant",
                "model": "claude-sonnet-5-5",
                "content": [
                    {"type": "text", "text": '{"ok": true}'}
                ],
                "stop_reason": reason,
                "stop_sequence": None,
                "usage": {"input_tokens": 1, "output_tokens": 1},
            },
        )

    def models_handler(request):
        return httpx.Response(200, json={"data": []})

    client, _, _ = _client(
        tmp_path,
        models_handler,
        config=("anthropic", "claude-sonnet-5-5", "opencode_go"),
        keys={"anthropic": "an-key"},
        anthropic_handler=anthropic_handler,
    )
    assert client.chat_json("tag", "sistema", "usuario") == {"ok": True}
    assert len(calls) == 2
    client.close()


def test_anthropic_400_explica_el_motivo(tmp_path):
    def anthropic_handler(request):
        return httpx2.Response(
            400,
            json={
                "type": "error",
                "error": {
                    "type": "invalid_request_error",
                    "message": "credit balance is too low",
                },
            },
        )

    def models_handler(request):
        return httpx.Response(200, json={"data": []})

    client, _, _ = _client(
        tmp_path,
        models_handler,
        config=("anthropic", "claude-sonnet-5-5", "opencode_go"),
        keys={"anthropic": "an-key"},
        anthropic_handler=anthropic_handler,
    )
    with pytest.raises(AIError, match="credit balance is too low"):
        client.chat_json("tag", "sistema", "usuario")
    client.close()


def test_embed_trocea_y_normaliza(tmp_path):
    sizes = []

    def handler(request):
        body = json.loads(request.content)
        sizes.append(len(body["input"]))
        return httpx.Response(
            200,
            json={
                "data": [
                    {"embedding": [float(len(text)), 1.0]}
                    for text in body["input"]
                ],
                "usage": {
                    "prompt_tokens": len(body["input"]),
                    "opencode": {"allowance": 0.001},
                },
            },
        )

    client, records, _ = _client(tmp_path, handler)
    vectors = client.embed("embed", [f"t{i}" for i in range(130)])

    assert sizes == [64, 64, 2]
    assert vectors.shape == (130, 2)
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0)
    assert len(records) == 3
    assert all(record.provider == "opencode_go" for record in records)
    client.close()


def test_embed_openrouter_registra_usage_cost(tmp_path):
    def handler(request):
        body = json.loads(request.content)
        assert body["model"] == "qwen/qwen3-embedding-8b"
        assert body["dimensions"] == 2
        return httpx.Response(
            200,
            json={
                "id": "emb-1",
                "data": [{"embedding": [1.0, 0.0]} for _ in body["input"]],
                "usage": {"prompt_tokens": 2, "cost": 0.004},
            },
        )

    client, records, _ = _client(
        tmp_path,
        handler,
        config=("opencode_go", "deepseek-v4.1-flash", "openrouter"),
        keys={"openrouter": "or-key"},
    )
    client.embed("embed", ["a", "b"])

    assert records[0].provider == "openrouter"
    assert records[0].model == "qwen/qwen3-embedding-8b"
    assert records[0].allowance_usd == pytest.approx(0.004)
    assert records[0].request_id == "emb-1"
    client.close()


def test_sin_clave_no_esta_listo_y_lo_explica(tmp_path):
    store = _store(tmp_path, env_keys={})
    client = AIClient(_settings(), store, lambda record: None)

    assert client.ready is False
    assert client.problem == "Falta la clave de OpenCode Go"
    with pytest.raises(AIError, match="Falta la clave de OpenCode Go"):
        client.chat_json("tag", "sistema", "usuario")
    client.close()


def test_sin_clave_del_chat_aunque_haya_embeddings(tmp_path):
    store = _store(
        tmp_path,
        config=("deepseek", "deepseek-flash", "opencode_go"),
        env_keys={"opencode_go": "go-key"},
    )
    client = AIClient(_settings(), store, lambda record: None)

    assert client.ready is False
    assert client.problem == "Falta la clave de DeepSeek"
    client.close()


class _ChangingStore:
    """Devuelve una configuración distinta en cada lectura."""

    def __init__(self, configs):
        self._configs = list(configs)
        self._index = 0

    def effective(self):
        config = self._configs[min(self._index, len(self._configs) - 1)]
        self._index += 1
        return config


def test_ready_y_problem_usan_la_misma_instantanea():
    with_key = EffectiveAIConfig(
        "opencode_go", "m", "opencode_go", None, {"opencode_go": "k"}
    )
    without_key = EffectiveAIConfig(
        "opencode_go", "m", "opencode_go", None, {}
    )
    store = _ChangingStore([with_key, without_key])
    client = AIClient(_settings(), store, lambda record: None)

    assert client._require_ready() is with_key
    client.close()


def test_400_de_openai_compatible_lleva_el_cuerpo(tmp_path):
    def handler(request):
        return httpx.Response(400, text="modelo no disponible")

    client, records, _ = _client(tmp_path, handler)
    with pytest.raises(AIError, match="modelo no disponible"):
        client.chat_json("tag", "sistema", "usuario")
    assert records == []
    client.close()


def test_401_no_se_reintenta(tmp_path):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(401, text="no autorizado")

    client, _, _ = _client(tmp_path, handler)
    with pytest.raises(AIError, match="OpenCode Go rechazó la clave"):
        client.chat_json("tag", "sistema", "usuario")
    assert len(calls) == 1
    client.close()


def test_cambio_de_proveedor_en_caliente(tmp_path):
    urls = []

    def handler(request):
        urls.append(str(request.url))
        return _chat_response()

    client, records, _ = _client(tmp_path, handler)
    client.chat_json("tag", "sistema", "usuario")

    conn = storage.connect(tmp_path / "laredaccion.db")
    try:
        storage.save_ai_config(
            conn, "deepseek", "deepseek-flash", "opencode_go", None, _NOW
        )
        storage.save_ai_key(conn, "deepseek", "ds-key", _NOW)
    finally:
        conn.close()
    client._store.refresh()

    client.chat_json("tag", "sistema", "usuario")

    assert urls[0].endswith("/zen/go/v1/chat/completions")
    assert urls[1] == "https://api.deepseek.com/chat/completions"
    assert [record.provider for record in records] == [
        "opencode_go",
        "deepseek",
    ]
    client.close()


def test_presupuesto_agotado_deja_la_ia_no_lista(tmp_path):
    db_path = tmp_path / "laredaccion.db"
    conn = storage.connect(db_path)
    try:
        storage.save_ai_config(
            conn,
            "opencode_go",
            "deepseek-v4.1-flash",
            "opencode_go",
            10.0,
            _NOW,
        )
        userdata.record_ai_usage(
            conn,
            models.UsageRecord(
                ts=_NOW,
                kind="tag",
                model="deepseek-v4.1-flash",
                prompt_tokens=1,
                completion_tokens=1,
                allowance_usd=10.0,
                request_id="agotado",
                provider="opencode_go",
            ),
        )
    finally:
        conn.close()

    store = AIConfigStore(
        db_path, _settings(), {"opencode_go": "go-key"}
    )
    client = AIClient(_settings(), store, lambda record: None)

    assert client.ready is False
    assert client.problem == (
        "Presupuesto del mes agotado (10,00 $ de 10,00 $)"
    )
    with pytest.raises(AIError, match="Presupuesto del mes agotado"):
        client.chat_json("tag", "sistema", "usuario")
    client.close()
