"""Medidores de consumo de los proveedores de IA.

Nunca lanza: cualquier fallo se devuelve en `ProviderMeters.error` para que la
página «Consumo IA» siga pintando lo que sí se pudo leer.
"""

import json
from datetime import datetime, timezone

import httpx

from . import models
from .ai_providers import (
    BALANCE_URLS,
    CREDITS_URLS,
    KEY_URLS,
    PROVIDER_LABELS,
    USAGE_URLS,
    redact_key,
)
from .config import AISettings

_OPENCODE_WINDOWS: tuple[tuple[str, str], ...] = (
    ("rolling", "5 horas"),
    ("weekly", "Semana"),
    ("monthly", "Mes"),
)


def fetch_meters(
    provider: str,
    api_key: str,
    client: httpx.Client,
    now: datetime,
    month_spent_usd: float,
    budget: float | None,
    *,
    month_total_usd: float | None = None,
    show_budget: bool = True,
    user_agent: str | None = None,
) -> models.ProviderMeters:
    """Lee los medidores propios del proveedor y añade el presupuesto."""
    now_utc = now.astimezone(timezone.utc)
    label = PROVIDER_LABELS.get(provider, provider)
    agent = user_agent or AISettings().user_agent
    windows: list[models.MeterWindow] = []
    figures: list[models.MeterFigure] = []
    error: str | None = None

    try:
        if provider == "opencode_go":
            windows = _opencode_windows(api_key, client, agent)
        elif provider == "openrouter":
            own_windows, own_figures = _openrouter_meters(
                api_key, client, agent
            )
            windows.extend(own_windows)
            figures.extend(own_figures)
        elif provider == "deepseek":
            own_figures, error = _deepseek_figures(api_key, client, agent)
            figures.extend(own_figures)
        elif provider == "anthropic":
            figures.append(
                models.MeterFigure(
                    label="Anthropic",
                    value=(
                        "Anthropic no publica el saldo: el gasto se calcula "
                        "con los precios de la tabla"
                    ),
                )
            )
        else:
            error = f"Proveedor de IA desconocido: {provider}"
    except Exception as exc:  # nunca debe tumbar «Consumo IA»
        error = redact_key(str(exc) or type(exc).__name__, api_key)

    if show_budget and budget is not None and budget > 0:
        total_spent = month_spent_usd if month_total_usd is None else month_total_usd
        percent = total_spent / budget * 100
        windows.append(
            models.MeterWindow(
                key="budget",
                label="Presupuesto del mes",
                status=_status(percent),
                percent=percent,
                resets_at=_next_month_start(now_utc),
            )
        )

    figures.append(
        models.MeterFigure(
            label="Gasto registrado este mes",
            value=_money(month_spent_usd),
        )
    )

    return models.ProviderMeters(
        provider=provider,
        label=label,
        checked_at=now_utc,
        windows=tuple(windows),
        figures=tuple(figures),
        error=error,
    )


def _opencode_windows(
    api_key: str, client: httpx.Client, user_agent: str
) -> list[models.MeterWindow]:
    payload = _get_json(
        USAGE_URLS["opencode_go"], api_key, client, user_agent
    )
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        raise RuntimeError("OpenCode Go no devolvió las ventanas de uso")
    windows: list[models.MeterWindow] = []
    for key, label in _OPENCODE_WINDOWS:
        value = usage.get(key)
        if not isinstance(value, dict):
            continue
        windows.append(
            models.MeterWindow(
                key=key,
                label=label,
                status=str(value.get("status") or ""),
                percent=_as_float(value.get("percent"), label),
                resets_at=_text_or_none(value.get("resetsAt")),
            )
        )
    return windows


def _openrouter_meters(
    api_key: str, client: httpx.Client, user_agent: str
) -> tuple[list[models.MeterWindow], list[models.MeterFigure]]:
    key_data = _unwrap(
        _get_json(KEY_URLS["openrouter"], api_key, client, user_agent)
    )
    credits = _unwrap(
        _get_json(CREDITS_URLS["openrouter"], api_key, client, user_agent)
    )
    windows: list[models.MeterWindow] = []
    figures: list[models.MeterFigure] = []

    total_credits = _as_float(credits.get("total_credits"), "saldo")
    total_usage = _as_float(credits.get("total_usage"), "saldo")
    if total_credits > 0:
        percent = total_usage / total_credits * 100
        windows.append(
            models.MeterWindow(
                key="balance",
                label="Saldo",
                status=_status(percent),
                percent=percent,
                resets_at=None,
            )
        )
    figures.append(
        models.MeterFigure(
            label="Saldo restante",
            value=_money(total_credits - total_usage),
        )
    )

    limit = _as_optional_float(key_data.get("limit"))
    remaining = _as_optional_float(key_data.get("limit_remaining"))
    if limit is not None and limit > 0 and remaining is not None:
        percent = (limit - remaining) / limit * 100
        windows.append(
            models.MeterWindow(
                key="key_limit",
                label="Límite de la clave",
                status=_status(percent),
                percent=percent,
                resets_at=_text_or_none(key_data.get("limit_reset")),
            )
        )

    daily = _as_float(key_data.get("usage_daily"), "gasto diario")
    weekly = _as_float(key_data.get("usage_weekly"), "gasto semanal")
    monthly = _as_float(key_data.get("usage_monthly"), "gasto mensual")
    figures.append(
        models.MeterFigure(
            label="Gasto hoy / semana / mes",
            value=f"{_money(daily)} / {_money(weekly)} / {_money(monthly)}",
        )
    )
    return windows, figures


def _deepseek_figures(
    api_key: str, client: httpx.Client, user_agent: str
) -> tuple[list[models.MeterFigure], str | None]:
    payload = _get_json(
        BALANCE_URLS["deepseek"], api_key, client, user_agent
    )
    balances = payload.get("balance_infos") or []
    if not isinstance(balances, list) or not balances:
        raise RuntimeError("DeepSeek no devolvió el saldo")
    first = balances[0]
    if not isinstance(first, dict):
        raise RuntimeError("DeepSeek devolvió un saldo inesperado")
    currency = str(first.get("currency") or "USD")
    total = _as_float(first.get("total_balance"), "saldo")
    figures = [
        models.MeterFigure(
            label="Saldo disponible",
            value=_money(total, currency),
        )
    ]
    if not payload.get("is_available"):
        return figures, "Sin saldo en DeepSeek"
    return figures, None


def _unwrap(payload: dict) -> dict:
    """OpenRouter envuelve key y credits en `{"data": {...}}`."""
    data = payload.get("data")
    return data if isinstance(data, dict) else payload


def _get_json(
    url: str, api_key: str, client: httpx.Client, user_agent: str
) -> dict:
    try:
        response = client.get(
            url,
            headers={
                "Authorization": f"Bearer {api_key}",
                "User-Agent": user_agent,
            },
        )
    except httpx.HTTPError as exc:
        raise RuntimeError(
            redact_key(
                f"No se pudo consultar el estado del proveedor: "
                f"{type(exc).__name__}: {exc}",
                api_key,
            )
        ) from None
    if response.status_code != 200:
        raise RuntimeError(
            f"No se pudo consultar el estado del proveedor: "
            f"HTTP {response.status_code}"
        )
    try:
        payload = json.loads(response.text)
    except ValueError:
        raise RuntimeError(
            "No se pudo consultar el estado del proveedor: JSON inválido"
        ) from None
    if not isinstance(payload, dict):
        raise RuntimeError(
            "No se pudo consultar el estado del proveedor: formato inesperado"
        )
    return payload


def _status(percent: float) -> str:
    if percent >= 100:
        return "limit"
    if percent >= 80:
        return "warn"
    return "ok"


def _next_month_start(now: datetime) -> str:
    first = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if first.month == 12:
        return first.replace(year=first.year + 1, month=1).isoformat()
    return first.replace(month=first.month + 1).isoformat()


def _money(value: float, currency: str = "USD") -> str:
    number = f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    symbol = "$" if currency.upper() in ("USD", "$") else currency
    return f"{number} {symbol}"


def _as_float(value, label: str) -> float:
    if isinstance(value, bool):
        raise RuntimeError(f"el proveedor no devolvió un número en {label}")
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            pass
    raise RuntimeError(f"el proveedor no devolvió un número en {label}")


def _as_optional_float(value) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _text_or_none(value) -> str | None:
    return str(value) if value is not None else None
