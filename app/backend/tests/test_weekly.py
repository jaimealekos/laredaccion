"""Pruebas del resumen semanal, sin IA y sin red."""

from datetime import date, datetime, timedelta, timezone

import numpy as np

from laredaccion import models, storage, weekly
from laredaccion.config import Settings

UTC = timezone.utc
NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)


def _source(source_id, name):
    return models.SourceDef(
        id=source_id,
        name=name,
        category="general",
        home_url=f"https://{source_id}.example",
        rss_urls=(),
        scrape_home=True,
        selector=None,
    )


def _item(source_id, index, title, slug):
    return models.RawItem(
        source_id=source_id,
        url=f"https://{source_id}.example/{slug}-{index}",
        title=title,
        summary=None,
        section=None,
        image=None,
        published_at=None,
        position=index,
        heading_level=1,
        origin="rss",
    )


def _fetch(conn, source_id, when, index, title):
    return storage.record_fetch(
        conn,
        source_id,
        models.FetchOutcome(
            ok=True,
            error=None,
            items=(
                _item(
                    source_id,
                    index,
                    title,
                    f"{when.isoformat()}-{title.replace(' ', '-')}",
                ),
            ),
        ),
        when,
    )


def _story(conn, source_ids, when, title):
    """Crea una historia con un artículo de cada medio."""
    ids = []
    for position, source_id in enumerate(source_ids):
        ids.extend(_fetch(conn, source_id, when + timedelta(minutes=position), position, title))
    storage.save_enrichment(
        conn,
        [
            models.Enrichment(
                article_id=article_id,
                topic="sociedad",
                subtopic=None,
                entities=(),
                kind="noticia",
                scope="espana",
                embedding=np.ones(1024, dtype=np.float32),
            )
            for article_id in ids
        ],
    )
    articles = storage.articles_by_ids(conn, ids)
    story_id = storage.create_story(conn, articles[0])
    for article in articles[1:]:
        storage.assign_story(conn, article.id, story_id)
    return story_id, ids


def _database(tmp_path):
    conn = storage.connect(tmp_path / "weekly.db")
    storage.sync_sources(
        conn,
        [
            _source("a", "Alfa"),
            _source("b", "Beta"),
            _source("c", "Gamma"),
            _source("d", "Delta"),
        ],
    )
    return conn


def test_weekly_due_da_el_domingo_a_las_9_de_madrid():
    settings = Settings()
    sunday = datetime(2026, 12, 13, 9, 0, tzinfo=models.TZ)
    early = datetime(2026, 12, 13, 8, 59, tzinfo=models.TZ)

    assert weekly.weekly_due(sunday, None, settings) == sunday
    assert weekly.weekly_due(sunday, date(2026, 12, 6), settings) == sunday
    assert weekly.weekly_due(sunday, date(2026, 12, 13), settings) is None
    # Antes de la hora toca el del domingo anterior, si falta.
    assert weekly.weekly_due(early, date(2026, 12, 6), settings) is None
    assert weekly.weekly_due(early, None, settings) == sunday - timedelta(days=7)


def test_weekly_due_recupera_el_domingo_perdido_con_el_servidor_parado():
    settings = Settings()
    sunday = datetime(2026, 12, 13, 9, 0, tzinfo=models.TZ)
    wednesday = datetime(2026, 12, 16, 18, 0, tzinfo=models.TZ)

    assert weekly.weekly_due(wednesday, date(2026, 12, 6), settings) == sunday
    assert weekly.weekly_due(wednesday, date(2026, 12, 13), settings) is None


def test_weekly_due_usa_la_hora_de_madrid_y_no_la_utc():
    settings = Settings()
    # 08:30 UTC del domingo 13/12 son las 09:30 en Madrid.
    utc = datetime(2026, 12, 13, 8, 30, tzinfo=UTC)

    due = weekly.weekly_due(utc, date(2026, 12, 6), settings)

    assert due == datetime(2026, 12, 13, 9, 0, tzinfo=models.TZ)


def test_build_weekly_deja_fuera_lo_de_hace_mas_de_7_dias_y_un_solo_medio(
    tmp_path,
):
    conn = _database(tmp_path)
    try:
        old, _ = _story(conn, ["a", "b", "c"], NOW - timedelta(days=8), "Vieja")
        alone, _ = _story(conn, ["a"], NOW - timedelta(days=1), "Sola")
        recent, _ = _story(conn, ["a", "b"], NOW - timedelta(days=2), "Reciente")

        items = weekly.build_weekly(conn, NOW, Settings())

        ids = [item["story_id"] for item in items]
        assert ids == [recent]
        assert old not in ids and alone not in ids
    finally:
        conn.close()


def test_build_weekly_ordena_por_medios_y_desempata_por_articulos(tmp_path):
    conn = _database(tmp_path)
    try:
        # Tres medios y tres artículos.
        older, _ = _story(conn, ["a", "b", "c"], NOW - timedelta(days=3), "Historia vieja")
        # Tres medios y cuatro artículos: gana el desempate.
        newest, _ = _story(conn, ["a", "b", "c"], NOW - timedelta(days=2), "Historia nueva")
        extra = _fetch(conn, "a", NOW - timedelta(days=1), 99, "Otro titular de Alfa")
        storage.assign_story(conn, extra[0], newest)
        # Dos medios: cabe si hay sitio.
        _story(conn, ["d", "b"], NOW - timedelta(days=1), "Historia de dos")
        # Fuera de la ventana de siete días.
        _story(conn, ["a", "b", "c"], NOW - timedelta(days=8), "Demasiado vieja")

        storage.save_generated_title(
            conn, newest, "Titular generado", NOW, 3, ["titular"]
        )
        items = weekly.build_weekly(
            conn,
            NOW,
            Settings(weekly_digest_size=2),
        )

        assert [item["story_id"] for item in items] == [newest, older]
        first = items[0]
        assert first["title"] == "Titular generado"
        assert first["generated"] is True
        assert first["n_sources"] == 3
        assert len(first["articles"]) == 3
        assert {article["source_name"] for article in first["articles"]} == {
            "Alfa",
            "Beta",
            "Gamma",
        }
        assert first["articles"][0]["source_name"] == "Alfa"
        assert first["articles"][0]["title"] == "Historia nueva"

        second = items[1]
        assert second["title"] == "Historia vieja"
        assert second["generated"] is False
        assert second["story_id"] == older
    finally:
        conn.close()


def test_guardar_y_leer_resumenes_semanales(tmp_path):
    conn = _database(tmp_path)
    try:
        sunday = NOW.astimezone(models.TZ).date()
        items = [{"story_id": 1, "title": "Una", "generated": False,
                  "n_sources": 2, "articles": []}]
        storage.save_weekly_digest(conn, sunday, NOW, items)
        storage.save_weekly_digest(conn, date(2026, 12, 6), NOW, [])

        days = storage.weekly_days(conn)
        assert [item["day"] for item in days] == [
            date(2026, 12, 13),
            date(2026, 12, 6),
        ]

        latest = storage.latest_weekly_digest(conn)
        assert latest is not None
        assert latest["day"] == date(2026, 12, 13)
        assert latest["items"] == items

        assert storage.weekly_digest_for_day(conn, date(2026, 12, 6)) == {
            "day": date(2026, 12, 6),
            "created_at": NOW,
            "items": [],
        }
        assert storage.weekly_digest_for_day(conn, date(2026, 12, 5)) is None
    finally:
        conn.close()


def test_weekly_no_incluye_historias_solo_de_opinion(tmp_path):
    conn = _database(tmp_path)
    try:
        news_id, _ = _story(conn, ["a", "b"], NOW, "Noticia")
        opinion_id, _ = _story(conn, ["c", "d"], NOW, "Opinión")
        with conn:
            conn.execute(
                "UPDATE articles SET kind = 'opinion' WHERE story_id = ?",
                (opinion_id,),
            )

        items = weekly.build_weekly(conn, NOW, Settings())

        assert [item["story_id"] for item in items] == [news_id]
    finally:
        conn.close()


def test_build_weekly_excluye_historias_de_resultados_de_sorteo(tmp_path):
    conn = _database(tmp_path)
    try:
        lottery_id, _ = _story(
            conn,
            ["a", "b"],
            NOW,
            "Bonoloto: 28, 30, 36, 42, 44 y 47, números premiados",
        )
        news_id, _ = _story(conn, ["c", "d"], NOW, "Noticia de verdad")
        front_page_id, _ = _story(
            conn, ["a", "b"], NOW, "Portada del domingo 20 de diciembre"
        )

        items = weekly.build_weekly(conn, NOW, Settings())

        ids = [item["story_id"] for item in items]
        assert news_id in ids
        assert lottery_id not in ids
        assert front_page_id not in ids
    finally:
        conn.close()
