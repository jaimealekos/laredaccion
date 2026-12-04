"""Pruebas del correo de invitación con un SMTP falso (criterio A2)."""

import logging
import smtplib
import ssl

from laredaccion import mailer, secretbox, storage


class FakeSMTP:
    instances = []

    def __init__(self, host, port, timeout=None, context=None):
        self.host = host
        self.port = port
        self.context = context
        self.calls = []
        self.message = None
        self.fail = False
        FakeSMTP.instances.append(self)

    def ehlo(self):
        self.calls.append("ehlo")

    def starttls(self, *, context=None):
        self.context = context
        self.calls.append("starttls")

    def login(self, user, password):
        self.calls.append(("login", user, password))

    def send_message(self, message):
        if self.fail:
            raise smtplib.SMTPException("550 buzón no disponible")
        self.message = message
        self.calls.append("send")

    def quit(self):
        self.calls.append("quit")


def _settings(tls="starttls", user="cuenta@example.com", password="clave"):
    return mailer.SmtpSettings(
        host="smtp.example.com",
        port=587,
        user=user,
        password=password,
        sender="La Redacción <no-reply@example.com>",
        tls=tls,
    )


def test_sin_configuracion_devuelve_motivo():
    assert mailer.send_invitation(None, "a@b.com", "ana", "http://x") == (
        "Correo sin configurar (LAREDACCION_SMTP_HOST)"
    )


def test_envia_la_invitacion_por_starttls(monkeypatch):
    FakeSMTP.instances = []
    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)

    reason = mailer.send_invitation(
        _settings(),
        "ana@example.com",
        "ana",
        "http://localhost:8098/#/invitacion/token",
    )

    assert reason is None
    client = FakeSMTP.instances[0]
    assert client.host == "smtp.example.com"
    assert "starttls" in client.calls
    assert ("login", "cuenta@example.com", "clave") in client.calls
    assert client.message["Subject"] == "Invitación a La Redacción"
    assert client.message["To"] == "ana@example.com"
    body = client.message.get_content()
    assert "ana" in body
    assert "http://localhost:8098/#/invitacion/token" in body
    assert "7 días" in body
    assert isinstance(client.context, ssl.SSLContext)
    assert client.context.check_hostname is True
    assert client.context.verify_mode == ssl.CERT_REQUIRED


def test_usa_ssl_y_no_lanza_si_el_envio_falla(monkeypatch):
    class Failing(FakeSMTP):
        def __init__(self, host, port, timeout=None, context=None):
            super().__init__(host, port, timeout, context)
            self.fail = True

    FakeSMTP.instances = []
    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", Failing)

    reason = mailer.send_invitation(
        _settings(tls="ssl"), "a@b.com", "ana", "http://x"
    )

    assert reason == "550 buzón no disponible"
    assert FakeSMTP.instances[0].port == 587
    assert isinstance(FakeSMTP.instances[0].context, ssl.SSLContext)
    assert FakeSMTP.instances[0].context.verify_mode == ssl.CERT_REQUIRED


def test_tls_desconocido_devuelve_motivo_y_no_lanza(monkeypatch):
    FakeSMTP.instances = []
    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)

    reason = mailer.send_invitation(
        _settings(tls="otro"), "a@b.com", "ana", "http://x"
    )

    assert "SMTP_TLS" in reason


def test_effective_smtp_avisa_si_la_clave_no_sirve(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv(secretbox.ENV_KEY, "a1" * 32)
    db_path = tmp_path / "laredaccion.db"
    conn = storage.connect(db_path)
    try:
        mailer.save_mail_config(conn, "cuenta@gmail.com", "abcdefghijklmnop")
    finally:
        conn.close()

    monkeypatch.setenv(secretbox.ENV_KEY, "b2" * 32)
    conn = storage.connect(db_path)
    try:
        with caplog.at_level(logging.WARNING, logger="laredaccion.mailer"):
            assert mailer.effective_smtp(conn, None) == (None, None)
    finally:
        conn.close()

    assert "No se pudo leer la cuenta de correo guardada" in caplog.text
