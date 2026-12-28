"""Pruebas de la sección de opinión, sin red ni IA."""

from types import SimpleNamespace
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from laredaccion import models, opinion, storage
from laredaccion.config import Settings

UTC = timezone.utc
NOW = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)


def _article(
    *,
    kind=None,
    url="https://medio.example/noticia",
    section=None,
    source_id="medio",
):
    return models.Article(
        id=1,
        source_id=source_id,
        url=url,
        title="Titular",
        summary=None,
        section=section,
        image=None,
        published_at=None,
        first_seen=NOW,
        last_seen=NOW,
        topic=None,
        subtopic=None,
        entities=(),
        kind=kind,
        scope=None,
        embedding=None,
        story_id=None,
    )


def _source(source_id, name=None):
    return models.SourceDef(
        id=source_id,
        name=name or source_id.title(),
        category="general",
        home_url=f"https://{source_id}.example",
        rss_urls=(),
        scrape_home=True,
        selector=None,
    )


def _seed(
    conn,
    source_id,
    key,
    seen,
    *,
    kind="opinion",
    url=None,
    section=None,
    position=None,
    embedding=None,
):
    item = models.RawItem(
        source_id=source_id,
        url=url or f"https://{source_id}.example/{key}",
        title=f"Titular {key}",
        summary=None,
        section=section,
        image=None,
        published_at=None,
        position=position,
        heading_level=None,
    )
    ids = storage.record_fetch(
        conn,
        source_id,
        models.FetchOutcome(ok=True, error=None, items=(item,)),
        seen,
    )
    storage.save_enrichment(
        conn,
        [
            models.Enrichment(
                article_id=ids[0],
                topic="sociedad",
                subtopic=None,
                entities=(),
                kind=kind,
                scope="espana",
                embedding=(
                    embedding
                    if embedding is not None
                    else np.array([1.0, 0.0], dtype=np.float32)
                ),
            )
        ],
    )
    return storage.articles_by_ids(conn, [ids[0]])[0]


@pytest.fixture
def conn(tmp_path):
    connection = storage.connect(tmp_path / "laredaccion.sqlite")
    try:
        yield connection
    finally:
        connection.close()


# --- is_opinion -----------------------------------------------------------


def test_is_opinion_por_kind_por_url_y_por_seccion_con_tilde():
    assert opinion.is_opinion(_article(kind="opinion"))
    assert opinion.is_opinion(
        _article(url="https://medio.example/opinion/firma")
    )
    assert opinion.is_opinion(_article(section="Opinión"))
    assert opinion.is_opinion(_article(section="opinión"))


def test_is_opinion_rechaza_otros_temas_y_secciones():
    assert not opinion.is_opinion(_article(section="Deportes"))
    assert not opinion.is_opinion(_article(section=None))
    assert not opinion.is_opinion(
        _article(url="https://medio.example/opiniones/firma")
    )


# --- opinion_candidates ---------------------------------------------------


def test_opinion_candidates_filtra_ventana_y_medios_desactivados(conn):
    storage.sync_sources(conn, [_source("activo"), _source("apagado")])
    reciente = _seed(conn, "activo", 1, NOW)
    antigua = _seed(conn, "activo", 2, NOW - timedelta(hours=72))
    apagada = _seed(conn, "apagado", 3, NOW)
    no_opinion = _seed(
        conn, "activo", 4, NOW, kind="noticia", section="Deportes"
    )
    storage.update_source(conn, "apagado", False, None)

    candidates = storage.opinion_candidates(
        conn, NOW - timedelta(hours=48)
    )
    ids = [article.id for article, _ in candidates]

    assert reciente.id in ids
    assert antigua.id not in ids
    assert apagada.id not in ids
    assert no_opinion.id not in ids


def test_opinion_candidates_devuelve_la_mejor_posicion_de_la_ventana(conn):
    storage.sync_sources(conn, [_source("medio")])
    article = _seed(conn, "medio", 1, NOW - timedelta(hours=2), position=8)
    storage.record_fetch(
        conn,
        "medio",
        models.FetchOutcome(
            ok=True,
            error=None,
            items=(
                models.RawItem(
                    source_id="medio",
                    url=article.url,
                    title="Titular repetido",
                    summary=None,
                    section=None,
                    image=None,
                    published_at=None,
                    position=2,
                    heading_level=None,
                ),
            ),
        ),
        NOW,
    )

    candidates = storage.opinion_candidates(
        conn, NOW - timedelta(hours=48)
    )

    assert len(candidates) == 1
    assert candidates[0][0].id == article.id
    assert candidates[0][1] == 2


def test_opinion_candidates_sin_aparicion_devuelve_posicion_none(conn):
    storage.sync_sources(conn, [_source("medio")])
    article = _seed(conn, "medio", 1, NOW, position=None)

    candidates = storage.opinion_candidates(
        conn, NOW - timedelta(hours=48)
    )

    assert len(candidates) == 1
    assert candidates[0][0].id == article.id
    assert candidates[0][1] is None


# --- build_opinion --------------------------------------------------------


def test_build_opinion_premia_salir_en_la_portada_del_medio(conn):
    storage.sync_sources(conn, [_source("portada"), _source("rss")])
    en_portada = _seed(conn, "portada", 1, NOW, position=0)
    solo_rss = _seed(conn, "rss", 2, NOW, position=None)

    items = opinion.build_opinion(conn, Settings(), NOW, 10)
    by_id = {item.article.id: item for item in items}

    assert by_id[en_portada.id].position == 0
    assert by_id[solo_rss.id].position is None
    assert by_id[en_portada.id].score > by_id[solo_rss.id].score
    assert [item.article.id for item in items] == [
        en_portada.id,
        solo_rss.id,
    ]


def test_build_opinion_actualidad_premia_el_articulo_pegado_a_la_portada(
    conn,
):
    storage.sync_sources(
        conn, [_source("general"), _source("cerca"), _source("lejos")]
    )
    principal = _seed(
        conn,
        "general",
        1,
        NOW,
        kind="noticia",
        position=0,
        embedding=np.array([1.0, 0.0], dtype=np.float32),
    )
    storage.create_story(conn, principal)
    cerca = _seed(
        conn,
        "cerca",
        2,
        NOW,
        position=None,
        embedding=np.array([1.0, 0.0], dtype=np.float32),
    )
    lejos = _seed(
        conn,
        "lejos",
        3,
        NOW,
        position=None,
        embedding=np.array([0.0, 1.0], dtype=np.float32),
    )

    items = opinion.build_opinion(conn, Settings(), NOW, 10)
    by_id = {item.article.id: item for item in items}

    assert by_id[cerca.id].score > by_id[lejos.id].score
    assert by_id[lejos.id].score == pytest.approx(0.0)


def test_build_opinion_actualidad_intermedia_y_suelo(conn):
    storage.sync_sources(
        conn, [_source("general"), _source("intermedia"), _source("baja")]
    )
    principal = _seed(
        conn,
        "general",
        1,
        NOW,
        kind="noticia",
        position=0,
        embedding=np.array([1.0, 0.0], dtype=np.float32),
    )
    storage.create_story(conn, principal)
    intermedia = _seed(
        conn,
        "intermedia",
        2,
        NOW,
        position=None,
        embedding=np.array([0.6, 0.8], dtype=np.float32),
    )
    baja = _seed(
        conn,
        "baja",
        3,
        NOW,
        position=None,
        embedding=np.array([0.3, np.sqrt(0.91)], dtype=np.float32),
    )

    items = opinion.build_opinion(conn, Settings(), NOW, 10)
    by_id = {item.article.id: item for item in items}

    # Coseno 0,6: actualidad = (0,6 - 0,45) / (0,75 - 0,45) = 0,5.
    # Sin portada, score = frescura * 0,5 * actualidad = 0,25.
    assert by_id[intermedia.id].score == pytest.approx(0.25)
    # Coseno 0,3: por debajo del suelo, actualidad 0 y score 0.
    assert by_id[baja.id].score == pytest.approx(0.0)


def test_build_opinion_la_nota_de_la_historia_pesa_en_la_actualidad(conn):
    storage.sync_sources(
        conn,
        [
            _source("principal"),
            _source("secundaria"),
            _source("op-principal"),
            _source("op-secundaria"),
        ],
    )
    principal = _seed(
        conn,
        "principal",
        1,
        NOW,
        kind="noticia",
        position=0,
        embedding=np.array([1.0, 0.0], dtype=np.float32),
    )
    storage.create_story(conn, principal)
    secundaria = _seed(
        conn,
        "secundaria",
        2,
        NOW - timedelta(hours=18),
        kind="noticia",
        position=0,
        embedding=np.array([0.0, 1.0], dtype=np.float32),
    )
    storage.create_story(conn, secundaria)
    pegado_principal = _seed(
        conn,
        "op-principal",
        3,
        NOW,
        position=None,
        embedding=np.array([1.0, 0.0], dtype=np.float32),
    )
    pegado_secundaria = _seed(
        conn,
        "op-secundaria",
        4,
        NOW,
        position=None,
        embedding=np.array([0.0, 1.0], dtype=np.float32),
    )

    items = opinion.build_opinion(conn, Settings(), NOW, 10)
    by_id = {item.article.id: item for item in items}

    assert (
        by_id[pegado_principal.id].score
        > by_id[pegado_secundaria.id].score
    )


def test_build_opinion_respeta_el_tope_por_medio(conn):
    storage.sync_sources(conn, [_source("a"), _source("b")])
    a1 = _seed(conn, "a", 1, NOW)
    _seed(conn, "a", 2, NOW - timedelta(hours=1))
    _seed(conn, "a", 3, NOW - timedelta(hours=2))
    _seed(conn, "b", 1, NOW - timedelta(hours=3))
    settings = Settings(opinion_per_source_max=1)

    items = opinion.build_opinion(conn, settings, NOW, 10)

    assert [item.article.source_id for item in items] == ["a", "b"]
    assert items[0].article.id == a1.id


def test_build_opinion_desempata_por_el_first_seen_mas_reciente(conn):
    storage.sync_sources(conn, [_source("a"), _source("b")])
    nuevo = _seed(conn, "a", 1, NOW, position=10)
    viejo = _seed(conn, "b", 2, NOW - timedelta(hours=48), position=0)
    settings = Settings(
        half_lives_h={"opinion": 48, "otros": 24}
    )

    items = opinion.build_opinion(conn, settings, NOW, 10)

    assert [item.article.id for item in items] == [nuevo.id, viejo.id]
    assert items[0].score == pytest.approx(items[1].score)


def test_build_opinion_corta_en_el_limite(conn):
    storage.sync_sources(
        conn, [_source("a"), _source("b"), _source("c")]
    )
    _seed(conn, "a", 1, NOW)
    _seed(conn, "b", 1, NOW - timedelta(hours=1))
    _seed(conn, "c", 1, NOW - timedelta(hours=2))

    items = opinion.build_opinion(conn, Settings(), NOW, 2)

    assert len(items) == 2
    assert [item.article.source_id for item in items] == ["a", "b"]


def test_build_opinion_no_repite_el_mismo_titular_del_mismo_medio(conn):
    storage.sync_sources(conn, [_source("a"), _source("b")])
    primero = _seed(conn, "a", 1, NOW, url="https://a.example/editorial-1")
    _seed(conn, "a", 1, NOW - timedelta(hours=1), url="https://a.example/editorial-2")
    otro_medio = _seed(conn, "b", 1, NOW - timedelta(hours=2))

    items = opinion.build_opinion(conn, Settings(), NOW, 10)

    assert [item.article.id for item in items] == [primero.id, otro_medio.id]


def test_la_actualidad_se_mide_contra_la_nota_mas_alta_de_portada(conn, monkeypatch):
    """La primera de Portada puede no ser la de más nota (mezcla internacional)."""
    bundle = SimpleNamespace(
        articles=[SimpleNamespace(embedding=np.asarray([1.0, 0.0], dtype=np.float32))]
    )
    stories = [SimpleNamespace(bundle=bundle, score=score) for score in (1.0, 2.0)]
    monkeypatch.setattr(opinion.ranker, "build_feed", lambda *_a, **_k: stories)

    context = opinion._actuality_context(conn, Settings(), NOW)

    assert [note for _centroid, note in context] == [0.5, 1.0]
