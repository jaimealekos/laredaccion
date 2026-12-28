"""Pruebas del ciclo por cuenta y del resumen del administrador (A12)."""

from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest

from laredaccion import accounts, digest, models, storage, userdata, xbot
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


def test_resumen_usa_los_ajustes_del_primer_administrador(
    tmp_path, monkeypatch
):
    db_path = tmp_path / "laredaccion.db"
    conn = storage.connect(db_path)
    storage.sync_sources(conn, [_source()])
    admin = accounts.create_user(
        conn, "admin", "admin@example.com", is_admin=True
    )
    userdata.set_user_overrides(
        conn, admin.id, {"weights": {"editorial": 0.1, "freshness": 0.9}}
    )
    conn.close()

    pipeline = Pipeline(
        _config(tmp_path), db_path, FakeAI(), FakeHTTP()
    )
    captured = {}

    def fake_generate(conn, ai, settings, now):
        captured["weights"] = settings.weights
        return None

    monkeypatch.setattr(digest, "generate_digest", fake_generate)
    try:
        assert pipeline._maybe_digest(Settings(digest_hour=0), NOW) is True
        assert captured["weights"].editorial == 0.1
        assert captured["weights"].freshness == 0.9
    finally:
        pipeline.stop()


@pytest.mark.parametrize(
    ("x_mode", "frontend", "expected"),
    [
        ("twikit", Path("/web"), Path("/web/fonts")),
        ("twikit", None, None),
        ("api", Path("/web"), None),
    ],
)
def test_el_resumen_lleva_imagen_solo_con_twikit_y_fuentes(
    tmp_path, monkeypatch, x_mode, frontend, expected
):
    db_path = tmp_path / "laredaccion.db"
    storage.connect(db_path).close()
    config = replace(_config(tmp_path), x_mode=x_mode, frontend_dir=frontend)
    pipeline = Pipeline(config, db_path, FakeAI(), FakeHTTP())
    captured = []
    monkeypatch.setattr(digest, "generate_digest", lambda *args: None)
    monkeypatch.setattr(pipeline, "_x_ready", lambda: True)
    monkeypatch.setattr(
        xbot,
        "enqueue_daily_report",
        lambda *args, fonts_dir: captured.append(fonts_dir),
    )
    try:
        settings = Settings(digest_hour=0, x_post_digest=True)
        assert pipeline._maybe_digest(settings, NOW) is True
        assert captured == [expected]
    finally:
        pipeline.stop()
