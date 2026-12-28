"""Pruebas de la publicación con twikit, sin red ni cuenta real."""

import logging
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from laredaccion import storage, xbot

UTC = timezone.utc
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
FONTS = Path(__file__).resolve().parents[2] / "frontend" / "fonts"


class FakeClient:
    """Cliente mínimo con la superficie que usa xbot."""

    def __init__(
        self,
        proxy=None,
        *,
        fail=None,
        rate_limited=False,
        upload_fail=None,
    ):
        self.proxy = proxy
        self.fail = fail
        self.rate_limited = rate_limited
        self.upload_fail = upload_fail
        self.logged_in = False
        self.loaded = False
        self.saved = None
        self.texts = []
        self.uploads = []
        self.calls = []

    def load_cookies(self, path):
        self.loaded = True

    def save_cookies(self, path):
        self.saved = path
        Path(path).write_text("{}", encoding="utf-8")

    async def login(self, **kwargs):
        self.logged_in = True
        self.login_kwargs = kwargs

    async def upload_media(self, image, media_type=None):
        if self.upload_fail:
            raise self.upload_fail
        self.uploads.append((image, media_type))
        return "media-1"

    async def create_tweet(self, text, **kwargs):
        self.calls.append((text, dict(kwargs)))
        if self.fail:
            raise self.fail
        self.texts.append(text)
        return SimpleNamespace(id="123")


async def _no_sleep(_seconds):
    return None


def _conn(tmp_path):
    return storage.connect(tmp_path / "x.sqlite")


def _enqueue(conn, text, url=None, origin="prueba"):
    return xbot.enqueue(conn, text, url, origin, NOW)


def _post(conn, tmp_path, client, *, daily_limit=10):
    return xbot.post_due_twikit(
        conn,
        NOW,
        username="cuenta",
        password="secreto",
        email="cuenta@example.com",
        totp_secret=None,
        proxy="socks5://tunnel:1080",
        cookies_path=tmp_path / "x_cookies.json",
        daily_limit=daily_limit,
        client_factory=lambda proxy: client,
        sleep=_no_sleep,
    )


def test_twikit_listo_con_cookies_o_usuario_y_contrasena(tmp_path):
    cookies = tmp_path / "x_cookies.json"
    assert xbot.twikit_ready("cuenta", "secreto") is True
    assert xbot.twikit_ready("cuenta", None) is False
    assert xbot.twikit_ready(None, None, cookies) is False
    cookies.write_text("{}", encoding="utf-8")
    assert xbot.twikit_ready(None, None, cookies) is True


def test_publica_la_cola_y_guarda_cookies_tras_el_login(tmp_path):
    conn = _conn(tmp_path)
    try:
        _enqueue(conn, "Primero")
        _enqueue(conn, "Segundo", "https://example.com/n")
        client = FakeClient()

        sent = _post(conn, tmp_path, client)

        assert sent == 2
        assert client.logged_in is True
        assert client.saved == str(tmp_path / "x_cookies.json")
        assert client.texts == [
            "Primero",
            "Segundo https://example.com/n",
        ]
        rows = xbot.queue(conn)
        assert [row["status"] for row in rows] == ["sent", "sent"]
        assert all(row["tweet_id"] == "123" for row in rows)
    finally:
        conn.close()


def test_con_cookies_guardadas_no_vuelve_a_iniciar_sesion(tmp_path):
    conn = _conn(tmp_path)
    try:
        (tmp_path / "x_cookies.json").write_text("{}", encoding="utf-8")
        _enqueue(conn, "Con cookies")
        client = FakeClient()

        assert _post(conn, tmp_path, client) == 1
        assert client.loaded is True
        assert client.logged_in is False
    finally:
        conn.close()


def test_respeta_el_limite_diario(tmp_path):
    conn = _conn(tmp_path)
    try:
        _enqueue(conn, "Uno")
        _enqueue(conn, "Dos")
        client = FakeClient()

        assert _post(conn, tmp_path, client, daily_limit=1) == 1
        assert client.texts == ["Uno"]
    finally:
        conn.close()


def test_un_fallo_deja_el_tuit_pendiente_con_intento(tmp_path):
    conn = _conn(tmp_path)
    try:
        _enqueue(conn, "Falla")
        client = FakeClient(fail=RuntimeError("sin red"))

        assert _post(conn, tmp_path, client) == 0
        row = xbot.queue(conn)[0]
        assert row["status"] == "pending"
        assert row["attempts"] == 1
        assert "sin red" in row["error"]
    finally:
        conn.close()


def test_un_limite_de_ritmo_corta_el_resto_de_la_cola(tmp_path):
    conn = _conn(tmp_path)
    try:
        _enqueue(conn, "Uno")
        _enqueue(conn, "Dos")
        client = FakeClient(fail=RuntimeError("rate limit 429"))

        assert _post(conn, tmp_path, client) == 0
        rows = xbot.queue(conn)  # del más reciente al más antiguo
        assert rows[0]["attempts"] == 0
        assert rows[1]["attempts"] == 1
    finally:
        conn.close()


def test_no_publica_sin_pendientes(tmp_path):
    conn = _conn(tmp_path)
    try:
        client = FakeClient()
        assert _post(conn, tmp_path, client) == 0
        assert client.logged_in is False
    finally:
        conn.close()


def test_encola_informe_diario_con_enlace(tmp_path):
    conn = _conn(tmp_path)
    try:
        digest = SimpleNamespace(
            text="### Política\n- Primer hecho del día\n- Otro hecho\n"
        )
        item_id = xbot.enqueue_daily_report(
            conn, digest, "https://example.com/", NOW
        )
        assert item_id is not None
        row = xbot.queue(conn)[0]
        assert row["origin"] == "informe diario"
        assert row["text"].startswith("Resumen del día: Primer hecho")
        assert "(+1 noticias)" in row["text"]
        assert row["url"] == "https://example.com/#/resumen"
    finally:
        conn.close()


def test_twikit_sube_la_imagen_y_el_tuit_lleva_media_ids(tmp_path):
    conn = _conn(tmp_path)
    try:
        _enqueue(conn, "Con imagen")
        conn.execute(
            "UPDATE x_queue SET image = ? WHERE text = ?",
            (b"\x89PNG\r\n\x1a\nimagen", "Con imagen"),
        )
        conn.commit()
        client = FakeClient()

        assert _post(conn, tmp_path, client) == 1
        assert client.uploads == [(b"\x89PNG\r\n\x1a\nimagen", "image/png")]
        assert client.calls == [("Con imagen", {"media_ids": ["media-1"]})]
        assert xbot.queue(conn)[0]["status"] == "sent"
        raw = conn.execute("SELECT image FROM x_queue").fetchone()["image"]
        assert raw is None
    finally:
        conn.close()


def test_sin_imagen_create_tweet_no_lleva_media_ids(tmp_path):
    conn = _conn(tmp_path)
    try:
        _enqueue(conn, "Sin imagen")
        client = FakeClient()

        assert _post(conn, tmp_path, client) == 1
        assert client.uploads == []
        assert client.calls == [("Sin imagen", {})]
    finally:
        conn.close()


def test_subida_fallida_reintenta_y_al_tercer_intento_publica_sin_imagen(
    tmp_path,
):
    conn = _conn(tmp_path)
    try:
        _enqueue(conn, "Con imagen")
        conn.execute(
            "UPDATE x_queue SET image = ? WHERE text = ?",
            (b"\x89PNGimagen", "Con imagen"),
        )
        conn.commit()
        client = FakeClient(upload_fail=RuntimeError("sin medio"))

        assert _post(conn, tmp_path, client) == 0
        row = xbot.queue(conn)[0]
        assert (row["status"], row["attempts"]) == ("pending", 1)
        assert client.texts == []

        assert _post(conn, tmp_path, client) == 0
        row = xbot.queue(conn)[0]
        assert (row["status"], row["attempts"]) == ("pending", 2)
        assert client.texts == []

        assert _post(conn, tmp_path, client) == 1
        row = xbot.queue(conn)[0]
        assert row["status"] == "sent"
        assert client.texts == ["Con imagen"]
        assert "media_ids" not in client.calls[-1][1]
        raw = conn.execute("SELECT image FROM x_queue").fetchone()["image"]
        assert raw is None
    finally:
        conn.close()


def test_limite_de_ritmo_en_la_subida_corta_la_tanda(tmp_path):
    conn = _conn(tmp_path)
    try:
        first = _enqueue(conn, "Uno")
        second = _enqueue(conn, "Dos")
        conn.execute("UPDATE x_queue SET image = ?", (b"\x89PNGimagen",))
        conn.commit()
        client = FakeClient(upload_fail=RuntimeError("rate limit 429"))

        assert _post(conn, tmp_path, client) == 0
        rows = {row["id"]: row for row in xbot.queue(conn)}
        assert rows[first]["attempts"] == 1
        assert rows[second]["attempts"] == 0
    finally:
        conn.close()


def test_encola_informe_diario_con_imagen_y_fecha_sin_anio(tmp_path):
    conn = _conn(tmp_path)
    try:
        digest = SimpleNamespace(
            day=date(2026, 12, 24),
            text="### Política\n- Primer hecho del día\n- Otro hecho\n",
        )
        item_id = xbot.enqueue_daily_report(
            conn, digest, "https://example.com/", NOW, fonts_dir=FONTS
        )
        assert item_id is not None
        row = xbot.queue(conn)[0]
        assert row["origin"] == "informe diario"
        assert row["text"] == "Resumen del jueves, 24 de diciembre"
        assert row["url"] == "https://example.com/#/resumen"
        raw = conn.execute("SELECT image FROM x_queue").fetchone()["image"]
        assert raw.startswith(b"\x89PNG")
    finally:
        conn.close()


def test_fallo_al_dibujar_encola_el_tuit_de_antes(tmp_path, caplog):
    conn = _conn(tmp_path)
    try:
        digest = SimpleNamespace(
            day=date(2026, 12, 24),
            text="### Política\n- Primer hecho del día\n- Otro hecho\n",
        )
        with caplog.at_level(logging.ERROR, logger="laredaccion.xbot"):
            item_id = xbot.enqueue_daily_report(
                conn,
                digest,
                "https://example.com/",
                NOW,
                fonts_dir=tmp_path / "sin_fuentes",
            )
        assert item_id is not None
        row = xbot.queue(conn)[0]
        assert row["text"].startswith("Resumen del día: Primer hecho")
        assert "(+1 noticias)" in row["text"]
        raw = conn.execute("SELECT image FROM x_queue").fetchone()["image"]
        assert raw is None
        assert any(record.exc_info for record in caplog.records)
    finally:
        conn.close()


def test_encola_informe_semanal_con_enlace(tmp_path):
    conn = _conn(tmp_path)
    try:
        items = [
            {"title": "La noticia de la semana", "n_sources": 9},
            {"title": "Otra", "n_sources": 2},
        ]
        item_id = xbot.enqueue_weekly_report(
            conn, items, "https://example.com/", NOW
        )
        assert item_id is not None
        row = xbot.queue(conn)[0]
        assert row["origin"] == "informe semanal"
        assert row["text"] == (
            "Resumen semanal: La noticia de la semana (9 medios) "
            "y 1 noticias más"
        )
        assert row["url"] == "https://example.com/#/resumen/semana"
    finally:
        conn.close()
