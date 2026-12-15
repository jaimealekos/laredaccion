"""Pruebas del ranking de medios y de los periodos naturales."""

from datetime import datetime, timedelta, timezone

import numpy as np

from laredaccion import models, ranking, storage
from laredaccion.config import Settings

UTC = timezone.utc
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
T0 = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)


def _source(source_id, name, category="general"):
    return models.SourceDef(
        id=source_id,
        name=name,
        category=category,
        home_url=f"https://{source_id}.example",
        rss_urls=(),
        scrape_home=True,
        selector=None,
    )


def _item(source_id, index, title, first_seen):
    return models.RawItem(
        source_id=source_id,
        url=f"https://{source_id}.example/{index}",
        title=title,
        summary=None,
        section=None,
        image=None,
        published_at=None,
        position=index,
        heading_level=1,
        origin="rss",
    )


def _vector(value=0.0):
    return np.full(1024, value, dtype=np.float32)


def _fetch(conn, source_id, now, index, title):
    return storage.record_fetch(
        conn,
        source_id,
        models.FetchOutcome(
            ok=True,
            error=None,
            items=(_item(source_id, index, title, now),),
        ),
        now,
    )


def _enrich(conn, ids):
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
                embedding=_vector(),
            )
            for article_id in ids
        ],
    )


def _database(tmp_path):
    conn = storage.connect(tmp_path / "ranking.db")
    storage.sync_sources(
        conn,
        [
            _source("uno", "Uno"),
            _source("dos", "Dos"),
            _source("tres", "Tres"),
        ],
    )
    return conn


def test_period_range_semana_actual_y_anterior():
    current = ranking.period_range("week", 0, NOW)
    previous = ranking.period_range("week", 1, NOW)

    assert current.start_date.isoformat() == "2026-12-14"
    assert current.end_date.isoformat() == "2026-12-20"
    assert current.label == "Semana del 14 al 20 de diciembre"
    assert previous.start_date.isoformat() == "2026-12-07"
    assert previous.label == "Semana del 7 al 13 de diciembre"


def test_period_range_mes_actual_y_anterior():
    current = ranking.period_range("month", 0, NOW)
    previous = ranking.period_range("month", 1, NOW)

    assert current.start_date.isoformat() == "2026-12-01"
    assert current.end_date.isoformat() == "2026-12-31"
    assert current.label == "Diciembre de 2026"
    assert previous.start_date.isoformat() == "2026-11-01"
    assert previous.label == "Noviembre de 2026"


def test_period_range_valida_periodo_y_desplazamiento():
    for period, offset in (("year", 0), ("week", -1), ("week", 13)):
        try:
            ranking.period_range(period, offset, NOW)
        except ValueError:
            continue
        raise AssertionError(f"No se validó {period}/{offset}")


def test_media_ranking_cuenta_noticias_y_cambios(tmp_path):
    conn = _database(tmp_path)
    try:
        first = _fetch(conn, "uno", T0, 1, "La noticia")
        second = _fetch(
            conn, "dos", T0 + timedelta(minutes=30), 1, "La noticia"
        )
        third = _fetch(
            conn, "tres", T0.replace(hour=10), 1, "La noticia"
        )
        extra = _fetch(conn, "uno", T0.replace(hour=11), 2, "Otra noticia")
        _enrich(conn, [first[0], second[0], third[0], extra[0]])

        article = storage.articles_by_ids(conn, [first[0]])[0]
        story_id = storage.create_story(conn, article)
        storage.assign_story(conn, second[0], story_id)
        storage.assign_story(conn, third[0], story_id)

        changed = T0.replace(hour=11, minute=30)
        _fetch(conn, "uno", changed, 2, "Otra noticia cambiada")

        stats = {
            item.source_id: item
            for item in ranking.media_ranking(
                conn, T0.replace(hour=0), NOW
            )
        }
        assert stats["uno"].published == 2
        assert stats["dos"].published == 1
        assert stats["tres"].published == 1
        assert stats["uno"].title_changes == 1
        assert stats["dos"].title_changes == 0
    finally:
        conn.close()


def test_media_ranking_ignora_lo_quitado(tmp_path):
    conn = _database(tmp_path)
    try:
        _fetch(conn, "uno", T0, 1, "La noticia")
        storage.remove_source(conn, "uno")

        stats = ranking.media_ranking(
            conn, T0.replace(hour=0), NOW
        )

        assert [item.source_id for item in stats] == ["dos", "tres"]
    finally:
        conn.close()


def models_settings():
    return Settings()
