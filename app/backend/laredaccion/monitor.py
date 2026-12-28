"""Informe del monitor de estado: luces, cifras e historial.

Las luces se deciden aquí, en funciones puras, para que la web solo tenga que
pintar el nivel y el motivo que llegan en el JSON. El informe se monta con un
número fijo de consultas agrupadas, nunca una por medio ni una por intento.
"""

import json
import sqlite3
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import models, proxy, storage, userdata
from .config import MonitorSettings

_LEVEL_ORDER = {"error": 0, "warn": 1, "ok": 2, "off": 3}
_AI_ERROR_PREFIXES = (
    "etiquetado:",
    "agrupado:",
    "vistas:",
    "perfil:",
    "resumen:",
)


@dataclass(frozen=True)
class Light:
    """Una luz del semáforo general o del informe."""

    key: str
    label: str
    level: str
    detail: str


@dataclass(frozen=True)
class Overall:
    """Titular global y las cuatro luces que lo justifican."""

    level: str
    title: str
    summary: str
    lights: tuple[Light, ...]


def source_light(
    *,
    enabled: bool,
    cadence_min: int,
    now: datetime,
    last_ok: datetime | None,
    last_ok_items: int | None,
    last_attempt: datetime | None,
    last_attempt_ok: bool | None,
    last_error: str | None,
    fail_streak: int,
    success_pct: float | None,
    median_items: float | None,
    settings: MonitorSettings,
) -> tuple[str, str]:
    """Nivel y motivo de un medio, con la primera regla que se cumple."""
    if not enabled:
        return "off", "Desactivado"

    stale_after = timedelta(minutes=settings.stale_factor * cadence_min)
    if last_ok is None:
        return "error", "Sin datos todavía"
    if now - last_ok > stale_after:
        return "error", f"Sin datos desde hace {_duration(now - last_ok)}"

    if fail_streak >= settings.fail_streak_error:
        return (
            "error",
            f"{fail_streak} fallos seguidos: {last_error or 'sin detalle'}",
        )

    if last_attempt is not None and last_attempt_ok is False:
        return (
            "warn",
            f"Último intento fallido: {last_error or 'sin detalle'}",
        )

    if success_pct is not None and success_pct < settings.success_warn_pct:
        return (
            "warn",
            f"Solo el {_num(success_pct)} % de recogidas correctas en 24 h",
        )

    if last_ok_items is not None:
        if last_ok_items == 0:
            detail = "Pocos titulares: 0"
            if median_items is not None:
                detail += f" (lo normal, {_num(median_items)})"
            return "warn", detail
        if (
            median_items is not None
            and last_ok_items < settings.low_items_ratio * median_items
        ):
            return (
                "warn",
                f"Pocos titulares: {last_ok_items} "
                f"(lo normal, {_num(median_items)})",
            )

    return "ok", "Correcto"


def overall(
    *,
    now: datetime,
    collection_enabled: bool,
    last_cycle_at: datetime | None,
    last_cycle_errors: Sequence[str],
    source_lights: Sequence[tuple[str, str]],
    ai_ready: bool,
    ai_problem: str | None,
    pending_ai: int,
    tag_failed_24h: int,
    ai_cost_month: float,
    budget_usd: float | None,
    settings: MonitorSettings,
    started_at: datetime | None = None,
    proxy_light: tuple[str, str] | None = None,
) -> Overall:
    """Las cinco luces generales y el peor nivel entre ellas."""
    recogida = _collection_light(
        now,
        collection_enabled,
        last_cycle_at,
        last_cycle_errors,
        settings,
        started_at,
    )
    periodicos = _sources_light(source_lights)
    ia = _ai_light(
        ai_ready,
        ai_problem,
        pending_ai,
        tag_failed_24h,
        last_cycle_errors,
        settings,
    )
    gasto = _budget_light(ai_cost_month, budget_usd, settings)
    proxy_level, proxy_detail = proxy_light or (
        "off",
        "Sin proxy configurado",
    )
    proxy_light_item = Light("proxy", "Proxy", proxy_level, proxy_detail)

    lights = (recogida, periodicos, ia, gasto, proxy_light_item)
    level = _worst(
        [light.level for light in lights if light.level != "off"] or ["ok"]
    )
    title = {
        "error": "Hay fallos",
        "warn": "Hay avisos",
        "ok": "Todo funciona",
    }[level]
    pending = [
        f"{light.label}: {light.detail}"
        for light in lights
        if light.level in ("warn", "error")
    ]
    summary = "; ".join(pending) if pending else "Todo en orden"
    return Overall(
        level=level,
        title=title,
        summary=summary,
        lights=lights,
    )


def report(
    conn: sqlite3.Connection,
    *,
    now: datetime,
    settings: MonitorSettings,
    cadence_min: int,
    collection_enabled: bool,
    ai_ready: bool,
    ai_problem: str | None,
    ai_provider: str,
    ai_model: str,
    budget_usd: float | None,
    max_tag_attempts: int,
    cache_stats: Mapping | None = None,
    last_cycle_at: datetime | None = None,
    last_cycle_duration_s: float | None = None,
    last_cycle_errors: Sequence[str] = (),
    started_at: datetime | None = None,
) -> dict:
    """Monta el informe completo del monitor con la conexión abierta."""
    since = now - timedelta(hours=24)
    now_utc = now.astimezone(timezone.utc)

    source_rows = conn.execute(
        "SELECT id, name, category, enabled, cadence_min, proxy_mode "
        "FROM sources WHERE removed = 0"
    ).fetchall()
    history_since = _history_since(now_utc, source_rows, cadence_min, settings)
    last_attempts = _last_attempts(conn)
    last_oks = _last_oks(conn, history_since)
    recent = _recent_fetches(conn, since)
    streaks = _fail_streaks(
        conn, max(1, settings.fail_streak_error), history_since
    )
    article_counts = _article_counts(conn, since)
    proxy_states = proxy.all_source_states(conn)

    sources: list[dict] = []
    source_lights: list[tuple[str, str]] = []
    for row in source_rows:
        source_id = row["id"]
        enabled = bool(row["enabled"])
        cadence = row["cadence_min"] or cadence_min
        attempt = last_attempts.get(source_id)
        good = last_oks.get(source_id)
        attempts = recent.get(source_id, [])
        successes = sum(1 for _ts, ok, _items, _via in attempts if ok)
        success_pct = (
            round(successes / len(attempts) * 100, 1) if attempts else None
        )
        success_items = [items for _ts, ok, items, _via in attempts if ok]
        median_items = (
            round(statistics.median(success_items), 1)
            if success_items
            else None
        )
        counts = article_counts.get(source_id, (0, 0))
        meta_pct = round(counts[1] / counts[0] * 100, 1) if counts[0] else 0.0

        last_ok = _parse_dt(good["ts"]) if good is not None else None
        last_ok_items = good["n_items"] if good is not None else None
        last_attempt = _parse_dt(attempt["ts"]) if attempt is not None else None
        last_attempt_ok = bool(attempt["ok"]) if attempt is not None else None
        last_error = attempt["error"] if attempt is not None else None

        level, reason = source_light(
            enabled=enabled,
            cadence_min=cadence,
            now=now_utc,
            last_ok=last_ok,
            last_ok_items=last_ok_items,
            last_attempt=last_attempt,
            last_attempt_ok=last_attempt_ok,
            last_error=last_error,
            fail_streak=streaks.get(source_id, 0),
            success_pct=success_pct,
            median_items=median_items,
            settings=settings,
        )
        if enabled:
            source_lights.append((level, reason))

        state = proxy_states.get(source_id)
        sources.append(
            {
                "id": source_id,
                "name": row["name"],
                "category": row["category"],
                "enabled": enabled,
                "level": level,
                "reason": reason,
                "last_ok": _iso(last_ok),
                "last_attempt": _iso(last_attempt),
                "last_error": last_error,
                "last_items": last_ok_items if last_ok_items is not None else 0,
                "median_items_24h": median_items,
                "attempts_24h": len(attempts),
                "success_pct_24h": success_pct,
                "new_articles_24h": counts[0],
                "meta_pct_24h": meta_pct,
                "proxy_mode": row["proxy_mode"],
                "proxy_until": (
                    _iso(state.proxy_until) if state is not None else None
                ),
                "timeline": [
                    {
                        "ts": _iso(ts),
                        "ok": ok,
                        "items": items,
                        "proxy": bool(via),
                    }
                    for ts, ok, items, via in attempts
                ],
            }
        )

    sources.sort(key=_source_sort_key)

    memory_last_cycle_at = last_cycle_at
    cycles = _cycles(conn)
    if last_cycle_at is None and cycles:
        last_cycle_at = _parse_dt(cycles[0]["started"]) + timedelta(
            seconds=cycles[0]["duration_s"]
        )
        last_cycle_duration_s = cycles[0]["duration_s"]
        last_cycle_errors = cycles[0]["errors"]

    # Con un arranque conocido, la luz de recogida mira solo lo que ha hecho
    # este proceso: los ciclos viejos de la base no la ponen en rojo antes de
    # que pase `cycle_stale_min` desde el arranque.
    light_cycle_at = memory_last_cycle_at
    if light_cycle_at is None and started_at is None:
        light_cycle_at = last_cycle_at

    summary = userdata.ai_usage_summary(conn, now_utc)
    ai_cost_today = round(sum(summary.today.values()), 2)
    ai_cost_month = round(userdata.ai_usage_month_spent_total(conn, now_utc), 2)
    pending_ai = storage.pending_count(conn)
    tag_failed_24h = _tag_failed(conn, since, max_tag_attempts)
    articles_24h = _count(conn, "articles", "first_seen", since)
    stories_24h = _count(conn, "stories", "first_seen", since)
    tagged_24h = conn.execute(
        "SELECT COUNT(*) AS n FROM articles "
        "WHERE tagged = 1 AND first_seen >= ?",
        (_iso(since),),
    ).fetchone()["n"]
    clusters = conn.execute(
        """
        SELECT COALESCE(SUM(new_stories), 0) AS new_stories,
               COALESCE(SUM(joined), 0) AS joined,
               COALESCE(SUM(asked_ai), 0) AS asked_ai
        FROM cycles WHERE started >= ?
        """,
        (_iso(since),),
    ).fetchone()

    proxy_problem = None
    try:
        proxy_config = proxy.get_config(conn)
    except storage.SecretBoxError as exc:
        # Un secreto ilegible no es «no hay proxy»: la luz lo explica.
        proxy_config = None
        proxy_problem = str(exc)
    proxy_health = proxy.health(conn, now_utc)
    proxy_level, proxy_detail = _proxy_light(
        proxy_config,
        proxy_health,
        source_rows,
        now_utc,
        cadence_min,
        problem=proxy_problem,
    )

    computed = overall(
        now=now_utc,
        collection_enabled=collection_enabled,
        last_cycle_at=light_cycle_at,
        last_cycle_errors=last_cycle_errors,
        source_lights=source_lights,
        ai_ready=ai_ready,
        ai_problem=ai_problem,
        pending_ai=pending_ai,
        tag_failed_24h=tag_failed_24h,
        ai_cost_month=ai_cost_month,
        budget_usd=budget_usd,
        settings=settings,
        started_at=started_at,
        proxy_light=(proxy_level, proxy_detail),
    )

    return {
        "generated_at": _iso(now_utc),
        "overall": {
            "level": computed.level,
            "title": computed.title,
            "summary": computed.summary,
        },
        "lights": [
            {
                "key": light.key,
                "label": light.label,
                "level": light.level,
                "detail": light.detail,
            }
            for light in computed.lights
        ],
        "kpis": {
            "last_cycle_at": _iso(last_cycle_at),
            "last_cycle_duration_s": last_cycle_duration_s,
            "cadence_min": cadence_min,
            "collection_enabled": collection_enabled,
            "articles_24h": articles_24h,
            "stories_24h": stories_24h,
            "pending_ai": pending_ai,
            "tag_failed_24h": tag_failed_24h,
            "sources_ok": sum(
                1 for item in sources if item["enabled"] and item["level"] == "ok"
            ),
            "sources_active": sum(1 for item in sources if item["enabled"]),
            "ai_cost_today": ai_cost_today,
            "ai_cost_month": ai_cost_month,
            "budget_usd": budget_usd,
            "ai_calls_today": summary.calls_today,
            "proxy_uses_24h": proxy_health.uses_24h,
            "db_size_mb": _db_size_mb(conn),
        },
        "sources": sources,
        "hourly": _hourly(conn, now_utc),
        "cycles": cycles,
        "ai": {
            "provider": ai_provider,
            "model": ai_model,
            "ready": ai_ready,
            "pending": pending_ai,
            "tagged_24h": tagged_24h,
            "tag_failed_24h": tag_failed_24h,
            "by_kind_24h": _usage_by_kind(conn, since),
            "clusters_24h": {
                "new_stories": clusters["new_stories"],
                "joined": clusters["joined"],
                "asked_ai": clusters["asked_ai"],
            },
        },
        "cache": dict(cache_stats or {"entries": 0, "mb": 0.0}),
    }


def _proxy_light(
    config,
    health,
    source_rows: Sequence[sqlite3.Row],
    now: datetime,
    cadence_min: int,
    problem: str | None = None,
) -> tuple[str, str]:
    """Nivel y motivo de la luz del proxy."""
    if problem is not None:
        return "error", problem
    if config is None:
        return "off", "Sin proxy configurado"
    if not config.enabled:
        return "off", "Proxy desactivado"
    if health.last_error_at is not None and (
        health.last_ok_at is None or health.last_error_at > health.last_ok_at
    ):
        return "error", health.last_error or "El último uso falló"

    always = any(
        row["proxy_mode"] == "always" and bool(row["enabled"])
        for row in source_rows
    )
    if always and (
        health.last_ok_at is None
        or now - health.last_ok_at > timedelta(minutes=2 * cadence_min)
    ):
        return "warn", "Hay medios en «siempre por proxy» sin descargas correctas"

    detail = f"{health.uses_24h} descargas por proxy en 24 h"
    if health.last_latency_ms is not None:
        detail += f" · {health.last_latency_ms} ms"
    return "ok", detail


def _collection_light(
    now: datetime,
    collection_enabled: bool,
    last_cycle_at: datetime | None,
    errors: Sequence[str],
    settings: MonitorSettings,
    started_at: datetime | None = None,
) -> Light:
    if not collection_enabled:
        return Light("recogida", "Recogida", "off", "Recogida desactivada")
    if last_cycle_at is None:
        if (
            started_at is not None
            and now - started_at <= timedelta(minutes=settings.cycle_stale_min)
        ):
            return Light("recogida", "Recogida", "warn", "Arrancando")
        return Light("recogida", "Recogida", "error", "Sin ningún ciclo todavía")
    age = now - last_cycle_at
    if age > timedelta(minutes=settings.cycle_stale_min):
        return Light(
            "recogida",
            "Recogida",
            "error",
            f"Último ciclo hace {_duration(age)}",
        )
    if errors:
        return Light(
            "recogida",
            "Recogida",
            "warn",
            f"Último ciclo con {len(errors)} errores",
        )
    return Light("recogida", "Recogida", "ok", f"Hace {_duration(age)}")


def _sources_light(source_lights: Sequence[tuple[str, str]]) -> Light:
    total = len(source_lights)
    if total == 0:
        return Light(
            "periodicos", "Periódicos", "warn", "Sin periódicos activos"
        )
    ok = sum(1 for level, _reason in source_lights if level == "ok")
    level = _worst([light for light, _reason in source_lights])
    return Light(
        "periodicos", "Periódicos", level, f"{ok} de {total} correctos"
    )


def _ai_light(
    ai_ready: bool,
    ai_problem: str | None,
    pending_ai: int,
    tag_failed_24h: int,
    errors: Sequence[str],
    settings: MonitorSettings,
) -> Light:
    if not ai_ready:
        return Light(
            "ia", "IA", "error", ai_problem or "La IA no está lista"
        )
    if pending_ai > settings.pending_ai_warn:
        return Light(
            "ia",
            "IA",
            "warn",
            f"{pending_ai} artículos pendientes de etiquetar",
        )
    if tag_failed_24h > 0:
        return Light(
            "ia",
            "IA",
            "warn",
            f"{tag_failed_24h} artículos agotaron sus intentos en 24 h",
        )
    if _has_ai_errors(errors):
        return Light("ia", "IA", "warn", "Errores de IA en el último ciclo")
    return Light("ia", "IA", "ok", "IA lista")


def _budget_light(
    spent: float,
    budget_usd: float | None,
    settings: MonitorSettings,
) -> Light:
    if not budget_usd:
        return Light(
            "gasto", "Gasto", "ok", f"Gasto del mes: {_money(spent)} $"
        )
    pct = spent / budget_usd * 100
    if pct >= settings.budget_error_pct:
        level = "error"
    elif pct >= settings.budget_warn_pct:
        level = "warn"
    else:
        level = "ok"
    return Light(
        "gasto",
        "Gasto",
        level,
        f"{_num(round(pct, 1))} % del presupuesto "
        f"({_money(spent)} $ de {_money(budget_usd)} $)",
    )


def _has_ai_errors(errors: Sequence[str]) -> bool:
    return any(
        error.startswith(prefix)
        for error in errors
        for prefix in _AI_ERROR_PREFIXES
    )


def _history_since(
    now: datetime,
    source_rows: Sequence[sqlite3.Row],
    general_cadence: int,
    settings: MonitorSettings,
) -> datetime:
    """Ventana de historial suficiente para decidir las luces de los medios.

    Es `max(24 h, stale_factor × la cadencia mayor)`: más atrás de eso ningún
    medio puede seguir en verde, así que no hace falta leer el resto.
    """
    cadences = [
        row["cadence_min"] or general_cadence for row in source_rows
    ]
    max_cadence = max(cadences or [general_cadence])
    minutes = max(24 * 60, settings.stale_factor * max_cadence)
    return now - timedelta(minutes=minutes)


def _last_attempts(conn: sqlite3.Connection) -> dict[str, sqlite3.Row]:
    # Una fila por medio con el índice (source_id, ts), sin recorrer todos.
    rows = conn.execute(
        """
        SELECT f.source_id, f.ts, f.ok, f.error, f.n_items
        FROM sources s
        JOIN fetches f ON f.id = (
          SELECT f2.id FROM fetches f2
          WHERE f2.source_id = s.id
          ORDER BY f2.ts DESC, f2.id DESC LIMIT 1
        )
        """
    ).fetchall()
    return {row["source_id"]: row for row in rows}


def _last_oks(
    conn: sqlite3.Connection, since: datetime
) -> dict[str, sqlite3.Row]:
    # La ventana basta: un último acierto anterior a ella ya deja el medio en
    # rojo por caducidad, así que no se necesita mirar más historial.
    rows = conn.execute(
        """
        SELECT f.source_id, f.ts, f.n_items
        FROM sources s
        JOIN fetches f ON f.id = (
          SELECT f2.id FROM fetches f2
          WHERE f2.source_id = s.id AND f2.ok = 1 AND f2.ts >= ?
          ORDER BY f2.ts DESC, f2.id DESC LIMIT 1
        )
        """,
        (_iso(since),),
    ).fetchall()
    return {row["source_id"]: row for row in rows}


def _recent_fetches(
    conn: sqlite3.Connection, since: datetime
) -> dict[str, list[tuple[datetime, bool, int, bool]]]:
    rows = conn.execute(
        """
        SELECT source_id, ts, ok, n_items, via_proxy FROM fetches
        WHERE ts >= ? ORDER BY source_id, ts, id
        """,
        (_iso(since),),
    ).fetchall()
    result: dict[str, list[tuple[datetime, bool, int, bool]]] = {}
    for row in rows:
        result.setdefault(row["source_id"], []).append(
            (
                _parse_dt(row["ts"]),
                bool(row["ok"]),
                row["n_items"],
                bool(row["via_proxy"]),
            )
        )
    return result


def _fail_streaks(
    conn: sqlite3.Connection, limit: int, since: datetime
) -> dict[str, int]:
    # Solo los intentos de la ventana suficiente, con el índice
    # (source_id, ts); nunca el historial completo.
    rows = conn.execute(
        """
        SELECT source_id, ok FROM (
          SELECT source_id, ok,
                 ROW_NUMBER() OVER (
                   PARTITION BY source_id ORDER BY ts DESC, id DESC
                 ) AS rn
          FROM fetches
          WHERE source_id IN (SELECT id FROM sources WHERE removed = 0)
            AND ts >= ?
        ) WHERE rn <= ?
        ORDER BY source_id, rn
        """,
        (_iso(since), limit),
    ).fetchall()
    streaks: dict[str, int] = {}
    stopped: set[str] = set()
    for row in rows:
        source_id = row["source_id"]
        if source_id in stopped:
            continue
        if row["ok"]:
            stopped.add(source_id)
            continue
        streaks[source_id] = streaks.get(source_id, 0) + 1
    return streaks


def _article_counts(
    conn: sqlite3.Connection, since: datetime
) -> dict[str, tuple[int, int]]:
    rows = conn.execute(
        """
        SELECT source_id, COUNT(*) AS n,
               SUM(
                 CASE WHEN (author IS NOT NULL AND author <> '')
                            OR (image IS NOT NULL AND image <> '')
                      THEN 1 ELSE 0 END
               ) AS with_meta
        FROM articles WHERE first_seen >= ?
        GROUP BY source_id
        """,
        (_iso(since),),
    ).fetchall()
    return {
        row["source_id"]: (row["n"], row["with_meta"] or 0) for row in rows
    }


def _cycles(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        """
        SELECT started, finished, fetched, failed, new_articles, tagged,
               new_stories, joined, errors
        FROM cycles ORDER BY started DESC, id DESC LIMIT 20
        """
    ).fetchall()
    result: list[dict] = []
    for row in rows:
        started = _parse_dt(row["started"])
        finished = _parse_dt(row["finished"])
        errors = json.loads(row["errors"])
        if errors:
            level = "error"
        elif row["failed"]:
            level = "warn"
        else:
            level = "ok"
        result.append(
            {
                "started": _iso(started),
                "duration_s": round(
                    (finished - started).total_seconds(), 1
                ),
                "fetched": row["fetched"],
                "failed": row["failed"],
                "new_articles": row["new_articles"],
                "tagged": row["tagged"],
                "new_stories": row["new_stories"],
                "joined": row["joined"],
                "errors": errors,
                "level": level,
            }
        )
    return result


def _hourly(conn: sqlite3.Connection, now: datetime) -> list[dict]:
    # Las cubetas son horas UTC; el frontend las convierte a la hora local.
    current = now.astimezone(timezone.utc).replace(
        minute=0, second=0, microsecond=0
    )
    starts = [current - timedelta(hours=23 - index) for index in range(24)]
    index = {_hour_key(start): position for position, start in enumerate(starts)}
    buckets = [
        {
            "hour": _iso(start),
            "new_articles": 0,
            "ai_cost": 0.0,
            "ai_calls": 0,
            "fetch_failures": 0,
        }
        for start in starts
    ]
    window_start = starts[0]

    article_rows = conn.execute(
        "SELECT first_seen FROM articles WHERE first_seen >= ?",
        (_iso(window_start),),
    ).fetchall()
    for row in article_rows:
        position = index.get(_hour_key(_parse_dt(row["first_seen"])))
        if position is not None:
            buckets[position]["new_articles"] += 1

    usage_rows = conn.execute(
        "SELECT ts, allowance_usd FROM ai_usage WHERE ts >= ?",
        (_iso(window_start),),
    ).fetchall()
    for row in usage_rows:
        position = index.get(_hour_key(_parse_dt(row["ts"])))
        if position is not None:
            buckets[position]["ai_cost"] += row["allowance_usd"]
            buckets[position]["ai_calls"] += 1

    failure_rows = conn.execute(
        "SELECT ts FROM fetches WHERE ok = 0 AND ts >= ?",
        (_iso(window_start),),
    ).fetchall()
    for row in failure_rows:
        position = index.get(_hour_key(_parse_dt(row["ts"])))
        if position is not None:
            buckets[position]["fetch_failures"] += 1

    for bucket in buckets:
        bucket["ai_cost"] = round(bucket["ai_cost"], 4)
    return buckets


def _usage_by_kind(
    conn: sqlite3.Connection, since: datetime
) -> dict[str, dict]:
    rows = conn.execute(
        """
        SELECT kind, COUNT(*) AS calls,
               COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
               COALESCE(SUM(completion_tokens), 0) AS completion_tokens,
               COALESCE(SUM(allowance_usd), 0.0) AS cost
        FROM ai_usage WHERE ts >= ? GROUP BY kind
        """,
        (_iso(since),),
    ).fetchall()
    return {
        row["kind"]: {
            "calls": row["calls"],
            "prompt_tokens": row["prompt_tokens"],
            "completion_tokens": row["completion_tokens"],
            "cost": round(row["cost"], 4),
        }
        for row in rows
    }


def _tag_failed(
    conn: sqlite3.Connection, since: datetime, max_attempts: int
) -> int:
    return conn.execute(
        """
        SELECT COUNT(*) AS n FROM articles
        WHERE tagged = 0 AND tag_attempts >= ? AND first_seen >= ?
        """,
        (max_attempts, _iso(since)),
    ).fetchone()["n"]


def _count(
    conn: sqlite3.Connection, table: str, column: str, since: datetime
) -> int:
    return conn.execute(
        f"SELECT COUNT(*) AS n FROM {table} WHERE {column} >= ?",
        (_iso(since),),
    ).fetchone()["n"]


def _db_size_mb(conn: sqlite3.Connection) -> float | None:
    row = conn.execute("PRAGMA database_list").fetchone()
    path = row["file"] if row is not None else ""
    if not path:
        return 0.0
    try:
        size = Path(path).stat().st_size
    except OSError:
        return None
    return round(size / (1024 * 1024), 1)


def _source_sort_key(source: dict) -> tuple:
    return (
        _LEVEL_ORDER.get(source["level"], 3),
        models.sort_key(source["name"]),
        source["id"],
    )


def _worst(levels: Sequence[str]) -> str:
    if not levels:
        return "ok"
    return min(levels, key=lambda level: _LEVEL_ORDER.get(level, 3))


def _hour_key(value: datetime) -> tuple[int, int, int, int]:
    utc = value.astimezone(timezone.utc)
    return (utc.year, utc.month, utc.day, utc.hour)


def _duration(value: timedelta) -> str:
    seconds = max(0, int(value.total_seconds()))
    if seconds < 60:
        return f"{seconds} s"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} min"
    hours = minutes // 60
    if hours < 24:
        return f"{hours} h"
    return f"{hours // 24} días"


def _num(value: float) -> str:
    number = float(value)
    if number.is_integer():
        return str(int(number))
    return f"{number:.1f}".replace(".", ",")


def _money(value: float) -> str:
    return f"{value:.2f}".replace(".", ",")


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(timezone.utc).isoformat()


def _parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value)
