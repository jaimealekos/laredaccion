"""Pruebas de la foto del mismo hecho que el titular, sin red."""

import math
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from laredaccion import (
    clusterer,
    config,
    models,
    photo_match,
    serialize,
    storage,
)
from laredaccion.ai_client import AIError
from laredaccion.api import create_app
from laredaccion.config import (
    AISettings,
    ClusterParams,
    Config,
    RedaccionParams,
    Settings,
)
from laredaccion.pipeline import Pipeline

UTC = timezone.utc
NOW = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)


def _unit(*values):
    array = np.asarray(values, dtype=np.float32)
    return array / np.linalg.norm(array)


def _source_def(source_id):
    return models.SourceDef(
        id=source_id,
        name=source_id.title(),
        category="general",
        home_url=f"https://{source_id}.example",
        rss_urls=(),
        scrape_home=True,
        selector=None,
    )


@pytest.fixture
def conn(tmp_path):
    connection = storage.connect(tmp_path / "datos" / "laredaccion.sqlite")
    storage.sync_sources(
        connection,
        [_source_def(source_id) for source_id in ("uno", "dos", "tres")],
    )
    yield connection
    connection.close()


def _add(
    conn,
    slug,
    vector,
    title,
    *,
    source="uno",
    image=None,
    credit=None,
    now=NOW,
):
    item = models.RawItem(
        source_id=source,
        url=f"https://{source}.example/{slug}",
        title=title,
        summary="Resumen",
        section=None,
        image=image,
        published_at=now,
        position=None,
        heading_level=None,
    )
    article_id = storage.record_fetch(
        conn,
        source,
        models.FetchOutcome(ok=True, error=None, items=(item,)),
        now,
    )[0]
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
                embedding=np.asarray(vector, dtype=np.float32),
            )
        ],
    )
    if credit is not None:
        with conn:
            conn.execute(
                "UPDATE articles SET image_credit = ? WHERE id = ?",
                (credit, article_id),
            )
    return storage.articles_by_ids(conn, [article_id])[0]


def _story_of(conn, articles):
    story_id = storage.create_story(conn, articles[0])
    for article in articles[1:]:
        storage.assign_story(conn, article.id, story_id)
    return story_id


class _NoAI:
    def chat_json(self, kind, system, user, max_tokens=8000):
        raise AssertionError("no debe pedir chat a la IA")

    def embed(self, kind, texts):
        raise AssertionError("no debe pedir embeddings a la IA")


class _EmbedAI:
    def __init__(self, *, fail=False):
        self.ready = True
        self.problem = None
        self.fail = fail
        self.calls = []

    def embed(self, kind, texts):
        self.calls.append((kind, list(texts)))
        if self.fail:
            raise AIError("servicio de IA caído")
        vectors = np.zeros((len(texts), 2), dtype=np.float32)
        vectors[:, 0] = 1.0
        return vectors

    def chat_json(self, kind, system, user, max_tokens=8000):
        raise AssertionError("no debe pedir chat a la IA")


class _Cache:
    def __init__(self):
        self.bumps = 0

    def bump(self):
        self.bumps += 1
        return self.bumps


@contextmanager
def _make_pipeline(tmp_path, ai):
    db_path = tmp_path / "pipeline.db"
    settings = Settings(
        redaccion=RedaccionParams(activada=True)
    )
    cfg = Config(
        sources=(_source_def("uno"),),
        settings=settings,
        ai=AISettings(embed_dims=2),
        data_dir=tmp_path,
        frontend_dir=None,
        ai_disabled=False,
        port=8098,
    )
    client = httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(500))
    )
    pipeline = Pipeline(
        cfg, db_path, ai, client, clock=lambda: NOW, tick_s=30
    )
    try:
        yield pipeline
    finally:
        pipeline.stop()
        client.close()


class _FakePipeline:
    def __init__(self, cfg):
        self._config = cfg
        self.triggered = 0
        self.last_report = None

    def settings(self):
        return Settings()

    def trigger(self):
        self.triggered += 1


# Criterio 1: sacos fuera de la web.


def test_criterio1_retira_saco_mezclado_sin_articulos_y_no_su_filtro_de_7(
    conn,
):
    u = _unit(1.0, 0.0)
    v = _unit(0.0, 1.0)
    mixed = _story_of(
        conn,
        [
            _add(conn, f"mix{i}", u if i < 4 else v, f"Mezcla {i}")
            for i in range(8)
        ],
    )
    small = _story_of(
        conn,
        [
            _add(conn, f"small{i}", u if i < 4 else v, f"Pequeña {i}")
            for i in range(7)
        ],
    )
    half = _story_of(
        conn,
        [
            _add(
                conn,
                f"half{i}",
                u if i < 7 else -u,
                f"Media {i}",
            )
            for i in range(8)
        ],
    )

    stats = clusterer.cluster_pending(
        conn, _NoAI(), ClusterParams(), NOW + timedelta(minutes=1)
    )

    assert stats == models.ClusterStats(
        new_stories=0, joined=0, asked_ai=0, merged=0, retired=1
    )
    rows = {
        row["id"]: row
        for row in conn.execute(
            "SELECT id, mixed_at, closed_at FROM stories"
        ).fetchall()
    }
    assert rows[mixed]["mixed_at"] is not None
    assert rows[mixed]["closed_at"] is not None
    assert rows[small]["mixed_at"] is None
    assert rows[small]["closed_at"] is None
    assert rows[half]["mixed_at"] is None
    assert rows[half]["closed_at"] is None

    feed_ids = {
        bundle.id
        for bundle in storage.stories_for_feed(
            conn, NOW - timedelta(hours=1), None
        )
    }
    assert mixed not in feed_ids
    assert {small, half} <= feed_ids
    assert storage.story_detail(conn, mixed).id == mixed

    report = SimpleNamespace(
        fetched=(),
        new_articles=0,
        enrich=SimpleNamespace(tagged=0),
        cluster=models.ClusterStats(
            new_stories=0, joined=0, asked_ai=0, retired=1
        ),
        purged=0,
        digest=False,
        weekly=False,
        debates=False,
        videos=False,
    )
    assert Pipeline._changed(report) is True


# Criterio 2: foto de AP de un artículo ajeno.


def test_criterio2_foto_ap_ajena_no_sale_y_sale_la_del_mismo_hecho(conn):
    e1 = _unit(1.0, 0.0)
    e2 = _unit(0.0, 1.0)
    lead = _add(conn, "c2lead", e1, "Titular del hecho", source="uno")
    ap_article = _add(
        conn,
        "c2ap",
        e2,
        "Otra noticia",
        source="dos",
        image="https://img.test/ap.jpg",
        credit="AP",
    )
    fact_article = _add(
        conn,
        "c2fact",
        e1,
        "Mismo hecho",
        source="tres",
        image="https://img.test/fact.jpg",
        credit="Reuters",
    )
    story_id = _story_of(conn, [lead, ap_article, fact_article])
    bundle = storage.story_detail(conn, story_id)
    allowed = photo_match.allowed_images(conn, [bundle], {})
    entries = [{"type": "tag", "text": "AP"}]

    unfiltered = serialize.story_photos(bundle, set(), entries, None)
    assert [photo["url"] for photo in unfiltered] == [
        "https://img.test/ap.jpg",
        "https://img.test/fact.jpg",
    ]
    filtered = serialize.story_photos(
        bundle, set(), entries, None, allowed=allowed[story_id]
    )
    assert [photo["url"] for photo in filtered] == [
        "https://img.test/fact.jpg"
    ]


# Criterio 3: sin nadie a 0,60 manda la más parecida; por debajo de 0,45 no.


def test_criterio3_sin_llegar_a_060_solo_la_mas_parecida_y_si_baja_de_045_ninguna(
    conn,
):
    reference = _unit(1.0, 0.0)

    def tilted(cosine):
        return _unit(cosine, math.sqrt(1.0 - cosine * cosine))

    lead = _add(conn, "c3lead", reference, "Hecho principal")
    close_article = _add(
        conn,
        "c3close",
        tilted(0.55),
        "Parecida",
        source="dos",
        image="https://img.test/close.jpg",
    )
    far_article = _add(
        conn,
        "c3far",
        tilted(0.20),
        "Lejana",
        source="dos",
        image="https://img.test/far.jpg",
    )
    close_story = _story_of(conn, [lead, close_article, far_article])

    lead2 = _add(conn, "c3lead2", reference, "Hecho principal dos")
    low_article = _add(
        conn,
        "c3low1",
        tilted(0.40),
        "Baja",
        source="dos",
        image="https://img.test/low1.jpg",
    )
    lower_article = _add(
        conn,
        "c3low2",
        tilted(0.20),
        "Baja dos",
        source="dos",
        image="https://img.test/low2.jpg",
    )
    low_story = _story_of(
        conn, [lead2, low_article, lower_article]
    )
    bundles = [
        storage.story_detail(conn, close_story),
        storage.story_detail(conn, low_story),
    ]

    allowed = photo_match.allowed_images(conn, bundles, {})

    assert allowed[close_story] == frozenset(
        {"https://img.test/close.jpg"}
    )
    assert allowed[low_story] == frozenset()
    assert serialize.story_photos(
        bundles[1], set(), (), None, allowed=allowed[low_story]
    ) == []


# Criterio 4: manda el titular redactado si tiene vector; si no, el artículo.


def test_criterio4_con_redaccion_y_vector_manda_el_titular_redactado(conn):
    e1 = _unit(1.0, 0.0)
    e2 = _unit(0.0, 1.0)
    lead = _add(
        conn,
        "c4lead",
        e1,
        "Titular del medio",
        source="uno",
        image="https://img.test/lead.jpg",
    )
    other = _add(
        conn,
        "c4other",
        e2,
        "Otro enfoque",
        source="dos",
        image="https://img.test/redact.jpg",
    )
    story_id = _story_of(conn, [lead, other])
    storage.save_story_redaction(
        conn,
        story_id,
        "Titular redactado",
        "Entradilla redactada",
        ["Párrafo"],
        "modelo",
        "prompt",
        "input",
        [],
        NOW,
    )
    storage.save_headline_vector(conn, story_id, "Titular redactado", e2)
    bundle = storage.story_detail(conn, story_id)
    redactions = storage.story_redactions(conn, [story_id])

    with_vector = photo_match.allowed_images(conn, [bundle], redactions)
    assert with_vector[story_id] == frozenset(
        {"https://img.test/redact.jpg"}
    )

    storage.save_story_redaction(
        conn,
        story_id,
        "Titular redactado",
        "Entradilla redactada",
        ["Párrafo"],
        "modelo",
        "prompt",
        "input",
        [],
        NOW + timedelta(minutes=1),
    )
    redactions = storage.story_redactions(conn, [story_id])
    without_vector = photo_match.allowed_images(conn, [bundle], redactions)
    assert without_vector[story_id] == frozenset(
        {"https://img.test/lead.jpg"}
    )


# Criterio 5: redacción rehecha y AIError.


def test_criterio5_redaccion_rehecha_pierde_vector_y_ai_error_no_rompe(
    tmp_path, monkeypatch
):
    from laredaccion import redaccion

    monkeypatch.setattr(
        redaccion,
        "process_pending",
        lambda *args, **kwargs: models.RedaccionStats(),
    )
    working = _EmbedAI()
    with _make_pipeline(tmp_path, working) as pipeline:
        conn = pipeline._conn
        lead = _add(conn, "c5lead", _unit(1.0, 0.0), "Titular del medio")
        story_id = storage.create_story(conn, lead)
        errors = []
        settings = Settings(redaccion=RedaccionParams(activada=True))

        assert photo_match.embed_headlines(conn, working) == 0
        assert working.calls == []

        storage.save_story_redaction(
            conn,
            story_id,
            "Titular redactado uno",
            "Entradilla uno",
            ["Párrafo"],
            "modelo",
            "prompt",
            "input",
            [],
            NOW,
        )
        cache = _Cache()
        pipeline._cache = cache

        assert pipeline._run_redaccion(settings, NOW, errors) == 0
        assert errors == []
        assert cache.bumps == 1
        assert story_id in storage.headline_vectors(conn, [story_id])
        expected = (
            models.ARTICLE_EMBED_INSTRUCTION
            + "Titular redactado uno"
            + ". "
            + "Entradilla uno"
        )
        assert working.calls[-1] == ("embed", [expected])

        storage.save_story_redaction(
            conn,
            story_id,
            "Titular redactado dos",
            "Entradilla dos",
            ["Párrafo"],
            "modelo",
            "prompt",
            "input",
            [],
            NOW + timedelta(minutes=1),
        )
        assert storage.headline_vectors(conn, [story_id]) == {}
        assert storage.redactions_without_vector(conn, 10) == [
            (story_id, "Titular redactado dos", "Entradilla dos")
        ]

        failing = _EmbedAI(fail=True)
        pipeline._ai = failing
        assert (
            pipeline._run_redaccion(
                settings, NOW + timedelta(minutes=2), errors
            )
            == 0
        )
        assert errors == []
        assert failing.calls
        assert storage.headline_vectors(conn, [story_id]) == {}
        assert cache.bumps == 1

        next_ai = _EmbedAI()
        pipeline._ai = next_ai
        assert (
            pipeline._run_redaccion(
                settings, NOW + timedelta(minutes=3), errors
            )
            == 0
        )
        assert errors == []
        assert story_id in storage.headline_vectors(conn, [story_id])
        assert next_ai.calls[-1] == (
            "embed",
            [
                models.ARTICLE_EMBED_INSTRUCTION
                + "Titular redactado dos"
                + ". "
                + "Entradilla dos"
            ],
        )
        assert cache.bumps == 2


# Criterio 6: la API aplica el filtro en lista y ficha.


def test_criterio6_api_stories_y_detalle_aplican_el_filtro(tmp_path):
    db_path = tmp_path / "laredaccion.db"
    conn = storage.connect(db_path)
    try:
        storage.sync_sources(
            conn,
            [_source_def(source_id) for source_id in ("uno", "dos", "tres")],
        )
        now = datetime.now(UTC)
        lead = _add(
            conn,
            "c6lead",
            _unit(1.0, 0.0),
            "Titular del hecho",
            source="uno",
            now=now,
        )
        ap_article = _add(
            conn,
            "c6ap",
            _unit(0.0, 1.0),
            "Otra noticia",
            source="dos",
            image="https://img.test/ap6.jpg",
            credit="AP",
            now=now,
        )
        fact_article = _add(
            conn,
            "c6fact",
            _unit(1.0, 0.0),
            "Mismo hecho",
            source="tres",
            image="https://img.test/fact6.jpg",
            credit="Reuters",
            now=now,
        )
        story_id = _story_of(conn, [lead, ap_article, fact_article])
    finally:
        conn.close()

    cfg = Config(
        sources=tuple(
            _source_def(source_id) for source_id in ("uno", "dos", "tres")
        ),
        settings=Settings(),
        ai=AISettings(),
        data_dir=tmp_path,
        frontend_dir=None,
        ai_disabled=True,
        port=8098,
    )
    app = create_app(cfg, db_path, _FakePipeline(cfg), None)
    client = TestClient(app)

    feed = client.get(
        "/api/v1/stories", params={"view": "general", "limit": 40}
    )
    assert feed.status_code == 200
    item = next(
        story for story in feed.json()["items"] if story["id"] == story_id
    )
    assert [photo["url"] for photo in item["photos"]] == [
        "https://img.test/fact6.jpg"
    ]

    detail = client.get(f"/api/v1/stories/{story_id}")
    assert detail.status_code == 200
    assert [photo["url"] for photo in detail.json()["photos"]] == [
        "https://img.test/fact6.jpg"
    ]


# Criterio 7: migraciones a una base vieja.


def test_criterio7_migraciones_anaden_sus_columnas_sin_perder_datos(tmp_path):
    path = tmp_path / "antigua-fotos.sqlite"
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
              sources_json TEXT NOT NULL DEFAULT '[]',
              turn_text TEXT,
              turn_at TEXT
            )
            """
        )
        raw.execute(
            "INSERT INTO stories (id, title, centroid, n_articles, "
            "first_seen, updated_at) VALUES (1, 'Vieja', ?, 2, ?, ?)",
            (
                models.vec_to_blob(
                    np.array([1.0, 0.0], dtype=np.float32)
                ),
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
        story_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(stories)")
        }
        redaction_columns = {
            row["name"]
            for row in conn.execute(
                "PRAGMA table_info(story_redactions)"
            )
        }
        assert "mixed_at" in story_columns
        assert "headline_vector" in redaction_columns
        story = conn.execute(
            "SELECT title, n_articles, mixed_at FROM stories WHERE id = 1"
        ).fetchone()
        assert story["title"] == "Vieja"
        assert story["n_articles"] == 2
        assert story["mixed_at"] is None
        saved = storage.story_redaction(conn, 1)
        assert saved.headline == "Titular"
        assert saved.standfirst == "Entradilla"
        assert saved.paragraphs == ("Párrafo",)
        vector = conn.execute(
            "SELECT headline_vector FROM story_redactions WHERE story_id = 1"
        ).fetchone()["headline_vector"]
        assert vector is None
    finally:
        conn.close()


# Configuración del nuevo umbral.


@pytest.mark.parametrize("value", [-0.1, 0.9])
def test_config_valida_mixed_coherence_entre_cero_y_min_coherence(
    tmp_path, value
):
    assert ClusterParams().mixed_coherence == 0.45
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "sources.yaml").write_text(
        "sources: []\n", encoding="utf-8"
    )
    (config_dir / "settings.yaml").write_text(
        "settings:\n"
        "  cluster:\n"
        f"    mixed_coherence: {value}\n"
        "ai: {}\n",
        encoding="utf-8",
    )
    with pytest.raises(config.ConfigError, match="mixed_coherence"):
        config.load_config(config_dir, {"LAREDACCION_AI_KEY": "x"})
