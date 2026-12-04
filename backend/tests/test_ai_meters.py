"""Pruebas de los medidores de cada proveedor, sin red."""

from datetime import datetime, timezone

import httpx

from laredaccion.account import fetch_meters

UTC = timezone.utc
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


def _meters(
    provider,
    handler,
    *,
    api_key="k",
    spent=1.5,
    budget=None,
    total=None,
    show_budget=True,
    user_agent=None,
):
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        return fetch_meters(
            provider,
            api_key,
            client,
            NOW,
            spent,
            budget,
            month_total_usd=total,
            show_budget=show_budget,
            user_agent=user_agent,
        )


def test_opencode_go_lee_sus_ventanas_y_anade_presupuesto():
    def handler(request):
        assert request.url.path == "/zen/go/v1/usage"
        return httpx.Response(
            200,
            json={
                "usage": {
                    "rolling": {
                        "status": "ok",
                        "percent": 12.5,
                        "resetsAt": "2026-12-03T17:00:00Z",
                    },
                    "weekly": {"status": "warn", "percent": 85},
                    "monthly": {
                        "status": "limit",
                        "percent": 100,
                        "resetsAt": None,
                    },
                }
            },
        )

    meters = _meters("opencode_go", handler, budget=10)

    assert meters.label == "OpenCode Go"
    assert [window.key for window in meters.windows] == [
        "rolling",
        "weekly",
        "monthly",
        "budget",
    ]
    assert [window.label for window in meters.windows] == [
        "5 horas",
        "Semana",
        "Mes",
        "Presupuesto del mes",
    ]
    assert meters.windows[0].percent == 12.5
    assert meters.windows[3].status == "ok"
    assert meters.windows[3].percent == 15
    assert meters.windows[3].resets_at == "2027-01-01T00:00:00+00:00"
    assert meters.error is None
    assert meters.figures[-1].label == "Gasto registrado este mes"
    assert meters.figures[-1].value == "1,50 $"


def test_presupuesto_compara_el_total_y_solo_sale_en_el_chat():
    def handler(request):
        return httpx.Response(200, json={"usage": {}})

    chat = _meters(
        "opencode_go",
        handler,
        spent=1.5,
        budget=10,
        total=4.0,
        show_budget=True,
    )
    budget = next(window for window in chat.windows if window.key == "budget")
    assert budget.percent == 40
    assert chat.figures[-1].label == "Gasto registrado este mes"
    assert chat.figures[-1].value == "1,50 $"

    embed = _meters(
        "opencode_go",
        handler,
        spent=2.5,
        budget=10,
        total=4.0,
        show_budget=False,
    )
    assert [window.key for window in embed.windows] == []
    assert embed.figures[-1].value == "2,50 $"


def test_usa_el_user_agent_en_los_medidores():
    def handler(request):
        assert request.headers["user-agent"] == "prueba/3.0"
        return httpx.Response(200, json={"usage": {}})

    meters = _meters(
        "opencode_go", handler, user_agent="prueba/3.0"
    )

    assert meters.error is None


def test_deepseek_saldo_y_sin_saldo():
    def handler(request):
        assert request.url.path == "/user/balance"
        return httpx.Response(
            200,
            json={
                "is_available": True,
                "balance_infos": [
                    {
                        "currency": "USD",
                        "total_balance": "10.04",
                    }
                ],
            },
        )

    meters = _meters("deepseek", handler, spent=0)

    assert meters.error is None
    assert meters.windows == ()
    assert meters.figures[0].label == "Saldo disponible"
    assert meters.figures[0].value == "10,04 $"

    def no_balance(request):
        return httpx.Response(
            200,
            json={
                "is_available": False,
                "balance_infos": [
                    {"currency": "USD", "total_balance": "0.00"}
                ],
            },
        )

    empty = _meters("deepseek", no_balance)
    assert empty.error == "Sin saldo en DeepSeek"
    assert empty.figures[0].value == "0,00 $"


def test_openrouter_saldo_limite_y_gastos():
    def handler(request):
        if request.url.path == "/api/v1/credits":
            return httpx.Response(
                200,
                json={"data": {"total_credits": 20, "total_usage": 5}},
            )
        return httpx.Response(
            200,
            json={
                "data": {
                    "limit": 100,
                    "limit_remaining": 90,
                    "limit_reset": "2026-12-31T00:00:00Z",
                    "usage_daily": 1,
                    "usage_weekly": 2,
                    "usage_monthly": 3,
                }
            },
        )

    meters = _meters("openrouter", handler, spent=3)

    assert [window.key for window in meters.windows] == [
        "balance",
        "key_limit",
    ]
    assert meters.windows[0].percent == 25
    assert meters.windows[1].percent == 10
    assert meters.windows[1].resets_at == "2026-12-31T00:00:00Z"
    figures = {figure.label: figure.value for figure in meters.figures}
    assert figures["Saldo restante"] == "15,00 $"
    assert figures["Gasto hoy / semana / mes"] == "1,00 $ / 2,00 $ / 3,00 $"
    assert figures["Gasto registrado este mes"] == "3,00 $"


def test_anthropic_solo_tiene_la_cifra_de_su_tabla():
    meters = _meters("anthropic", lambda request: httpx.Response(500))

    assert meters.windows == ()
    assert meters.figures[0].label == "Anthropic"
    assert "no publica el saldo" in meters.figures[0].value
    assert meters.error is None


def test_un_fallo_no_lanza_y_se_guarda_en_error():
    meters = _meters(
        "opencode_go", lambda request: httpx.Response(503, text="caído")
    )

    assert meters.windows == ()
    assert "HTTP 503" in meters.error
    assert meters.figures[-1].label == "Gasto registrado este mes"


def test_proveedor_desconocido_no_lanza():
    meters = _meters("nadie", lambda request: httpx.Response(200))

    assert meters.windows == ()
    assert "desconocido" in meters.error
