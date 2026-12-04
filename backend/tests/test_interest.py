"""Pruebas del perfil de interés, sin red."""

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from laredaccion import accounts, models, storage, userdata
from laredaccion.ai_client import AIError
from laredaccion.config import InterestParams
from laredaccion.interest import (
    article_features,
    build_profile,
    interest_score,
    signal_value,
    update_profile,
)

UTC = timezone.utc
NOW = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)
_DIMS = 4


def _article(
    article_id=1,
    topic=None,
    kind=None,
    scope=None,
    source_id="uno",
    entities=(),
    embedding=None,
):
    return models.Article(
        id=article_id,
        source_id=source_id,
        url=f"https://{source_id}.example/{article_id}",
        title="Titular",
        summary=None,
        section=None,
        image=None,
        published_at=None,
        first_seen=NOW,
        last_seen=NOW,
        topic=topic,
        subtopic=None,
        entities=tuple(entities),
        kind=kind,
        scope=scope,
        embedding=embedding,
        story_id=None,
    )


def _event(event_id=1, event_type="impression", ms=0, ts=NOW):
    return models.Event(
        id=event_id,
        article_id=1,
        type=event_type,
        ms=ms,
        ts=ts,
    )


def _source():
    return models.SourceDef(
        id="uno",
        name="Uno",
        category="general",
        home_url="https://uno.example",
        rss_urls=(),
        scrape_home=False,
        selector=None,
    )


def _user(conn):
    existing = accounts.list_users(conn)
    if existing:
        return existing[0].id
    return accounts.create_user(conn, "tester", "tester@example.com").id


def _store_article(conn, title, url, topic, embedding=None):
    """Guarda un artículo etiquetado con un embedding unitario por defecto."""
    storage.sync_sources(conn, [_source()])
    article_ids = storage.record_fetch(
        conn,
        "uno",
        models.FetchOutcome(
            ok=True,
            error=None,
            items=(
                models.RawItem(
                    source_id="uno",
                    url=url,
                    title=title,
                    summary=None,
                    section=None,
                    image=None,
                    published_at=None,
                    position=None,
                    heading_level=None,
                ),
            ),
        ),
        NOW,
    )
    storage.save_enrichment(
        conn,
        [
            models.Enrichment(
                article_id=article_ids[0],
                topic=topic,
                subtopic=None,
                entities=(),
                kind="noticia",
                scope="espana",
                embedding=(
                    embedding
                    if embedding is not None
                    else np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
                ),
            )
        ],
    )
    return article_ids[0]


def _profile(weights=None, vector=None):
    return models.InterestProfile(
        weights=weights or {},
        vector=vector,
        text_hash="",
        text_vector=None,
        updated_at=NOW,
    )


class FakeAI:
    """IA simulada: cuenta las llamadas y puede fallar en los embeddings."""

    def __init__(self, vector=None, fail_embed=False):
        self.vector = vector
        self.fail_embed = fail_embed
        self.embed_calls = []

    def chat_json(self, kind, system, user, max_tokens=8000):
        raise AssertionError("interest no debe pedir chat")

    def embed(self, kind, texts):
        self.embed_calls.append(list(texts))
        if self.fail_embed:
            raise AIError("IA caída")
        base = (
            np.asarray(self.vector, dtype=np.float32)
            if self.vector is not None
            else np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
        )
        return np.tile(base, (len(texts), 1))


def test_signal_value_casos_del_contrato():
    assert signal_value([_event(1, "open", 0)]) == pytest.approx(1.0)
    assert signal_value(
        [_event(1, "open", 0), _event(2, "return", 180_000)]
    ) == pytest.approx(2.2)
    assert signal_value(
        [_event(1, "open", 0), _event(2, "return", 5_000)]
    ) == pytest.approx(0.2)
    assert signal_value([_event(1, "impression", 3_000)]) == pytest.approx(
        -0.15
    )
    assert signal_value([_event(1, "impression", 1_000)]) == pytest.approx(0.0)
    assert signal_value(
        [_event(1, "open", 0), _event(2, "return", 1_200_000)]
    ) == pytest.approx(3.0)
    assert signal_value(
        [_event(1, "open", 0), _event(2, "expand", 0)]
    ) == pytest.approx(1.3)
    assert signal_value(
        [
            _event(1, "open", 0),
            _event(2, "expand", 0),
            _event(3, "expand", 0),
        ]
    ) == pytest.approx(1.3)


def test_article_features_orden_y_omision():
    article = _article(
        topic="tecnologia",
        kind="analisis",
        scope="madrid",
        source_id="abc",
        entities=("China", "OpenAI"),
    )
    assert article_features(article) == [
        "topic:tecnologia",
        "kind:analisis",
        "scope:madrid",
        "source:abc",
        "entity:china",
        "entity:openai",
    ]
    assert article_features(_article(source_id="xyz")) == ["source:xyz"]


def test_build_profile_lecturas_largas_dan_peso_alto():
    samples = [
        (_article(index, topic="tecnologia"), 2.2, NOW) for index in range(10)
    ]

    profile = build_profile(samples, None, "", InterestParams(), NOW)

    assert profile.weights["topic:tecnologia"] > 0.5


def test_build_profile_impresiones_ignoradas_dan_peso_negativo():
    samples = [
        (_article(index, topic="deportes"), -0.15, NOW) for index in range(10)
    ]

    profile = build_profile(samples, None, "", InterestParams(), NOW)

    assert profile.weights["topic:deportes"] < 0


def test_build_profile_lectura_antigua_pesa_menos():
    params = InterestParams(half_life_days=14)
    recent = build_profile(
        [(_article(1, topic="tecnologia"), 2.2, NOW)], None, "", params, NOW
    )
    old = build_profile(
        [
            (
                _article(1, topic="tecnologia"),
                2.2,
                NOW - timedelta(days=60),
            )
        ],
        None,
        "",
        params,
        NOW,
    )

    old_weight = old.weights.get("topic:tecnologia", 0.0)
    assert abs(old_weight) < abs(recent.weights["topic:tecnologia"])


def test_build_profile_una_sola_muestra_pesa_poco():
    profile = build_profile(
        [(_article(1, topic="tecnologia"), 1.0, NOW)],
        None,
        "",
        InterestParams(),
        NOW,
    )

    assert abs(profile.weights["topic:tecnologia"]) < 0.3


def test_build_profile_vector_incluye_embeddings_y_texto():
    article = _article(
        1, embedding=np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
    )
    text = np.array([0.0, 1.0, 0.0, 0.0], dtype=np.float32)

    profile = build_profile(
        [(article, 1.0, NOW)],
        text,
        "hash",
        InterestParams(text_weight=3.0),
        NOW,
    )

    expected = np.array([1.0, 3.0, 0.0, 0.0], dtype=np.float32) / np.sqrt(10)
    assert np.allclose(profile.vector, expected)
    assert profile.text_hash == "hash"


def test_build_profile_omite_las_muestras_sin_embedding_del_vector():
    con = _article(
        1, embedding=np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
    )
    sin = _article(2, embedding=None)

    profile = build_profile(
        [(con, 1.0, NOW), (sin, 2.2, NOW)], None, "", InterestParams(), NOW
    )

    assert np.allclose(
        profile.vector, np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
    )


def test_build_profile_vector_nulo_si_la_norma_es_cero():
    zeros = _article(
        1, embedding=np.array([0.0, 0.0, 0.0, 0.0], dtype=np.float32)
    )

    assert (
        build_profile([(zeros, 1.0, NOW)], None, "", InterestParams(), NOW).vector
        is None
    )
    assert build_profile([], None, "", InterestParams(), NOW).vector is None
    assert (
        build_profile(
            [],
            np.zeros(4, dtype=np.float32),
            "hash",
            InterestParams(text_weight=0.0),
            NOW,
        ).vector
        is None
    )


def test_interest_score_explicacion_aportaciones_y_orden():
    params = InterestParams()
    vector = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
    profile = _profile(
        weights={
            "topic:tecnologia": 0.8,
            "kind:analisis": -0.4,
            "scope:madrid": 0.1,
            "entity:china": 0.2,
        },
        vector=vector,
    )
    article = _article(
        1,
        topic="tecnologia",
        kind="analisis",
        scope="madrid",
        entities=("China",),
        embedding=vector,
    )

    score, explanation = interest_score(article, profile, params)

    assert score == pytest.approx(0.5 + 0.5 * (0.8 - 0.4 + 0.2 + 0.1) / 4)
    assert [label for label, _ in explanation] == [
        "parecido a lo que lees",
        "tema: tecnología",
        "tipo: análisis",
        "sobre: china",
    ]
    assert [value for _, value in explanation] == pytest.approx(
        [0.5, 0.1, -0.05, 0.025]
    )


def test_interest_score_incluye_parecido_si_supera_el_umbral():
    params = InterestParams()
    profile = _profile(
        weights={"topic:tecnologia": 0.8},
        vector=np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32),
    )
    # coseno 0.36 → c = 0.2 → 0.5·c = 0.1 >= 0.05
    embedding = np.array(
        [0.36, np.sqrt(1 - 0.36**2), 0.0, 0.0], dtype=np.float32
    )
    article = _article(1, topic="tecnologia", embedding=embedding)

    _, explanation = interest_score(article, profile, params)

    assert "parecido a lo que lees" in [label for label, _ in explanation]


def test_interest_score_omite_parecido_si_aporta_poco():
    params = InterestParams()
    profile = _profile(
        weights={"topic:tecnologia": 0.8},
        vector=np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32),
    )
    # coseno 0.324 → c = 0.08 → 0.5·c = 0.04 < 0.05
    embedding = np.array(
        [0.324, np.sqrt(1 - 0.324**2), 0.0, 0.0], dtype=np.float32
    )
    article = _article(1, topic="tecnologia", embedding=embedding)

    _, explanation = interest_score(article, profile, params)

    assert [label for label, _ in explanation] == ["tema: tecnología"]


def test_interest_score_prioriza_su_tema_y_lo_explica():
    samples = [
        (_article(index, topic="tecnologia"), 2.2, NOW) for index in range(10)
    ]
    profile = build_profile(samples, None, "", InterestParams(), NOW)

    technology_score, explanation = interest_score(
        _article(100, topic="tecnologia"), profile, InterestParams()
    )
    sports_score, _ = interest_score(
        _article(101, topic="deportes", source_id="dos"),
        profile,
        InterestParams(),
    )

    assert technology_score > sports_score
    assert -1.0 <= technology_score <= 1.0
    assert -1.0 <= sports_score <= 1.0
    assert any(label == "tema: tecnología" for label, _ in explanation)


def test_interest_score_perfil_vacio():
    result = interest_score(
        _article(1, topic="tecnologia"), _profile(), InterestParams()
    )

    assert result == (0.0, [])


def test_update_profile_con_mismo_texto_embebe_una_vez(tmp_path):
    conn = storage.connect(tmp_path / "interest.sqlite")
    try:
        ai = FakeAI()

        user_id = _user(conn)
        first = update_profile(
            conn, ai, "Me interesa la tecnología", InterestParams(), NOW,
            user_id=user_id,
        )
        second = update_profile(
            conn, ai, "Me interesa la tecnología", InterestParams(), NOW,
            user_id=user_id,
        )

        assert len(ai.embed_calls) == 1
        assert first.text_hash == second.text_hash != ""
        assert np.array_equal(first.text_vector, second.text_vector)
    finally:
        conn.close()


def test_update_profile_no_propaga_ai_error_y_conserva_el_hash(tmp_path):
    conn = storage.connect(tmp_path / "interest.sqlite")
    try:
        user_id = _user(conn)
        saved = update_profile(
            conn, FakeAI(), "perfil original", InterestParams(), NOW,
            user_id=user_id,
        )

        profile = update_profile(
            conn,
            FakeAI(fail_embed=True),
            "perfil nuevo",
            InterestParams(),
            NOW,
            user_id=user_id,
        )

        assert profile.text_hash == saved.text_hash
        assert np.array_equal(profile.text_vector, saved.text_vector)

        retry = FakeAI()
        update_profile(conn, retry, "perfil nuevo", InterestParams(), NOW, user_id=user_id)
        assert len(retry.embed_calls) == 1
    finally:
        conn.close()


def test_update_profile_usa_la_ventana_y_omite_las_senales_cero(tmp_path):
    conn = storage.connect(tmp_path / "interest.sqlite")
    try:
        reciente = _store_article(
            conn, "Reciente", "https://uno.example/a", "tecnologia"
        )
        antiguo = _store_article(
            conn, "Antiguo", "https://uno.example/b", "deportes"
        )
        ignorado = _store_article(
            conn, "Ignorado", "https://uno.example/c", "salud"
        )
        userdata.add_events(
            conn,
            _user(conn),
            [
                models.NewEvent(
                    article_id=reciente, type="open", ms=0, ts=NOW
                ),
                models.NewEvent(
                    article_id=antiguo,
                    type="open",
                    ms=0,
                    ts=NOW - timedelta(days=61),
                ),
                models.NewEvent(
                    article_id=ignorado,
                    type="impression",
                    ms=1_000,
                    ts=NOW,
                ),
            ],
        )

        profile = update_profile(
            conn, FakeAI(), "", InterestParams(window_days=60), NOW,
            user_id=_user(conn),
        )

        assert "topic:tecnologia" in profile.weights
        assert "topic:deportes" not in profile.weights
        assert "topic:salud" not in profile.weights
    finally:
        conn.close()


def test_update_profile_agrupa_los_eventos_de_cada_articulo(tmp_path):
    conn = storage.connect(tmp_path / "interest.sqlite")
    try:
        article_id = _store_article(
            conn, "Con retorno", "https://uno.example/a", "tecnologia"
        )
        userdata.add_events(
            conn,
            _user(conn),
            [
                models.NewEvent(
                    article_id=article_id, type="open", ms=0, ts=NOW
                ),
                models.NewEvent(
                    article_id=article_id,
                    type="return",
                    ms=180_000,
                    ts=NOW,
                ),
            ],
        )

        profile = update_profile(conn, FakeAI(), "", InterestParams(), NOW, user_id=_user(conn))

        article = storage.articles_by_ids(conn, [article_id])[0]
        expected = build_profile(
            [(article, 2.2, NOW)], None, "", InterestParams(), NOW
        )
        assert profile.weights == expected.weights
    finally:
        conn.close()
