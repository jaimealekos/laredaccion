"""Pruebas del módulo de almacenamiento SQLite."""

import json
import sqlite3
import zlib
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from laredaccion import accounts, models, storage

UTC = timezone.utc


def _source(
    source_id="uno",
    name="Uno",
    category="general",
    home_url="https://uno.example",
    rss_urls=(),
    scrape_home=False,
    selector=None,
):
    return models.SourceDef(
        id=source_id,
        name=name,
        category=category,
        home_url=home_url,
        rss_urls=rss_urls,
        scrape_home=scrape_home,
        selector=selector,
    )


def _item(
    source_id="uno",
    url="https://uno.example/a",
    title="Titular",
    summary=None,
    section=None,
    image=None,
    published_at=None,
    position=None,
    heading_level=None,
    author=None,
    origin="rss",
):
    return models.RawItem(
        source_id=source_id,
        url=url,
        title=title,
        summary=summary,
        section=section,
        image=image,
        published_at=published_at,
        position=position,
        heading_level=heading_level,
        author=author,
        origin=origin,
    )


def _run_fetch(conn, source_id, now, items, ok=True, error=None):
    outcome = models.FetchOutcome(ok=ok, error=error, items=tuple(items))
    return storage.record_fetch(conn, source_id, outcome, now)


def _enrich(
    article_id,
    vector,
    topic="sociedad",
    kind="noticia",
    scope="espana",
    entities=(),
):
    return models.Enrichment(
        article_id=article_id,
        topic=topic,
        subtopic=None,
        entities=tuple(entities),
        kind=kind,
        scope=scope,
        embedding=np.asarray(vector, dtype=np.float32),
    )


@pytest.fixture
def conn(tmp_path):
    connection = storage.connect(tmp_path / "datos" / "laredaccion.sqlite")
    yield connection
    connection.close()


def test_connect_crea_esquema_y_reabre_sin_perder_datos(tmp_path):
    path = tmp_path / "anidado" / "lar.sqlite"

    first = storage.connect(path)
    try:
        tables = {
            row["name"]
            for row in first.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert {
            "sources",
            "fetches",
            "stories",
            "articles",
            "appearances",
            "articles_fts",
            "settings",
            "digests",
            "ai_usage",
        } <= tables
        assert not {
            "events",
            "profile",
            "user_profiles",
            "views",
            "view_matches",
            "view_creations",
        } & tables
        assert first.execute("PRAGMA user_version").fetchone()[0] == 1
        storage.sync_sources(first, [_source()])
    finally:
        first.close()

    second = storage.connect(path)
    try:
        assert [row.id for row in storage.list_sources(second)] == ["uno"]
        assert second.execute("PRAGMA user_version").fetchone()[0] == 1
    finally:
        second.close()


def test_sync_sources_no_duplica_y_respeta_estado(conn):
    storage.sync_sources(conn, [_source()])
    storage.sync_sources(conn, [_source()])
    assert len(storage.list_sources(conn)) == 1

    storage.update_source(conn, "uno", enabled=False, cadence_min=15)
    storage.sync_sources(conn, [_source(name="Uno actualizado")])

    row = storage.list_sources(conn)[0]
    assert row.name == "Uno actualizado"
    assert row.enabled is False
    assert row.cadence_min == 15


def test_update_source_cadence_min_cero_guarda_null(conn):
    storage.sync_sources(conn, [_source()])

    assert storage.update_source(conn, "uno", None, 30).cadence_min == 30
    assert storage.update_source(conn, "uno", None, 0).cadence_min is None


def test_record_fetch_guarda_articulos_y_apariencias(conn):
    storage.sync_sources(conn, [_source()])
    now = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    items = [
        _item(url="https://uno.example/a", position=0, heading_level=1),
        _item(url="https://uno.example/b"),
        _item(url="https://uno.example/c", position=2, heading_level=3),
    ]

    new_ids = _run_fetch(conn, "uno", now, items)

    assert len(new_ids) == 3
    assert conn.execute("SELECT COUNT(*) FROM appearances").fetchone()[0] == 2

    later = datetime(2026, 11, 26, 9, 0, tzinfo=UTC)
    assert _run_fetch(conn, "uno", later, items) == []
    last_seen = {
        row["last_seen"] for row in conn.execute("SELECT last_seen FROM articles")
    }
    assert last_seen == {later.isoformat()}


def test_record_fetch_rellena_huecos_y_no_pisa_lo_ya_rellenado(conn):
    storage.sync_sources(conn, [_source()])
    first = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    url = "https://uno.example/a"
    article_id = _run_fetch(conn, "uno", first, [_item(url=url)])[0]

    published = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
    second = datetime(2026, 11, 26, 9, 0, tzinfo=UTC)
    assert _run_fetch(
        conn,
        "uno",
        second,
        [
            _item(
                url=url,
                summary="Resumen",
                image="https://img.example/a.jpg",
                published_at=published,
            )
        ],
    ) == []

    article = storage.articles_by_ids(conn, [article_id])[0]
    assert article.summary == "Resumen"
    assert article.image == "https://img.example/a.jpg"
    assert article.published_at == published

    third = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)
    _run_fetch(
        conn,
        "uno",
        third,
        [
            _item(
                url=url,
                summary="Otro resumen",
                image="https://img.example/otra.jpg",
                published_at=datetime(2026, 11, 20, 8, 0, tzinfo=UTC),
            )
        ],
    )

    article = storage.articles_by_ids(conn, [article_id])[0]
    assert article.summary == "Resumen"
    assert article.image == "https://img.example/a.jpg"
    assert article.published_at == published


def test_record_fetch_rechaza_fechas_sin_zona_horaria(conn):
    storage.sync_sources(conn, [_source()])

    with pytest.raises(ValueError, match="Fecha sin zona horaria: usa UTC"):
        _run_fetch(
            conn,
            "uno",
            datetime(2026, 11, 26, 8, 0),
            [_item(url="https://uno.example/a")],
        )


def test_record_fetch_revierte_todo_si_falla(conn):
    storage.sync_sources(conn, [_source()])
    now = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    items = [
        _item(url="https://uno.example/bueno"),
        _item(url="https://uno.example/malo", title=None),
    ]

    with pytest.raises(sqlite3.IntegrityError):
        _run_fetch(conn, "uno", now, items)

    assert conn.execute("SELECT COUNT(*) FROM fetches").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0] == 0


def test_pending_enrichment_respeta_intentos_y_save_enrichment(conn):
    storage.sync_sources(conn, [_source()])
    now = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    first_id, second_id = _run_fetch(
        conn,
        "uno",
        now,
        [
            _item(url="https://uno.example/primero"),
            _item(url="https://uno.example/segundo"),
        ],
    )

    assert [a.id for a in storage.pending_enrichment(conn, 10, 2)] == [
        first_id,
        second_id,
    ]

    storage.mark_enrichment_failed(conn, [first_id])
    storage.mark_enrichment_failed(conn, [first_id])
    assert [a.id for a in storage.pending_enrichment(conn, 10, 2)] == [second_id]

    storage.save_enrichment(conn, [_enrich(second_id, [1.0, 0.0])])

    assert storage.pending_enrichment(conn, 10, 2) == []
    unclustered = storage.unclustered(conn, 10)
    assert [a.id for a in unclustered] == [second_id]


def test_save_enrichment_guarda_entities_no_vacias(conn):
    storage.sync_sources(conn, [_source()])
    now = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    article_id = _run_fetch(
        conn, "uno", now, [_item(url="https://uno.example/entidades")]
    )[0]

    storage.save_enrichment(
        conn,
        [
            _enrich(
                article_id,
                [1.0, 0.0],
                entities=("Gobierno", "Madrid"),
            )
        ],
    )

    article = storage.articles_by_ids(conn, [article_id])[0]
    assert article.entities == ("Gobierno", "Madrid")
    assert article.story_id is None


def test_create_and_assign_story_calcula_centroide_normalizado(conn):
    storage.sync_sources(conn, [_source()])
    now = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    first_id, second_id = _run_fetch(
        conn,
        "uno",
        now,
        [
            _item(url="https://uno.example/primero"),
            _item(url="https://uno.example/segundo"),
        ],
    )
    storage.save_enrichment(
        conn,
        [_enrich(first_id, [1.0, 0.0]), _enrich(second_id, [0.0, 1.0])],
    )
    first, second = storage.articles_by_ids(conn, [first_id, second_id])

    story_id = storage.create_story(conn, first)
    storage.assign_story(conn, second.id, story_id)

    row = conn.execute(
        "SELECT centroid, n_articles FROM stories WHERE id = ?", (story_id,)
    ).fetchone()
    expected = np.array([1.0, 1.0], dtype=np.float32) / np.sqrt(2.0)
    assert np.allclose(models.blob_to_vec(row["centroid"]), expected, atol=1e-5)
    assert row["n_articles"] == 2


def test_assign_story_recalcula_n_articles_y_la_historia_antigua(conn):
    storage.sync_sources(conn, [_source()])
    now = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    first_id, second_id, third_id = _run_fetch(
        conn,
        "uno",
        now,
        [
            _item(url="https://uno.example/primero"),
            _item(url="https://uno.example/segundo"),
            _item(url="https://uno.example/tercero"),
        ],
    )
    storage.save_enrichment(
        conn,
        [
            _enrich(first_id, [1.0, 0.0]),
            _enrich(second_id, [0.0, 1.0]),
            _enrich(third_id, [1.0, 0.0]),
        ],
    )
    first, second, _ = storage.articles_by_ids(
        conn, [first_id, second_id, third_id]
    )
    old_story = storage.create_story(conn, first)
    new_story = storage.create_story(conn, second)

    storage.assign_story(conn, third_id, old_story)
    storage.assign_story(conn, third_id, new_story)

    old_row = conn.execute(
        "SELECT centroid, n_articles FROM stories WHERE id = ?", (old_story,)
    ).fetchone()
    new_row = conn.execute(
        "SELECT centroid, n_articles FROM stories WHERE id = ?", (new_story,)
    ).fetchone()
    assert old_row["n_articles"] == 1
    assert np.allclose(
        models.blob_to_vec(old_row["centroid"]), [1.0, 0.0], atol=1e-5
    )
    assert new_row["n_articles"] == 2
    assert np.allclose(
        models.blob_to_vec(new_row["centroid"]),
        np.array([1.0, 1.0], dtype=np.float32) / np.sqrt(2.0),
        atol=1e-5,
    )

    storage.assign_story(conn, third_id, new_story)
    assert (
        conn.execute(
            "SELECT n_articles FROM stories WHERE id = ?", (new_story,)
        ).fetchone()["n_articles"]
        == 2
    )

    storage.assign_story(conn, first_id, new_story)
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM stories WHERE id = ?", (old_story,)
        ).fetchone()[0]
        == 0
    )
    assert (
        conn.execute(
            "SELECT n_articles FROM stories WHERE id = ?", (new_story,)
        ).fetchone()["n_articles"]
        == 3
    )


def test_assign_story_sin_embeddings_lanza_valueerror(conn):
    storage.sync_sources(conn, [_source()])
    now = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    first_id, second_id = _run_fetch(
        conn,
        "uno",
        now,
        [
            _item(url="https://uno.example/primero"),
            _item(url="https://uno.example/segundo"),
        ],
    )
    storage.save_enrichment(conn, [_enrich(first_id, [1.0, 0.0])])
    article = storage.articles_by_ids(conn, [first_id])[0]
    story_id = storage.create_story(conn, article)
    with conn:
        conn.execute(
            "UPDATE articles SET embedding = NULL WHERE id = ?", (first_id,)
        )

    with pytest.raises(ValueError, match="sin artículos con embedding"):
        storage.assign_story(conn, second_id, story_id)

    assert (
        conn.execute(
            "SELECT story_id FROM articles WHERE id = ?", (second_id,)
        ).fetchone()["story_id"]
        is None
    )


def test_create_story_exige_embedding(conn):
    storage.sync_sources(conn, [_source()])
    now = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    article_id = _run_fetch(
        conn, "uno", now, [_item(url="https://uno.example/sin-vector")]
    )[0]
    article = storage.articles_by_ids(conn, [article_id])[0]

    with pytest.raises(
        ValueError,
        match=f"Artículo {article_id} sin embedding: etiquétalo antes de agruparlo",
    ):
        storage.create_story(conn, article)


def test_stories_for_feed_filtra_por_categoria_y_ids(conn):
    storage.sync_sources(
        conn,
        [
            _source(),
            _source(
                source_id="deportes",
                name="Deportes",
                category="deportes",
                home_url="https://deportes.example",
            ),
        ],
    )
    now = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)

    general_id = _run_fetch(
        conn, "uno", now, [_item(url="https://uno.example/general")]
    )[0]
    sports_id = _run_fetch(
        conn,
        "deportes",
        now,
        [_item(source_id="deportes", url="https://deportes.example/partido")],
    )[0]
    storage.save_enrichment(
        conn,
        [_enrich(general_id, [1.0, 0.0]), _enrich(sports_id, [0.0, 1.0])],
    )
    general_article, sports_article = storage.articles_by_ids(
        conn, [general_id, sports_id]
    )
    general_story = storage.create_story(conn, general_article)
    sports_story = storage.create_story(conn, sports_article)

    general_bundles = storage.stories_for_feed(conn, now, {"general"})
    assert [bundle.id for bundle in general_bundles] == [general_story]

    all_bundles = storage.stories_for_feed(conn, now, None)
    assert {bundle.id for bundle in all_bundles} == {general_story, sports_story}


def test_appearances_solo_de_la_ultima_recogida_correcta(conn):
    storage.sync_sources(conn, [_source()])
    first_now = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    article_id = _run_fetch(
        conn,
        "uno",
        first_now,
        [_item(url="https://uno.example/a", position=0, heading_level=1)],
    )[0]
    storage.save_enrichment(conn, [_enrich(article_id, [1.0, 0.0])])
    article = storage.articles_by_ids(conn, [article_id])[0]
    story_id = storage.create_story(conn, article)

    assert len(storage.story_detail(conn, story_id).appearances) == 1

    later = datetime(2026, 11, 26, 9, 0, tzinfo=UTC)
    _run_fetch(
        conn, "uno", later, [_item(url="https://uno.example/b", position=0)]
    )

    failed = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)
    _run_fetch(
        conn,
        "uno",
        failed,
        [_item(url="https://uno.example/a", position=5, heading_level=2)],
        ok=False,
        error="caída",
    )

    bundle = storage.story_detail(conn, story_id)
    assert bundle.appearances == ()
    assert [a.id for a in bundle.articles] == [article_id]


def test_search_ignora_tildes_y_escapa_comillas(conn):
    storage.sync_sources(conn, [_source()])
    now = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    _run_fetch(
        conn,
        "uno",
        now,
        [
            _item(
                url="https://uno.example/uno",
                title="La violencia machista crece",
            ),
            _item(
                url="https://uno.example/dos",
                title="Violéncia machista en la calle",
            ),
        ],
    )

    titles = {a.title for a in storage.search(conn, "violencia machista", 10)}
    assert "La violencia machista crece" in titles
    assert "Violéncia machista en la calle" in titles
    assert storage.search(conn, "", 10) == []
    assert storage.search(conn, 'a"b', 10) == []


def test_search_respeta_limite_y_ordena_de_mas_reciente_a_mas_antiguo(conn):
    storage.sync_sources(conn, [_source()])
    now = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    _run_fetch(
        conn,
        "uno",
        now,
        [
            _item(
                url="https://uno.example/dia-1",
                title="Elecciones uno",
                published_at=datetime(2026, 11, 24, 8, 0, tzinfo=UTC),
            ),
            _item(
                url="https://uno.example/dia-2",
                title="Elecciones dos",
                published_at=datetime(2026, 11, 25, 8, 0, tzinfo=UTC),
            ),
            _item(
                url="https://uno.example/dia-3",
                title="Elecciones tres",
                published_at=datetime(2026, 11, 26, 8, 0, tzinfo=UTC),
            ),
        ],
    )

    assert [a.title for a in storage.search(conn, "elecciones", 2)] == [
        "Elecciones tres",
        "Elecciones dos",
    ]
    assert [a.title for a in storage.search(conn, "elecciones", 10)] == [
        "Elecciones tres",
        "Elecciones dos",
        "Elecciones uno",
    ]


def test_purge_vacia_vectores_y_conserva_las_filas(conn):
    storage.sync_sources(conn, [_source()])
    old_now = datetime(2025, 1, 1, 8, 0, tzinfo=UTC)
    new_now = datetime(2026, 1, 1, 8, 0, tzinfo=UTC)

    old_id = _run_fetch(
        conn, "uno", old_now, [_item(url="https://uno.example/antiguo")]
    )[0]
    new_id = _run_fetch(
        conn, "uno", new_now, [_item(url="https://uno.example/reciente")]
    )[0]
    storage.save_enrichment(
        conn, [_enrich(old_id, [1.0, 0.0]), _enrich(new_id, [0.0, 1.0])]
    )
    old_article, new_article = storage.articles_by_ids(conn, [old_id, new_id])
    old_story = storage.create_story(conn, old_article)
    new_story = storage.create_story(conn, new_article)
    usage_now = datetime.now(timezone.utc)
    old_usage = usage_now - timedelta(days=401)
    recent_usage = usage_now - timedelta(days=1)
    with conn:
        conn.execute(
            """
            INSERT INTO ai_usage
              (ts, kind, model, prompt_tokens, completion_tokens,
               allowance_usd, request_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                old_usage.isoformat(),
                "enrich",
                "modelo",
                10,
                5,
                0.0,
                "consumo-antiguo",
            ),
        )
        conn.execute(
            """
            INSERT INTO ai_usage
              (ts, kind, model, prompt_tokens, completion_tokens,
               allowance_usd, request_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                recent_usage.isoformat(),
                "enrich",
                "modelo",
                10,
                5,
                0.0,
                "consumo-reciente",
            ),
        )

    cleared = storage.purge(conn, datetime(2025, 6, 1, tzinfo=UTC))

    assert cleared == 1
    remaining = [row["id"] for row in conn.execute("SELECT id FROM articles")]
    assert remaining == [old_id, new_id]
    assert storage.articles_by_ids(conn, [old_id])[0].embedding is None
    assert storage.articles_by_ids(conn, [new_id])[0].embedding is not None
    assert conn.execute("SELECT COUNT(*) FROM fetches").fetchone()[0] == 2
    usage_ids = [
        row["request_id"] for row in conn.execute("SELECT request_id FROM ai_usage")
    ]
    assert usage_ids == ["consumo-reciente"]
    assert (
        conn.execute("SELECT COUNT(*) FROM stories WHERE id = ?", (old_story,))
        .fetchone()[0]
        == 1
    )
    assert (
        conn.execute("SELECT COUNT(*) FROM stories WHERE id = ?", (new_story,))
        .fetchone()[0]
        == 1
    )


def test_last_attempts_source_status_y_pending_count(conn):
    storage.sync_sources(
        conn,
        [
            _source(),
            _source(source_id="dos", name="Dos", home_url="https://dos.example"),
        ],
    )
    first = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    second = datetime(2026, 11, 26, 9, 0, tzinfo=UTC)
    third = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)

    _run_fetch(
        conn,
        "uno",
        first,
        [_item(url="https://uno.example/a"), _item(url="https://uno.example/b")],
    )
    _run_fetch(conn, "uno", second, [], ok=False, error="caída")
    _run_fetch(
        conn,
        "dos",
        third,
        [_item(source_id="dos", url="https://dos.example/a")],
    )

    attempts = storage.last_attempts(conn)
    assert attempts == {"uno": second, "dos": third}

    status = {item.source_id: item for item in storage.source_status(conn)}
    assert status["uno"].last_attempt == second
    assert status["uno"].last_ok == first
    assert status["uno"].last_error == "caída"
    assert status["uno"].last_items == 0
    assert storage.pending_count(conn) == 3


def test_errores_de_referencias_inexistentes(conn):
    with pytest.raises(KeyError, match="Historia 999 no existe"):
        storage.story_detail(conn, 999)

    with pytest.raises(KeyError, match="Fuente 'nope' no existe"):
        storage.update_source(conn, "nope", False, None)



def test_source_front_devuelve_la_ultima_recogida_correcta(conn):
    storage.sync_sources(conn, [_source()])
    first = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    second = datetime(2026, 11, 26, 9, 0, tzinfo=UTC)
    failed = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)

    _run_fetch(
        conn,
        "uno",
        first,
        [
            _item(url="https://uno.example/a", position=1),
            _item(url="https://uno.example/b"),
            _item(url="https://uno.example/c", position=0),
        ],
    )
    _run_fetch(
        conn,
        "uno",
        second,
        [
            _item(
                url="https://uno.example/b", position=0, heading_level=2
            ),
            _item(
                url="https://uno.example/a", position=1, heading_level=1
            ),
            _item(url="https://uno.example/d"),
        ],
    )
    _run_fetch(
        conn,
        "uno",
        failed,
        [_item(url="https://uno.example/e", position=0)],
        ok=False,
        error="caída",
    )

    ts, items = storage.source_front(conn, "uno")

    assert ts == second
    assert [article.url for article, _position, _level in items] == [
        "https://uno.example/b",
        "https://uno.example/a",
        "https://uno.example/d",
    ]
    assert [position for _article, position, _level in items] == [0, 1, None]
    assert [level for _article, _position, level in items] == [2, 1, None]


def test_source_front_sin_recogida_correcta_y_medio_inexistente(conn):
    storage.sync_sources(conn, [_source()])
    _run_fetch(
        conn, "uno", datetime(2026, 11, 26, 8, 0, tzinfo=UTC), [],
        ok=False,
        error="caída",
    )

    assert storage.source_front(conn, "uno") == (None, [])

    with pytest.raises(KeyError, match="Fuente 'nope' no existe"):
        storage.source_front(conn, "nope")


def test_record_fetch_guarda_author_y_no_pisa_el_ya_conocido(conn):
    storage.sync_sources(conn, [_source()])
    first = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    url = "https://uno.example/a"
    article_id = _run_fetch(
        conn, "uno", first, [_item(url=url, author="Ana Pérez")]
    )[0]

    assert storage.articles_by_ids(conn, [article_id])[0].author == "Ana Pérez"

    second = datetime(2026, 11, 26, 9, 0, tzinfo=UTC)
    _run_fetch(conn, "uno", second, [_item(url=url, author="Otra Firma")])

    article = storage.articles_by_ids(conn, [article_id])[0]
    assert article.author == "Ana Pérez"


def test_articles_missing_page_meta_y_set_page_meta(conn):
    storage.sync_sources(conn, [_source()])
    first = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    second = datetime(2026, 11, 26, 9, 0, tzinfo=UTC)
    complete_id = _run_fetch(
        conn,
        "uno",
        first,
        [
            _item(
                url="https://uno.example/completo",
                author="Firma",
                image="https://img.example/a.jpg",
            )
        ],
    )[0]
    sin_imagen_id = _run_fetch(
        conn,
        "uno",
        second,
        [_item(url="https://uno.example/con-firma", author="Otra Firma")],
    )[0]
    sin_nada_id = _run_fetch(
        conn,
        "uno",
        second,
        [_item(url="https://uno.example/sin-nada")],
    )[0]

    assert [
        article.id for article in storage.articles_missing_page_meta(conn, 10)
    ] == [sin_nada_id, sin_imagen_id, complete_id]

    storage.set_page_meta(
        conn, sin_imagen_id, "No debe pisar", "https://img.example/b.jpg"
    )
    article = storage.articles_by_ids(conn, [sin_imagen_id])[0]
    assert article.author == "Otra Firma"
    assert article.image == "https://img.example/b.jpg"
    row = conn.execute(
        "SELECT author_checked, image_checked FROM articles WHERE id = ?",
        (sin_imagen_id,),
    ).fetchone()
    assert row["author_checked"] == 1
    assert row["image_checked"] == 1

    storage.set_page_meta(conn, sin_nada_id, None, None)
    assert storage.articles_by_ids(conn, [sin_nada_id])[0].image is None
    assert [
        article.id for article in storage.articles_missing_page_meta(conn, 10)
    ] == [complete_id]

    storage.set_page_meta(conn, complete_id, None, None)
    assert storage.articles_by_ids(conn, [complete_id])[0].image == (
        "https://img.example/a.jpg"
    )
    assert [
        article.id for article in storage.articles_missing_page_meta(conn, 10)
    ] == []

    row = conn.execute(
        "SELECT author, image, author_checked, image_checked "
        "FROM articles WHERE id = ?",
        (complete_id,),
    ).fetchone()
    assert row["author"] == "Firma"
    assert row["image"] == "https://img.example/a.jpg"
    assert row["author_checked"] == 1
    assert row["image_checked"] == 1


def test_set_page_meta_la_imagen_de_la_pagina_gana_a_la_del_rss(conn):
    storage.sync_sources(conn, [_source()])
    now = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    article_id = _run_fetch(
        conn,
        "uno",
        now,
        [
            _item(
                url="https://uno.example/a",
                author="Firma",
                image="https://img.example/rss.jpg",
            )
        ],
    )[0]

    assert [
        article.id for article in storage.articles_missing_page_meta(conn, 10)
    ] == [article_id]

    storage.set_page_meta(conn, article_id, None, None)
    assert storage.articles_by_ids(conn, [article_id])[0].image == (
        "https://img.example/rss.jpg"
    )

    storage.set_page_meta(
        conn, article_id, None, "https://img.example/pagina.jpg"
    )
    assert storage.articles_by_ids(conn, [article_id])[0].image == (
        "https://img.example/pagina.jpg"
    )


def test_generic_images_umbral_ventana_y_url_repetida(conn):
    storage.sync_sources(conn, [_source()])
    now = datetime.now(UTC)
    generica = "https://img.example/generica.png"

    generica_ids = _run_fetch(
        conn,
        "uno",
        now,
        [
            _item(url=f"https://uno.example/generica-{index}", image=generica)
            for index in range(3)
        ],
    )
    assert len(generica_ids) == 3
    assert storage.generic_images(conn, 3, 7) == {generica}
    assert storage.generic_images(conn, 4, 7) == set()
    assert storage.generic_images(conn, 0, 7) == set()

    repetida = "https://img.example/repetida.png"
    repeated_url = "https://uno.example/repetida"
    _run_fetch(conn, "uno", now, [_item(url=repeated_url, image=repetida)])
    _run_fetch(conn, "uno", now, [_item(url=repeated_url, image=repetida)])
    assert repetida not in storage.generic_images(conn, 3, 7)

    dos_veces = "https://img.example/dos.png"
    _run_fetch(
        conn,
        "uno",
        now,
        [
            _item(url="https://uno.example/dos-1", image=dos_veces),
            _item(url="https://uno.example/dos-2", image=dos_veces),
        ],
    )
    assert dos_veces not in storage.generic_images(conn, 3, 7)

    antigua = "https://img.example/antigua.png"
    old = now - timedelta(days=8)
    _run_fetch(
        conn,
        "uno",
        old,
        [
            _item(url=f"https://uno.example/antigua-{index}", image=antigua)
            for index in range(3)
        ],
    )
    assert antigua not in storage.generic_images(conn, 3, 7)


def test_connect_migra_una_base_sin_columnas_de_firma_e_imagen(tmp_path):
    path = tmp_path / "antigua.sqlite"
    raw = sqlite3.connect(path)
    try:
        raw.execute("CREATE TABLE articles (id INTEGER PRIMARY KEY, title TEXT)")
        raw.execute("INSERT INTO articles (id, title) VALUES (1, 'Viejo')")
        raw.execute("PRAGMA user_version = 1")
        raw.commit()
    finally:
        raw.close()

    conn = storage.connect(path)
    try:
        columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(articles)")
        }
        assert {"author", "author_checked", "image_checked"} <= columns
        row = conn.execute(
            "SELECT image_checked FROM articles WHERE id = 1"
        ).fetchone()
        assert row["image_checked"] == 0
    finally:
        conn.close()


def test_source_front_con_at_elige_la_ultima_recogida_hasta_esa_fecha(conn):
    storage.sync_sources(conn, [_source()])
    first = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    second = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)

    _run_fetch(
        conn, "uno", first, [_item(url="https://uno.example/a", position=0)]
    )
    _run_fetch(
        conn,
        "uno",
        second,
        [
            _item(url="https://uno.example/a", position=0),
            _item(url="https://uno.example/b", position=1),
        ],
    )

    ts, items = storage.source_front(
        conn, "uno", first + timedelta(minutes=30)
    )
    assert ts == first
    assert [article.url for article, _position, _level in items] == [
        "https://uno.example/a"
    ]

    ts, items = storage.source_front(conn, "uno", second)
    assert ts == second
    assert [article.url for article, _position, _level in items] == [
        "https://uno.example/a",
        "https://uno.example/b",
    ]

    assert storage.source_front(
        conn, "uno", first - timedelta(hours=1)
    ) == (None, [])


def test_source_front_con_at_incluye_solo_rss_vigente_y_no_los_de_portada(conn):
    storage.sync_sources(conn, [_source()])
    first = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    second = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)
    third = datetime(2026, 11, 26, 16, 0, tzinfo=UTC)

    _run_fetch(
        conn,
        "uno",
        first,
        [
            _item(url="https://uno.example/portada", position=0),
            _item(url="https://uno.example/rss"),
        ],
    )
    _run_fetch(
        conn, "uno", second, [_item(url="https://uno.example/rss")]
    )
    _run_fetch(
        conn,
        "uno",
        third,
        [
            _item(url="https://uno.example/portada", position=0),
            _item(url="https://uno.example/rss"),
        ],
    )

    ts, items = storage.source_front(
        conn, "uno", second + timedelta(minutes=30)
    )
    assert ts == second
    assert [article.url for article, _position, _level in items] == [
        "https://uno.example/rss"
    ]


def test_save_snapshot_comprime_no_duplica_y_lista_y_lee(conn):
    slot = datetime(2026, 12, 1, 8, 0, tzinfo=models.TZ)
    later = datetime(2026, 12, 1, 20, 0, tzinfo=models.TZ)
    stories = [{"id": 1, "title": "Una historia"}]

    first = storage.save_snapshot(
        conn, slot, slot + timedelta(minutes=2), stories
    )
    assert storage.has_snapshot(conn, slot) is True
    assert storage.save_snapshot(
        conn, slot, slot + timedelta(minutes=5), []
    ) == first

    second = storage.save_snapshot(
        conn, later, later + timedelta(minutes=1), []
    )

    rows = storage.list_snapshots(conn)
    assert [(row[0], row[1]) for row in rows] == [(second, later), (first, slot)]

    read_slot, taken_at, read_stories = storage.get_snapshot(conn, first)
    assert read_slot == slot
    assert taken_at == slot + timedelta(minutes=2)
    assert read_stories == stories

    raw = conn.execute(
        "SELECT data FROM front_snapshots WHERE id = ?", (first,)
    ).fetchone()["data"]
    assert json.loads(zlib.decompress(raw)) == stories


def test_get_snapshot_inexistente_lanza_keyerror(conn):
    with pytest.raises(KeyError, match="Foto 999 no existe"):
        storage.get_snapshot(conn, 999)


def _create_story(conn, url, title, vector, now):
    article_id = _run_fetch(
        conn, "uno", now, [_item(url=url, title=title)]
    )[0]
    storage.save_enrichment(conn, [_enrich(article_id, vector)])
    article = storage.articles_by_ids(conn, [article_id])[0]
    return storage.create_story(conn, article), article_id


def test_merge_stories_mueve_articulos_recalcula_y_borra_rechazos(conn):
    storage.sync_sources(conn, [_source()])
    old = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    new = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)
    keep_id, keep_article = _create_story(
        conn, "https://uno.example/keep", "Historia A", [1.0, 0.0], old
    )
    drop_id, drop_article = _create_story(
        conn, "https://uno.example/drop", "Historia B", [0.0, 1.0], new
    )
    storage.reject_merge(conn, keep_id, drop_id)

    storage.merge_stories(conn, keep_id, drop_id)

    assert storage.merge_rejections(conn) == set()
    assert _story_exists(conn, drop_id) is False
    row = conn.execute(
        "SELECT first_seen, updated_at, n_articles, centroid "
        "FROM stories WHERE id = ?",
        (keep_id,),
    ).fetchone()
    assert row["first_seen"] == old.isoformat()
    assert row["updated_at"] == new.isoformat()
    assert row["n_articles"] == 2
    expected = np.array([1.0, 1.0], dtype=np.float32) / np.sqrt(2.0)
    assert np.allclose(models.blob_to_vec(row["centroid"]), expected, atol=1e-5)
    assert {
        row["story_id"]
        for row in conn.execute(
            "SELECT story_id FROM articles WHERE id IN (?, ?)",
            (keep_article, drop_article),
        )
    } == {keep_id}


def test_merge_stories_borra_el_titular_generado(conn):
    storage.sync_sources(conn, [_source()])
    old = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    new = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)
    keep_id, _ = _create_story(conn, "https://uno.example/k", "A", [1.0, 0.0], old)
    drop_id, _ = _create_story(conn, "https://uno.example/d", "B", [0.0, 1.0], new)
    with conn:
        conn.execute(
            """
            UPDATE stories
            SET gen_title = 'Titular viejo', gen_title_at = ?,
                gen_title_sources = 2, gen_title_facts = '[]',
                gen_title_tried_at = ?
            WHERE id = ?
            """,
            (old.isoformat(), old.isoformat(), keep_id),
        )

    storage.merge_stories(conn, keep_id, drop_id)

    row = conn.execute(
        """
        SELECT gen_title, gen_title_at, gen_title_sources,
               gen_title_facts, gen_title_tried_at
        FROM stories WHERE id = ?
        """,
        (keep_id,),
    ).fetchone()
    assert tuple(row) == (None, None, None, None, None)


def test_merge_stories_borra_la_nota_de_relevancia(conn):
    storage.sync_sources(conn, [_source()])
    old = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    new = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)
    keep_id, _ = _create_story(conn, "https://uno.example/k", "A", [1.0, 0.0], old)
    drop_id, _ = _create_story(conn, "https://uno.example/d", "B", [0.0, 1.0], new)
    storage.save_relevance(conn, {keep_id: 7.5}, new)

    storage.merge_stories(conn, keep_id, drop_id)

    row = conn.execute(
        "SELECT relevance, relevance_at FROM stories WHERE id = ?",
        (keep_id,),
    ).fetchone()
    assert tuple(row) == (None, None)


def test_save_relevance_guarda_en_transaccion_e_ignora_inexistente(conn):
    storage.sync_sources(conn, [_source()])
    now = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    story_id, _ = _create_story(
        conn, "https://uno.example/a", "A", [1.0, 0.0], now
    )

    storage.save_relevance(conn, {story_id: 6.5, 999: 9.0}, now)

    row = conn.execute(
        "SELECT relevance, relevance_at FROM stories WHERE id = ?",
        (story_id,),
    ).fetchone()
    assert row["relevance"] == 6.5
    assert row["relevance_at"] == now.isoformat()
    assert conn.execute(
        "SELECT COUNT(*) FROM stories WHERE id = 999"
    ).fetchone()[0] == 0


def test_merge_rejections_ordena_el_par_e_inserta_una_vez(conn):
    storage.reject_merge(conn, 9, 3)
    storage.reject_merge(conn, 3, 9)

    assert storage.merge_rejections(conn) == {(3, 9)}
    rows = conn.execute(
        "SELECT story_a, story_b, created_at FROM story_merge_rejections"
    ).fetchall()
    assert len(rows) == 1
    assert rows[0]["created_at"]


def test_reject_merge_actualiza_la_fecha_al_rechazar_de_nuevo(conn):
    first = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)
    second = datetime(2026, 12, 16, 11, 30, tzinfo=UTC)
    storage.reject_merge(conn, 9, 3, at=first)
    storage.reject_merge(conn, 3, 9, at=second)

    assert storage.merge_rejections(conn) == {(3, 9)}
    assert storage.merge_rejection_times(conn) == {(3, 9): second}
    assert conn.execute(
        "SELECT COUNT(*) FROM story_merge_rejections"
    ).fetchone()[0] == 1


def test_merge_stories_valida_ids(conn):
    storage.sync_sources(conn, [_source()])
    keep_id, _ = _create_story(
        conn,
        "https://uno.example/keep",
        "Historia A",
        [1.0, 0.0],
        datetime(2026, 11, 26, 8, 0, tzinfo=UTC),
    )

    with pytest.raises(ValueError, match="consigo misma"):
        storage.merge_stories(conn, keep_id, keep_id)
    with pytest.raises(KeyError, match="Historia 999 no existe"):
        storage.merge_stories(conn, 999, keep_id)
    with pytest.raises(KeyError, match="Historia 999 no existe"):
        storage.merge_stories(conn, keep_id, 999)


def _story_exists(conn, story_id):
    return (
        conn.execute(
            "SELECT COUNT(*) FROM stories WHERE id = ?", (story_id,)
        ).fetchone()[0]
        == 1
    )


def test_connect_crea_story_merge_rejections_en_una_base_antigua(tmp_path):
    path = tmp_path / "antigua.sqlite"
    raw = sqlite3.connect(path)
    try:
        raw.execute("PRAGMA user_version = 1")
        raw.commit()
    finally:
        raw.close()

    conn = storage.connect(path)
    try:
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert "story_merge_rejections" in tables
    finally:
        conn.close()


def test_connect_migra_una_base_sin_detail_en_digests(tmp_path):
    path = tmp_path / "antigua.sqlite"
    raw = sqlite3.connect(path)
    try:
        raw.execute(
            """
            CREATE TABLE digests (
              id INTEGER PRIMARY KEY,
              day TEXT NOT NULL UNIQUE,
              text TEXT NOT NULL,
              created_at TEXT NOT NULL
            )
            """
        )
        raw.execute(
            "INSERT INTO digests (day, text, created_at) VALUES (?, ?, ?)",
            ("2026-11-26", "Viejo", "2026-11-26T08:00:00+00:00"),
        )
        raw.execute("PRAGMA user_version = 1")
        raw.commit()
    finally:
        raw.close()

    conn = storage.connect(path)
    try:
        columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(digests)")
        }
        assert "detail" in columns
        row = conn.execute(
            "SELECT detail FROM digests WHERE day = '2026-11-26'"
        ).fetchone()
        assert row["detail"] is None
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert "front_snapshots" in tables
    finally:
        conn.close()


def test_active_session_user_ids_compara_fechas_parseadas(tmp_path):
    now = datetime(2026, 12, 4, 8, 0, tzinfo=UTC)
    conn = storage.connect(tmp_path / "sesiones.sqlite")
    try:
        expired = accounts.create_user(
            conn, "caduca", "caduca@example.com"
        )
        alive = accounts.create_user(conn, "vive", "vive@example.com")
        with conn:
            # Caducó a las 07:30 UTC, aunque su texto ISO ordena después.
            conn.execute(
                """
                INSERT INTO sessions
                  (token_hash, user_id, created_at, expires_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    "caduca",
                    expired.id,
                    "2026-12-04T00:00:00+00:00",
                    "2026-12-04T09:30:00+02:00",
                ),
            )
            # Sigue vigente a las 08:30 UTC, aunque su texto ordena antes.
            conn.execute(
                """
                INSERT INTO sessions
                  (token_hash, user_id, created_at, expires_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    "vive",
                    alive.id,
                    "2026-12-04T00:00:00+00:00",
                    "2026-12-04T06:30:00-02:00",
                ),
            )

        assert storage.active_session_user_ids(conn, now) == [alive.id]
    finally:
        conn.close()


def test_normalize_title_colapsa_comillas_y_mayusculas():
    assert storage.normalize_title("  «Hola»   MUNDO  ") == '"hola" mundo'
    assert storage.normalize_title("“Hola” mundo") == '"hola" mundo'
    assert storage.normalize_title("‘Hola’ mundo") == "'hola' mundo"


def test_article_titles_guarda_la_version_inicial_con_su_origen(conn):
    storage.sync_sources(conn, [_source()])
    now = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)

    article_id = _run_fetch(
        conn, "uno", now, [_item(url="https://uno.example/a", origin="home")]
    )[0]

    rows = conn.execute(
        "SELECT article_id, title, origin, seen_at FROM article_titles"
    ).fetchall()
    assert len(rows) == 1
    assert rows[0]["article_id"] == article_id
    assert rows[0]["origin"] == "home"
    assert rows[0]["title"] == "Titular"


def test_titular_cambiado_en_el_mismo_origen_actualiza_el_articulo(conn):
    storage.sync_sources(conn, [_source()])
    url = "https://uno.example/a"
    first = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    article_id = _run_fetch(
        conn, "uno", first, [_item(url=url, title="Titular", origin="rss")]
    )[0]

    same = datetime(2026, 11, 26, 9, 0, tzinfo=UTC)
    _run_fetch(
        conn, "uno", same, [_item(url=url, title="Titular", origin="rss")]
    )
    assert conn.execute("SELECT COUNT(*) FROM article_titles").fetchone()[0] == 1

    changed = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)
    _run_fetch(
        conn,
        "uno",
        changed,
        [_item(url=url, title="Titular nuevo", origin="rss")],
    )

    article = storage.articles_by_ids(conn, [article_id])[0]
    assert article.title == "Titular nuevo"
    versions = storage.title_versions(conn, [article_id])[article_id]
    assert [row["title"] for row in versions] == ["Titular", "Titular nuevo"]
    assert versions[-1]["seen_at"] == changed


def test_titular_de_otra_via_no_cambia_el_del_articulo(conn):
    storage.sync_sources(conn, [_source()])
    url = "https://uno.example/a"
    first = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    article_id = _run_fetch(
        conn, "uno", first, [_item(url=url, title="Titular casa", origin="home")]
    )[0]

    second = datetime(2026, 11, 26, 9, 0, tzinfo=UTC)
    _run_fetch(
        conn, "uno", second, [_item(url=url, title="Titular RSS", origin="rss")]
    )
    article = storage.articles_by_ids(conn, [article_id])[0]
    assert article.title == "Titular casa"
    versions = storage.title_versions(conn, [article_id])[article_id]
    assert [row["title"] for row in versions] == ["Titular casa"]

    third = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)
    _run_fetch(
        conn,
        "uno",
        third,
        [_item(url=url, title="Titular RSS 2", origin="rss")],
    )
    article = storage.articles_by_ids(conn, [article_id])[0]
    assert article.title == "Titular casa"
    versions = storage.title_versions(conn, [article_id])[article_id]
    assert [row["title"] for row in versions] == ["Titular casa"]


def test_articulo_antiguo_sin_historial_estrena_version_inicial(conn):
    storage.sync_sources(conn, [_source()])
    url = "https://uno.example/a"
    first = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    article_id = _run_fetch(conn, "uno", first, [_item(url=url)])[0]
    conn.execute("DELETE FROM article_titles")

    second = datetime(2026, 11, 26, 9, 0, tzinfo=UTC)
    _run_fetch(conn, "uno", second, [_item(url=url, title="Titular")])
    versions = storage.title_versions(conn, [article_id])[article_id]
    assert len(versions) == 1

    third = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)
    _run_fetch(conn, "uno", third, [_item(url=url, title="Titular nuevo")])
    assert (
        storage.articles_by_ids(conn, [article_id])[0].title == "Titular nuevo"
    )


def test_title_versions_va_en_bloque_y_solo_del_origen_inicial(conn):
    storage.sync_sources(conn, [_source()])
    first = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    ids = _run_fetch(
        conn,
        "uno",
        first,
        [
            _item(url="https://uno.example/a", title="A"),
            _item(url="https://uno.example/b", title="B"),
        ],
    )

    assert storage.title_versions(conn, ids) == {
        ids[0]: [{"title": "A", "seen_at": first}],
        ids[1]: [{"title": "B", "seen_at": first}],
    }
    assert storage.title_versions(conn, []) == {}


def test_update_source_guarda_ideologia_y_la_puede_borrar(conn):
    storage.sync_sources(conn, [_source()])

    assert storage.update_source(
        conn, "uno", None, None, ideology="derecha"
    ).ideology == "derecha"
    assert storage.update_source(
        conn, "uno", None, None, ideology=None
    ).ideology is None


def test_connect_migra_una_base_sin_ideologia_ni_historial_de_titulares(tmp_path):
    path = tmp_path / "antigua-ideologia.sqlite"
    raw = sqlite3.connect(path)
    try:
        raw.execute(
            """
            CREATE TABLE sources (
              id TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL,
              home_url TEXT NOT NULL, rss_urls TEXT NOT NULL,
              scrape_home INTEGER NOT NULL, selector TEXT,
              enabled INTEGER NOT NULL DEFAULT 1, cadence_min INTEGER,
              origin TEXT NOT NULL DEFAULT 'config',
              removed INTEGER NOT NULL DEFAULT 0,
              proxy_mode TEXT NOT NULL DEFAULT 'auto'
            )
            """
        )
        raw.execute(
            "INSERT INTO sources (id, name, category, home_url, rss_urls, scrape_home)"
            " VALUES ('medio', 'Medio', 'general', 'https://m.example', '[]', 1)"
        )
        raw.execute("PRAGMA user_version = 1")
        raw.commit()
    finally:
        raw.close()

    conn = storage.connect(path)
    try:
        columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(sources)")
        }
        assert "ideology" in columns
        assert "wp_json_urls" in columns
        row = conn.execute(
            "SELECT ideology FROM sources WHERE id = 'medio'"
        ).fetchone()
        assert row["ideology"] is None
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert "article_titles" in tables
    finally:
        conn.close()


def test_connect_migra_relevance_sin_perder_datos_de_una_base_vieja(tmp_path):
    path = tmp_path / "antigua-relevance.sqlite"
    raw = sqlite3.connect(path)
    try:
        raw.execute(
            """
            CREATE TABLE stories (
              id INTEGER PRIMARY KEY,
              title TEXT NOT NULL,
              centroid BLOB NOT NULL,
              n_articles INTEGER NOT NULL,
              first_seen TEXT NOT NULL,
              updated_at TEXT NOT NULL,
              gen_title TEXT,
              gen_title_at TEXT,
              gen_title_sources INTEGER,
              gen_title_facts TEXT,
              gen_title_tried_at TEXT
            )
            """
        )
        raw.execute(
            "INSERT INTO stories (id, title, centroid, n_articles, "
            "first_seen, updated_at) VALUES (1, 'Vieja', ?, 1, ?, ?)",
            (
                models.vec_to_blob(np.array([1.0, 0.0], dtype=np.float32)),
                "2026-11-26T08:00:00+00:00",
                "2026-11-26T08:00:00+00:00",
            ),
        )
        raw.execute("PRAGMA user_version = 1")
        raw.commit()
    finally:
        raw.close()

    conn = storage.connect(path)
    try:
        columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(stories)")
        }
        assert {"relevance", "relevance_at"} <= columns
        row = conn.execute(
            "SELECT title, n_articles, relevance, relevance_at "
            "FROM stories WHERE id = 1"
        ).fetchone()
        assert row["title"] == "Vieja"
        assert row["n_articles"] == 1
        assert row["relevance"] is None
        assert row["relevance_at"] is None
    finally:
        conn.close()


def test_connect_migra_closed_at_sin_perder_datos_de_una_base_vieja(tmp_path):
    path = tmp_path / "antigua-closed.sqlite"
    raw = sqlite3.connect(path)
    try:
        raw.execute(
            """
            CREATE TABLE stories (
              id INTEGER PRIMARY KEY,
              title TEXT NOT NULL,
              centroid BLOB NOT NULL,
              n_articles INTEGER NOT NULL,
              first_seen TEXT NOT NULL,
              updated_at TEXT NOT NULL,
              relevance REAL,
              relevance_at TEXT
            )
            """
        )
        raw.execute(
            "INSERT INTO stories (id, title, centroid, n_articles, "
            "first_seen, updated_at) VALUES (1, 'Vieja', ?, 3, ?, ?)",
            (
                models.vec_to_blob(np.array([1.0, 0.0], dtype=np.float32)),
                "2026-11-26T08:00:00+00:00",
                "2026-11-26T08:00:00+00:00",
            ),
        )
        raw.execute("PRAGMA user_version = 1")
        raw.commit()
    finally:
        raw.close()

    conn = storage.connect(path)
    try:
        columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(stories)")
        }
        assert "closed_at" in columns
        row = conn.execute(
            "SELECT title, n_articles, closed_at FROM stories WHERE id = 1"
        ).fetchone()
        assert row["title"] == "Vieja"
        assert row["n_articles"] == 3
        assert row["closed_at"] is None
    finally:
        conn.close()


def test_recent_members_filtra_viejas_y_cerradas_y_ordena(conn):
    storage.sync_sources(conn, [_source()])
    now = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)
    old_id = _run_fetch(
        conn, "uno", now - timedelta(hours=49), [_item(url="https://uno.example/vieja")]
    )[0]
    closed_id = _run_fetch(
        conn, "uno", now - timedelta(hours=2), [_item(url="https://uno.example/cerrada")]
    )[0]
    first_id = _run_fetch(
        conn, "uno", now - timedelta(hours=1), [_item(url="https://uno.example/primera")]
    )[0]
    second_id = _run_fetch(
        conn, "uno", now - timedelta(minutes=30), [_item(url="https://uno.example/segunda")]
    )[0]
    storage.save_enrichment(
        conn,
        [
            _enrich(old_id, [1.0, 0.0]),
            _enrich(closed_id, [0.0, 1.0]),
            _enrich(first_id, [1.0, 0.0]),
            _enrich(second_id, [0.0, 1.0]),
        ],
    )
    old_story = storage.create_story(
        conn, storage.articles_by_ids(conn, [old_id])[0]
    )
    closed_story = storage.create_story(
        conn, storage.articles_by_ids(conn, [closed_id])[0]
    )
    first_story = storage.create_story(
        conn, storage.articles_by_ids(conn, [first_id])[0]
    )
    storage.assign_story(conn, second_id, first_story)
    storage.close_stories(conn, [closed_story], now)

    members = storage.recent_members(conn, now - timedelta(hours=48))

    assert [member.article_id for member in members] == [first_id, second_id]
    assert [member.story_id for member in members] == [first_story, first_story]
    assert members[0].title == "Titular"
    assert members[0].topic == "sociedad"
    assert np.allclose(members[0].embedding, [1.0, 0.0])
    assert old_story != first_story


def test_el_credito_acompana_siempre_a_su_imagen(conn):
    storage.sync_sources(conn, [_source()])
    now = datetime(2026, 12, 23, 8, 0, tzinfo=UTC)
    article_id = _run_fetch(
        conn, "uno", now, [_item(url="https://uno.example/foto")]
    )[0]

    def saved():
        article = storage.articles_by_ids(conn, [article_id])[0]
        return article.image, article.image_credit

    first, second = "https://img.example/a.jpg", "https://img.example/b.jpg"
    storage.set_page_meta(conn, article_id, None, first, "EFE")
    assert saved() == (first, "EFE")
    storage.set_page_meta(conn, article_id, None, None)
    assert saved() == (first, "EFE")
    storage.set_page_meta(conn, article_id, None, second)
    assert saved() == (second, None)


def test_unplaced_sources_son_los_que_no_tienen_puesto(tmp_path):
    conn = storage.connect(tmp_path / "puestos.db")
    now = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
    storage.sync_sources(
        conn,
        [
            models.SourceDef(
                id=name, name=name, category="general",
                home_url=f"https://{name}.example", rss_urls=(),
                scrape_home=True, selector=None,
            )
            for name in ("portada", "rss", "nueva")
        ],
    )
    for name, position in (("portada", 3), ("rss", None)):
        item = models.RawItem(
            source_id=name, url=f"https://{name}.example/a", title="Titular",
            summary=None, section=None, image=None, published_at=None,
            position=position, heading_level=None,
        )
        storage.record_fetch(
            conn, name, models.FetchOutcome(ok=True, error=None, items=(item,)), now
        )
    # «nueva» no se ha recogido nunca: no hay nada que decir de ella.
    assert storage.unplaced_sources(conn) == {"rss"}
    conn.close()


def test_connect_migra_giro_y_story_movement_sin_perder_datos(tmp_path):
    path = tmp_path / "antigua-giro.sqlite"
    raw = sqlite3.connect(path)
    try:
        raw.execute(
            """
            CREATE TABLE stories (
              id INTEGER PRIMARY KEY,
              title TEXT NOT NULL,
              centroid BLOB NOT NULL,
              n_articles INTEGER NOT NULL,
              first_seen TEXT NOT NULL,
              updated_at TEXT NOT NULL
            )
            """
        )
        raw.execute(
            """
            CREATE TABLE story_redactions (
              story_id INTEGER PRIMARY KEY REFERENCES stories(id)
                ON DELETE CASCADE,
              state TEXT NOT NULL,
              headline TEXT,
              standfirst TEXT,
              paragraphs_json TEXT,
              model TEXT,
              prompt_hash TEXT NOT NULL,
              input_hash TEXT NOT NULL,
              warnings_json TEXT NOT NULL,
              created_at TEXT,
              updated_at TEXT NOT NULL,
              tried_at TEXT,
              error TEXT,
              source_count INTEGER NOT NULL DEFAULT 0,
              lead_source_id TEXT NOT NULL DEFAULT '',
              sources_json TEXT NOT NULL DEFAULT '[]'
            )
            """
        )
        raw.execute(
            "INSERT INTO stories (id, title, centroid, n_articles, "
            "first_seen, updated_at) VALUES (1, 'Vieja', ?, 2, ?, ?)",
            (
                models.vec_to_blob(np.array([1.0, 0.0], dtype=np.float32)),
                "2026-12-26T08:00:00+00:00",
                "2026-12-26T08:00:00+00:00",
            ),
        )
        raw.execute(
            "INSERT INTO story_redactions (story_id, state, headline, "
            "standfirst, paragraphs_json, prompt_hash, input_hash, "
            "warnings_json, updated_at) VALUES (1, 'lista', 'Titular', "
            "'Entradilla', '[\"Párrafo\"]', 'p', 'i', '[]', "
            "'2026-12-26T09:00:00+00:00')"
        )
        raw.execute("PRAGMA user_version = 1")
        raw.commit()
    finally:
        raw.close()

    conn = storage.connect(path)
    try:
        columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(story_redactions)")
        }
        assert {"turn_text", "turn_at"} <= columns
        saved = storage.story_redaction(conn, 1)
        assert saved.headline == "Titular"
        assert saved.paragraphs == ("Párrafo",)
        assert saved.turn_text is None
        assert saved.turn_at is None
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert "story_movement" in tables
        movement_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(story_movement)")
        }
        assert movement_columns == {"story_id", "at", "fronts"}
        conn.execute(
            "INSERT INTO story_movement (story_id, at, fronts) "
            "VALUES (1, '2026-12-26T10:00:00+00:00', 3)"
        )
        conn.commit()
        assert conn.execute(
            "SELECT fronts FROM story_movement WHERE story_id = 1"
        ).fetchone()["fronts"] == 3
    finally:
        conn.close()
