"""Avisos por correo cuando un medio o el proxy cambian de estado.

Las luces se calculan con el mismo módulo del monitor. La tabla `alert_state`
guarda el último nivel avisado de cada clave para no repetir correos y respetar
el enfriamiento por clave.
"""

import logging
import sqlite3
from collections.abc import Mapping
from datetime import datetime, timedelta

from . import mailer, monitor, proxy
from .config import Config, Settings

_LOGGER = logging.getLogger(__name__)

_no_mail_logged = False


def load_states(
    conn: sqlite3.Connection,
) -> dict[str, tuple[str, datetime]]:
    """Último nivel avisado de cada clave y cuándo se avisó."""
    rows = conn.execute(
        "SELECT key, level, notified_at FROM alert_state"
    ).fetchall()
    return {
        row["key"]: (row["level"], datetime.fromisoformat(row["notified_at"]))
        for row in rows
    }


def save_states(
    conn: sqlite3.Connection,
    states: Mapping[str, tuple[str, datetime]],
) -> None:
    """Guarda (o actualiza) el nivel avisado de las claves indicadas."""
    with conn:
        for key, (level, notified_at) in states.items():
            conn.execute(
                """
                INSERT INTO alert_state (key, level, notified_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                  level = excluded.level,
                  notified_at = excluded.notified_at
                """,
                (key, level, notified_at.isoformat()),
            )


def current_states(
    conn: sqlite3.Connection,
    config: Config,
    settings: Settings,
    now: datetime,
) -> dict[str, dict]:
    """Luces de los medios y del proxy, con lo necesario para el correo."""
    report = monitor.report(
        conn,
        now=now,
        settings=settings.monitor,
        cadence_min=settings.cadence_min,
        collection_enabled=not config.collection_disabled,
        ai_ready=True,
        ai_problem=None,
        ai_provider="",
        ai_model="",
        budget_usd=None,
        max_tag_attempts=config.ai.max_attempts,
    )
    entries: dict[str, dict] = {}
    for source in report["sources"]:
        entries[f"source:{source['id']}"] = {
            "name": source["name"],
            "level": source["level"],
            "reason": source["reason"],
            "last_ok": source["last_ok"],
        }
    proxy_light = next(
        light for light in report["lights"] if light["key"] == "proxy"
    )
    saved = proxy.health(conn, now)
    entries["proxy"] = {
        "name": "Proxy",
        "level": proxy_light["level"],
        "reason": proxy_light["detail"],
        "last_ok": (
            saved.last_ok_at.isoformat() if saved.last_ok_at is not None else None
        ),
    }
    return entries


def changes(
    current: Mapping[str, dict],
    previous: Mapping[str, tuple[str, datetime]],
    now: datetime,
    cooldown_hours: float,
) -> tuple[list[dict], dict[str, tuple[str, datetime]]]:
    """Cambios que toca avisar y el estado que queda guardado.

    Avisa al pasar a `error` y al volver a `ok` después de un aviso. Respeta un
    enfriamiento por clave desde el último correo realmente enviado.
    """
    window = timedelta(hours=cooldown_hours)
    to_send: list[dict] = []
    updated: dict[str, tuple[str, datetime]] = {}
    for key, item in current.items():
        level = item["level"]
        old = previous.get(key)
        old_level, old_at = (old if old is not None else (None, None))
        went_error = level == "error" and old_level != "error"
        recovered = level == "ok" and old_level == "error"
        if not (went_error or recovered):
            continue
        if old_at is not None and now - old_at < window:
            # El cambio se observa, pero no se manda hasta que pase el plazo.
            # No se guarda el nivel nuevo: al vencer el enfriamiento se vuelve
            # a detectar el cambio y entonces se avisa.
            continue
        to_send.append({**item, "key": key})
        updated[key] = (level, now)
    return to_send, updated


def run(
    conn: sqlite3.Connection,
    config: Config,
    settings: Settings,
    now: datetime,
) -> int:
    """Calcula avisos, manda un solo correo y guarda el estado avisado."""
    if not settings.alerts_email:
        return 0
    current = current_states(conn, config, settings, now)
    to_send, updated = changes(
        current,
        load_states(conn),
        now,
        settings.monitor.alert_cooldown_hours,
    )
    if not to_send:
        save_states(conn, updated)
        return 0

    smtp, _source = mailer.effective_smtp(conn, config.smtp)
    if smtp is None or not smtp.host:
        _log_without_mail()
        return 0
    recipients = _admin_emails(conn)
    if not recipients:
        _log_without_mail()
        return 0

    subject, body = _message(config.public_url, to_send)
    reason = mailer.send_alert(smtp, recipients, subject, body)
    if reason is not None:
        raise RuntimeError(reason)
    save_states(conn, updated)
    return len(to_send)


def _admin_emails(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT email FROM users WHERE is_admin = 1 AND email <> '' "
        "ORDER BY created_at, id"
    ).fetchall()
    return [row["email"] for row in rows]


def _message(public_url: str, items: list[dict]) -> tuple[str, str]:
    if len(items) == 1:
        item = items[0]
        if item["level"] == "error":
            subject = f"La Redacción: {item['name']} no funciona"
        else:
            subject = f"La Redacción: {item['name']} vuelve a funcionar"
    else:
        subject = "La Redacción: cambios de estado"
    lines = []
    for item in items:
        if item["level"] == "error":
            last_ok = item.get("last_ok") or "nunca"
            lines.append(
                f"{item['name']} no funciona: {item['reason']}. "
                f"Última recogida correcta: {last_ok}."
            )
        else:
            lines.append(f"{item['name']} vuelve a funcionar.")
    lines.append("")
    lines.append(f"Estado: {public_url.rstrip('/')}/#/estado")
    return subject, "\n".join(lines)


def _log_without_mail() -> None:
    global _no_mail_logged
    if not _no_mail_logged:
        _no_mail_logged = True
        _LOGGER.warning(
            "Hay avisos de estado, pero el correo no está configurado"
        )
