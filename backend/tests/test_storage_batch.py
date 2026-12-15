"""Pruebas del montaje por lotes del feed (contrato de rendimiento)."""

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from laredaccion import models, storage

UTC = timezone.utc
_VECTOR = np.array([1.0, 0.0], dtype=np.float32)


def _source(source_id, name=None):
    return models.SourceDef(
        id=source_id,
        name=name or source_id.title(),
        category="general",
        home_url=f"https://{source_id}.example",
        rss_urls=(),
        scrape_home=False,
        selector=None,
    )


def _item(source_id, url, title, position=None, heading_level=None):
    return models.RawItem(
        source_id=source_id,
        url=url,
        title=title,
        summary=None,
        section=None,
        image=None,
        published_at=None,
        position=position,
        heading_level=heading_level,
        author=None,
    )


def _run_fetch(conn, source_id, now, items, ok=True):
    outcome = models.FetchOutcome(
        ok=ok,
        error=None if ok else "caída",
        items=tuple(items),
    )
    return storage.record_fetch(conn, source_id, outcome, now)


def _enrich(conn, article_ids):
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
                embedding=_VECTOR,
            )
            for article_id in article_ids
        ],
    )


def _signature(bundle):
    return (
        bundle.id,
        bundle.title,
        bundle.first_seen,
        bundle.updated_at,
        tuple(
            (article.id, article.source_id, article.title, article.first_seen)
            for article in bundle.articles
        ),
        tuple(
            (
                appearance.article_id,
                appearance.source_id,
                appearance.position,
                appearance.heading_level,
            )
            for appearance in bundle.appearances
        ),
        bundle.source_names,
    )


def _legacy_bundle(conn, story):
    """Montaje anterior, historia a historia, como referencia."""
    rows = conn.execute(
        f"""
        SELECT {storage._ARTICLE_COLUMNS} FROM articles
        WHERE story_id = ?
        ORDER BY first_seen ASC, id ASC
        """,
        (story["id"],),
    ).fetchall()
    articles = [storage._article(row) for row in rows]

    latest_ok = {}
    appearances = {}
    for article in articles:
        if article.source_id not in latest_ok:
            fetch = conn.execute(
                """
                SELECT id FROM fetches
                WHERE source_id = ? AND ok = 1
                ORDER BY ts DESC, id DESC LIMIT 1
                """,
                (article.source_id,),
            ).fetchone()
            latest_ok[article.source_id] = (
                fetch["id"] if fetch is not None else None
            )
        fetch_id = latest_ok[article.source_id]
        if fetch_id is None:
            continue
        appearance = conn.execute(
            """
            SELECT position, heading_level FROM appearances
            WHERE fetch_id = ? AND article_id = ?
            """,
            (fetch_id, article.id),
        ).fetchone()
        if appearance is not None:
            appearances[article.id] = models.Appearance(
                article_id=article.id,
                source_id=article.source_id,
                position=appearance["position"],
                heading_level=appearance["heading_level"],
            )

    articles.sort(key=lambda article: storage._feed_sort_key(article, appearances))
    source_ids = {article.source_id for article in articles}
    source_names = {}
    if source_ids:
        placeholders = ", ".join("?" for _ in source_ids)
        name_rows = conn.execute(
            f"SELECT id, name FROM sources WHERE id IN ({placeholders})",
            tuple(source_ids),
        ).fetchall()
        source_names = {row["id"]: row["name"] for row in name_rows}

    return models.StoryBundle(
        id=story["id"],
        title=articles[0].title if articles else story["title"],
        first_seen=storage._parse_dt(story["first_seen"]),
        updated_at=storage._parse_dt(story["updated_at"]),
        articles=tuple(articles),
        appearances=tuple(
            appearances[article.id]
            for article in articles
            if article.id in appearances
        ),
        source_names=source_names,
    )


@pytest.fixture
def conn(tmp_path):
    connection = storage.connect(tmp_path / "datos" / "laredaccion.sqlite")
    yield connection
    connection.close()


def test_lotes_equivalen_al_montaje_historia_a_historia(conn):
    storage.sync_sources(
        conn,
        [_source("uno"), _source("dos"), _source("sinok")],
    )
    tie = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    later = tie + timedelta(hours=1)

    uno_ids = _run_fetch(
        conn,
        "uno",
        tie,
        [
            _item("uno", "https://uno.example/a1", "A uno", position=0),
            _item("uno", "https://uno.example/a2", "A dos"),
            _item("uno", "https://uno.example/a3", "A tres"),
        ],
    )
    dos_ids = _run_fetch(
        conn,
        "dos",
        later,
        [
            _item("dos", "https://dos.example/b1", "B uno", position=1),
            _item("dos", "https://dos.example/b2", "B dos"),
        ],
    )
    sinok_ids = _run_fetch(
        conn,
        "sinok",
        tie,
        [_item("sinok", "https://sinok.example/c1", "C uno", position=0)],
        ok=False,
    )
    _run_fetch(
        conn,
        "uno",
        later + timedelta(hours=1),
        [_item("uno", "https://uno.example/a1", "A uno", position=5)],
    )

    all_ids = uno_ids + dos_ids + sinok_ids
    _enrich(conn, all_ids)
    by_url = {
        article.url: article
        for article in storage.articles_by_ids(conn, all_ids)
    }

    story_a = storage.create_story(conn, by_url["https://uno.example/a1"])
    storage.assign_story(conn, by_url["https://uno.example/a2"].id, story_a)
    storage.assign_story(conn, by_url["https://dos.example/b1"].id, story_a)

    story_b = storage.create_story(conn, by_url["https://uno.example/a3"])
    storage.assign_story(conn, by_url["https://dos.example/b2"].id, story_b)
    storage.assign_story(conn, by_url["https://sinok.example/c1"].id, story_b)

    since = tie - timedelta(hours=1)
    actual = storage.stories_for_feed(conn, since, None, None)
    rows = conn.execute(
        f"""
        SELECT {storage._STORY_COLUMNS} FROM stories
        ORDER BY updated_at DESC, id DESC
        """
    ).fetchall()
    expected = [_legacy_bundle(conn, row) for row in rows]

    assert [_signature(bundle) for bundle in actual] == [
        _signature(bundle) for bundle in expected
    ]

    bundle_a = next(bundle for bundle in actual if bundle.id == story_a)
    assert [article.title for article in bundle_a.articles] == [
        "B uno",
        "A uno",
        "A dos",
    ]
    assert [
        (appearance.article_id, appearance.position)
        for appearance in bundle_a.appearances
    ] == [
        (by_url["https://dos.example/b1"].id, 1),
        (by_url["https://uno.example/a1"].id, 5),
    ]
    assert bundle_a.source_names == {"uno": "Uno", "dos": "Dos"}

    bundle_b = next(bundle for bundle in actual if bundle.id == story_b)
    assert bundle_b.appearances == ()
    assert bundle_b.source_names == {
        "uno": "Uno",
        "dos": "Dos",
        "sinok": "Sinok",
    }


def test_el_numero_de_consultas_no_crece_con_las_historias(conn):
    storage.sync_sources(conn, [_source("uno")])
    now = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    article_ids = _run_fetch(
        conn,
        "uno",
        now,
        [
            _item("uno", f"https://uno.example/{index}", f"Titular {index}")
            for index in range(10)
        ],
    )
    _enrich(conn, article_ids)
    articles = storage.articles_by_ids(conn, article_ids)
    for article in articles[:2]:
        storage.create_story(conn, article)

    since = now - timedelta(hours=1)

    def count_queries(action):
        statements = []
        conn.set_trace_callback(statements.append)
        try:
            action()
        finally:
            conn.set_trace_callback(None)
        return len(statements)

    with_two = count_queries(
        lambda: storage.stories_for_feed(conn, since, None, None)
    )

    for article in articles[2:]:
        storage.create_story(conn, article)

    with_ten = count_queries(
        lambda: storage.stories_for_feed(conn, since, None, None)
    )

    assert with_two == with_ten
    assert with_ten <= 8


def test_sin_vectores_monta_lo_mismo_pero_sin_embedding(conn):
    storage.sync_sources(conn, [_source("uno")])
    now = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    article_ids = _run_fetch(
        conn,
        "uno",
        now,
        [
            _item("uno", f"https://uno.example/{index}", f"Titular {index}", index)
            for index in range(4)
        ],
    )
    _enrich(conn, article_ids)
    for article in storage.articles_by_ids(conn, article_ids):
        storage.create_story(conn, article)
    since = now - timedelta(hours=1)

    full = storage.stories_for_feed(conn, since, None, None)
    light = storage.stories_for_feed(conn, since, None, None, with_embeddings=False)

    assert [_signature(bundle) for bundle in light] == [
        _signature(bundle) for bundle in full
    ]
    assert all(
        article.embedding is not None for bundle in full for article in bundle.articles
    )
    assert all(
        article.embedding is None for bundle in light for article in bundle.articles
    )


def test_el_ultimo_fetch_correcto_se_elige_por_hora_y_no_por_id(conn):
    storage.sync_sources(conn, [_source("uno")])
    later = "2026-11-26T09:00:00+00:00"
    earlier = "2026-11-26T08:00:00+00:00"
    # El de id menor es el más reciente: tiene que ganar por la hora.
    conn.execute(
        "INSERT INTO fetches (id, source_id, ts, ok, error, n_items) VALUES (10, 'uno', ?, 1, NULL, 0)",
        (later,),
    )
    conn.execute(
        "INSERT INTO fetches (id, source_id, ts, ok, error, n_items) VALUES (20, 'uno', ?, 1, NULL, 0)",
        (earlier,),
    )
    conn.commit()

    assert storage._latest_ok_fetch_ids(conn, {"uno"}) == {"uno": 10}
