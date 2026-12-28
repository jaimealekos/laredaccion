"""Pruebas del tuit de cada noticia importante de Portada, sin red."""

import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from laredaccion import (
    fetcher,
    models,
    ranker,
    storage,
    xbot,
    xstories,
)
from laredaccion.config import Settings

UTC = timezone.utc
NOW = datetime(2026, 12, 25, 10, 0, tzinfo=models.TZ)
FONTS = Path(__file__).resolve().parents[2] / "frontend" / "fonts"


def _article(article_id, source_id="s1", topic="politica_nacional", **extra):
    return models.Article(
        id=article_id,
        source_id=source_id,
        url=f"https://{source_id}.example/{article_id}",
        title=f"Titular {article_id}",
        summary=None,
        section=None,
        image=extra.get("image"),
        published_at=NOW,
        first_seen=NOW,
        last_seen=NOW,
        topic=topic,
        subtopic=None,
        entities=(),
        kind="noticia",
        scope="espana",
        embedding=None,
        story_id=extra.get("story_id", 1),
        author=None,
        image_credit=extra.get("image_credit"),
    )


def _bundle(
    story_id,
    articles,
    *,
    first_seen=None,
    full_articles=None,
    source_names=None,
):
    return models.StoryBundle(
        id=story_id,
        title=f"Historia {story_id}",
        first_seen=first_seen or NOW,
        updated_at=NOW,
        articles=tuple(articles),
        appearances=(),
        source_names=source_names
        or {item.source_id: f"Medio {item.source_id}" for item in articles},
        full_articles=full_articles,
    )


def _ranked(bundle):
    return models.RankedStory(bundle=bundle, score=1.0, explanation=())


def _ensure_story(conn, story_id):
    conn.execute(
        "INSERT OR IGNORE INTO stories "
        "(id, title, centroid, n_articles, first_seen, updated_at) "
        "VALUES (?, ?, ?, 1, ?, ?)",
        (
            story_id,
            f"Historia {story_id}",
            b"\x00",
            NOW.astimezone(UTC).isoformat(),
            NOW.astimezone(UTC).isoformat(),
        ),
    )
    conn.commit()


def _redaction(conn, story_id, *, headline="Titular redactado", standfirst="Entradilla de la historia"):
    _ensure_story(conn, story_id)
    storage.save_story_redaction(
        conn,
        story_id,
        headline,
        standfirst,
        ["Párrafo"],
        "modelo",
        "prompt",
        "input",
        [],
        NOW,
    )


def _feed(monkeypatch, stories):
    called = {}

    def fake_build_feed(conn, settings, view_key, now, limit, offset, *args, **kwargs):
        called.update(
            view_key=view_key, now=now, limit=limit, offset=offset
        )
        return [_ranked(story) for story in stories]

    monkeypatch.setattr(ranker, "build_feed", fake_build_feed)
    return called


def _conn(tmp_path):
    return storage.connect(tmp_path / "xstories.db")


def _settings(min_sources=2, **kwargs):
    return Settings(x_story_min_sources=min_sources, **kwargs)


def _queue(conn):
    return conn.execute(
        "SELECT * FROM x_queue ORDER BY id ASC"
    ).fetchall()


def _good_articles(count=2, start=1):
    return [
        _article(start + i, source_id=f"s{i + 1}")
        for i in range(count)
    ]


def test_enlaces_del_bot_a_la_direccion_propia_de_cada_noticia():
    assert (
        xbot.story_link("https://example.com/", 42)
        == "https://example.com/historia/42"
    )
    assert xbot.story_link("https://example.com", 7) == "https://example.com/historia/7"
    assert (
        xbot.report_link("https://example.com/", "resumen")
        == "https://example.com/#/resumen"
    )


# --- criterio 1: selección y condiciones -----------------------------------


def test_elige_la_primera_por_orden_de_portada_que_cumple(tmp_path, monkeypatch):
    conn = _conn(tmp_path)
    try:
        good = _bundle(2, _good_articles(2, start=3))
        _redaction(conn, 1)
        _redaction(conn, 2)
        # Se hace que la primera no cumpla por haber entrado hace rato y la segunda sí.
        bad = _bundle(
            1,
            _good_articles(2, start=1),
            first_seen=NOW - timedelta(hours=5),
        )
        called = _feed(monkeypatch, [bad, good])

        item_id = xstories.enqueue_next(
            conn, _settings(2), "https://example.com/", NOW
        )

        assert item_id is not None
        rows = _queue(conn)
        assert len(rows) == 1
        assert rows[0]["origin"] == "noticia"
        assert rows[0]["text"] == "Titular redactado"
        assert rows[0]["image"] is None
        assert rows[0]["url"] == "https://example.com/historia/2"
        assert called["view_key"] == "general"
        assert called["limit"] == ranker.FRONT_PAGE_SIZE
        assert called["offset"] == 0
    finally:
        conn.close()


def test_descarta_por_medios_insuficientes_y_acepta_justo_el_minimo(tmp_path, monkeypatch):
    conn = _conn(tmp_path)
    try:
        short = _bundle(1, _good_articles(2))
        _redaction(conn, 1)
        _feed(monkeypatch, [short])

        assert (
            xstories.enqueue_next(
                conn, _settings(3), "https://example.com/", NOW
            )
            is None
        )
        assert _queue(conn) == []

        exact = _bundle(2, _good_articles(3))
        _redaction(conn, 2)
        _feed(monkeypatch, [exact])
        assert (
            xstories.enqueue_next(
                conn, _settings(3), "https://example.com/", NOW
            )
            is not None
        )
        assert len(_queue(conn)) == 1
    finally:
        conn.close()


@pytest.mark.parametrize("state", ["sin_redaccion", "fallida", "sin_titular"])
def test_descarta_sin_redaccion_lista_o_sin_campos(tmp_path, monkeypatch, state):
    conn = _conn(tmp_path)
    try:
        bundle = _bundle(1, _good_articles(2))
        if state == "fallida":
            _ensure_story(conn, 1)
            storage.mark_story_redaction_failed(
                conn, 1, "prompt", "input", "error", [], NOW
            )
        elif state == "sin_titular":
            _redaction(conn, 1, headline="")
        _feed(monkeypatch, [bundle])

        assert (
            xstories.enqueue_next(
                conn, _settings(2), "https://example.com/", NOW
            )
            is None
        )
        assert _queue(conn) == []
    finally:
        conn.close()


def test_horario_759_no_encola_y_800_si(tmp_path, monkeypatch):
    conn = _conn(tmp_path)
    try:
        bundle = _bundle(1, _good_articles(2))
        _redaction(conn, 1)
        _feed(monkeypatch, [bundle])
        early = datetime(2026, 12, 25, 7, 59, tzinfo=models.TZ)

        assert (
            xstories.enqueue_next(
                conn, _settings(2), "https://example.com/", early
            )
            is None
        )
        assert _queue(conn) == []

        at_eight = datetime(2026, 12, 25, 8, 0, tzinfo=models.TZ)
        assert (
            xstories.enqueue_next(
                conn, _settings(2), "https://example.com/", at_eight
            )
            is not None
        )
    finally:
        conn.close()


def test_no_encola_si_hay_otra_pendiente_de_noticia(tmp_path, monkeypatch):
    conn = _conn(tmp_path)
    try:
        xbot.enqueue(conn, "Otra", None, "noticia", NOW - timedelta(minutes=5))
        bundle = _bundle(1, _good_articles(2))
        _redaction(conn, 1)
        _feed(monkeypatch, [bundle])

        assert (
            xstories.enqueue_next(
                conn, _settings(2), "https://example.com/", NOW
            )
            is None
        )
        assert len(_queue(conn)) == 1

        # Una pendiente de otro origen no bloquea.
        conn.execute("UPDATE x_queue SET origin = 'informe diario'")
        conn.commit()
        assert (
            xstories.enqueue_next(
                conn, _settings(2), "https://example.com/", NOW
            )
            is not None
        )
    finally:
        conn.close()


def test_descarta_ya_tuiteada_y_no_repite_tras_encolar_descartar_o_fusionar(
    tmp_path, monkeypatch
):
    conn = _conn(tmp_path)
    try:
        articles = _good_articles(2)
        bundle = _bundle(1, articles)
        _redaction(conn, 1)
        _feed(monkeypatch, [bundle])

        first = xstories.enqueue_next(
            conn, _settings(2), "https://example.com/", NOW
        )
        assert first is not None
        # Ya hay una pendiente de noticia: primero se descarta.
        xbot.discard(conn, first)
        later = NOW + timedelta(hours=1)
        assert (
            xstories.enqueue_next(
                conn, _settings(2), "https://example.com/", later
            )
            is None
        )
        assert len(_queue(conn)) == 1

        # La historia se fusiona en otra de id distinto con los mismos artículos.
        merged = _bundle(7, articles)
        _redaction(conn, 7)
        _feed(monkeypatch, [merged])
        assert (
            xstories.enqueue_next(
                conn, _settings(2), "https://example.com/", later
            )
            is None
        )
        # Y si comparte solo uno de los artículos, también queda tuiteada.
        partial = _bundle(8, [articles[0], _article(99, source_id="s9")])
        _redaction(conn, 8)
        _feed(monkeypatch, [partial])
        assert (
            xstories.enqueue_next(
                conn, _settings(2), "https://example.com/", later
            )
            is None
        )
    finally:
        conn.close()


def test_deja_media_hora_entre_dos_noticias(tmp_path, monkeypatch):
    conn = _conn(tmp_path)
    try:
        _redaction(conn, 1)
        _redaction(conn, 2)
        _feed(
            monkeypatch,
            [
                _bundle(1, _good_articles(2, start=1)),
                _bundle(2, _good_articles(2, start=3)),
            ],
        )

        def attempt(minutes):
            return xstories.enqueue_next(
                conn,
                _settings(2),
                "https://example.com/",
                NOW + timedelta(minutes=minutes),
            )

        xbot.discard(conn, attempt(0))
        assert attempt(29) is None
        assert attempt(30) is not None
    finally:
        conn.close()


def test_anota_los_articulos_completos_y_borra_los_de_mas_de_30_dias(
    tmp_path, monkeypatch
):
    conn = _conn(tmp_path)
    try:
        bundled = [_article(1, source_id="s1"), _article(2, source_id="s2")]
        extra = [_article(3, source_id="s2"), _article(4, source_id="s3")]
        bundle = _bundle(
            1,
            bundled,
            full_articles=tuple(bundled + extra),
        )
        _redaction(conn, 1)
        _feed(monkeypatch, [bundle])
        conn.execute(
            "INSERT INTO x_story_articles (article_id, posted_at) VALUES (?, ?)",
            (500, (NOW - timedelta(days=31)).astimezone(UTC).isoformat()),
        )
        conn.execute(
            "INSERT INTO x_story_articles (article_id, posted_at) VALUES (?, ?)",
            (501, (NOW - timedelta(days=29)).astimezone(UTC).isoformat()),
        )
        conn.commit()

        assert (
            xstories.enqueue_next(
                conn, _settings(2), "https://example.com/", NOW
            )
            is not None
        )
        rows = conn.execute(
            "SELECT article_id FROM x_story_articles ORDER BY article_id"
        ).fetchall()
        assert [row["article_id"] for row in rows] == [1, 2, 3, 4, 501]
    finally:
        conn.close()


def test_si_falla_enqueue_no_anota_articulos(tmp_path, monkeypatch):
    conn = _conn(tmp_path)
    try:
        bundle = _bundle(1, _good_articles(2))
        _redaction(conn, 1)
        _feed(monkeypatch, [bundle])

        def boom(*args, **kwargs):
            raise RuntimeError("enqueue caído")

        monkeypatch.setattr(xbot, "enqueue", boom)
        with pytest.raises(RuntimeError):
            xstories.enqueue_next(
                conn, _settings(2), "https://example.com/", NOW
            )
        rows = conn.execute("SELECT * FROM x_story_articles").fetchall()
        assert rows == []
        assert _queue(conn) == []
    finally:
        conn.close()


# --- entrada en Portada -----------------------------------------------------


def _attempt(conn, minutes=0):
    return xstories.enqueue_next(
        conn, _settings(2), "https://example.com/", NOW + timedelta(minutes=minutes)
    )


def _old_front(conn, monkeypatch):
    """Portada ya anotada con una historia que lleva horas en la web."""
    old = _bundle(1, _good_articles(2), first_seen=NOW - timedelta(hours=5))
    _redaction(conn, 1)
    _feed(monkeypatch, [old])
    assert _attempt(conn) is None
    return old


def test_al_arrancar_no_tuitea_lo_que_ya_estaba_en_portada(tmp_path, monkeypatch):
    conn = _conn(tmp_path)
    try:
        _old_front(conn, monkeypatch)
        assert _attempt(conn, 10) is None
        assert _queue(conn) == []
    finally:
        conn.close()


def test_tuitea_la_que_entra_aunque_llevara_horas_en_la_web(tmp_path, monkeypatch):
    conn = _conn(tmp_path)
    try:
        old = _old_front(conn, monkeypatch)
        entering = _bundle(
            2, _good_articles(2, start=3), first_seen=NOW - timedelta(hours=5)
        )
        _redaction(conn, 2)
        _feed(monkeypatch, [old, entering])

        assert _attempt(conn, 10) is not None
        assert _queue(conn)[0]["url"].endswith("/historia/2")
    finally:
        conn.close()


@pytest.mark.parametrize(("minutes", "expected"), [(70, True), (71, False)])
def test_la_entrada_caduca_a_la_hora(tmp_path, monkeypatch, minutes, expected):
    conn = _conn(tmp_path)
    try:
        old = _old_front(conn, monkeypatch)
        _feed(monkeypatch, [old, _bundle(2, _good_articles(2, start=3))])
        assert _attempt(conn, 10) is None  # Entra, pero aún sin redacción.
        _redaction(conn, 2)

        assert (_attempt(conn, minutes) is not None) is expected
    finally:
        conn.close()


def test_la_que_sale_y_vuelve_no_es_nueva(tmp_path, monkeypatch):
    conn = _conn(tmp_path)
    try:
        old = _old_front(conn, monkeypatch)
        other = _bundle(2, _good_articles(2, start=3), first_seen=NOW - timedelta(hours=5))
        _feed(monkeypatch, [other])
        _attempt(conn, 10)
        # Vuelve fusionada en otra historia, con uno solo de sus artículos.
        back = _bundle(3, [old.articles[0], _article(99, source_id="s9")])
        _redaction(conn, 3)
        _feed(monkeypatch, [back])

        assert _attempt(conn, 20) is None
        assert _queue(conn) == []
    finally:
        conn.close()


def test_de_madrugada_anota_las_entradas(tmp_path, monkeypatch):
    conn = _conn(tmp_path)
    try:
        night = datetime(2026, 12, 25, 5, 0, tzinfo=models.TZ)
        bundle = _bundle(1, _good_articles(2), first_seen=night)
        _redaction(conn, 1)
        _feed(monkeypatch, [bundle])
        args = (_settings(2), "https://example.com/")
        assert xstories.enqueue_next(conn, *args, night) is None

        assert xstories.enqueue_next(conn, *args, night.replace(hour=8)) is None
    finally:
        conn.close()


def test_tras_una_parada_larga_no_toma_la_portada_por_nueva(tmp_path, monkeypatch):
    conn = _conn(tmp_path)
    try:
        _old_front(conn, monkeypatch)
        _redaction(conn, 2)
        _feed(monkeypatch, [_bundle(2, _good_articles(2, start=3))])

        assert _attempt(conn, 6 * 60 + 1) is None
        assert _queue(conn) == []
    finally:
        conn.close()
