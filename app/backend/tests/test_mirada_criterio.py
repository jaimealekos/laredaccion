"""Pruebas de «Lo que casi nadie cuenta», el termómetro y «Tu criterio»."""

import math
import random
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from laredaccion import (
    accounts,
    config,
    criteria,
    models,
    outlook,
    ranker,
    storage,
)
from laredaccion.api import create_app
from laredaccion.config import AISettings, Config, ConfigError, Settings

UTC = timezone.utc
NOW = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
ADMIN_PASSWORD = "admin-secreta"
USER_PASSWORD = "lector-secreta"


def _source_def(source_id, category="general"):
    return models.SourceDef(
        id=source_id,
        name=source_id.title(),
        category=category,
        home_url=f"https://{source_id}.example",
        rss_urls=(),
        scrape_home=True,
        selector=None,
    )


def _raw(source_id, key, title, position, summary=None):
    return models.RawItem(
        source_id=source_id,
        url=f"https://{source_id}.example/{key}",
        title=title,
        summary=summary,
        section=None,
        image=None,
        published_at=None,
        position=position,
        heading_level=None,
    )


def _enrich(article_id, topic="sociedad"):
    return models.Enrichment(
        article_id=article_id,
        topic=topic,
        subtopic=None,
        entities=(),
        kind="noticia",
        scope="espana",
        embedding=np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32),
    )


class _FakePipeline:
    def __init__(self, cfg):
        self._config = cfg
        self.last_report = None
        self.triggered = 0

    def settings(self):
        return self._config.settings

    def trigger(self):
        self.triggered += 1


def _make_app(
    tmp_path,
    sources=(),
    *,
    lineas_propuestas=None,
    ideologies=None,
    disabled=(),
    seed=None,
):
    db_path = tmp_path / "laredaccion.db"
    conn = storage.connect(db_path)
    try:
        storage.sync_sources(conn, list(sources))
        for source_id, line in (ideologies or {}).items():
            storage.update_source(conn, source_id, None, None, ideology=line)
        for source_id in disabled:
            storage.update_source(conn, source_id, False, None)
        admin = accounts.create_user(
            conn, "admin", "admin@example.com", is_admin=True
        )
        accounts.set_password(conn, admin.id, ADMIN_PASSWORD)
        user = accounts.create_user(
            conn, "lector", "lector@example.com"
        )
        accounts.set_password(conn, user.id, USER_PASSWORD)
        if seed is not None:
            seed(conn)
    finally:
        conn.close()
    cfg = Config(
        sources=tuple(sources),
        settings=Settings(),
        ai=AISettings(),
        data_dir=tmp_path,
        frontend_dir=None,
        ai_disabled=True,
        port=8098,
        lineas_propuestas=dict(lineas_propuestas or {}),
    )
    pipeline = _FakePipeline(cfg)
    app = create_app(cfg, db_path, pipeline, None)
    return SimpleNamespace(
        app=app,
        db_path=db_path,
        config=cfg,
        pipeline=pipeline,
        admin_id=admin.id,
        user_id=user.id,
        client=TestClient(app),
    )


def _login(client, login, password):
    response = client.post(
        "/api/v1/auth/login",
        json={"login": login, "password": password},
    )
    assert response.status_code == 200, response.text
    return client


def _bundle(
    story_id,
    sources,
    *,
    relevance,
    first_seen,
    updated_at,
    topic="sociedad",
    title=None,
    generated_title=None,
    summary=None,
):
    articles = tuple(
        models.Article(
            id=story_id * 100 + index,
            source_id=source_id,
            url=f"https://{source_id}.example/{story_id}-{index}",
            title=title or f"Historia {story_id}",
            summary=summary,
            section=None,
            image=None,
            published_at=None,
            first_seen=first_seen,
            last_seen=first_seen,
            topic=topic,
            subtopic=None,
            entities=(),
            kind="noticia",
            scope="espana",
            embedding=None,
            story_id=story_id,
        )
        for index, source_id in enumerate(sources)
    )
    return models.StoryBundle(
        id=story_id,
        title=title or f"Historia {story_id}",
        first_seen=first_seen,
        updated_at=updated_at,
        articles=articles,
        appearances=(),
        source_names={source_id: source_id for source_id in sources},
        generated_title=generated_title,
        relevance=relevance,
    )


def _ranked_story(story_id, sources, *, relevance, first_seen, updated_at, topic="sociedad", generated_title=None, summary=None):
    return models.RankedStory(
        bundle=_bundle(
            story_id,
            sources,
            relevance=relevance,
            first_seen=first_seen,
            updated_at=updated_at,
            topic=topic,
            generated_title=generated_title,
            summary=summary,
        ),
        score=0.0,
        explanation=(),
    )


# --- Criterio 1: Lo que casi nadie cuenta -------------------------------


def test_criterio_1_franja_excluye_y_ordena(monkeypatch):
    recent = NOW - timedelta(hours=1)
    feed = [
        _ranked_story(
            story_id,
            ("a",),
            relevance=9.0,
            first_seen=recent,
            updated_at=NOW - timedelta(hours=2),
        )
        for story_id in range(1, 41)
    ]
    feed += [
        _ranked_story(
            41,
            ("a", "b", "c"),
            relevance=9.0,
            first_seen=recent,
            updated_at=NOW,
        ),
        _ranked_story(
            42,
            ("a", "b"),
            relevance=6.0,
            first_seen=recent,
            updated_at=NOW,
        ),
        _ranked_story(
            43,
            ("a", "b"),
            relevance=9.0,
            first_seen=NOW - timedelta(hours=25),
            updated_at=NOW,
        ),
        _ranked_story(
            44,
            ("a", "b"),
            relevance=9.0,
            first_seen=recent,
            updated_at=NOW,
            topic="deportes",
        ),
        _ranked_story(
            45,
            ("a", "b"),
            relevance=7.0,
            first_seen=recent,
            updated_at=NOW - timedelta(hours=5),
        ),
        _ranked_story(
            46,
            ("a", "b"),
            relevance=8.0,
            first_seen=recent,
            updated_at=NOW - timedelta(hours=4),
        ),
        _ranked_story(
            47,
            ("a", "b"),
            relevance=8.0,
            first_seen=recent,
            updated_at=NOW - timedelta(hours=3),
        ),
        _ranked_story(
            48,
            ("a", "b"),
            relevance=9.0,
            first_seen=recent,
            updated_at=NOW - timedelta(hours=2),
        ),
        _ranked_story(
            49,
            ("a", "b"),
            relevance=7.5,
            first_seen=recent,
            updated_at=NOW - timedelta(hours=1),
        ),
        _ranked_story(
            50,
            ("a",),
            relevance=9.5,
            first_seen=recent,
            updated_at=NOW,
        ),
    ]
    calls = []

    def fake_build_feed(
        conn,
        settings,
        view,
        now,
        limit,
        offset,
        excluded=frozenset(),
        with_embeddings=False,
        source_orders=None,
    ):
        calls.append((view, limit, offset, excluded, source_orders))
        return feed

    monkeypatch.setattr(ranker, "build_feed", fake_build_feed)
    excluded = frozenset({"excluido"})
    orders = {"general": ("a", "b")}
    # La 48 es la primera, pero la IA no la ha dado por hecho nuevo; la 45
    # queda fuera por el tope, que se aplica después de ese filtro.
    marks = {48: False, 47: True, 46: True, 49: True, 45: True, 50: True}
    monkeypatch.setattr(storage, "fact_marks", lambda conn, ids: marks)
    result = outlook.little_covered(
        object(), Settings(), NOW, excluded, orders
    )

    assert [item.bundle.id for item in result] == [50, 47, 46, 49]
    assert calls == [("general", 2000, 0, excluded, orders)]


def test_criterio_1_cuenta_tambien_los_medios_excluidos(monkeypatch):
    recent = NOW - timedelta(hours=1)
    feed = [
        _ranked_story(
            story_id,
            ("a",),
            relevance=9.0,
            first_seen=recent,
            updated_at=NOW,
        )
        for story_id in range(1, 42)
    ]
    # Tras quitar los excluidos queda un medio, pero la llevaban tres.
    feed[40] = replace(
        feed[40],
        bundle=replace(
            feed[40].bundle,
            source_times={"a": recent, "b": recent, "c": recent},
        ),
    )
    monkeypatch.setattr(ranker, "build_feed", lambda *a, **k: feed)
    assert (
        outlook.candidates(
            object(), Settings(), NOW, frozenset({"b", "c"}), None
        )
        == []
    )


def test_criterio_1_un_titular_que_es_solo_una_cita_no_entra(monkeypatch):
    recent = NOW - timedelta(hours=1)

    def story(story_id, title):
        item = _ranked_story(
            story_id,
            ("a",),
            relevance=9.0,
            first_seen=recent,
            updated_at=NOW,
        )
        return replace(item, bundle=replace(item.bundle, title=title))

    feed = [story(story_id, "Un hecho") for story_id in range(1, 41)]
    feed += [
        story(41, '"No quiere el fin de la guerra"'),
        story(42, "«No quiere el fin de la guerra»."),
        story(43, '"Alerta roja" en Galicia y "aviso" en Asturias'),
        story(44, '"Alerta" en Galicia por el "temporal"'),
    ]
    monkeypatch.setattr(ranker, "build_feed", lambda *a, **k: feed)
    result = outlook.candidates(object(), Settings(), NOW)
    assert [item.bundle.id for item in result] == [43, 44]


# --- Criterio 2: Termómetro ---------------------------------------------


def _seed_thermometer(conn):
    for source_id, line in (
        ("l1", "izquierda"),
        ("l2", "izquierda"),
        ("l3", "centroizquierda"),
        ("l4", "centroizquierda"),
        ("r1", "centroderecha"),
        ("r2", "centroderecha"),
        ("r3", "derecha"),
        ("r4", "derecha"),
        ("c1", "centro"),
        ("rss", "izquierda"),
    ):
        storage.sync_sources(conn, [_source_def(source_id)])
        storage.update_source(conn, source_id, None, None, ideology=line)

    story_sources = {
        "A": ["l1", "l2", "l3", "l4"],
        "A2": ["l1", "l2", "l3", "c1"],
        "B": ["r1", "r2", "r3", "r4"],
        "B2": ["r1", "r2", "r3", "c1"],
        "C": ["l1", "l2"],
        "D": ["l1", "l2", "r1", "r2"],
    }
    by_source = defaultdict(list)
    for story_key, source_ids in story_sources.items():
        for source_id in source_ids:
            by_source[source_id].append(story_key)

    articles_by_story = defaultdict(list)
    for source_id in sorted(by_source):
        keys = by_source[source_id]
        raw_items = tuple(
            _raw(source_id, f"{source_id}-{story_key}", f"Titular {story_key}", index)
            for index, story_key in enumerate(keys)
        )
        ids = storage.record_fetch(
            conn,
            source_id,
            models.FetchOutcome(ok=True, error=None, items=raw_items),
            NOW,
        )
        storage.save_enrichment(conn, [_enrich(article_id) for article_id in ids])
        for story_key, article_id in zip(keys, ids):
            articles_by_story[story_key].append(article_id)

    rss_ids = storage.record_fetch(
        conn,
        "rss",
        models.FetchOutcome(
            ok=True,
            error=None,
            items=(_raw("rss", "rss-A", "Titular Rss", None),),
        ),
        NOW,
    )
    storage.save_enrichment(conn, [_enrich(article_id) for article_id in rss_ids])
    articles_by_story["A"].append(rss_ids[0])

    story_ids = {}
    for story_key in story_sources:
        ids = articles_by_story[story_key]
        article = storage.articles_by_ids(conn, [ids[0]])[0]
        story_id = storage.create_story(conn, article)
        for article_id in ids[1:]:
            storage.assign_story(conn, article_id, story_id)
        story_ids[story_key] = story_id
    return story_ids


def test_criterio_2_termometro_disponible_cuotas_y_medios_rss(tmp_path):
    conn = storage.connect(tmp_path / "positivo.sqlite")
    try:
        story_ids = _seed_thermometer(conn)
        result = outlook.thermometer(conn, Settings(), NOW)

        assert result["disponible"] is True
        assert [item["story"]["id"] for item in result["izquierda"]] == [
            story_ids["A"],
            story_ids["A2"],
        ]
        assert [item["story"]["id"] for item in result["derecha"]] == [
            story_ids["B"],
            story_ids["B2"],
        ]
        blocks_a = result["izquierda"][0]["bloques"]
        assert blocks_a == {
            "izquierda": {"llevan": 4, "total": 4},
            "centro": {"llevan": 0, "total": 1},
            "derecha": {"llevan": 0, "total": 4},
        }
        blocks_a2 = result["izquierda"][1]["bloques"]
        assert blocks_a2["izquierda"] == {"llevan": 3, "total": 4}
        assert blocks_a2["centro"] == {"llevan": 1, "total": 1}
        blocks_b = result["derecha"][0]["bloques"]
        assert blocks_b["derecha"] == {"llevan": 4, "total": 4}
        assert result["izquierda"][0]["story"]["id"] == story_ids["A"]
        assert "score" in result["izquierda"][0]["story"]
        assert outlook.thermometer_available(conn) is True
    finally:
        conn.close()

    conn = storage.connect(tmp_path / "negativo.sqlite")
    try:
        for source_id, line in (
            ("l1", "izquierda"),
            ("l2", "izquierda"),
            ("l3", "izquierda"),
            ("r1", "derecha"),
            ("r2", "derecha"),
            ("r3", "derecha"),
            ("r4", "derecha"),
        ):
            storage.sync_sources(conn, [_source_def(source_id)])
            storage.update_source(conn, source_id, None, None, ideology=line)
        empty = outlook.thermometer(conn, Settings(), NOW)
        assert empty == {
            "disponible": False,
            "izquierda": [],
            "derecha": [],
        }
        assert outlook.thermometer_available(conn) is False
    finally:
        conn.close()


# --- Criterio 3: rutas públicas y de administración ---------------------


def test_criterio_3_mirada_publica_y_rutas_admin_protegidas(tmp_path):
    ctx = _make_app(tmp_path)
    public = TestClient(ctx.app)

    mirada = public.get("/api/v1/mirada")
    assert mirada.status_code == 200
    body = mirada.json()
    assert "poco_contadas" in body and "termometro" in body
    assert set(body["termometro"]) >= {"disponible", "izquierda", "derecha"}

    views = public.get("/api/v1/views")
    assert views.status_code == 200
    assert views.json()["termometro"] is False

    protected = [
        ("GET", "/api/v1/criteria", None),
        (
            "POST",
            "/api/v1/criteria/votes",
            {"a": 1, "b": 2, "choice": "a"},
        ),
        ("PUT", "/api/v1/criteria/weight", {"weight": 0.2}),
        ("GET", "/api/v1/ideology-proposal", None),
        ("POST", "/api/v1/ideology-proposal", {}),
    ]
    for method, path, payload in protected:
        kwargs = {"json": payload} if payload is not None else {}
        assert public.request(method, path, **kwargs).status_code == 401

    reader = _login(TestClient(ctx.app), "lector", USER_PASSWORD)
    for method, path, payload in protected:
        kwargs = {"json": payload} if payload is not None else {}
        assert reader.request(method, path, **kwargs).status_code == 403


# --- Criterio 4: Líneas propuestas --------------------------------------


def test_criterio_4_propuesta_no_pisa_y_rechaza_linea_desconocida(tmp_path):
    sources = [
        _source_def("uno"),
        _source_def("dos"),
        _source_def("tres"),
        _source_def("cuatro"),
    ]
    ctx = _make_app(
        tmp_path / "app",
        sources,
        ideologies={"dos": "centro"},
        disabled=("tres",),
        lineas_propuestas={
            "uno": "izquierda",
            "dos": "derecha",
            "tres": "centro",
        },
    )
    client = _login(TestClient(ctx.app), "admin", ADMIN_PASSWORD)

    proposal = client.get("/api/v1/ideology-proposal")
    assert proposal.status_code == 200
    assert proposal.json()["items"] == [
        {
            "id": "uno",
            "name": "Uno",
            "ideology": "izquierda",
            "ideology_label": "Izquierda",
        }
    ]

    applied = client.post("/api/v1/ideology-proposal", json={})
    assert applied.status_code == 200
    assert applied.json() == {"updated": 1}

    conn = storage.connect(ctx.db_path)
    try:
        by_id = {source.id: source for source in storage.list_sources(conn)}
        assert by_id["uno"].ideology == "izquierda"
        assert by_id["dos"].ideology == "centro"
        assert by_id["tres"].ideology is None
        assert by_id["cuatro"].ideology is None
    finally:
        conn.close()
    assert client.get("/api/v1/ideology-proposal").json()["items"] == []

    bad_dir = tmp_path / "config_mala"
    bad_dir.mkdir()
    (bad_dir / "sources.yaml").write_text(
        """
sources:
  - id: uno
    name: Uno
    category: general
    home_url: https://uno.example
    rss_urls: [https://uno.example/rss]
""",
        encoding="utf-8",
    )
    (bad_dir / "lineas-propuestas.yaml").write_text(
        "lineas:\n  uno: inventada\n", encoding="utf-8"
    )
    with pytest.raises(ConfigError):
        config.load_config(bad_dir, {})


# --- Criterio 5: Parejas de «Tu criterio» -------------------------------


def _criteria_feed():
    feed = []
    components = {}
    for index in range(1, 13):
        story_id = index
        relevance = 7.0
        feed.append(
            _ranked_story(
                story_id,
                (f"m{index}",),
                relevance=relevance,
                first_seen=NOW - timedelta(hours=1),
                updated_at=NOW,
                generated_title=(
                    "Titular generado 12" if story_id == 12 else None
                ),
                summary=(
                    f"Entradilla {story_id} con texto suficiente para "
                    "figurar como resumen completo de la historia."
                ),
            )
        )
        rel = 1.0 + index * 0.1
        attention = -0.2 * rel + 0.01 * (index % 4)
        components[story_id] = (attention, rel)
    feed.append(
        _ranked_story(
            100,
            ("m100",),
            relevance=7.0,
            first_seen=NOW - timedelta(hours=1),
            updated_at=NOW,
        )
    )
    components[100] = (100.0, 100.0)
    return feed, components


def _patch_criteria_ranker(monkeypatch, feed, components):
    monkeypatch.setattr(
        ranker,
        "build_feed",
        lambda conn, settings, view, now, limit, offset, **kwargs: feed,
    )
    monkeypatch.setattr(
        ranker,
        "components",
        lambda bundle, settings, now, unplaced: components[bundle.id],
    )


def test_criterio_5_parejas_informativas_y_max_dos_por_historia(
    tmp_path, monkeypatch
):
    feed, components = _criteria_feed()
    _patch_criteria_ranker(monkeypatch, feed, components)
    conn = storage.connect(tmp_path / "criterio.sqlite")
    try:
        result = criteria.pairs(conn, Settings(), NOW, limit=8)
        assert 0 < len(result) <= 8
        uses = Counter()
        for pair in result:
            for bundle in (pair.a, pair.b):
                assert bundle.id != 100
                uses[bundle.id] += 1
            attention_a, relevance_a = components[pair.a.id]
            attention_b, relevance_b = components[pair.b.id]
            denominator = relevance_b - relevance_a
            assert denominator != 0
            weight = (attention_a - attention_b) / denominator
            assert 0.03 <= weight <= 0.45
        assert max(uses.values()) <= 2
    finally:
        conn.close()


def test_criterio_5_pareja_votada_al_reves_no_repite(
    tmp_path, monkeypatch
):
    components = {1: (0.0, 1.0), 2: (0.0, 2.0)}
    components[1] = (-0.21, 1.1)
    components[2] = (-0.22, 1.2)
    feed = [
        _ranked_story(
            story_id,
            (f"m{story_id}",),
            relevance=7.0,
            first_seen=NOW - timedelta(hours=1),
            updated_at=NOW,
        )
        for story_id in (1, 2)
    ]
    _patch_criteria_ranker(monkeypatch, feed, components)
    conn = storage.connect(tmp_path / "votada.sqlite")
    try:
        before = criteria.pairs(conn, Settings(), NOW, limit=5)
        assert len(before) == 1
        with conn:
            conn.execute(
                """
                INSERT INTO criteria_votes (
                  at, story_a, story_b, title_a, title_b,
                  attention_a, attention_b, relevance_a, relevance_b, choice
                )
                VALUES (?, 2, 1, 'B', 'A', 0, 0, 0, 0, 'igual')
                """,
                (NOW.isoformat(),),
            )
        assert criteria.pairs(conn, Settings(), NOW, limit=5) == []
    finally:
        conn.close()


def test_criterio_5_respuesta_sin_nota_ni_medios(tmp_path, monkeypatch):
    feed, components = _criteria_feed()
    _patch_criteria_ranker(monkeypatch, feed, components)
    ctx = _make_app(tmp_path)
    client = _login(TestClient(ctx.app), "admin", ADMIN_PASSWORD)

    response = client.get("/api/v1/criteria")
    assert response.status_code == 200
    pairs = response.json()["pairs"]
    assert pairs
    for pair in pairs:
        for side in ("a", "b"):
            assert set(pair[side]) == {"id", "title", "standfirst"}
        assert "score" not in pair
        assert "n_sources" not in pair
        assert "sources" not in pair
    by_id = {}
    for pair in pairs:
        for side in ("a", "b"):
            by_id[pair[side]["id"]] = pair[side]
    assert by_id[1]["title"] == "Historia 1"
    assert by_id[1]["standfirst"] == (
        "Entradilla 1 con texto suficiente para figurar como "
        "resumen completo de la historia."
    )
    if 12 in by_id:
        assert by_id[12]["title"] == "Titular generado 12"


# --- Criterio 6: Peso sugerido ------------------------------------------


def _synthetic_votes(target_weight, count=400, seed=7):
    rng = random.Random(seed)
    votes = []
    for _ in range(count):
        relevance_delta = rng.choice((-2.0, -1.0, 1.0, 2.0))
        attention_delta = rng.uniform(-0.6, 0.6)
        value = 2.0 * (
            attention_delta + target_weight * relevance_delta
        )
        probability = 1.0 / (1.0 + math.exp(-value))
        choice = "a" if rng.random() < probability else "b"
        base_attention = rng.uniform(0.5, 2.0)
        base_relevance = rng.uniform(1.0, 8.0)
        votes.append(
            {
                "attention_a": base_attention + attention_delta / 2.0,
                "attention_b": base_attention - attention_delta / 2.0,
                "relevance_a": base_relevance + relevance_delta / 2.0,
                "relevance_b": base_relevance - relevance_delta / 2.0,
                "choice": choice,
            }
        )
    return votes


def test_criterio_6_suggest_umbral_y_valores_sinteticos():
    sample = _synthetic_votes(0.30, count=29)
    assert criteria.suggest(sample) is None
    with_ignored = sample + [
        {**sample[0], "choice": "igual"} for _ in range(5)
    ]
    assert criteria.suggest(with_ignored) is None

    high = criteria.suggest(_synthetic_votes(0.30))
    assert high is not None
    assert high["weight"] > 0.2
    assert 0.0 <= high["agreement_now"] <= 1.0
    assert 0.0 <= high["agreement_suggested"] <= 1.0

    # Quien solo mira la trascendencia no saca un peso que la API rechace.
    extreme = criteria.suggest(_synthetic_votes(5.0))
    assert extreme is not None
    assert 0.4 < extreme["weight"] <= 0.5

    low = criteria.suggest(_synthetic_votes(0.02))
    assert low is not None
    assert low["weight"] < 0.1


def test_criterio_6_no_guarda_votos_de_historias_sin_nota(tmp_path):
    conn = storage.connect(tmp_path / "votos.sqlite")
    try:
        story_ids = _seed_thermometer(conn)
        first, second = story_ids["A"], story_ids["B"]
        storage.save_relevance(conn, {first: 8.0}, NOW)
        with pytest.raises(ValueError):
            criteria.record_vote(conn, Settings(), NOW, first, second, "a")
        assert criteria.list_votes(conn) == []

        storage.save_relevance(conn, {second: 4.0}, NOW)
        criteria.record_vote(conn, Settings(), NOW, first, second, "a")
        assert len(criteria.list_votes(conn)) == 1
    finally:
        conn.close()


# --- Criterio 7: El peso cambia la Portada -------------------------------


def test_criterio_7_peso_reordena_portada_y_null_vuelve_al_defecto(tmp_path):
    sources = [_source_def("s1"), _source_def("s2")]
    now = datetime.now(UTC)
    story_ids = {}

    def seed(conn):
        ids_by_source = {}
        for source_id in ("s1", "s2"):
            ids = storage.record_fetch(
                conn,
                source_id,
                models.FetchOutcome(
                    ok=True,
                    error=None,
                    items=(
                        _raw(source_id, "A", f"Titular A {source_id}", 0),
                        _raw(source_id, "B", f"Titular B {source_id}", 100),
                    ),
                ),
                now,
            )
            ids_by_source[source_id] = ids
        all_ids = [article_id for ids in ids_by_source.values() for article_id in ids]
        storage.save_enrichment(conn, [_enrich(article_id) for article_id in all_ids])
        article_a = storage.articles_by_ids(conn, [ids_by_source["s1"][0]])[0]
        story_a = storage.create_story(conn, article_a)
        storage.assign_story(conn, ids_by_source["s2"][0], story_a)
        article_b = storage.articles_by_ids(conn, [ids_by_source["s1"][1]])[0]
        story_b = storage.create_story(conn, article_b)
        storage.assign_story(conn, ids_by_source["s2"][1], story_b)
        storage.save_relevance(
            conn, {story_a: 5.0, story_b: 10.0}, now
        )
        story_ids["a"] = story_a
        story_ids["b"] = story_b

    ctx = _make_app(tmp_path, sources, seed=seed)
    client = _login(TestClient(ctx.app), "admin", ADMIN_PASSWORD)

    def order():
        response = client.get(
            "/api/v1/stories", params={"view": "general", "limit": 40}
        )
        assert response.status_code == 200
        ids = [item["id"] for item in response.json()["items"]]
        return [story_id for story_id in ids if story_id in story_ids.values()]

    assert order() == [story_ids["a"], story_ids["b"]]

    changed = client.put(
        "/api/v1/criteria/weight", json={"weight": 0.5}
    )
    assert changed.status_code == 200
    assert order() == [story_ids["b"], story_ids["a"]]

    reset = client.put("/api/v1/criteria/weight", json={"weight": None})
    assert reset.status_code == 200
    assert order() == [story_ids["a"], story_ids["b"]]
    state = client.get("/api/v1/criteria").json()
    assert state["weight"] == 0.15
    assert state["default_weight"] == 0.15

    invalid = client.put(
        "/api/v1/criteria/weight", json={"weight": 0.6}
    )
    assert invalid.status_code == 400
