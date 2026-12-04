"""Pruebas del ciclo por cuenta y del resumen del administrador (A12)."""

from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from laredaccion import accounts, digest, models, storage, userdata
from laredaccion.config import AISettings, Config, Settings
from laredaccion.pipeline import Pipeline

UTC = timezone.utc
NOW = datetime(2026, 12, 3, 8, 0, tzinfo=UTC)


class FakeAI:
    def __init__(self):
        self.embed_calls = []
        self.ready = True
        self.problem = None

    def embed(self, kind, texts):
        self.embed_calls.append(list(texts))
        return np.zeros((len(texts), 2), dtype=np.float32)


class FakeHTTP:
    pass


def _source():
    return models.SourceDef(
        id="uno",
        name="Uno",
        category="general",
        home_url="https://uno.example",
        rss_urls=(),
        scrape_home=True,
        selector=None,
    )


def _config(tmp_path):
    return Config(
        sources=(_source(),),
        settings=Settings(),
        ai=AISettings(),
        data_dir=tmp_path,
        frontend_dir=None,
        ai_disabled=True,
        port=8098,
    )


def _article(conn, slug, topic):
    ids = storage.record_fetch(
        conn,
        "uno",
        models.FetchOutcome(
            ok=True,
            error=None,
            items=(
                models.RawItem(
                    source_id="uno",
                    url=f"https://uno.example/{slug}",
                    title=f"Titular {slug}",
                    summary=None,
                    section=None,
                    image=None,
                    published_at=NOW,
                    position=0,
                    heading_level=1,
                ),
            ),
        ),
        NOW,
    )
    storage.save_enrichment(
        conn,
        [
            models.Enrichment(
                article_id=ids[0],
                topic=topic,
                subtopic=None,
                entities=(),
                kind="noticia",
                scope="espana",
                embedding=np.asarray([1.0, 0.0], dtype=np.float32),
            )
        ],
    )
    return ids[0]


def test_ciclo_recalcula_el_perfil_de_cada_cuenta(tmp_path, monkeypatch):
    db_path = tmp_path / "laredaccion.db"
    conn = storage.connect(db_path)
    storage.sync_sources(conn, [_source()])
    admin = accounts.create_user(
        conn, "admin", "admin@example.com", is_admin=True
    )
    lector = accounts.create_user(conn, "lector", "lector@example.com")
    sport = _article(conn, "sport", "deportes")
    culture = _article(conn, "culture", "cultura")
    userdata.add_events(
        conn,
        admin.id,
        [models.NewEvent(article_id=sport, type="open", ms=0, ts=NOW)],
    )
    userdata.add_events(
        conn,
        lector.id,
        [models.NewEvent(article_id=culture, type="open", ms=0, ts=NOW)],
    )
    conn.close()

    pipeline = Pipeline(
        _config(tmp_path), db_path, FakeAI(), FakeHTTP()
    )
    try:
        updated = pipeline._update_profiles(Settings(), NOW)
        assert updated == 2
        admin_profile = userdata.load_profile(pipeline._conn, admin.id)
        lector_profile = userdata.load_profile(pipeline._conn, lector.id)
        assert "topic:deportes" in admin_profile.weights
        assert "topic:deportes" not in lector_profile.weights
        assert "topic:cultura" in lector_profile.weights
    finally:
        pipeline.stop()


def test_resumen_usa_al_primer_administrador(tmp_path, monkeypatch):
    db_path = tmp_path / "laredaccion.db"
    conn = storage.connect(db_path)
    storage.sync_sources(conn, [_source()])
    admin = accounts.create_user(
        conn, "admin", "admin@example.com", is_admin=True
    )
    conn.close()

    pipeline = Pipeline(
        _config(tmp_path), db_path, FakeAI(), FakeHTTP()
    )
    captured = {}

    def fake_generate(conn, ai, settings, now, user_id=None):
        captured["user_id"] = user_id
        return None

    monkeypatch.setattr(digest, "generate_digest", fake_generate)
    try:
        assert pipeline._maybe_digest(Settings(digest_hour=0), NOW) is True
        assert captured["user_id"] == admin.id
    finally:
        pipeline.stop()
