"""Pruebas del almacenamiento de configuración y consumo de IA."""

import sqlite3
from datetime import datetime, timezone

from laredaccion import storage

UTC = timezone.utc
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


def test_migracion_de_ai_usage_marca_las_filas_antiguas_como_opencode_go(
    tmp_path,
):
    db_path = tmp_path / "vieja.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE ai_usage (
          id INTEGER PRIMARY KEY,
          ts TEXT NOT NULL,
          kind TEXT NOT NULL,
          model TEXT NOT NULL,
          prompt_tokens INTEGER NOT NULL,
          completion_tokens INTEGER NOT NULL,
          allowance_usd REAL NOT NULL,
          request_id TEXT NOT NULL UNIQUE
        );
        INSERT INTO ai_usage
          (ts, kind, model, prompt_tokens, completion_tokens,
           allowance_usd, request_id)
        VALUES ('2026-12-01T10:00:00+00:00', 'tag', 'viejo', 1, 2, 0.1, 'r1');
        """
    )
    conn.close()

    conn = storage.connect(db_path)
    try:
        row = conn.execute("SELECT provider FROM ai_usage").fetchone()
        assert row["provider"] == "opencode_go"
    finally:
        conn.close()


def test_config_y_claves_de_ia_se_guardan_y_se_borran(tmp_path):
    conn = storage.connect(tmp_path / "db.sqlite")
    try:
        assert storage.get_ai_config(conn) is None
        storage.save_ai_config(
            conn, "deepseek", "deepseek-flash", "openrouter", 12.5, NOW
        )
        row = storage.get_ai_config(conn)
        assert row.chat_provider == "deepseek"
        assert row.chat_model == "deepseek-flash"
        assert row.embed_provider == "openrouter"
        assert row.monthly_budget_usd == 12.5
        assert row.updated_at == NOW

        storage.save_ai_key(conn, "deepseek", "clave", NOW)
        assert storage.get_ai_keys(conn) == {"deepseek": "clave"}
        assert storage.get_ai_key(conn, "deepseek") == "clave"
        assert storage.delete_ai_key(conn, "deepseek") is True
        assert storage.delete_ai_key(conn, "deepseek") is False
    finally:
        conn.close()
