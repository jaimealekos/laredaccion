"""Correo por Gmail configurable desde la web (criterios C1-C7)."""

import smtplib
from types import SimpleNamespace

from fastapi.testclient import TestClient

from laredaccion import accounts, mailer, secretbox, storage
from laredaccion.api import create_app
from laredaccion.config import AISettings, Config, Settings, apply_overrides

ADMIN_PASSWORD = "admin-secreto"
USER_PASSWORD = "lector-secreto"
APP_PASSWORD = "abcdefghijklmnop"
AUTH_ERROR = (
    "Gmail rechazó la cuenta o la clave de aplicación: comprueba que la "
    "verificación en dos pasos está activada y que la clave es una clave de "
    "aplicación (16 letras)"
)


class FakeSMTP:
    instances = []
    login_error = None

    def __init__(self, host, port, timeout=None, context=None):
        self.host = host
        self.port = port
        self.calls = []
        self.message = None
        FakeSMTP.instances.append(self)

    def ehlo(self):
        self.calls.append("ehlo")

    def starttls(self, *, context=None):
        self.calls.append("starttls")

    def login(self, user, password):
        if FakeSMTP.login_error is not None:
            raise FakeSMTP.login_error
        self.calls.append(("login", user, password))

    def send_message(self, message):
        self.message = message
        self.calls.append("send")

    def quit(self):
        self.calls.append("quit")


class FakePipeline:
    def __init__(self, config):
        self._config = config
        self.triggered = 0
        self.last_report = None

    def settings(self):
        return apply_overrides(self._config.settings, {})

    def trigger(self):
        self.triggered += 1


def _make(tmp_path, env_smtp=None):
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
        ai_disabled=True,
        port=8098,
        smtp=env_smtp,
    )
    app = create_app(config, db_path, FakePipeline(config), None)
    return SimpleNamespace(
        app=app,
        db_path=db_path,
        config=config,
        admin_id=admin.id,
        lector_id=lector.id,
    )


def _client(context, login=None, password=None):
    client = TestClient(context.app)
    if login is not None:
        response = client.post(
            "/api/v1/auth/login",
            json={"login": login, "password": password},
        )
        assert response.status_code == 200, response.text
    return client


def _admin(context):
    return _client(context, "admin", ADMIN_PASSWORD)


def _env_smtp():
    return mailer.SmtpSettings(
        host="smtp.example.com",
        port=587,
        user="env@example.com",
        password="clave-entorno",
        sender="La Redacción <env@example.com>",
        tls="starttls",
    )


def test_put_guarda_get_no_devuelve_la_clave_y_vacio_la_conserva(tmp_path):
    context = _make(tmp_path)
    admin = _admin(context)

    empty = admin.get("/api/v1/mail")
    assert empty.status_code == 200
    assert empty.json() == {
        "address": None,
        "configured": False,
        "source": None,
        "updated_at": None,
    }

    saved = admin.put(
        "/api/v1/mail",
        json={
            "address": "Cuenta@Gmail.com",
            "app_password": "abcd efgh ijkl mnop",
        },
    )
    assert saved.status_code == 200
    body = saved.json()
    assert body["address"] == "cuenta@gmail.com"
    assert body["configured"] is True
    assert body["source"] == "web"
    assert body["updated_at"]
    assert "app_password" not in body
    assert "abcdefghijklmnop" not in saved.text

    conn = storage.connect(context.db_path)
    try:
        row = conn.execute(
            "SELECT address, app_password FROM mail_config WHERE id = 1"
        ).fetchone()
    finally:
        conn.close()
    assert row["address"] == "cuenta@gmail.com"
    assert row["app_password"] != APP_PASSWORD
    assert row["app_password"].startswith("v1:")
    conn = storage.connect(context.db_path)
    try:
        saved_config = mailer.mail_config(conn)
    finally:
        conn.close()
    assert saved_config is not None
    assert saved_config.app_password == APP_PASSWORD

    kept = admin.put(
        "/api/v1/mail",
        json={"address": "cuenta@gmail.com", "app_password": ""},
    )
    assert kept.status_code == 200
    conn = storage.connect(context.db_path)
    try:
        saved_config = mailer.mail_config(conn)
    finally:
        conn.close()
    assert saved_config is not None
    assert saved_config.app_password == APP_PASSWORD


def test_valida_direccion_y_clave_de_aplicacion(tmp_path):
    context = _make(tmp_path)
    admin = _admin(context)

    for address in ("sin-arroba", "a@b", "dos@@puntos.es"):
        bad_address = admin.put(
            "/api/v1/mail",
            json={"address": address, "app_password": APP_PASSWORD},
        )
        assert bad_address.status_code == 400
        assert bad_address.json() == {"error": "Escribe un correo válido, p. ej. avisos@tudominio.es"}

    # Google Workspace: cuenta de Google con dominio propio.
    workspace = admin.put(
        "/api/v1/mail",
        json={"address": "Avisos@MiDominio.es", "app_password": APP_PASSWORD},
    )
    assert workspace.status_code == 200
    assert workspace.json()["address"] == "avisos@midominio.es"

    for password in ("abcdefghijklmno", "abcdefghijklmnopq"):
        bad_password = admin.put(
            "/api/v1/mail",
            json={"address": "cuenta@gmail.com", "app_password": password},
        )
        assert bad_password.status_code == 400
        assert bad_password.json() == {
            "error": "La clave de aplicación de Gmail tiene 16 letras"
        }

    missing = admin.put(
        "/api/v1/mail",
        json={"address": "cuenta@gmail.com", "app_password": ""},
    )
    assert missing.status_code == 400

    googlemail = admin.put(
        "/api/v1/mail",
        json={
            "address": "cuenta@googlemail.com",
            "app_password": "abcd efgh ijkl mnop",
        },
    )
    assert googlemail.status_code == 200
    assert googlemail.json()["address"] == "cuenta@googlemail.com"

    changed = admin.put(
        "/api/v1/mail",
        json={"address": "otra@gmail.com", "app_password": ""},
    )
    assert changed.status_code == 400
    assert changed.json() == {
        "error": "La clave de aplicación de Gmail tiene 16 letras"
    }


def test_effective_smtp_prefiere_web_y_delete_vuelve_al_entorno(tmp_path):
    context = _make(tmp_path, env_smtp=_env_smtp())
    admin = _admin(context)

    env_only = admin.get("/api/v1/mail")
    assert env_only.status_code == 200
    assert env_only.json()["source"] == "entorno"
    assert env_only.json()["configured"] is True
    assert env_only.json()["address"] == "La Redacción <env@example.com>"

    admin.put(
        "/api/v1/mail",
        json={"address": "cuenta@gmail.com", "app_password": APP_PASSWORD},
    )
    assert admin.get("/api/v1/mail").json()["source"] == "web"

    conn = storage.connect(context.db_path)
    try:
        smtp, source = mailer.effective_smtp(conn, _env_smtp())
    finally:
        conn.close()
    assert source == "web"
    assert smtp.host == "smtp.gmail.com"
    assert smtp.port == 587
    assert smtp.tls == "starttls"
    assert smtp.user == "cuenta@gmail.com"
    assert smtp.sender == "cuenta@gmail.com"
    assert smtp.password == APP_PASSWORD

    removed = admin.delete("/api/v1/mail")
    assert removed.status_code == 204
    back = admin.get("/api/v1/mail")
    assert back.json()["source"] == "entorno"
    conn = storage.connect(context.db_path)
    try:
        smtp, source = mailer.effective_smtp(conn, _env_smtp())
    finally:
        conn.close()
    assert source == "entorno"
    assert smtp.host == "smtp.example.com"


def test_sin_configuracion_effective_smtp_devuelve_none(tmp_path):
    conn = storage.connect(tmp_path / "sin.db")
    try:
        assert mailer.effective_smtp(conn, None) == (None, None)
    finally:
        conn.close()


def test_invitacion_y_prueba_usan_el_smtp_de_la_web(tmp_path, monkeypatch):
    FakeSMTP.instances = []
    FakeSMTP.login_error = None
    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    context = _make(tmp_path)
    admin = _admin(context)
    admin.put(
        "/api/v1/mail",
        json={"address": "cuenta@gmail.com", "app_password": APP_PASSWORD},
    )

    created = admin.post(
        "/api/v1/users",
        json={"username": "nueva", "email": "nueva@example.com"},
    )
    assert created.status_code == 201
    assert created.json()["email_sent"] is True

    invitation = FakeSMTP.instances[0]
    assert (invitation.host, invitation.port) == ("smtp.gmail.com", 587)
    assert "starttls" in invitation.calls
    assert ("login", "cuenta@gmail.com", APP_PASSWORD) in invitation.calls
    assert invitation.message["Subject"] == "Invitación a La Redacción"
    assert invitation.message["To"] == "nueva@example.com"

    FakeSMTP.instances = []
    tested = admin.post("/api/v1/mail/test")
    assert tested.status_code == 200
    assert tested.json() == {
        "sent": True,
        "error": None,
        "to": "admin@example.com",
    }
    test_client = FakeSMTP.instances[0]
    assert (test_client.host, test_client.port) == ("smtp.gmail.com", 587)
    assert "starttls" in test_client.calls
    assert ("login", "cuenta@gmail.com", APP_PASSWORD) in test_client.calls
    assert test_client.message["Subject"] == "Prueba de correo de La Redacción"
    assert test_client.message["To"] == "admin@example.com"


def test_error_de_autenticacion_devuelve_el_mensaje_en_castellano(
    tmp_path, monkeypatch
):
    FakeSMTP.instances = []
    FakeSMTP.login_error = smtplib.SMTPAuthenticationError(535, b"bad")
    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    context = _make(tmp_path)
    admin = _admin(context)
    admin.put(
        "/api/v1/mail",
        json={"address": "cuenta@gmail.com", "app_password": APP_PASSWORD},
    )

    tested = admin.post("/api/v1/mail/test")
    assert tested.status_code == 200
    assert tested.json() == {
        "sent": False,
        "error": AUTH_ERROR,
        "to": "admin@example.com",
    }

    created = admin.post(
        "/api/v1/users",
        json={"username": "nueva", "email": "nueva@example.com"},
    )
    assert created.status_code == 201
    assert created.json()["email_sent"] is False
    assert created.json()["email_error"] == AUTH_ERROR


def test_permisos_sin_sesion_y_usuario_normal(tmp_path):
    context = _make(tmp_path)
    public = TestClient(context.app)
    lector = _client(context, "lector", USER_PASSWORD)

    assert public.get("/api/v1/mail").status_code == 401
    assert public.put(
        "/api/v1/mail",
        json={"address": "cuenta@gmail.com", "app_password": APP_PASSWORD},
    ).status_code == 401
    assert public.delete("/api/v1/mail").status_code == 401
    assert public.post("/api/v1/mail/test").status_code == 401

    assert lector.get("/api/v1/mail").status_code == 403
    assert lector.put(
        "/api/v1/mail",
        json={"address": "cuenta@gmail.com", "app_password": APP_PASSWORD},
    ).status_code == 403
    assert lector.delete("/api/v1/mail").status_code == 403
    assert lector.post("/api/v1/mail/test").status_code == 403


def test_base_existente_sin_tabla_la_crea_al_abrir(tmp_path):
    db_path = tmp_path / "vieja.db"
    conn = storage.connect(db_path)
    conn.execute("DROP TABLE mail_config")
    conn.commit()
    conn.close()

    conn = storage.connect(db_path)
    try:
        row = conn.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name = 'mail_config'"
        ).fetchone()
        assert row is not None
        assert conn.execute(
            "SELECT COUNT(*) FROM mail_config"
        ).fetchone()[0] == 0
    finally:
        conn.close()


def test_estado_del_correo_explica_la_clave_incorrecta(tmp_path, monkeypatch):
    monkeypatch.setenv(secretbox.ENV_KEY, "a1" * 32)
    context = _make(tmp_path)
    admin = _admin(context)
    admin.put(
        "/api/v1/mail",
        json={"address": "cuenta@gmail.com", "app_password": APP_PASSWORD},
    )

    monkeypatch.setenv(secretbox.ENV_KEY, "b2" * 32)
    response = admin.get("/api/v1/mail")

    assert response.status_code == 200
    body = response.json()
    assert body["configured"] is False
    assert body["source"] is None
    assert "clave no es la correcta" in body["error"]
