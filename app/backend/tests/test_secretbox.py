"""Secretos cifrados en reposo y migración de valores en claro."""

import logging
import os
from datetime import datetime, timezone

import pytest

from laredaccion import mailer, secretbox, storage

UTC = timezone.utc
NOW = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
KEY_A = "a1" * 32
KEY_B = "b2" * 32


def test_cifra_descifra_y_ata_el_registro():
    box = secretbox.SecretBox(bytes.fromhex(KEY_A))

    token = box.encrypt("sk-secreta", "deepseek")

    assert token.startswith("v1:")
    assert token.count(":") == 2
    assert "sk-secreta" not in token
    assert box.decrypt(token, "deepseek") == "sk-secreta"
    with pytest.raises(secretbox.SecretBoxError, match="clave no es la correcta"):
        box.decrypt(token, "openrouter")


def test_clave_equivocada_da_un_error_claro():
    token = secretbox.SecretBox(bytes.fromhex(KEY_A)).encrypt("x", "1")
    other = secretbox.SecretBox(bytes.fromhex(KEY_B))

    with pytest.raises(secretbox.SecretBoxError, match="No se pudo descifrar"):
        other.decrypt(token, "1")


def test_clave_del_entorno_o_fichero_generado(tmp_path, monkeypatch):
    monkeypatch.setenv(secretbox.ENV_KEY, KEY_A)
    assert secretbox.load_key(tmp_path) == bytes.fromhex(KEY_A)

    monkeypatch.delenv(secretbox.ENV_KEY)
    generated = secretbox.load_key(tmp_path / "datos")
    assert len(generated) == 32
    path = tmp_path / "datos" / secretbox.KEY_FILE
    assert path.is_file()
    assert path.read_text(encoding="ascii") == generated.hex()
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600

    assert secretbox.load_key(tmp_path / "datos") == generated


def test_clave_del_entorno_mal_formada():
    with pytest.raises(secretbox.SecretBoxError, match="64 caracteres"):
        secretbox.load_key(".", {secretbox.ENV_KEY: "no-es-hex"})


def test_migra_las_claves_en_claro_al_abrir(tmp_path):
    db_path = tmp_path / "laredaccion.db"
    conn = storage.connect(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO ai_keys (provider, api_key, updated_at) "
                "VALUES ('deepseek', 'en-claro', ?)",
                (NOW.isoformat(),),
            )
            conn.execute(
                "INSERT INTO mail_config "
                "(id, address, app_password, updated_at) "
                "VALUES (1, 'avisos@example.com', 'clave-en-claro', ?)",
                (NOW.isoformat(),),
            )
    finally:
        conn.close()

    conn = storage.connect(db_path)
    try:
        ai_row = conn.execute(
            "SELECT api_key FROM ai_keys WHERE provider = 'deepseek'"
        ).fetchone()
        mail_row = conn.execute(
            "SELECT app_password FROM mail_config WHERE id = 1"
        ).fetchone()
        assert ai_row["api_key"].startswith("v1:")
        assert mail_row["app_password"].startswith("v1:")
        assert storage.get_ai_key(conn, "deepseek") == "en-claro"
        saved = mailer.mail_config(conn)
    finally:
        conn.close()
    assert saved is not None
    assert saved.app_password == "clave-en-claro"

    # Idempotente: volver a abrir no vuelve a cifrar ni pierde el valor.
    conn = storage.connect(db_path)
    try:
        assert storage.get_ai_key(conn, "deepseek") == "en-claro"
    finally:
        conn.close()


def test_clave_equivocada_no_tumba_el_arranque(tmp_path, monkeypatch):
    db_path = tmp_path / "laredaccion.db"
    monkeypatch.setenv(secretbox.ENV_KEY, KEY_A)
    conn = storage.connect(db_path)
    try:
        storage.save_ai_key(conn, "deepseek", "secreto", NOW)
    finally:
        conn.close()

    monkeypatch.setenv(secretbox.ENV_KEY, KEY_B)
    conn = storage.connect(db_path)
    try:
        with pytest.raises(secretbox.SecretBoxError, match="clave no es la correcta"):
            storage.get_ai_key(conn, "deepseek")
    finally:
        conn.close()


def test_crea_la_clave_con_open_exclusivo_y_0600(tmp_path, monkeypatch):
    seen = []
    real_open = os.open

    def fake_open(path, flags, mode=0o777, *, dir_fd=None):
        seen.append((flags, mode))
        return real_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(secretbox.os, "open", fake_open)

    key = secretbox.load_key(tmp_path)

    assert seen
    flags, mode = seen[0]
    assert flags & os.O_CREAT
    assert flags & os.O_EXCL
    assert flags & os.O_WRONLY
    assert mode == 0o600
    assert (tmp_path / secretbox.KEY_FILE).read_text(encoding="ascii") == key.hex()


def test_si_otra_instancia_crea_la_clave_lee_la_existente(tmp_path, monkeypatch):
    existing = "ab" * 32

    def racing_open(path, flags, mode=0o777, *, dir_fd=None):
        (tmp_path / secretbox.KEY_FILE).write_text(existing, encoding="ascii")
        raise FileExistsError

    monkeypatch.setattr(secretbox.os, "open", racing_open)

    assert secretbox.load_key(tmp_path) == bytes.fromhex(existing)


def test_error_de_chmod_en_posix_no_se_traga(tmp_path, monkeypatch):
    class FakeOs:
        name = "posix"
        environ = os.environ

        def __getattr__(self, name):
            return getattr(os, name)

        @staticmethod
        def chmod(path, mode):
            raise OSError("sin permisos")

    monkeypatch.setattr(secretbox, "os", FakeOs())

    with pytest.raises(OSError, match="sin permisos"):
        secretbox.load_key(tmp_path)


def test_clave_mal_formada_no_tumba_connect(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv(secretbox.ENV_KEY, "no-es-hex")

    with caplog.at_level(logging.WARNING, logger="laredaccion.storage"):
        conn = storage.connect(tmp_path / "laredaccion.db")
        conn.close()

    assert "No se pudieron cifrar los secretos guardados" in caplog.text
