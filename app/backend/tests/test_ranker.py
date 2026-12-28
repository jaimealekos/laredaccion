"""Pruebas del módulo de puntuación y montaje del feed, sin red."""

import math
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from laredaccion import models, ranker, storage
from laredaccion.config import RankWeights, Settings

UTC = timezone.utc
NOW = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _sin_base_no_hay_medios_sin_portada(monkeypatch):
    """Las pruebas que montan las historias a mano llaman con `conn=None`."""
    real = storage.unplaced_sources
    monkeypatch.setattr(
        storage,
        "unplaced_sources",
        lambda conn: frozenset() if conn is None else real(conn),
    )
    real_vectors = storage.story_vectors
    monkeypatch.setattr(
        storage,
        "story_vectors",
        lambda conn, ids: {} if conn is None else real_vectors(conn, ids),
    )


def _article(
    article_id=1,
    source_id="uno",
    title="Titular",
    *,
    topic=None,
    kind=None,
    embedding=None,
    first_seen=None,
    summary=None,
    entities=(),
    scope=None,
):
    seen = first_seen or NOW
    return models.Article(
        id=article_id,
        source_id=source_id,
        url=f"https://{source_id}.example/{article_id}",
        title=title,
        summary=summary,
        section=None,
        image=None,
        published_at=None,
        first_seen=seen,
        last_seen=seen,
        topic=topic,
        subtopic=None,
        entities=entities,
        kind=kind,
        scope=scope,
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
    relevance=None,
    relevance_at=None,
):
    return models.StoryBundle(
        id=bundle_id,
        title=title,
        first_seen=first_seen or NOW,
        updated_at=updated_at or NOW,
        articles=tuple(articles),
        appearances=tuple(appearances),
        source_names=dict(source_names or {}),
        relevance=relevance,
        relevance_at=relevance_at,
    )


def _story_bundle(
    bundle_id,
    *,
    sources=1,
    scope="espana",
    topic="sociedad",
    age_hours=0,
    title=None,
    relevance=None,
):
    """Historia directa para pruebas de feed sin pasar por la base."""
    seen = NOW - timedelta(hours=age_hours)
    heading = title or f"Historia {bundle_id}"
    articles = [
        _article(
            bundle_id * 100 + index,
            f"m{bundle_id}_{index}",
            heading,
            topic=topic,
            kind="noticia",
            first_seen=seen,
            scope=scope,
        )
        for index in range(sources)
    ]
    return _bundle(
        bundle_id,
        articles=articles,
        first_seen=seen,
        title=heading,
        relevance=relevance,
    )


# --- clasificación internacional ----------------------------------------


def test_is_international_mayoria_empate_sin_ambito_y_deporte():
    majority = _bundle(
        articles=[
            _article(1, "a", scope="internacional"),
            _article(2, "b", scope="internacional"),
            _article(3, "c", scope="espana"),
            _article(4, "d", scope=None),
        ]
    )
    tie = _bundle(
        articles=[
            _article(1, "a", scope="internacional"),
            _article(2, "b", scope="espana"),
        ]
    )
    no_scope = _bundle(
        articles=[
            _article(1, "a", scope=None),
            _article(2, "b", scope=None),
        ]
    )
    sport = _bundle(
        articles=[
            _article(1, "a", topic="deportes", scope="internacional"),
            _article(2, "b", topic="deportes", scope="internacional"),
        ]
    )

    assert ranker._is_international(majority) is True
    assert ranker._is_international(tie) is False
    assert ranker._is_international(no_scope) is False
    assert ranker._is_international(sport) is False


def test_affects_spain_por_ambito_y_mencion():
    international = [
        _article(index, f"m{index}", scope="internacional")
        for index in range(5)
    ]
    one_of_four = [
        *international[:3],
        _article(3, "m3", scope="espana"),
    ]
    one_of_five = [
        *international[:4],
        _article(4, "m4", scope="espana"),
    ]
    no_scope = [
        _article(index, f"m{index}", scope=None) for index in range(4)
    ]

    assert ranker._affects_spain(international) is False
    assert ranker._affects_spain(one_of_four) is True
    assert ranker._affects_spain(one_of_five) is False
    assert ranker._affects_spain(no_scope) is False


@pytest.mark.parametrize(
    ("title", "summary", "entities"),
    [
        ("España envía ayuda", None, ()),
        ("Gobierno ESPAÑOL", None, ()),
        ("Titular", "Lo dijo un español", ()),
        ("Titular", None, ("España",)),
    ],
)
def test_affects_spain_por_mencion_en_texto_o_entidades(
    title, summary, entities
):
    article = _article(
        1,
        "m1",
        title,
        summary=summary,
        entities=entities,
        scope="internacional",
    )

    assert ranker._affects_spain([article]) is True


def test_international_key_suma_log_de_1_5_si_afecta_a_espana():
    spain = models.RankedStory(
        bundle=_bundle(
            articles=[
                _article(1, "a", scope="espana"),
                _article(2, "b", scope="internacional"),
            ]
        ),
        score=0.5,
        explanation=(),
    )
    plain = models.RankedStory(
        bundle=_bundle(
            articles=[
                _article(3, "c", scope="internacional"),
                _article(4, "d", scope="internacional"),
            ]
        ),
        score=0.5,
        explanation=(),
    )
    high_score = models.RankedStory(
        bundle=plain.bundle,
        score=0.9,
        explanation=(),
    )

    assert ranker._international_key(spain, NOW) == pytest.approx(
        0.5 + math.log(1.5)
    )
    assert ranker._international_key(plain, NOW) == pytest.approx(0.5)
    assert ranker._international_key(high_score, NOW) == pytest.approx(0.9)


# --- atención, trascendencia y pesos ------------------------------------


def test_historia_de_hace_cinco_dias_con_articulos_nuevos_supera_a_veinte_sin_portada():
    vieja = _bundle(
        bundle_id=1,
        first_seen=NOW - timedelta(days=5),
        updated_at=NOW - timedelta(days=5),
        relevance=5,
        articles=[
            _article(index, f"medio{index}", first_seen=NOW)
            for index in range(1, 6)
        ],
        appearances=[
            _appearance(index, f"medio{index}", 0)
            for index in range(1, 6)
        ],
    )
    enteros = _bundle(
        bundle_id=2,
        first_seen=NOW,
        updated_at=NOW,
        relevance=10,
        articles=[
            _article(index, f"otro{index}", first_seen=NOW)
            for index in range(10, 30)
        ],
        appearances=[
            _appearance(index, f"otro{index}", None)
            for index in range(10, 30)
        ],
    )

    ranked = ranker.rank([enteros, vieja], Settings(), NOW)

    assert [item.bundle.id for item in ranked] == [1, 2]
    assert ranked[0].score > ranked[1].score


def test_un_medio_con_tres_articulos_cuenta_una_vez_por_el_mejor():
    articles = [
        _article(1, "uno", first_seen=NOW),
        _article(2, "uno", first_seen=NOW),
        _article(3, "uno", first_seen=NOW),
    ]
    appearances = [
        _appearance(1, "uno", 10),
        _appearance(2, "uno", 0),
        _appearance(3, "uno", 5),
    ]
    bundle = _bundle(
        articles=articles,
        appearances=appearances,
        relevance=10,
    )

    ranked = ranker.rank([bundle], Settings(), NOW)[0]

    # Mejor posición 0 -> atención 1; un solo medio en 24 h topea a 5.
    assert ranked.score == pytest.approx(math.log(2) + 0.15 * 5)


def test_a_igual_atencion_manda_la_trascendencia_y_la_exclusiva_topea_a_5():
    baja = _bundle(
        bundle_id=1,
        articles=[_article(1, "uno", first_seen=NOW)],
        appearances=[_appearance(1, "uno", 0)],
        relevance=3,
    )
    alta = _bundle(
        bundle_id=2,
        articles=[_article(2, "uno", first_seen=NOW)],
        appearances=[_appearance(2, "uno", 0)],
        relevance=5,
    )
    diez = _bundle(
        bundle_id=3,
        articles=[_article(3, "uno", first_seen=NOW)],
        appearances=[_appearance(3, "uno", 0)],
        relevance=10,
    )

    ranked = ranker.rank([baja, alta], Settings(), NOW)
    assert [item.bundle.id for item in ranked] == [2, 1]

    cinco = ranker.rank([alta], Settings(), NOW)[0]
    tope = ranker.rank([diez], Settings(), NOW)[0]
    assert tope.score == pytest.approx(cinco.score)


def test_mas_frescura_hunde_antes_lo_viejo_y_frescura_cero_no_lo_hunde():
    vieja = _bundle(
        articles=[
            _article(1, "uno", first_seen=NOW - timedelta(hours=48))
        ],
        appearances=[_appearance(1, "uno", 0)],
    )
    nueva = _bundle(
        articles=[_article(2, "dos", first_seen=NOW)],
        appearances=[_appearance(2, "dos", 0)],
    )
    normal = Settings()
    mas_frescura = Settings(
        weights=RankWeights(editorial=0.3, freshness=0.6)
    )
    sin_frescura = Settings(
        weights=RankWeights(editorial=0.6, freshness=0.0)
    )

    vieja_normal = ranker.rank([vieja], normal, NOW)[0]
    vieja_fresca = ranker.rank([vieja], mas_frescura, NOW)[0]
    assert vieja_fresca.score < vieja_normal.score

    vieja_sin = ranker.rank([vieja], sin_frescura, NOW)[0]
    nueva_sin = ranker.rank([nueva], sin_frescura, NOW)[0]
    assert vieja_sin.score == pytest.approx(nueva_sin.score)


# --- rank ----------------------------------------------------------------


def test_rank_usa_formula_de_atencion_y_trascendencia():
    settings = Settings()
    bundle = _bundle(
        articles=[
            _article(1, "uno", first_seen=NOW),
            _article(2, "dos", first_seen=NOW),
        ],
        appearances=[
            _appearance(1, "uno", 0),
            _appearance(2, "dos", 0),
        ],
        relevance=8,
    )

    ranked = ranker.rank([bundle], settings, NOW)[0]

    assert ranked.score == pytest.approx(
        math.log(1 + 2) + 0.15 * 8
    )


def test_rank_explicacion_incluye_en_cuatro_portadas():
    articles = [_article(index, f"f{index}") for index in range(1, 5)]
    appearances = [
        _appearance(index, f"f{index}", 10) for index in range(1, 5)
    ]
    bundle = _bundle(articles=articles, appearances=appearances)

    ranked = ranker.rank([bundle], Settings(), NOW)[0]
    by_label = dict(ranked.explanation)

    attention = 4 / (1 + 10 / 12)
    assert by_label["en 4 portadas"] == pytest.approx(
        math.log(1 + attention)
    )


def test_rank_explicacion_abre_medio_y_trascendencia():
    bundle = _bundle(
        articles=[_article(1, "uno", first_seen=NOW)],
        appearances=[_appearance(1, "uno", 0)],
        source_names={"uno": "Diario Uno"},
        relevance=6,
    )

    ranked = ranker.rank([bundle], Settings(), NOW)[0]
    by_label = dict(ranked.explanation)
    contributions = [abs(value) for _, value in ranked.explanation]

    assert "abre Diario Uno" in by_label
    assert "reciente" not in by_label
    # Un solo medio en 24 h: la nota 6 se topea a 5.
    assert by_label["trascendencia"] == pytest.approx(0.15 * 5)
    assert by_label["abre Diario Uno"] == pytest.approx(math.log(2))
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

    ranked = ranker.rank([poor, rich], Settings(), NOW)
    assert [item.bundle.id for item in ranked] == [1, 2]

    old = _bundle(
        bundle_id=3,
        articles=[_article(6)],
        updated_at=NOW - timedelta(hours=1),
    )
    new = _bundle(bundle_id=4, articles=[_article(7)], updated_at=NOW)
    ranked = ranker.rank([old, new], Settings(), NOW)
    assert [item.bundle.id for item in ranked] == [4, 3]


def test_las_copias_conservan_la_nota_al_excluir_quitar_opinion_y_ordenar():
    articles = [
        _article(1, "a", "Noticia", first_seen=NOW),
        _article(2, "b", "Opinión", kind="opinion", first_seen=NOW),
    ]
    appearances = [_appearance(1, "a", 0), _appearance(2, "b", 5)]
    bundle = _bundle(
        articles=articles,
        appearances=appearances,
        relevance=7.5,
        relevance_at=NOW,
    )

    excluded = ranker._without_excluded(bundle, frozenset({"b"}))
    without_opinion = ranker._without_opinion(bundle)
    ordered = ranker.apply_source_order(bundle, ("b", "a"))

    for copy in (excluded, without_opinion, ordered):
        assert copy is not None
        assert copy.relevance == 7.5
        assert copy.relevance_at == NOW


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
    scope="espana",
    entities=(),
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
                entities=entities,
                kind=kind,
                scope=scope,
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


def test_build_feed_nacional_excluye_internacionales_y_deporte(tmp_path):
    conn = _database(tmp_path)
    try:
        national_id = _seed_story(conn, "gen", 1, "Nacional", NOW)
        international_id = _seed_story(
            conn, "gen", 2, "Internacional", NOW, scope="internacional"
        )
        sports_id = _seed_story(
            conn,
            "gen",
            3,
            "Deporte",
            NOW,
            topic="deportes",
            kind="deportes",
        )
        sports_media_id = _seed_story(
            conn, "dep", 4, "Política en diario deportivo", NOW
        )

        nacional = ranker.build_feed(
            conn, Settings(), "nacional", NOW, 10, 0
        )
        internacional = ranker.build_feed(
            conn, Settings(), "internacional", NOW, 10, 0
        )

        assert [item.bundle.id for item in nacional] == [national_id]
        assert [item.bundle.id for item in internacional] == [
            international_id
        ]
        assert sports_id not in [item.bundle.id for item in nacional]
        assert sports_media_id not in [item.bundle.id for item in nacional]
    finally:
        conn.close()


def test_build_feed_internacional_ordena_por_nota_con_prima_de_espana(
    monkeypatch,
):
    def international(bundle_id, scopes, position):
        articles = [
            _article(
                index,
                f"m{bundle_id}_{index}",
                topic="sociedad",
                kind="noticia",
                first_seen=NOW,
                scope=scope,
            )
            for index, scope in enumerate(scopes)
        ]
        appearances = [
            _appearance(bundle_id * 100 + index, article.source_id, position)
            for index, article in enumerate(articles)
        ]
        return _bundle(
            bundle_id,
            articles=articles,
            appearances=appearances,
            relevance=5,
        )

    spain = international(
        1, ["internacional"] * 3 + ["espana"], 5
    )
    plain = international(2, ["internacional"] * 4, 2)
    monkeypatch.setattr(
        ranker, "_stories_for_feed", lambda *_args: [plain, spain]
    )

    ranked = ranker.rank([plain, spain], Settings(), NOW)
    assert ranked[0].bundle.id == 2
    assert (
        ranker._international_key(
            next(item for item in ranked if item.bundle.id == 1), NOW
        )
        > ranker._international_key(ranked[0], NOW)
    )

    feed = ranker.build_feed(
        None, Settings(), "internacional", NOW, 10, 0
    )

    assert [item.bundle.id for item in feed] == [1, 2]


def test_build_feed_portada_internacional_en_cada_quinta_posicion(
    monkeypatch,
):
    national = [_story_bundle(bundle_id) for bundle_id in range(1, 36)]
    international = [
        _story_bundle(
            bundle_id,
            sources=3 + index,
            scope="internacional",
            age_hours=1,
            relevance=index + 1,
        )
        for index, bundle_id in enumerate(range(100, 108))
    ]
    monkeypatch.setattr(
        ranker,
        "_stories_for_feed",
        lambda *_args: [*national, *international],
    )

    feed = ranker.build_feed(None, Settings(), "general", NOW, 100, 0)

    national_ids = {story.id for story in national}
    page = feed[:40]
    fifth = [
        item.bundle.id
        for position, item in enumerate(page, start=1)
        if position % 5 == 0
    ]
    assert fifth == [107, 106, 105, 104, 103, 102, 101, 100]
    assert len(fifth) == 8
    for position, item in enumerate(page, start=1):
        if position % 5 != 0:
            assert item.bundle.id in national_ids
    rest = feed[40:]
    assert len(rest) == 3
    assert all(item.bundle.id in national_ids for item in rest)
    ids = [item.bundle.id for item in feed]
    assert len(ids) == len(set(ids)) == 43


def test_build_feed_portada_seleccion_filtra_medios_y_temas(monkeypatch):
    national = [_story_bundle(bundle_id) for bundle_id in range(1, 11)]
    selected = _story_bundle(50, sources=3, scope="internacional")
    soft = [
        _story_bundle(
            60 + index,
            sources=10 - index,
            scope="internacional",
            topic=topic,
        )
        for index, topic in enumerate(
            ("gente", "cultura", "opinion", "otros")
        )
    ]
    weak = _story_bundle(70, sources=2, scope="internacional")
    bundles = [*national, selected, *soft, weak]
    monkeypatch.setattr(
        ranker, "_stories_for_feed", lambda *_args: bundles
    )

    ids = [
        item.bundle.id
        for item in ranker.build_feed(
            None, Settings(), "general", NOW, 100, 0
        )
    ]

    assert ids[4] == 50
    assert ids[11:] == [60, 61, 62, 63, 70]
    assert len(ids) == len(set(ids)) == len(bundles)


def test_build_feed_portada_seleccion_agotada_sigue_con_nacionales(
    monkeypatch,
):
    national = [_story_bundle(bundle_id) for bundle_id in range(1, 13)]
    selected = _story_bundle(50, sources=3, scope="internacional")
    monkeypatch.setattr(
        ranker,
        "_stories_for_feed",
        lambda *_args: [*national, selected],
    )

    ids = [
        item.bundle.id
        for item in ranker.build_feed(
            None, Settings(), "general", NOW, 100, 0
        )
    ]

    assert ids[4] == 50
    assert ids[9] != 50
    assert len(ids) == len(set(ids)) == 13
    assert set(ids) == {*range(1, 13), 50}


def test_build_feed_portada_paginas_sin_perdidas_ni_repetidas(
    monkeypatch,
):
    national = [_story_bundle(bundle_id) for bundle_id in range(1, 41)]
    selected = [
        _story_bundle(
            100 + index,
            sources=3 + index,
            scope="internacional",
            relevance=3 + index,
        )
        for index in range(9)
    ]
    rest_intl = [
        _story_bundle(200, sources=2, scope="internacional"),
        _story_bundle(201, sources=1, scope="internacional"),
    ]
    bundles = [*national, *selected, *rest_intl]
    monkeypatch.setattr(
        ranker, "_stories_for_feed", lambda *_args: bundles
    )

    def feed(limit, offset):
        return [
            item.bundle.id
            for item in ranker.build_feed(
                None, Settings(), "general", NOW, limit, offset
            )
        ]

    full = feed(100, 0)
    first = feed(40, 0)
    second = feed(40, 40)

    assert first + second == full
    assert len(full) == len(set(full)) == len(bundles)
    assert second[4] == 100
    assert full[-2:] == [200, 201]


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


def test_build_feed_excluye_resultados_de_sorteo_y_conserva_mezclas(tmp_path):
    conn = _database(tmp_path)
    try:
        lottery_id = _seed_story(
            conn,
            "gen",
            1,
            "Bonoloto: 28, 30, 36, 42, 44 y 47, números premiados",
            NOW,
        )
        mixed_id = _seed_story(conn, "gen", 2, "Noticia con enlace", NOW)
        lottery_article = _seed_story(
            conn,
            "gen",
            3,
            "Comprobar Bonoloto: resultados del sorteo de hoy",
            NOW,
        )
        lottery_in_mixed = conn.execute(
            "SELECT id FROM articles WHERE story_id = ?", (lottery_article,)
        ).fetchone()["id"]
        storage.assign_story(conn, lottery_in_mixed, mixed_id)

        feed = ranker.build_feed(conn, Settings(), "general", NOW, 10, 0)
        by_id = {item.bundle.id: item for item in feed}

        assert lottery_id not in by_id
        assert mixed_id in by_id
        assert [article.title for article in by_id[mixed_id].bundle.articles] == [
            "Noticia con enlace"
        ]
    finally:
        conn.close()



def test_build_feed_general_excluye_cronicas_de_partidos_y_deportes_las_conserva(
    tmp_path,
):
    conn = _database(tmp_path)
    try:
        match_id = _seed_story(
            conn,
            "gen",
            1,
            "El Eibar gana al Ceuta 0-2 | Resumen LaLiga Hypermotion",
            NOW,
            topic="deportes",
            kind="deportes",
        )
        news_id = _seed_story(
            conn,
            "gen",
            2,
            "Simeone pide salud y algún título a los Reyes",
            NOW,
            topic="deportes",
            kind="deportes",
        )

        general = {
            item.bundle.id
            for item in ranker.build_feed(conn, Settings(), "general", NOW, 10, 0)
        }
        deportes = {
            item.bundle.id
            for item in ranker.build_feed(conn, Settings(), "deportes", NOW, 10, 0)
        }

        assert match_id not in general
        assert news_id in general
        assert {match_id, news_id} <= deportes
    finally:
        conn.close()



def test_build_feed_excluye_la_portada_diaria_del_medio(tmp_path):
    conn = _database(tmp_path)
    try:
        front_page_id = _seed_story(
            conn, "gen", 1, "Portada del domingo 20 de diciembre", NOW
        )
        news_id = _seed_story(conn, "gen", 2, "Noticia del día", NOW)

        feed = ranker.build_feed(conn, Settings(), "general", NOW, 10, 0)
        by_id = {item.bundle.id: item for item in feed}

        assert front_page_id not in by_id
        assert news_id in by_id
    finally:
        conn.close()


def test_build_feed_general_deja_el_baloncesto_al_final_de_su_portada(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(ranker, "FRONT_PAGE_SIZE", 3)
    conn = _database(tmp_path)
    try:
        keys = ["baloncesto/campazzo", "uno", "dos", "tres", "deportes/nba/mara", "cuatro"]
        # De la más antigua a la más reciente: la primera de `keys` puntúa más.
        ids = [
            _seed_story(
                conn, "gen", key, f"Noticia {key}",
                NOW - timedelta(hours=age), topic="deportes",
            )
            for age, key in reversed(list(enumerate(keys)))
        ][::-1]

        def feed(view, limit, offset):
            return [
                item.bundle.id
                for item in ranker.build_feed(
                    conn, Settings(), view, NOW, limit, offset
                )
            ]

        # Sigue en su portada, la primera o la segunda, pero la última.
        assert feed("general", 3, 0) == [ids[1], ids[2], ids[0]]
        assert feed("general", 3, 3) == [ids[3], ids[5], ids[4]]
        assert feed("deportes", 6, 0) == ids
    finally:
        conn.close()


def test_build_feed_un_suceso_en_un_club_de_baloncesto_no_baja(tmp_path):
    conn = _database(tmp_path)
    try:
        other = _seed_story(
            conn, "gen", "otra", "Otra", NOW - timedelta(hours=1)
        )
        crime = _seed_story(
            conn, "gen", "baloncesto/denuncia", "Denuncia", NOW,
            topic="sucesos",
        )
        feed = ranker.build_feed(conn, Settings(), "general", NOW, 10, 0)
        assert [item.bundle.id for item in feed] == [crime, other]
    finally:
        conn.close()


def _basketball_bundle(n_sources):
    """Una noticia suelta de hace 34 h y, hace 5 h, la que dan todos los medios."""
    old = NOW - timedelta(hours=34)
    articles = [
        replace(
            _article(
                index, f"medio{index}", topic="deportes", kind="deportes",
                first_seen=old if index == 0 else NOW - timedelta(hours=5),
            ),
            url=f"https://medio{index}.example/baloncesto/nba/mara",
        )
        for index in range(n_sources)
    ]
    appearances = [
        _appearance(index, f"medio{index}", 0)
        for index in range(n_sources)
    ]
    return models.StoryBundle(
        id=n_sources,
        title="Mara",
        first_seen=old,
        updated_at=NOW,
        articles=tuple(articles),
        appearances=tuple(appearances),
        source_names={},
    )


def test_baloncesto_de_interes_general_no_baja(monkeypatch):
    wide, minor = _basketball_bundle(10), _basketball_bundle(9)
    other = replace(
        _basketball_bundle(1), id=1, articles=(_article(1, "uno"),)
    )

    monkeypatch.setattr(
        ranker, "_stories_for_feed", lambda *_args: [minor, other, wide]
    )
    feed = ranker.build_feed(None, Settings(), "general", NOW, 10, 0)
    assert [item.bundle.id for item in feed] == [10, 1, 9]


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://m.example/baloncesto/euroliga/campazzo.html", True),
        ("https://m.example/deportes/fenomeno-aday-mara-nba-2026.html", True),
        ("https://m.example/futbol/cosmos.html", False),
        ("https://m.example/cultura/urbanbasico.html", False),
    ],
)
def test_is_basketball_por_la_direccion(url, expected):
    article = replace(_article(1, "gen"), url=url)
    assert models.is_basketball(article) is expected


def test_un_medio_sin_portada_da_un_voto_fijo_que_cae_con_la_edad():
    def attention(hours, unplaced):
        bundle = _bundle(
            articles=[
                _article(1, "elpais", first_seen=NOW - timedelta(hours=hours))
            ]
        )
        ranked = ranker.rank([bundle], Settings(), NOW, frozenset(unplaced))[0]
        base = ranker._RELEVANCE_WEIGHT * ranker._DEFAULT_RELEVANCE
        return math.exp(ranked.score - base) - 1

    assert attention(1, {"elpais"}) == pytest.approx(0.2)
    assert attention(24, {"elpais"}) == pytest.approx(0.1)
    # Quien sí tiene portada y ha retirado la noticia no suma.
    assert attention(1, set()) == pytest.approx(0.0)


# --- no repetir asunto en la Portada ------------------------------------


def _ranked(bundle, score=1.0):
    return models.RankedStory(bundle=bundle, score=score, explanation=())


def test_spread_subjects_tres_parecidas_primera_no_se_mueve():
    stories = [
        _ranked(_story_bundle(story_id)) for story_id in range(1, 81)
    ]
    vectors = {}
    for story_id in range(1, 81):
        vector = np.zeros(82, dtype=np.float32)
        if story_id in (1, 2, 3):
            vector[0] = 1.0
        else:
            vector[story_id] = 1.0
        vectors[story_id] = vector

    result = ranker._spread_subjects(stories, vectors, 10)

    ids = [story.bundle.id for story in result]
    assert ids[0] == 1
    # La segunda y la tercera bajan 10 y 20 en su clave: quedan detrás de
    # las 8 y 20 siguientes historias distintas, respectivamente.
    assert ids[:10] == [1, 4, 5, 6, 7, 8, 9, 10, 11, 2]
    assert ids[10] == 12
    assert ids[21] == 3
    assert [value for value in ids if value not in (2, 3)] == [
        1,
        *range(4, 81),
    ]


def test_spread_subjects_sin_vector_no_cuenta_y_conserva_lo_demas():
    stories = [
        _ranked(_story_bundle(story_id)) for story_id in range(1, 6)
    ]
    vectors = {
        story_id: np.array([1.0, 0.0], dtype=np.float32)
        for story_id in (1, 2, 4)
    }

    result = ranker._spread_subjects(stories, vectors, 10)

    assert [story.bundle.id for story in result] == [1, 3, 5, 2, 4]


def test_front_page_order_mantiene_internacional_cada_cinco_y_aplaza_nacionales(
    monkeypatch,
):
    national = [
        _ranked(_story_bundle(story_id), score=2.0)
        for story_id in range(1, 14)
    ]
    selected = [
        _ranked(
            _story_bundle(
                100 + index,
                sources=3,
                scope="internacional",
                relevance=9,
            ),
            score=3.0 - index,
        )
        for index in range(3)
    ]
    vectors = {}
    for story_id in range(1, 14):
        vector = np.zeros(40, dtype=np.float32)
        vector[0 if story_id in (1, 2, 3) else story_id] = 1.0
        vectors[story_id] = vector
    for index, story in enumerate(selected):
        vector = np.zeros(40, dtype=np.float32)
        vector[20 + index] = 1.0
        vectors[story.bundle.id] = vector
    monkeypatch.setattr(
        ranker.storage,
        "story_vectors",
        lambda conn, ids: {
            story_id: vectors[story_id]
            for story_id in ids
            if story_id in vectors
        },
    )

    result = ranker._front_page_order(
        object(), [*national, *selected], NOW
    )

    ids = [story.bundle.id for story in result]
    assert [ids[4], ids[9], ids[14]] == [100, 101, 102]
    assert ids == [
        1,
        4,
        5,
        6,
        100,
        7,
        8,
        9,
        10,
        101,
        11,
        2,
        12,
        13,
        102,
        3,
    ]


def test_front_page_order_aplaza_internacionales_seleccionadas(
    monkeypatch,
):
    selected = [
        _ranked(
            _story_bundle(
                100 + index,
                sources=3,
                scope="internacional",
                relevance=9,
            ),
            score=10.0 - index,
        )
        for index in range(6)
    ]
    vectors = {}
    for story_id in range(100, 106):
        vector = np.zeros(10, dtype=np.float32)
        vector[0 if story_id in (100, 101, 102) else story_id - 100] = 1.0
        vectors[story_id] = vector
    monkeypatch.setattr(
        ranker.storage,
        "story_vectors",
        lambda conn, ids: {
            story_id: vectors[story_id]
            for story_id in ids
            if story_id in vectors
        },
    )

    result = ranker._front_page_order(object(), selected, NOW)

    assert [story.bundle.id for story in result] == [
        100,
        101,
        103,
        104,
        105,
        102,
    ]


def test_vistas_nacional_internacional_y_deportes_no_aplican_reparto(
    monkeypatch,
):
    national = [_story_bundle(1, relevance=9), _story_bundle(2, relevance=2)]
    international = [
        _story_bundle(3, sources=3, scope="internacional", relevance=9),
        _story_bundle(4, sources=3, scope="internacional", relevance=2),
    ]
    sports = [
        _story_bundle(5, topic="deportes", relevance=9),
        _story_bundle(6, topic="deportes", relevance=2),
    ]
    bundles = [*national, *international, *sports]

    def forbidden(*args, **kwargs):
        raise AssertionError("no debe repartir asuntos fuera de la Portada")

    monkeypatch.setattr(ranker, "_stories_for_feed", lambda *a: bundles)
    monkeypatch.setattr(ranker, "_spread_subjects", forbidden)
    monkeypatch.setattr(ranker.storage, "story_vectors", forbidden)

    def ids(view):
        return [
            item.bundle.id
            for item in ranker.build_feed(
                None, Settings(), view, NOW, 10, 0
            )
        ]

    assert ids("nacional") == [1, 2]
    assert ids("internacional") == [3, 4]
    assert ids("deportes") == [5, 6]
