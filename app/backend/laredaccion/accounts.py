"""Cuentas, contraseñas, sesiones e invitaciones.

Contraseñas con scrypt; de los tokens solo se guarda su SHA-256. Las sesiones
duran 30 días y las invitaciones 7. Sin dependencias nuevas.
"""

import base64
import hashlib
import hmac
import logging
import re
import secrets
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from . import mailer

_LOGGER = logging.getLogger(__name__)

SESSION_COOKIE = "lr_session"
SESSION_DAYS = 30
INVITE_DAYS = 7
MIN_PASSWORD_LENGTH = 10

_SCRYPT_N = 2**17
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_MAXMEM = 2**28
_SALT_BYTES = 16
_KEY_BYTES = 32
# Espera máxima (breve) para conseguir un hueco de hash scrypt; si no, 429.
HASH_SLOT_TIMEOUT_S = 0.2
_HASH_CONDITION = threading.Condition()
_ACTIVE_HASHES = 0


class PasswordHashBusy(Exception):
    """No hay hueco para calcular otro hash de contraseña en el plazo dado."""


_USERNAME_RE = re.compile(r"[a-z0-9._-]{3,32}")
# Misma expresión que usa la API para la dirección del correo de avisos.
MAIL_ADDRESS_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


@dataclass(frozen=True)
class User:
    """Cuenta tal como la ve la API."""

    id: int
    username: str
    email: str
    is_admin: bool


@dataclass(frozen=True)
class Account(User):
    """Cuenta con los datos que necesita el administrador."""

    created_at: datetime
    active: bool
    invite_expires: datetime | None


@contextmanager
def password_hash_slot(
    limit: int, timeout_s: float | None = None
) -> Iterator[None]:
    """Limita a `limit` los cálculos scrypt simultáneos del proceso."""
    global _ACTIVE_HASHES
    if limit < 1:
        raise ValueError("El límite de hashes simultáneos debe ser 1 o más")
    if timeout_s is None:
        timeout_s = HASH_SLOT_TIMEOUT_S
    deadline = time.monotonic() + timeout_s
    with _HASH_CONDITION:
        while _ACTIVE_HASHES >= limit:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise PasswordHashBusy(
                    "Demasiados intentos a la vez; prueba en unos segundos"
                )
            _HASH_CONDITION.wait(remaining)
        _ACTIVE_HASHES += 1
    try:
        yield
    finally:
        with _HASH_CONDITION:
            _ACTIVE_HASHES -= 1
            _HASH_CONDITION.notify_all()


def hash_password(password: str) -> str:
    """Devuelve `scrypt$n$r$p$sal$hash` con sal aleatoria."""
    salt = secrets.token_bytes(_SALT_BYTES)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_KEY_BYTES,
        maxmem=_SCRYPT_MAXMEM,
    )
    return "$".join(
        (
            "scrypt",
            str(_SCRYPT_N),
            str(_SCRYPT_R),
            str(_SCRYPT_P),
            _b64(salt),
            _b64(digest),
        )
    )


def verify_password(password: str, stored: str | None) -> bool:
    """Comprueba una contraseña contra el formato guardado."""
    if not stored:
        return False
    parts = stored.split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return False
    try:
        n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
        salt = _unb64(parts[4])
        expected = _unb64(parts[5])
        digest = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            dklen=len(expected),
            maxmem=_SCRYPT_MAXMEM,
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest, expected)


def validate_password(password: str) -> None:
    """Lanza si la contraseña no llega al mínimo."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(
            "La contraseña nueva necesita al menos 10 caracteres"
        )


def validate_username(username: str) -> str:
    """Normaliza y valida el nombre de usuario; lo guarda en minúsculas."""
    value = username.strip().lower()
    if not _USERNAME_RE.fullmatch(value):
        raise ValueError(
            "El usuario debe tener entre 3 y 32 caracteres y usar solo "
            "letras minúsculas, números, punto, guion o guion bajo"
        )
    return value


def validate_email(email: str) -> str:
    """Valida un correo con la misma expresión que la API de avisos.

    La expresión no admite espacios ni CR/LF (evita inyección de cabeceras).
    """
    if not MAIL_ADDRESS_RE.fullmatch(email):
        raise ValueError("El correo no es válido")
    return email


def create_user(
    conn: sqlite3.Connection,
    username: str,
    email: str,
    *,
    is_admin: bool = False,
    now: datetime | None = None,
) -> User:
    """Crea una cuenta sin contraseña y sin invitación."""
    username = validate_username(username)
    email = validate_email(email)
    _ensure_free(conn, username, email)
    created_at = now or _now()
    with conn:
        cursor = conn.execute(
            """
            INSERT INTO users (username, email, is_admin, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (username, email, 1 if is_admin else 0, _iso(created_at)),
        )
    return User(
        id=cursor.lastrowid,
        username=username,
        email=email,
        is_admin=is_admin,
    )


def get_user(
    conn: sqlite3.Connection, user_id: int
) -> User | None:
    """Cuenta por id, o `None` si no existe."""
    row = conn.execute(
        "SELECT id, username, email, is_admin FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    return _user_row(row) if row is not None else None


def find_user_by_username(
    conn: sqlite3.Connection, username: str
) -> User | None:
    """Cuenta por nombre de usuario, sin distinguir mayúsculas."""
    row = conn.execute(
        "SELECT id, username, email, is_admin FROM users "
        "WHERE lower(username) = lower(?)",
        (username.strip(),),
    ).fetchone()
    return _user_row(row) if row is not None else None


def find_user_by_login(
    conn: sqlite3.Connection, login: str
) -> User | None:
    """Cuenta por nombre de usuario o correo, sin distinguir mayúsculas."""
    value = login.strip()
    row = conn.execute(
        "SELECT id, username, email, is_admin FROM users "
        "WHERE lower(username) = lower(?) OR lower(email) = lower(?)",
        (value, value),
    ).fetchone()
    return _user_row(row) if row is not None else None


def list_users(conn: sqlite3.Connection) -> list[User]:
    """Todas las cuentas, por fecha de creación."""
    rows = conn.execute(
        "SELECT id, username, email, is_admin FROM users "
        "ORDER BY created_at, id"
    ).fetchall()
    return [_user_row(row) for row in rows]


def list_accounts(
    conn: sqlite3.Connection, now: datetime | None = None
) -> list[Account]:
    """Cuentas con su estado de activación e invitación."""
    now = now or _now()
    rows = conn.execute(
        "SELECT id, username, email, is_admin, created_at, password_hash, "
        "invite_hash, invite_expires FROM users ORDER BY created_at, id"
    ).fetchall()
    return [_account_row(row, now) for row in rows]


def get_account(
    conn: sqlite3.Connection, user_id: int, now: datetime | None = None
) -> Account | None:
    """Cuenta completa por id, o `None` si no existe."""
    now = now or _now()
    row = conn.execute(
        "SELECT id, username, email, is_admin, created_at, password_hash, "
        "invite_hash, invite_expires FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    return _account_row(row, now) if row is not None else None


def first_admin(conn: sqlite3.Connection) -> User | None:
    """Primer administrador por fecha de creación, o `None`."""
    row = conn.execute(
        "SELECT id, username, email, is_admin FROM users "
        "WHERE is_admin = 1 ORDER BY created_at, id LIMIT 1"
    ).fetchone()
    return _user_row(row) if row is not None else None


def password_hash(conn: sqlite3.Connection, user_id: int) -> str | None:
    """Hash de la contraseña de una cuenta."""
    row = conn.execute(
        "SELECT password_hash FROM users WHERE id = ?", (user_id,)
    ).fetchone()
    return row["password_hash"] if row is not None else None


def set_password(
    conn: sqlite3.Connection, user_id: int, password: str
) -> None:
    """Fija una contraseña nueva, validando el mínimo."""
    validate_password(password)
    with conn:
        cursor = conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (hash_password(password), user_id),
        )
    if cursor.rowcount == 0:
        raise KeyError(f"Usuario {user_id} no existe")


def authenticate(
    conn: sqlite3.Connection,
    login: str,
    password: str,
) -> User | None:
    """Devuelve la cuenta si el usuario o correo y la contraseña coinciden."""
    row = conn.execute(
        "SELECT id, username, email, is_admin, password_hash FROM users "
        "WHERE lower(username) = lower(?) OR lower(email) = lower(?)",
        (login.strip(), login.strip()),
    ).fetchone()
    stored = row["password_hash"] if row is not None else None
    # Sin cuenta o sin contraseña se calcula igual un scrypt: el tiempo de
    # respuesta no delata qué usuarios existen.
    matches = verify_password(password, stored or _DUMMY_HASH)
    if stored is None or not matches:
        return None
    if _needs_rehash(stored):
        with conn:
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (hash_password(password), row["id"]),
            )
    return _user_row(row)


def create_session(
    conn: sqlite3.Connection,
    user_id: int,
    now: datetime | None = None,
) -> str:
    """Crea una sesión y devuelve el token; en la base solo queda su hash."""
    now = now or _now()
    token = secrets.token_urlsafe(32)
    with conn:
        conn.execute(
            """
            INSERT INTO sessions (token_hash, user_id, created_at, expires_at)
            VALUES (?, ?, ?, ?)
            """,
            (
                _token_hash(token),
                user_id,
                _iso(now),
                _iso(now + timedelta(days=SESSION_DAYS)),
            ),
        )
    return token


def resolve_session(
    conn: sqlite3.Connection,
    token: str,
    now: datetime | None = None,
) -> User | None:
    """Cuenta de una sesión válida; borra la sesión si ya caducó."""
    now = now or _now()
    token_hash = _token_hash(token)
    row = conn.execute(
        """
        SELECT s.expires_at, u.id, u.username, u.email, u.is_admin
        FROM sessions s JOIN users u ON u.id = s.user_id
        WHERE s.token_hash = ?
        """,
        (token_hash,),
    ).fetchone()
    if row is None:
        return None
    if _parse_dt(row["expires_at"]) <= now:
        with conn:
            conn.execute(
                "DELETE FROM sessions WHERE token_hash = ?", (token_hash,)
            )
        return None
    return _user_row(row)


def delete_session(conn: sqlite3.Connection, token: str) -> None:
    """Cierra una sesión concreta si existía."""
    with conn:
        conn.execute(
            "DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),)
        )


def close_other_sessions(
    conn: sqlite3.Connection, user_id: int, keep_token: str | None
) -> None:
    """Cierra todas las sesiones de la cuenta menos la indicada."""
    keep_hash = _token_hash(keep_token) if keep_token else None
    with conn:
        if keep_hash is None:
            conn.execute(
                "DELETE FROM sessions WHERE user_id = ?", (user_id,)
            )
        else:
            conn.execute(
                "DELETE FROM sessions WHERE user_id = ? AND token_hash != ?",
                (user_id, keep_hash),
            )


def create_invite(
    conn: sqlite3.Connection,
    user_id: int,
    now: datetime | None = None,
) -> str:
    """Genera una invitación de 7 días y anula la anterior."""
    now = now or _now()
    token = secrets.token_urlsafe(32)
    with conn:
        cursor = conn.execute(
            "UPDATE users SET invite_hash = ?, invite_expires = ? WHERE id = ?",
            (
                _token_hash(token),
                _iso(now + timedelta(days=INVITE_DAYS)),
                user_id,
            ),
        )
    if cursor.rowcount == 0:
        raise KeyError(f"Usuario {user_id} no existe")
    return token


def invite_user(
    conn: sqlite3.Connection,
    token: str,
    now: datetime | None = None,
) -> User | None:
    """Cuenta con una invitación vigente, o `None`."""
    now = now or _now()
    row = conn.execute(
        "SELECT id, username, email, is_admin, invite_expires FROM users "
        "WHERE invite_hash = ?",
        (_token_hash(token),),
    ).fetchone()
    if row is None or row["invite_expires"] is None:
        return None
    if _parse_dt(row["invite_expires"]) <= now:
        return None
    return _user_row(row)


def use_invite(
    conn: sqlite3.Connection,
    token: str,
    password: str,
    now: datetime | None = None,
) -> User:
    """Fija la contraseña y anula la invitación de forma atómica.

    El `UPDATE` exige que la invitación siga siendo la misma y no esté
    caducada, así que dos peticiones con el mismo token no pueden usarla las
    dos. Al aceptarla se cierran todas las sesiones abiertas de la cuenta.
    """
    now = now or _now()
    token_hash = _token_hash(token)
    row = conn.execute(
        "SELECT id FROM users WHERE invite_hash = ? AND invite_expires > ?",
        (token_hash, _iso(now)),
    ).fetchone()
    if row is None:
        raise KeyError("La invitación no existe o ha caducado")
    validate_password(password)
    user_id = row["id"]
    with conn:
        cursor = conn.execute(
            """
            UPDATE users
            SET password_hash = ?, invite_hash = NULL, invite_expires = NULL
            WHERE id = ? AND invite_hash = ? AND invite_expires > ?
            """,
            (hash_password(password), user_id, token_hash, _iso(now)),
        )
        if cursor.rowcount == 0:
            raise KeyError("La invitación no existe o ha caducado")
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    user = get_user(conn, user_id)
    if user is None:
        raise KeyError("La invitación no existe o ha caducado")
    return user


def adopt_orphans(conn: sqlite3.Connection, admin_id: int) -> None:
    """Pasa al administrador los pesos anteriores a las cuentas.

    Es idempotente: lo que ya tiene dueño no se toca.
    """
    with conn:
        rows = conn.execute(
            "SELECT key, value FROM settings WHERE key = 'weights'"
        ).fetchall()
        for row in rows:
            conn.execute(
                """
                INSERT OR REPLACE INTO user_settings (user_id, key, value)
                VALUES (?, ?, ?)
                """,
                (admin_id, row["key"], row["value"]),
            )
            conn.execute("DELETE FROM settings WHERE key = ?", (row["key"],))


def ensure_initial_admin(
    conn: sqlite3.Connection,
    username: str | None,
    email: str | None,
    smtp: mailer.SmtpSettings | None,
    public_url: str,
    now: datetime | None = None,
) -> str | None:
    """Crea el administrador inicial si falta y adopta los datos huérfanos.

    Devuelve el enlace de invitación si acaba de crear la cuenta.
    """
    now = now or _now()
    admin = first_admin(conn)
    link = None
    if admin is None and username and email:
        try:
            user = create_user(
                conn, username, email, is_admin=True, now=now
            )
        except ValueError as exc:
            _LOGGER.warning(
                "No se pudo crear el administrador inicial: %s", exc
            )
            admin = first_admin(conn)
        else:
            token = create_invite(conn, user.id, now)
            link = mailer.invite_link(public_url, token)
            effective, _ = mailer.effective_smtp(conn, smtp)
            reason = mailer.send_invitation(
                effective, user.email, user.username, link
            )
            if reason is None:
                # El enlace da la cuenta de administrador: si ya va por
                # correo, no se deja además en el registro.
                _LOGGER.warning(
                    "Administrador inicial %s creado. Invitación enviada "
                    "por correo",
                    user.username,
                )
            else:
                _LOGGER.warning(
                    "Administrador inicial %s creado. Invitación (%s): %s "
                    "(enlace de un solo uso)",
                    user.username,
                    reason,
                    link,
                )
            admin = user
    if admin is not None:
        adopt_orphans(conn, admin.id)
    return link


def _ensure_free(
    conn: sqlite3.Connection, username: str, email: str
) -> None:
    if conn.execute(
        "SELECT 1 FROM users WHERE lower(username) = lower(?)", (username,)
    ).fetchone():
        raise ValueError(f"El usuario '{username}' ya existe")
    if conn.execute(
        "SELECT 1 FROM users WHERE lower(email) = lower(?)", (email,)
    ).fetchone():
        raise ValueError(f"El correo '{email}' ya existe")


def _user_row(row: sqlite3.Row) -> User:
    return User(
        id=row["id"],
        username=row["username"],
        email=row["email"],
        is_admin=bool(row["is_admin"]),
    )


def _account_row(row: sqlite3.Row, now: datetime) -> Account:
    invite_expires = None
    if row["invite_hash"] is not None and row["invite_expires"] is not None:
        expires = _parse_dt(row["invite_expires"])
        if expires > now:
            invite_expires = expires
    return Account(
        id=row["id"],
        username=row["username"],
        email=row["email"],
        is_admin=bool(row["is_admin"]),
        created_at=_parse_dt(row["created_at"]),
        active=row["password_hash"] is not None,
        invite_expires=invite_expires,
    )


def _needs_rehash(stored: str) -> bool:
    """Indica si un hash válido se calculó con parámetros más débiles."""
    parts = stored.split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return False
    try:
        return int(parts[1]) < _SCRYPT_N
    except ValueError:
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _b64(value: bytes) -> str:
    return base64.b64encode(value).decode("ascii")


def _unb64(value: str) -> bytes:
    return base64.b64decode(value.encode("ascii"))


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value)


# Hash de referencia para no delatar por tiempo si un usuario existe (authenticate).
_DUMMY_HASH = hash_password("contraseña-que-nunca-coincide")
