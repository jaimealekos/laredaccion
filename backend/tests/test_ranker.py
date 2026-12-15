"""Pruebas del módulo de puntuación y montaje del feed, sin red."""

import math
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from laredaccion import accounts, interest, models, ranker, storage, userdata
from laredaccion.config import RankWeights, Settings

UTC = timezone.utc
NOW = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)


def _article(
    article_id=1,
    source_id="uno",
    title="Titular",
    *,
    topic=None,
    kind=None,
    embedding=None,
    first_seen=None,
):
    seen = first_seen or NOW
    return models.Article(
        id=article_id,
        source_id=source_id,
        url=f"https://{source_id}.example/{article_id}",
        title=title,
        summary=None,
        section=None,
        image=None,
        published_at=None,
        first_seen=seen,
        last_seen=seen,
        topic=topic,
        subtopic=None,
        entities=(),
        kind=kind,
        scope=None,
        embedding=embedding,
        story_id=None,
    )


def _appearance(article_id, source_id, position):
    return models.Appearance(
        article_id=article_id,
        source_id=source_id,
        position=position,
        heading_level=None,
    )


def _bundle(
    bundle_id=1,
    *,
    articles,
    appearances=(),
    source_names=None,
    first_seen=None,
    updated_at=None,
    title="Historia",
):
    return models.StoryBundle(
        id=bundle_id,
        title=title,
        first_seen=first_seen or NOW,
        updated_at=updated_at or NOW,
        articles=tuple(articles),
        appearances=tuple(appearances),
        source_names=dict(source_names or {}),
    )


def _profile(weights):
    return models.InterestProfile(
        weights=weights,
        vector=None,
        text_hash="",
        text_vector=None,
        updated_at=NOW,
    )


# --- editorial_score -----------------------------------------------------


def test_editorial_score_una_fuente_sin_posicion():
    bundle = _bundle(articles=[_article(1)])

    assert ranker.editorial_score(bundle) == pytest.approx(
        0.4 / 7, abs=1e-9
    )


def test_editorial_score_cuatro_fuentes_con_apertura():
    articles = [_article(index, f"f{index}") for index in range(1, 5)]
    appearances = [
        _appearance(index, f"f{index}", 0) for index in range(1, 5)
    ]
    bundle = _bundle(articles=articles, appearances=appearances)

    expected = 0.6 * (1 - math.exp(-1)) + 0.4
    assert ranker.editorial_score(bundle) == pytest.approx(
        expected, abs=1e-9
    )


def test_editorial_mas_fuentes_mayor_a_igual_posicion():
    one = _bundle(
        articles=[_article(1, "a")],
        appearances=[_appearance(1, "a", 5)],
    )
    two = _bundle(
        articles=[_article(1, "a"), _article(2, "b")],
        appearances=[_appearance(1, "a", 5), _appearance(2, "b", 5)],
    )

    assert ranker.editorial_score(two) > ranker.editorial_score(one)


def test_editorial_toma_la_menor_posicion_de_las_apariencias():
    first = _bundle(
        articles=[_article(1, "a"), _article(2, "b")],
        appearances=[_appearance(1, "a", 0), _appearance(2, "b", 50)],
    )
    second = _bundle(
        articles=[_article(3, "c"), _article(4, "d")],
        appearances=[_appearance(3, "c", 10), _appearance(4, "d", 20)],
    )

    assert ranker.editorial_score(first) > ranker.editorial_score(second)


# --- freshness_score -----------------------------------------------------


def test_freshness_noticia_de_18_horas_y_de_0_horas():
    half_lives = Settings().half_lives_h
    fresh = _bundle(articles=[_article(1, kind="noticia")])
    old = _bundle(
        articles=[_article(1, kind="noticia")],
        first_seen=NOW - timedelta(hours=18),
    )

    assert ranker.freshness_score(fresh, NOW, half_lives) == pytest.approx(
        1.0
    )
    assert ranker.freshness_score(old, NOW, half_lives) == pytest.approx(
        0.5
    )


def test_freshness_sin_otros_lanza_value_error():
    bundle = _bundle(articles=[_article(1, kind="noticia")])

    with pytest.raises(ValueError, match="otros"):
        ranker.freshness_score(bundle, NOW, {"noticia": 18})


def test_freshness_usa_el_kind_mas_frecuente_y_el_primero_en_empate():
    half_lives = Settings().half_lives_h
    majority = _bundle(
        articles=[
            _article(1, kind="analisis"),
            _article(2, kind="noticia"),
            _article(3, kind="noticia"),
        ],
        first_seen=NOW - timedelta(hours=18),
    )
    tie = _bundle(
        articles=[
            _article(1, kind="analisis"),
            _article(2, kind="noticia"),
        ],
        first_seen=NOW - timedelta(hours=18),
    )

    assert ranker.freshness_score(
        majority, NOW, half_lives
    ) == pytest.approx(0.5)
    assert ranker.freshness_score(tie, NOW, half_lives) == pytest.approx(
        0.5 ** (18 / 48)
    )


# --- rank ----------------------------------------------------------------


def test_rank_sin_interes_ignora_perfil_y_conserva_peso_total():
    settings = Settings(
        weights=RankWeights(interest=0.5, editorial=0.3, freshness=0.2)
    )
    profile = _profile({"topic:tecnologia": 1.0})
    vector = np.array([1.0, 0.0], dtype=np.float32)
    tech = _bundle(
        bundle_id=1,
        articles=[_article(1, topic="tecnologia", embedding=vector)],
    )
    sports = _bundle(
        bundle_id=2,
        articles=[_article(2, topic="deportes", embedding=vector)],
    )

    without_profile = ranker.rank(
        [sports, tech], None, settings, NOW, use_interest=False
    )
    with_profile = ranker.rank(
        [sports, tech], profile, settings, NOW, use_interest=False
    )

    assert [item.bundle.id for item in without_profile] == [
        item.bundle.id for item in with_profile
    ]

    single = _bundle(articles=[_article(3)])
    ranked = ranker.rank(
        [single], profile, settings, NOW, use_interest=False
    )[0]
    expected = 0.6 * (0.4 / 7) + 0.4 * 1.0
    assert ranked.score == pytest.approx(expected)


def test_rank_sin_interes_reescala_pesos_que_no_suman_uno():
    settings = Settings(
        weights=RankWeights(interest=0.4, editorial=0.3, freshness=0.2)
    )
    bundle = _bundle(
        articles=[_article(1, "uno")],
        appearances=[_appearance(1, "uno", 0)],
    )
    editorial = ranker.editorial_score(bundle)
    freshness = ranker.freshness_score(bundle, NOW, settings.half_lives_h)
    factor = (0.4 + 0.3 + 0.2) / (0.3 + 0.2)

    ranked = ranker.rank(
        [bundle], None, settings, NOW, use_interest=False
    )[0]
    expected = (0.3 * factor) * editorial + (0.2 * factor) * freshness

    assert ranked.score == pytest.approx(expected)


def test_rank_con_interes_premia_el_tema_del_perfil():
    settings = Settings()
    profile = _profile({"topic:tecnologia": 1.0})
    vector = np.array([1.0, 0.0], dtype=np.float32)
    tech = _bundle(
        bundle_id=1,
        articles=[_article(1, topic="tecnologia", embedding=vector)],
    )
    sports = _bundle(
        bundle_id=2,
        articles=[_article(2, topic="deportes", embedding=vector)],
    )

    ranked = ranker.rank(
        [sports, tech], profile, settings, NOW, use_interest=True
    )
    assert [item.bundle.id for item in ranked] == [tech.id, sports.id]


def test_rank_explicacion_de_interes_usa_la_nota_del_articulo():
    settings = Settings()
    profile = _profile({"topic:tecnologia": 1.0})
    vector = np.array([1.0, 0.0], dtype=np.float32)
    article = _article(1, topic="tecnologia", embedding=vector)
    bundle = _bundle(articles=[article])
    score, _ = interest.interest_score(article, profile, settings.interest)

    ranked = ranker.rank(
        [bundle], profile, settings, NOW, use_interest=True
    )[0]
    values = dict(ranked.explanation)

    assert "tema: tecnología" in values
    assert values["tema: tecnología"] == pytest.approx(
        settings.weights.interest * score
    )


def test_rank_sin_interes_no_explica_etiquetas_de_interes():
    settings = Settings()
    profile = _profile({"topic:tecnologia": 1.0})
    vector = np.array([1.0, 0.0], dtype=np.float32)
    bundle = _bundle(
        articles=[_article(1, topic="tecnologia", embedding=vector)]
    )

    without_profile = ranker.rank(
        [bundle], None, settings, NOW, use_interest=False
    )[0]
    with_profile = ranker.rank(
        [bundle], profile, settings, NOW, use_interest=False
    )[0]

    assert with_profile.score == pytest.approx(without_profile.score)
    interest_prefixes = (
        "tema:",
        "tipo:",
        "ámbito:",
        "medio:",
        "sobre:",
        "parecido",
    )
    assert not any(
        label.startswith(interest_prefixes)
        for label, _ in with_profile.explanation
    )


def test_rank_explicacion_incluye_en_cuatro_portadas():
    articles = [_article(index, f"f{index}") for index in range(1, 5)]
    appearances = [
        _appearance(index, f"f{index}", 10) for index in range(1, 5)
    ]
    bundle = _bundle(articles=articles, appearances=appearances)

    ranked = ranker.rank([bundle], None, Settings(), NOW, True)[0]
    labels = [label for label, _ in ranked.explanation]

    assert "en 4 portadas" in labels


def test_rank_explicacion_abre_medio_y_reciente():
    bundle = _bundle(
        articles=[_article(1, "uno")],
        appearances=[_appearance(1, "uno", 0)],
        source_names={"uno": "Diario Uno"},
    )

    ranked = ranker.rank([bundle], None, Settings(), NOW, True)[0]
    labels = [label for label, _ in ranked.explanation]
    contributions = [abs(value) for _, value in ranked.explanation]

    assert "abre Diario Uno" in labels
    assert "reciente" in labels
    assert contributions == sorted(contributions, reverse=True)
    assert len(ranked.explanation) <= 5


def test_rank_ordena_por_score_y_desempata_por_updated_at():
    rich = _bundle(
        bundle_id=1,
        articles=[_article(index, f"f{index}") for index in range(1, 5)],
        appearances=[
            _appearance(index, f"f{index}", 0) for index in range(1, 5)
        ],
    )
    poor = _bundle(bundle_id=2, articles=[_article(5)])

    ranked = ranker.rank([poor, rich], None, Settings(), NOW, False)
    assert [item.bundle.id for item in ranked] == [1, 2]

    old = _bundle(
        bundle_id=3,
        articles=[_article(6)],
        updated_at=NOW - timedelta(hours=1),
    )
    new = _bundle(bundle_id=4, articles=[_article(7)], updated_at=NOW)
    ranked = ranker.rank([old, new], None, Settings(), NOW, False)
    assert [item.bundle.id for item in ranked] == [4, 3]


# --- build_feed y story_view --------------------------------------------


def _source(source_id, name, category):
    return models.SourceDef(
        id=source_id,
        name=name,
        category=category,
        home_url=f"https://{source_id}.example",
        rss_urls=(),
        scrape_home=False,
        selector=None,
    )


def _raw(source_id, key, title, position):
    return models.RawItem(
        source_id=source_id,
        url=f"https://{source_id}.example/{key}",
        title=title,
        summary=None,
        section=None,
        image=None,
        published_at=None,
        position=position,
        heading_level=None,
    )


def _database(tmp_path):
    conn = storage.connect(tmp_path / "laredaccion.sqlite")
    storage.sync_sources(
        conn,
        [
            _source("gen", "General Uno", "general"),
            _source("dep", "Deportes Uno", "deportes"),
        ],
    )
    return conn


def _seed_story(
    conn,
    source_id,
    key,
    title,
    seen,
    *,
    topic="sociedad",
    kind="noticia",
    position=0,
):
    ids = storage.record_fetch(
        conn,
        source_id,
        models.FetchOutcome(
            ok=True,
            error=None,
            items=(_raw(source_id, key, title, position),),
        ),
        seen,
    )
    article = storage.articles_by_ids(conn, ids)[0]
    storage.save_enrichment(
        conn,
        [
            models.Enrichment(
                article_id=article.id,
                topic=topic,
                subtopic=None,
                entities=(),
                kind=kind,
                scope="espana",
                embedding=np.array([1.0, 0.0], dtype=np.float32),
            )
        ],
    )
    enriched = storage.articles_by_ids(conn, [article.id])[0]
    return storage.create_story(conn, enriched)


def test_build_feed_general_y_deportes_filtran_por_categoria(tmp_path):
    conn = _database(tmp_path)
    try:
        general_id = _seed_story(
            conn, "gen", 1, "Historia general", NOW
        )
        sports_id = _seed_story(
            conn,
            "dep",
            2,
            "Historia deportiva",
            NOW,
            topic="deportes",
            kind="deportes",
        )

        general_feed = ranker.build_feed(
            conn, Settings(), "general", NOW, 10, 0
        )
        sports_feed = ranker.build_feed(
            conn, Settings(), "deportes", NOW, 10, 0
        )

        assert [item.bundle.id for item in general_feed] == [general_id]
        assert [item.bundle.id for item in sports_feed] == [sports_id]
    finally:
        conn.close()


def test_build_feed_deportes_filtra_por_tema_y_no_por_medio(tmp_path):
    conn = _database(tmp_path)
    try:
        politics_id = _seed_story(
            conn, "dep", 1, "Debate electoral en un diario deportivo", NOW,
            topic="politica_nacional",
        )
        sports_id = _seed_story(
            conn, "gen", 2, "Crónica deportiva en un diario general", NOW,
            topic="deportes", kind="deportes",
        )

        sports_feed = ranker.build_feed(
            conn, Settings(), "deportes", NOW, 10, 0
        )

        ids = [item.bundle.id for item in sports_feed]
        assert ids == [sports_id]
        assert politics_id not in ids
    finally:
        conn.close()


def test_build_feed_vista_inexistente_lanza_unknown_view(tmp_path):
    conn = _database(tmp_path)
    try:
        with pytest.raises(ranker.UnknownView) as excinfo:
            ranker.build_feed(conn, Settings(), "v99", NOW, 10, 0)
        assert "v99" in str(excinfo.value)

        with pytest.raises(ranker.UnknownView):
            ranker.build_feed(conn, Settings(), "foo", NOW, 10, 0)
    finally:
        conn.close()


def test_build_feed_vista_con_superindice_no_es_un_id(tmp_path):
    conn = _database(tmp_path)
    try:
        with pytest.raises(ranker.UnknownView):
            ranker.build_feed(conn, Settings(), "v²", NOW, 10, 0)
    finally:
        conn.close()


def test_build_feed_vista_personalizada_incluye_solo_sus_historias(tmp_path):
    conn = _database(tmp_path)
    try:
        _seed_story(conn, "gen", 1, "Historia general", NOW)
        sports_id = _seed_story(
            conn,
            "dep",
            2,
            "Historia deportiva",
            NOW,
            topic="deportes",
            kind="deportes",
        )
        user_id = accounts.create_user(
            conn, "tester", "tester@example.com"
        ).id
        view = userdata.create_view(
            conn,
            user_id,
            "Mi vista",
            "Solo deporte",
            np.array([1.0, 0.0], dtype=np.float32),
        )
        article_id = conn.execute(
            "SELECT id FROM articles WHERE story_id = ?", (sports_id,)
        ).fetchone()["id"]
        userdata.save_view_matches(conn, view.id, [(article_id, True)])

        feed = ranker.build_feed(
            conn, Settings(), f"v{view.id}", NOW, 10, 0, user_id
        )

        assert [item.bundle.id for item in feed] == [sports_id]
    finally:
        conn.close()


def test_build_feed_pagina_sin_repetir(tmp_path):
    conn = _database(tmp_path)
    try:
        storage.sync_sources(
            conn,
            [
                _source(f"g{index}", f"General {index}", "general")
                for index in range(5)
            ],
        )
        for index in range(5):
            _seed_story(
                conn,
                f"g{index}",
                index,
                f"Historia {index}",
                NOW - timedelta(hours=index),
            )

        full = ranker.build_feed(conn, Settings(), "general", NOW, 100, 0)
        first = ranker.build_feed(conn, Settings(), "general", NOW, 2, 0)
        second = ranker.build_feed(conn, Settings(), "general", NOW, 2, 2)

        assert len(full) == 5
        first_ids = [item.bundle.id for item in first]
        second_ids = [item.bundle.id for item in second]
        assert first_ids == [item.bundle.id for item in full[:2]]
        assert second_ids == [item.bundle.id for item in full[2:4]]
        assert set(first_ids).isdisjoint(second_ids)
    finally:
        conn.close()


def test_story_view_devuelve_historia_puntuada_y_propaga_keyerror(
    tmp_path,
):
    conn = _database(tmp_path)
    try:
        story_id = _seed_story(conn, "gen", 1, "Historia general", NOW)

        result = ranker.story_view(conn, Settings(), story_id, NOW)

        assert result.bundle.id == story_id
        assert isinstance(result.score, float)
        with pytest.raises(KeyError):
            ranker.story_view(conn, Settings(), 9999, NOW)
    finally:
        conn.close()


def test_build_feed_general_excluye_historias_de_opinion(tmp_path):
    conn = _database(tmp_path)
    try:
        news_id = _seed_story(conn, "gen", 1, "Noticia", NOW)
        opinion_id = _seed_story(
            conn, "gen", 2, "Opinión", NOW, kind="opinion"
        )
        mixed_id = _seed_story(conn, "gen", 3, "Noticia con opinión", NOW)
        opinion_in_mixed = _seed_story(
            conn, "gen", 4, "Columna", NOW, kind="opinion"
        )
        column_id = conn.execute(
            "SELECT id FROM articles WHERE story_id = ?", (opinion_in_mixed,)
        ).fetchone()["id"]
        storage.assign_story(conn, column_id, mixed_id)

        feed = ranker.build_feed(conn, Settings(), "general", NOW, 10, 0)
        by_id = {item.bundle.id: item for item in feed}

        assert news_id in by_id
        assert mixed_id in by_id
        assert opinion_id not in by_id
        assert "Columna" not in [
            article.title for article in by_id[mixed_id].bundle.articles
        ]
    finally:
        conn.close()
