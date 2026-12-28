"""Pruebas de cuentas, contraseñas, sesiones e invitaciones (criterios A1-A3)."""

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from laredaccion import accounts, storage

UTC = timezone.utc
NOW = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)


def _user(conn, username="ana", email="ana@example.com", admin=False):
    return accounts.create_user(
        conn, username, email, is_admin=admin, now=NOW
    )


@pytest.fixture
def conn(tmp_path):
    connection = storage.connect(tmp_path / "datos" / "laredaccion.sqlite")
    yield connection
    connection.close()


def test_base_antigua_conserva_tablas_retiradas_y_adopta_pesos(tmp_path):
    path = tmp_path / "antigua.sqlite"
    raw = sqlite3.connect(path)
    try:
        raw.executescript(
            """
            CREATE TABLE events (
              id INTEGER PRIMARY KEY, article_id INTEGER NOT NULL,
              type TEXT NOT NULL, ms INTEGER NOT NULL, ts TEXT NOT NULL
            );
            CREATE TABLE views (
              id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE,
              description TEXT NOT NULL, embedding BLOB NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE TABLE profile (
              id INTEGER PRIMARY KEY CHECK (id = 1), weights TEXT NOT NULL,
              vector BLOB, text_hash TEXT NOT NULL, text_vector BLOB,
              updated_at TEXT NOT NULL
            );
            CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE view_matches (
              view_id INTEGER NOT NULL, article_id INTEGER NOT NULL,
              match INTEGER NOT NULL, PRIMARY KEY (view_id, article_id)
            );
            """
        )
        raw.execute(
            "INSERT INTO events (article_id, type, ms, ts) VALUES (1, 'open', 0, ?)",
            (NOW.isoformat(),),
        )
        raw.execute(
            "INSERT INTO views (id, name, description, embedding, created_at) "
            "VALUES (7, 'Ciencia', 'x', X'00', ?)",
            (NOW.isoformat(),),
        )
        raw.execute(
            "INSERT INTO view_matches (view_id, article_id, match) "
            "VALUES (7, 1, 1)"
        )
        raw.execute(
            "INSERT INTO profile (id, weights, text_hash, updated_at) "
            "VALUES (1, ?, 'hash', ?)",
            ('{"topic:ciencia": 0.5}', NOW.isoformat()),
        )
        raw.execute(
            "INSERT INTO settings (key, value) VALUES ('profile_text', ?)",
            ('"me gusta la ciencia"',),
        )
        raw.execute(
            "INSERT INTO settings (key, value) VALUES ('weights', ?)",
            ('{"editorial": 0.7, "freshness": 0.3}',),
        )
        raw.execute("PRAGMA user_version = 1")
        raw.commit()
    finally:
        raw.close()

    conn = storage.connect(path)
    try:
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert {"users", "sessions", "user_settings"} <= tables
        assert "user_profiles" not in tables
        event_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(events)")
        }
        view_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(views)")
        }
        assert "user_id" not in event_columns
        assert "user_id" not in view_columns
        assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1
        assert conn.execute("SELECT id FROM views").fetchone()["id"] == 7
        assert conn.execute("SELECT COUNT(*) FROM profile").fetchone()[0] == 1

        admin = _user(conn, admin=True)
        accounts.adopt_orphans(conn, admin.id)
        moved = dict(
            conn.execute(
                "SELECT key, value FROM user_settings WHERE user_id = ?",
                (admin.id,),
            ).fetchall()
        )
        assert moved == {"weights": '{"editorial": 0.7, "freshness": 0.3}'}
        remaining = dict(
            conn.execute("SELECT key, value FROM settings").fetchall()
        )
        assert remaining == {"profile_text": '"me gusta la ciencia"'}
        assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM views").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM profile").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM view_matches").fetchone()[0] == 1

        accounts.adopt_orphans(conn, admin.id)
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM user_settings WHERE user_id = ?",
                (admin.id,),
            ).fetchone()[0]
            == 1
        )
        assert conn.execute("SELECT COUNT(*) FROM view_matches").fetchone()[0] == 1
    finally:
        conn.close()

    again = storage.connect(path)
    try:
        assert again.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1
        assert again.execute("SELECT COUNT(*) FROM views").fetchone()[0] == 1
        assert again.execute("SELECT COUNT(*) FROM view_matches").fetchone()[0] == 1
    finally:
        again.close()


def test_scrypt_formato_verificacion_y_minimo(conn):
    stored = accounts.hash_password("contraseña larga")

    parts = stored.split("$")
    assert parts[0] == "scrypt"
    assert parts[1:] == ["131072", "8", "1", parts[4], parts[5]]
    assert accounts.verify_password("contraseña larga", stored) is True
    assert accounts.verify_password("otra", stored) is False
    assert accounts.verify_password("", None) is False

    with pytest.raises(ValueError, match="al menos 10 caracteres"):
        accounts.validate_password("corta")


def test_authenticate_recalcula_hash_con_parametros_antiguos(conn):
    user = _user(conn)
    salt = accounts.secrets.token_bytes(accounts._SALT_BYTES)
    old_digest = accounts.hashlib.scrypt(
        b"vieja contrasena",
        salt=salt,
        n=2**14,
        r=8,
        p=1,
        dklen=accounts._KEY_BYTES,
    )
    old_hash = "$".join(
        (
            "scrypt",
            "16384",
            "8",
            "1",
            accounts._b64(salt),
            accounts._b64(old_digest),
        )
    )
    with conn:
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (old_hash, user.id),
        )

    assert accounts.authenticate(conn, user.username, "vieja contrasena") == user
    updated = accounts.password_hash(conn, user.id)
    assert updated is not None
    assert updated.split("$")[1] == "131072"
    assert accounts.verify_password("vieja contrasena", updated) is True


def test_invitacion_caduca_usa_y_no_se_repite(conn):
    user = _user(conn)
    token = accounts.create_invite(conn, user.id, NOW)

    assert accounts.invite_user(conn, token, NOW + timedelta(days=6)) == user
    assert accounts.invite_user(conn, token, NOW + timedelta(days=8)) is None
    session = accounts.create_session(conn, user.id, NOW)

    accepted = accounts.use_invite(
        conn, token, "nueva contraseña", NOW + timedelta(days=1)
    )
    assert accepted.id == user.id
    assert accounts.resolve_session(conn, session, NOW + timedelta(days=1)) is None
    assert accounts.authenticate(conn, user.username, "nueva contraseña")
    assert accounts.invite_user(conn, token, NOW + timedelta(days=1)) is None
    with pytest.raises(KeyError, match="no existe o ha caducado"):
        accounts.use_invite(conn, token, "otra contraseña", NOW)


def test_sesiones_caducan_y_se_borran_al_validar(conn):
    user = _user(conn)
    token = accounts.create_session(conn, user.id, NOW)

    assert accounts.resolve_session(conn, token, NOW + timedelta(days=1)) == user
    assert (
        accounts.resolve_session(conn, token, NOW + timedelta(days=31))
        is None
    )
    assert (
        conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
    )

    token = accounts.create_session(conn, user.id, NOW)
    accounts.close_other_sessions(conn, user.id, None)
    assert accounts.resolve_session(conn, token, NOW) is None


def test_crear_cuenta_valida_usuario_correo_y_duplicados(conn):
    created = _user(conn, username="  ANA ", email="ana@example.com")
    assert created.username == "ana"

    with pytest.raises(ValueError, match="El usuario"):
        accounts.create_user(conn, "a", "a@example.com")
    with pytest.raises(ValueError, match="El correo"):
        accounts.create_user(conn, "otro", "sin-arroba")
    for invalid in (
        "ana arroba@example.com",
        "ana@example.com\r\nBcc: x@example.com",
        "ana@example.com\n",
    ):
        with pytest.raises(ValueError, match="El correo"):
            accounts.validate_email(invalid)
    with pytest.raises(ValueError, match="ya existe"):
        accounts.create_user(conn, "ana", "otro@example.com")
    with pytest.raises(ValueError, match="ya existe"):
        accounts.create_user(conn, "otro", "ANA@example.com")


def test_admin_inicial_se_crea_con_invitacion_y_adopta(
    conn, monkeypatch, caplog
):
    sent = []

    def fake_send(smtp, to, username, link):
        sent.append((to, username, link))
        return None

    monkeypatch.setattr(accounts.mailer, "send_invitation", fake_send)

    link = accounts.ensure_initial_admin(
        conn,
        "ana",
        "ana@example.com",
        None,
        "http://localhost:8098",
        now=NOW,
    )

    admin = accounts.first_admin(conn)
    assert admin is not None and admin.username == "ana"
    assert link == "http://localhost:8098/#/invitacion/" + link.rsplit("/", 1)[1]
    assert sent and sent[0][0] == "ana@example.com"
    assert "Invitación enviada por correo" in caplog.text
    assert link not in caplog.text
    account = accounts.get_account(conn, admin.id, NOW)
    assert account.active is False
    assert account.invite_expires == NOW + timedelta(days=7)


def test_admin_inicial_sin_correo_deja_el_enlace_en_el_registro(
    conn, monkeypatch, caplog
):
    monkeypatch.setattr(
        accounts.mailer, "send_invitation", lambda *args: "sin configurar"
    )

    link = accounts.ensure_initial_admin(
        conn, "ana", "ana@example.com", None, "http://localhost:8098", now=NOW
    )

    assert link in caplog.text
