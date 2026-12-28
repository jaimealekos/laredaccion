"""Pruebas de la simplificación del 22/12/2026, sin red."""

import math
from datetime import datetime, timezone

import numpy as np
import pytest
from fastapi.testclient import TestClient

from laredaccion import accounts, models, ranker, storage, userdata
from laredaccion.api import create_app
from laredaccion.config import (
    AISettings,
    Config,
    RankWeights,
    Settings,
    apply_overrides,
)

UTC = timezone.utc
NOW = datetime.now(timezone.utc)
PASSWORD = "clave-secreta"


class FakePipeline:
    def __init__(self, config, db_path):
        self._config = config
        self._db_path = db_path
        self.last_report = None

    def settings(self):
        conn = storage.connect(self._db_path)
        try:
            return apply_overrides(
                self._config.settings, userdata.get_overrides(conn)
            )
        finally:
            conn.close()

    def trigger(self):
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


def _seed_story(conn, path="https://uno.example/a", title="Titular"):
    article_id = storage.record_fetch(
        conn,
        "uno",
        models.FetchOutcome(
            ok=True,
            error=None,
            items=(
                models.RawItem(
                    source_id="uno",
                    url=path,
                    title=title,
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
                embedding=np.asarray([1.0, 0.0], dtype=np.float32),
            )
        ],
    )
    article = storage.articles_by_ids(conn, [article_id])[0]
    story_id = storage.create_story(conn, article)
    return article_id, story_id


def _app(tmp_path):
    db_path = tmp_path / "laredaccion.db"
    conn = storage.connect(db_path)
    storage.sync_sources(conn, [_source()])
    _article_id, story_id = _seed_story(conn)
    admin = accounts.create_user(
        conn, "admin", "admin@example.com", is_admin=True
    )
    accounts.set_password(conn, admin.id, PASSWORD)
    lector = accounts.create_user(conn, "lector", "lector@example.com")
    accounts.set_password(conn, lector.id, PASSWORD)
    conn.close()
    config = Config(
        sources=(_source(),),
        settings=Settings(),
        ai=AISettings(),
        data_dir=tmp_path,
        frontend_dir=None,
        ai_disabled=True,
        port=8098,
    )
    app = create_app(
        config, db_path, FakePipeline(config, db_path), None
    )
    return app, db_path, admin.id, lector.id, story_id


def _login(app, login):
    client = TestClient(app)
    response = client.post(
        "/api/v1/auth/login",
        json={"login": login, "password": PASSWORD},
    )
    assert response.status_code == 200, response.text
    return client


def test_para_mi_y_v1_dan_error_con_y_sin_sesion_y_views_solo_fijas(tmp_path):
    app, _db, _admin_id, _lector_id, _story_id = _app(tmp_path)
    anonymous = TestClient(app)
    with_session = _login(app, "lector")

    for client in (anonymous, with_session):
        views = client.get("/api/v1/views")
        assert views.status_code == 200
        assert [item["key"] for item in views.json()["items"]] == [
            "general",
            "nacional",
            "internacional",
            "deportes",
        ]
        for key in ("para-mi", "v1"):
            response = client.get("/api/v1/stories", params={"view": key})
            assert response.status_code == 404
            assert "error" in response.json()


def test_cuenta_con_ajustes_retirados_carga_y_ve_la_portada(tmp_path):
    app, db_path, _admin_id, lector_id, _story_id = _app(tmp_path)
    conn = storage.connect(db_path)
    try:
        userdata.set_user_overrides(
            conn,
            lector_id,
            {
                "profile_text": "me gusta la ciencia",
                "weights": {
                    "interest": 0.5,
                    "editorial": 0.3,
                    "freshness": 0.2,
                },
            },
        )
    finally:
        conn.close()

    client = _login(app, "lector")
    settings = client.get("/api/v1/settings")
    assert settings.status_code == 200
    assert "profile_text" not in settings.json()
    assert "interest" not in settings.json()["weights"]
    assert settings.json()["weights"] == {"editorial": 0.3, "freshness": 0.2}

    stories = client.get("/api/v1/stories", params={"view": "general"})
    assert stories.status_code == 200
    assert stories.json()["items"]


def test_pesos_guardados_solo_con_interes_usan_los_por_defecto(tmp_path):
    conn = storage.connect(tmp_path / "datos.sqlite")
    try:
        user = accounts.create_user(
            conn, "lector", "lector@example.com"
        )
        userdata.set_user_overrides(
            conn, user.id, {"weights": {"interest": 0.9}}
        )
        overrides = userdata.get_user_overrides(conn, user.id)
        assert overrides == {}
        settings = apply_overrides(Settings(), overrides)
        assert settings.weights == RankWeights(
            editorial=0.6, freshness=0.4
        )

        userdata.set_user_overrides(
            conn,
            user.id,
            {"weights": {"interest": 0.9, "editorial": 0.0, "freshness": 0.0}},
        )
        overrides = userdata.get_user_overrides(conn, user.id)
        assert overrides == {}
        assert apply_overrides(Settings(), overrides).weights == settings.weights
    finally:
        conn.close()


def test_base_antigua_con_tablas_retiradas_conserva_datos_y_borra_articulos(
    tmp_path,
):
    path = tmp_path / "antigua.sqlite"
    conn = storage.connect(path)
    try:
        storage.sync_sources(conn, [_source()])
        article_id, _story_id = _seed_story(conn)
        user = accounts.create_user(
            conn, "admin", "admin@example.com", is_admin=True
        )
        with conn:
            conn.executescript(
                """
                CREATE TABLE events (
                  id INTEGER PRIMARY KEY,
                  article_id INTEGER NOT NULL REFERENCES articles(id)
                    ON DELETE CASCADE,
                  type TEXT NOT NULL,
                  ms INTEGER NOT NULL,
                  ts TEXT NOT NULL
                );
                CREATE TABLE profile (
                  id INTEGER PRIMARY KEY CHECK (id = 1),
                  weights TEXT NOT NULL,
                  vector BLOB,
                  text_hash TEXT NOT NULL,
                  text_vector BLOB,
                  updated_at TEXT NOT NULL
                );
                CREATE TABLE user_profiles (
                  user_id INTEGER PRIMARY KEY REFERENCES users(id)
                    ON DELETE CASCADE,
                  weights TEXT NOT NULL,
                  vector BLOB,
                  text_hash TEXT NOT NULL,
                  text_vector BLOB,
                  updated_at TEXT NOT NULL
                );
                CREATE TABLE views (
                  id INTEGER PRIMARY KEY,
                  name TEXT NOT NULL UNIQUE,
                  description TEXT NOT NULL,
                  embedding BLOB NOT NULL,
                  created_at TEXT NOT NULL
                );
                CREATE TABLE view_matches (
                  view_id INTEGER NOT NULL REFERENCES views(id)
                    ON DELETE CASCADE,
                  article_id INTEGER NOT NULL REFERENCES articles(id)
                    ON DELETE CASCADE,
                  match INTEGER NOT NULL,
                  PRIMARY KEY (view_id, article_id)
                );
                CREATE TABLE view_creations (
                  user_id INTEGER NOT NULL REFERENCES users(id)
                    ON DELETE CASCADE,
                  day TEXT NOT NULL,
                  count INTEGER NOT NULL DEFAULT 0,
                  PRIMARY KEY (user_id, day)
                );
                """
            )
            conn.execute(
                "INSERT INTO events (article_id, type, ms, ts) "
                "VALUES (?, 'open', 100, ?)",
                (article_id, NOW.isoformat()),
            )
            conn.execute(
                "INSERT INTO profile (id, weights, text_hash, updated_at) "
                "VALUES (1, '{}', '', ?)",
                (NOW.isoformat(),),
            )
            conn.execute(
                "INSERT INTO user_profiles "
                "(user_id, weights, text_hash, updated_at) "
                "VALUES (?, '{}', '', ?)",
                (user.id, NOW.isoformat()),
            )
            conn.execute(
                "INSERT INTO views (id, name, description, embedding, "
                "created_at) VALUES (1, 'Ciencia', 'x', X'00', ?)",
                (NOW.isoformat(),),
            )
            conn.execute(
                "INSERT INTO view_matches (view_id, article_id, match) "
                "VALUES (1, ?, 1)",
                (article_id,),
            )
            conn.execute(
                "INSERT INTO view_creations (user_id, day, count) "
                "VALUES (?, '2026-12-22', 1)",
                (user.id,),
            )
    finally:
        conn.close()

    conn = storage.connect(path)
    try:
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert {
            "events",
            "profile",
            "user_profiles",
            "views",
            "view_matches",
            "view_creations",
        } <= tables
        assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM view_matches").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM profile").fetchone()[0] == 1
        assert (
            conn.execute("SELECT COUNT(*) FROM user_profiles").fetchone()[0]
            == 1
        )
        assert (
            conn.execute("SELECT COUNT(*) FROM view_creations").fetchone()[0]
            == 1
        )

        with conn:
            conn.execute("DELETE FROM articles WHERE id = ?", (article_id,))

        assert (
            conn.execute(
                "SELECT COUNT(*) FROM articles WHERE id = ?", (article_id,)
            ).fetchone()[0]
            == 0
        )
        assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0
        assert (
            conn.execute("SELECT COUNT(*) FROM view_matches").fetchone()[0]
            == 0
        )
        assert conn.execute("SELECT COUNT(*) FROM profile").fetchone()[0] == 1
    finally:
        conn.close()


def test_base_nueva_no_crea_tablas_retiradas(tmp_path):
    conn = storage.connect(tmp_path / "nueva.sqlite")
    try:
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    finally:
        conn.close()

    assert not {
        "events",
        "profile",
        "user_profiles",
        "views",
        "view_matches",
        "view_creations",
    } & tables


def test_general_mantiene_orden_y_nota_con_los_pesos_por_defecto(tmp_path):
    conn = storage.connect(tmp_path / "datos.sqlite")
    try:
        storage.sync_sources(conn, [_source()])
        _first, first_story = _seed_story(
            conn, "https://uno.example/a", "Primera"
        )
        _second, second_story = _seed_story(
            conn, "https://uno.example/b", "Segunda"
        )
        settings = Settings()
        assert settings.weights == RankWeights(
            editorial=0.6, freshness=0.4
        )
        feed = ranker.build_feed(
            conn, settings, "general", NOW, 10, 0
        )

        # La segunda historia es la única con artículo en la portada actual.
        assert [item.bundle.id for item in feed] == [
            second_story,
            first_story,
        ]
        assert feed[0].score == pytest.approx(math.log(2) + 0.15 * 3)
        assert feed[1].score == pytest.approx(0.15 * 3)
        assert [item.score for item in feed] == sorted(
            (item.score for item in feed), reverse=True
        )
    finally:
        conn.close()


def test_patch_con_profile_text_da_error(tmp_path):
    app, _db, _admin_id, _lector_id, _story_id = _app(tmp_path)
    client = _login(app, "lector")

    response = client.patch(
        "/api/v1/settings", json={"profile_text": "me interesa la ciencia"}
    )

    assert response.status_code == 400
    assert "profile_text" in response.json()["error"]


def test_un_peso_a_cero_sin_interest_se_conserva(tmp_path):
    app, db_path, _admin_id, lector_id, _story_id = _app(tmp_path)
    client = _login(app, "lector")

    response = client.patch("/api/v1/settings", json={"weights": {"editorial": 0}})

    assert response.status_code == 200, response.text
    assert response.json()["weights"]["editorial"] == 0
    conn = storage.connect(db_path)
    try:
        assert userdata.get_user_overrides(conn, lector_id)["weights"] == {
            "editorial": 0
        }
    finally:
        conn.close()
