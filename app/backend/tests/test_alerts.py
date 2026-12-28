"""Pruebas de los avisos por correo del monitor, sin red."""

from datetime import datetime, timedelta, timezone

from laredaccion import alerts, mailer, storage
from laredaccion.config import (
    AISettings,
    Config,
    MonitorSettings,
    Settings,
)
from laredaccion.mailer import SmtpSettings

UTC = timezone.utc
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


def _config(tmp_path, smtp=True):
    return Config(
        sources=(),
        settings=Settings(),
        ai=AISettings(),
        data_dir=tmp_path,
        frontend_dir=None,
        ai_disabled=True,
        port=8098,
        smtp=(
            SmtpSettings(host="smtp.example", sender="avisos@example.com")
            if smtp
            else None
        ),
        public_url="https://redaccion.example",
    )


def _settings(cooldown=6):
    return Settings(
        monitor=MonitorSettings(alert_cooldown_hours=cooldown)
    )


def _entry(name, level, reason="fallo"):
    return {
        "name": name,
        "level": level,
        "reason": reason,
        "last_ok": "2026-12-05T10:00:00+00:00",
    }


def _db(tmp_path):
    conn = storage.connect(tmp_path / "alertas.db")
    with conn:
        conn.execute(
            """
            INSERT INTO users
              (username, email, is_admin, created_at)
            VALUES ('admin', 'admin@example.com', 1, ?)
            """,
            (NOW.isoformat(),),
        )
    return conn


# --- Lógica pura ------------------------------------------------------------


def test_uno_al_pasar_a_rojo_y_nada_mientras_sigue_rojo():
    current = {"source:medio": _entry("Medio", "error", "HTTP 403")}
    sent, updated = alerts.changes(current, {}, NOW, 6)
    assert [item["name"] for item in sent] == ["Medio"]
    assert updated["source:medio"] == ("error", NOW)

    again, updated = alerts.changes(current, updated, NOW, 6)
    assert again == []
    assert updated == {}


def test_uno_al_volver_a_ok_despues_de_un_aviso():
    previous = {"source:medio": ("error", NOW - timedelta(hours=7))}
    current = {"source:medio": _entry("Medio", "ok", "Correcto")}

    sent, updated = alerts.changes(current, previous, NOW, 6)

    assert [item["name"] for item in sent] == ["Medio"]
    assert updated["source:medio"] == ("ok", NOW)


def test_el_enfriamiento_impide_el_correo_y_no_pierde_el_cambio():
    previous = {"source:medio": ("error", NOW - timedelta(hours=1))}
    current = {"source:medio": _entry("Medio", "ok", "Correcto")}

    sent, updated = alerts.changes(current, previous, NOW, 6)

    assert sent == []
    # El estado guardado sigue en rojo: al vencer el plazo se avisará.
    assert updated == {}

    sent, updated = alerts.changes(
        current, previous, NOW + timedelta(hours=6), 6
    )
    assert [item["name"] for item in sent] == ["Medio"]
    assert updated["source:medio"] == ("ok", NOW + timedelta(hours=6))


def test_varios_cambios_salen_juntos():
    current = {
        "source:uno": _entry("Uno", "error"),
        "source:dos": _entry("Dos", "error"),
    }
    sent, _updated = alerts.changes(current, {}, NOW, 6)
    assert {item["name"] for item in sent} == {"Uno", "Dos"}


# --- Envío ------------------------------------------------------------------


def _sent_messages(monkeypatch):
    sent = []

    def fake_send(smtp, message):
        sent.append(message)

    monkeypatch.setattr(mailer, "_send", fake_send)
    return sent


def test_envia_uno_al_pasar_a_rojo_y_ninguno_mientras_sigue(tmp_path, monkeypatch):
    sent = _sent_messages(monkeypatch)
    conn = _db(tmp_path)
    config = _config(tmp_path)
    try:
        states = {"source:medio": _entry("Medio", "error", "HTTP 403")}
        monkeypatch.setattr(
            alerts, "current_states", lambda *args: dict(states)
        )

        assert alerts.run(conn, config, _settings(), NOW) == 1
        assert len(sent) == 1
        assert sent[0]["Subject"] == "La Redacción: Medio no funciona"
        assert "HTTP 403" in sent[0].get_content()
        assert "https://redaccion.example/#/estado" in sent[0].get_content()

        assert alerts.run(conn, config, _settings(), NOW) == 0
        assert len(sent) == 1
    finally:
        conn.close()


def test_envia_al_volver_a_ok(tmp_path, monkeypatch):
    sent = _sent_messages(monkeypatch)
    conn = _db(tmp_path)
    config = _config(tmp_path)
    try:
        states = {"source:medio": _entry("Medio", "error")}
        monkeypatch.setattr(
            alerts, "current_states", lambda *args: dict(states)
        )
        assert alerts.run(conn, config, _settings(0), NOW) == 1

        states["source:medio"] = _entry("Medio", "ok", "Correcto")
        assert alerts.run(
            conn, config, _settings(0), NOW + timedelta(hours=1)
        ) == 1
        assert sent[-1]["Subject"] == (
            "La Redacción: Medio vuelve a funcionar"
        )
    finally:
        conn.close()


def test_el_enfriamiento_se_aplica_en_el_ciclo(tmp_path, monkeypatch):
    sent = _sent_messages(monkeypatch)
    conn = _db(tmp_path)
    config = _config(tmp_path)
    try:
        alerts.save_states(
            conn, {"source:medio": ("error", NOW - timedelta(hours=1))}
        )
        states = {"source:medio": _entry("Medio", "ok", "Correcto")}
        monkeypatch.setattr(
            alerts, "current_states", lambda *args: dict(states)
        )

        assert alerts.run(conn, config, _settings(6), NOW) == 0
        assert sent == []
        # No se guarda el nivel nuevo: al vencer el enfriamiento avisará.
        assert alerts.load_states(conn)["source:medio"] == (
            "error",
            NOW - timedelta(hours=1),
        )

        assert alerts.run(
            conn, config, _settings(6), NOW + timedelta(hours=6)
        ) == 1
        assert sent[-1]["Subject"] == (
            "La Redacción: Medio vuelve a funcionar"
        )
    finally:
        conn.close()


def test_varios_cambios_en_un_solo_correo(tmp_path, monkeypatch):
    sent = _sent_messages(monkeypatch)
    conn = _db(tmp_path)
    config = _config(tmp_path)
    try:
        states = {
            "source:uno": _entry("Uno", "error"),
            "source:dos": _entry("Dos", "error"),
        }
        monkeypatch.setattr(
            alerts, "current_states", lambda *args: dict(states)
        )

        assert alerts.run(conn, config, _settings(), NOW) == 2
        assert len(sent) == 1
        assert sent[0]["Subject"] == "La Redacción: cambios de estado"
        body = sent[0].get_content()
        assert "Uno no funciona" in body
        assert "Dos no funciona" in body
    finally:
        conn.close()


def test_sin_correo_configurado_no_manda_nada(tmp_path, monkeypatch):
    sent = _sent_messages(monkeypatch)
    conn = _db(tmp_path)
    config = _config(tmp_path, smtp=False)
    alerts._no_mail_logged = False
    try:
        states = {"source:medio": _entry("Medio", "error")}
        monkeypatch.setattr(
            alerts, "current_states", lambda *args: dict(states)
        )

        assert alerts.run(conn, config, _settings(), NOW) == 0
        assert sent == []
    finally:
        conn.close()
