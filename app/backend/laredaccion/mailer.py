"""Envío de correo por SMTP, sin dependencias nuevas.

La configuración puede venir de la web (una cuenta de Gmail guardada en la
base) o del entorno; la de la web manda. Si no hay servidor, el envío devuelve
el motivo en vez de lanzar. La API enseña igualmente el enlace de invitación
para que el administrador lo copie.
"""

import logging
import smtplib
import sqlite3
import ssl
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.message import EmailMessage

from . import storage

_LOGGER = logging.getLogger(__name__)

_DEFAULT_PORT = 587
_DEFAULT_TLS = "starttls"
_TLS_MODES = ("starttls", "ssl", "none")
_TIMEOUT_S = 30
_GMAIL_HOST = "smtp.gmail.com"
_GMAIL_PORT = 587
_GMAIL_TLS = "starttls"
_NOT_CONFIGURED = "Correo sin configurar (LAREDACCION_SMTP_HOST)"
_AUTH_ERROR = (
    "Gmail rechazó la cuenta o la clave de aplicación: comprueba que la "
    "verificación en dos pasos está activada y que la clave es una clave de "
    "aplicación (16 letras)"
)


@dataclass(frozen=True)
class SmtpSettings:
    """Servidor SMTP configurado por entorno o desde la web."""

    host: str
    port: int = _DEFAULT_PORT
    user: str | None = None
    password: str | None = field(default=None, repr=False)  # nunca en logs
    sender: str = ""
    tls: str = _DEFAULT_TLS


@dataclass(frozen=True)
class MailConfig:
    """Cuenta de Gmail guardada desde la web."""

    address: str
    app_password: str = field(repr=False)  # nunca en logs
    updated_at: str


def invite_link(public_url: str, token: str) -> str:
    """Enlace que abre la pantalla de invitación en la web."""
    return f"{public_url.rstrip('/')}/#/invitacion/{token}"


def gmail_settings(address: str, app_password: str) -> SmtpSettings:
    """Configuración SMTP de Gmail para una cuenta y su clave de aplicación."""
    return SmtpSettings(
        host=_GMAIL_HOST,
        port=_GMAIL_PORT,
        user=address,
        password=app_password,
        sender=address,
        tls=_GMAIL_TLS,
    )


def mail_config(conn: sqlite3.Connection) -> MailConfig | None:
    """Cuenta guardada desde la web, o `None` si no hay ninguna.

    La clave de aplicación se descifra aquí; si la clave de secretos no sirve,
    `SecretBoxError` lo explica con claridad.
    """
    row = conn.execute(
        "SELECT address, app_password, updated_at FROM mail_config WHERE id = 1"
    ).fetchone()
    if row is None:
        return None
    return MailConfig(
        address=row["address"],
        app_password=storage.secret_box(conn).decrypt(
            row["app_password"], "1"
        ),
        updated_at=row["updated_at"],
    )


def save_mail_config(
    conn: sqlite3.Connection,
    address: str,
    app_password: str,
    now: datetime | None = None,
) -> None:
    """Guarda (o sustituye) la cuenta de Gmail configurada desde la web."""
    moment = now or datetime.now(timezone.utc)
    encrypted = storage.secret_box(conn).encrypt(app_password, "1")
    with conn:
        conn.execute(
            """
            INSERT INTO mail_config (id, address, app_password, updated_at)
            VALUES (1, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              address = excluded.address,
              app_password = excluded.app_password,
              updated_at = excluded.updated_at
            """,
            (address, encrypted, _iso(moment)),
        )


def delete_mail_config(conn: sqlite3.Connection) -> None:
    """Borra la cuenta guardada; el correo vuelve a la configuración del entorno."""
    with conn:
        conn.execute("DELETE FROM mail_config WHERE id = 1")


def effective_smtp(
    conn: sqlite3.Connection, env_smtp: SmtpSettings | None
) -> tuple[SmtpSettings | None, str | None]:
    """SMTP efectivo y su origen: la web manda sobre el entorno."""
    try:
        saved = mail_config(conn)
    except storage.SecretBoxError as exc:
        # La cuenta guardada está cifrada con otra clave: el correo queda sin
        # configurar en vez de tumbar el arranque o una petición, pero el
        # motivo queda en el log y en el estado que devuelve la API.
        _LOGGER.warning("No se pudo leer la cuenta de correo guardada: %s", exc)
        return None, None
    if saved is not None:
        return gmail_settings(saved.address, saved.app_password), "web"
    if env_smtp is not None and env_smtp.host:
        return env_smtp, "entorno"
    return None, None


def send_invitation(
    smtp: SmtpSettings | None,
    to: str,
    username: str,
    link: str,
) -> str | None:
    """Manda la invitación; devuelve `None` si salió o el motivo si no."""
    if smtp is None or not smtp.host:
        return _NOT_CONFIGURED

    try:
        _send(smtp, _message(smtp, to, username, link))
    except Exception as exc:  # el correo nunca debe tumbar la petición
        return _reason(exc)
    return None


def send_test(smtp: SmtpSettings | None, to: str) -> str | None:
    """Manda un correo de prueba; devuelve `None` si salió o el motivo si no."""
    if smtp is None or not smtp.host:
        return _NOT_CONFIGURED

    try:
        _send(smtp, _test_message(smtp, to))
    except Exception as exc:  # el correo nunca debe tumbar la petición
        return _reason(exc)
    return None


def send_alert(
    smtp: SmtpSettings | None,
    recipients: list[str],
    subject: str,
    body: str,
) -> str | None:
    """Manda un aviso de estado; devuelve `None` si salió o el motivo."""
    if smtp is None or not smtp.host:
        return _NOT_CONFIGURED
    if not recipients:
        return "No hay administradores con correo"
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = smtp.sender or smtp.user or smtp.host
    message["To"] = ", ".join(recipients)
    message.set_content(body)
    try:
        _send(smtp, message)
    except Exception as exc:  # el correo nunca debe tumbar el ciclo
        return _reason(exc)
    return None


def _message(
    smtp: SmtpSettings, to: str, username: str, link: str
) -> EmailMessage:
    message = EmailMessage()
    message["Subject"] = "Invitación a La Redacción"
    message["From"] = smtp.sender or smtp.user or smtp.host
    message["To"] = to
    message.set_content(
        "Hola:\n\n"
        f"Tienes una invitación a La Redacción para la cuenta «{username}».\n"
        f"Abre este enlace para elegir tu contraseña:\n\n{link}\n\n"
        "La invitación caduca en 7 días. Si no esperabas este correo, "
        "ignóralo.\n"
    )
    return message


def _test_message(smtp: SmtpSettings, to: str) -> EmailMessage:
    message = EmailMessage()
    message["Subject"] = "Prueba de correo de La Redacción"
    message["From"] = smtp.sender or smtp.user or smtp.host
    message["To"] = to
    message.set_content(
        "Este es un correo de prueba de La Redacción.\n\n"
        "Si lo estás leyendo, el envío de invitaciones por correo funciona.\n"
    )
    return message


def _send(smtp: SmtpSettings, message: EmailMessage) -> None:
    if smtp.tls not in _TLS_MODES:
        raise ValueError(
            f"LAREDACCION_SMTP_TLS={smtp.tls!r} no válido; "
            "usa starttls, ssl o none"
        )
    context = ssl.create_default_context()
    if smtp.tls == "ssl":
        client = smtplib.SMTP_SSL(
            smtp.host, smtp.port, timeout=_TIMEOUT_S, context=context
        )
    else:
        client = smtplib.SMTP(smtp.host, smtp.port, timeout=_TIMEOUT_S)
    try:
        if smtp.tls == "starttls":
            client.ehlo()
            client.starttls(context=context)
            client.ehlo()
        if smtp.user and smtp.password:
            client.login(smtp.user, smtp.password)
        client.send_message(message)
    finally:
        client.quit()


def _reason(exc: Exception) -> str:
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return _AUTH_ERROR
    return str(exc) or exc.__class__.__name__


def _iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()
