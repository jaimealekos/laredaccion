"""Pruebas del listado de modelos por proveedor, sin red."""

from pathlib import Path

import httpx
import pytest
import yaml

from laredaccion.ai_providers import AIError, clear_model_cache, list_models

_REPO = Path(__file__).resolve().parents[2]
PRICES = yaml.safe_load(
    (_REPO / "config" / "settings.yaml").read_text(encoding="utf-8")
)["ai"]["prices"]


def _models(handler):
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        return list_models("opencode_go", "k", client, PRICES)


def test_opencode_go_filtra_y_lee_precios():
    clear_model_cache()

    def handler(request):
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "b-chat",
                        "name": "B Chat",
                        "type": "chat",
                        "api": ["chat-completions"],
                        "capabilities": {"structured_output": True},
                        "cost": {
                            "text": {
                                "input": {"price": 0.15},
                                "output": {"price": 0.6},
                            }
                        },
                    },
                    {
                        "id": "a-embed",
                        "name": "A Embed",
                        "type": "embedding",
                        "api": ["embeddings"],
                        "capabilities": {},
                    },
                    {
                        "id": "c-no-json",
                        "name": "C",
                        "type": "chat",
                        "api": ["chat-completions"],
                        "capabilities": {"structured_output": False},
                    },
                    {
                        "id": "d-other-api",
                        "name": "D",
                        "type": "chat",
                        "api": ["messages"],
                        "capabilities": {"structured_output": True},
                    },
                ]
            },
        )

    items = _models(handler)

    assert [item.id for item in items] == ["b-chat"]
    assert items[0].name == "B Chat"
    assert items[0].input_usd_m == pytest.approx(0.15)
    assert items[0].output_usd_m == pytest.approx(0.6)


def test_anthropic_lee_precios_de_la_tabla_y_ordena_por_nombre():
    clear_model_cache()

    def handler(request):
        assert request.headers["x-api-key"] == "an"
        assert request.headers["anthropic-version"] == "2023-06-01"
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": "claude-sonnet-5-5", "display_name": "Zeta"},
                    {"id": "claude-fable-5-2", "display_name": "Alfa"},
                    {"id": "sin-precio", "display_name": "Beta"},
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        items = list_models("anthropic", "an", client, PRICES)

    assert [item.name for item in items] == ["Alfa", "Beta", "Zeta"]
    by_id = {item.id: item for item in items}
    assert by_id["claude-fable-5-2"].input_usd_m == pytest.approx(8)
    assert by_id["claude-fable-5-2"].output_usd_m == pytest.approx(40)
    assert by_id["sin-precio"].input_usd_m is None


def test_deepseek_lee_precios_de_la_tabla():
    clear_model_cache()

    def handler(request):
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": "deepseek-v4-pro", "name": "DeepSeek V4 Pro"},
                    {"id": "deepseek-flash", "name": "DeepSeek Flash"},
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        items = list_models("deepseek", "ds", client, PRICES)

    by_id = {item.id: item for item in items}
    assert by_id["deepseek-flash"].input_usd_m == pytest.approx(0.15)
    assert by_id["deepseek-flash"].output_usd_m == pytest.approx(0.6)
    assert by_id["deepseek-v4-pro"].output_usd_m == pytest.approx(1.98)


def test_openrouter_filtra_y_convierte_precios():
    clear_model_cache()

    def handler(request):
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "ok/model",
                        "name": "Ok",
                        "supported_parameters": ["response_format"],
                        "architecture": {"output_modalities": ["text"]},
                        "pricing": {
                            "prompt": "0.000001",
                            "completion": "0.000002",
                        },
                        "context_length": 8000,
                    },
                    {
                        "id": "sin-response-format",
                        "name": "No",
                        "supported_parameters": [],
                        "architecture": {"output_modalities": ["text"]},
                        "pricing": {"prompt": "0", "completion": "0"},
                    },
                    {
                        "id": "solo-imagen",
                        "name": "Imagen",
                        "supported_parameters": ["response_format"],
                        "architecture": {"output_modalities": ["image"]},
                        "pricing": {"prompt": "0", "completion": "0"},
                    },
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        items = list_models("openrouter", "or", client, PRICES)

    assert [item.id for item in items] == ["ok/model"]
    assert items[0].input_usd_m == pytest.approx(1.0)
    assert items[0].output_usd_m == pytest.approx(2.0)
    assert items[0].context == 8000


def test_401_explica_que_la_clave_fue_rechazada():
    clear_model_cache()

    def handler(request):
        return httpx.Response(401, text="no")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(AIError, match="rechazó la clave \\(HTTP 401\\)"):
            list_models("anthropic", "mala", client, PRICES)


def test_usa_el_user_agent_de_los_ajustes():
    clear_model_cache()

    def handler(request):
        assert request.headers["user-agent"] == "prueba/9.0"
        return httpx.Response(200, json={"data": []})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        list_models(
            "deepseek",
            "clave-larga-secreta",
            client,
            PRICES,
            user_agent="prueba/9.0",
        )


def test_los_errores_no_devuelven_la_clave():
    clear_model_cache()
    clave = "clave-larga-secreta"

    def handler(request):
        return httpx.Response(400, text=f"clave rechazada: {clave}")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(AIError) as excinfo:
            list_models("deepseek", clave, client, PRICES)

    assert clave not in str(excinfo.value)
    assert "***" in str(excinfo.value)


def test_cachea_diez_minutos_por_proveedor_y_clave():
    clear_model_cache()
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "deepseek-flash",
                        "name": "Flash",
                    }
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        first = list_models("deepseek", "misma", client, PRICES)
        second = list_models("deepseek", "misma", client, PRICES)

    assert len(calls) == 1
    assert first == second
