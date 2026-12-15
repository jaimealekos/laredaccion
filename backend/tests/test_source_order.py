"""Pruebas del orden de periódicos por cuenta y categoría (cambio 2)."""

from datetime import datetime, timezone
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from laredaccion import accounts, models, ranker, storage, userdata
from laredaccion.api import create_app
from laredaccion.config import AISettings, Config, Settings

UTC = timezone.utc
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
ADMIN_PASSWORD = "admin-secreto"
USER_PASSWORD = "lector-secreto"


class FakePipeline:
    def __init__(self, config):
        self._config = config
        self.last_report = None

    def settings(self):
        return self._config.settings

    def trigger(self):
        pass


def _source(source_id, name, category="general"):
    return models.SourceDef(
        id=source_id,
        name=name,
        category=category,
        home_url=f"https://{source_id}.example",
        rss_urls=(),
        scrape_home=True,
        selector=None,
    )


def _sources():
    return [
        _source("abc", "ABC"),
        _source("as", "As", "deportes"),
        _source("eldiario", "elDiario.es"),
        _source("elpais", "El País"),
        _source("marca", "Marca", "deportes"),
        _source("publico", "Público"),
    ]


def _config(tmp_path, sources):
    return Config(
        sources=tuple(sources),
        settings=Settings(),
        ai=AISettings(),
        data_dir=tmp_path,
        frontend_dir=None,
        ai_disabled=True,
        port=8098,
    )


def _make(tmp_path, sources=None):
    sources = list(sources or _sources())
    db_path = tmp_path / "lar.db"
    conn = storage.connect(db_path)
    try:
        storage.sync_sources(conn, sources)
        admin = accounts.create_user(
            conn, "admin", "admin@example.com", is_admin=True
        )
        accounts.set_password(conn, admin.id, ADMIN_PASSWORD)
        user = accounts.create_user(conn, "lector", "lector@example.com")
        accounts.set_password(conn, user.id, USER_PASSWORD)
    finally:
        conn.close()

    config = _config(tmp_path, sources)
    app = create_app(config, db_path, FakePipeline(config), None)
    return SimpleNamespace(
        app=app,
        db_path=db_path,
        sources=sources,
        admin_id=admin.id,
        user_id=user.id,
    )


def _client(context, login=None, password=None):
    client = TestClient(context.app)
    if login is not None:
        response = client.post(
            "/api/v1/auth/login",
            json={"login": login, "password": password},
        )
        assert response.status_code == 200, response.text
    return client


def _article(article_id, source_id, title, position, topic="sociedad"):
    return models.Article(
        id=article_id,
        source_id=source_id,
        url=f"https://{source_id}.example/{article_id}",
        title=title,
        summary=None,
        section=None,
        image=None,
        published_at=None,
        first_seen=NOW,
        last_seen=NOW,
        topic=topic,
        subtopic=None,
        entities=(),
        kind="noticia",
        scope="espana",
        embedding=None,
        story_id=None,
    )


def _appearance(article_id, source_id, position):
    return models.Appearance(
        article_id=article_id,
        source_id=source_id,
        position=position,
        heading_level=None,
    )


def _bundle(articles, appearances=()):
    return models.StoryBundle(
        id=1,
        title=articles[0].title,
        first_seen=NOW,
        updated_at=NOW,
        articles=tuple(articles),
        appearances=tuple(appearances),
        source_names={
            article.source_id: article.source_id for article in articles
        },
    )


# apply_source_order ---------------------------------------------------------


def test_apply_source_order_vacio_devuelve_el_mismo_bundle():
    articles = [
        _article(1, "abc", "Titular ABC", 0),
        _article(2, "elpais", "Titular El País", 5),
    ]
    bundle = _bundle(articles)

    assert ranker.apply_source_order(bundle, ()) is bundle


def test_apply_source_order_pone_primero_el_medio_preferido():
    articles = [
        _article(1, "abc", "Titular ABC", 0),
        _article(2, "elpais", "Titular El País", 5),
        _article(3, "publico", "Titular Público", 8),
    ]
    appearances = [
        _appearance(1, "abc", 0),
        _appearance(2, "elpais", 5),
        _appearance(3, "publico", 8),
    ]
    bundle = _bundle(articles, appearances)

    ordered = ranker.apply_source_order(bundle, ("elpais", "publico"))

    assert [article.source_id for article in ordered.articles] == [
        "elpais",
        "publico",
        "abc",
    ]
    assert ordered.title == "Titular El País"
    assert ordered.appearances == bundle.appearances
    assert ordered.source_names == bundle.source_names


def test_apply_source_order_deja_detras_los_medios_no_listados():
    articles = [
        _article(1, "publico", "Titular Público", 0),
        _article(2, "abc", "Titular ABC", 5),
        _article(3, "elpais", "Titular El País", 8),
    ]
    bundle = _bundle(articles)

    ordered = ranker.apply_source_order(bundle, ("abc",))

    assert [article.source_id for article in ordered.articles] == [
        "abc",
        "publico",
        "elpais",
    ]
    assert ordered.title == "Titular ABC"


def test_apply_source_order_no_cambia_la_nota_de_la_historia():
    articles = [
        _article(1, "abc", "Titular ABC", 0),
        _article(2, "elpais", "Titular El País", 5),
    ]
    appearances = [_appearance(1, "abc", 0), _appearance(2, "elpais", 5)]
    bundle = _bundle(articles, appearances)

    before = ranker.rank([bundle], None, Settings(), NOW, False)[0]
    ordered = ranker.apply_source_order(bundle, ("elpais", "abc"))
    after = ranker.rank([ordered], None, Settings(), NOW, False)[0]

    assert after.score == pytest.approx(before.score)
    assert after.bundle.title == "Titular El País"


def test_apply_source_order_conserva_el_titular_generado():
    articles = [
        _article(1, "abc", "Titular ABC", 0),
        _article(2, "elpais", "Titular El País", 5),
    ]
    bundle = _bundle(articles)
    bundle = models.StoryBundle(
        **{
            **bundle.__dict__,
            "generated_title": "Titular generado",
            "generated_at": NOW,
        }
    )

    ordered = ranker.apply_source_order(bundle, ("elpais", "abc"))

    assert ordered.generated_title == "Titular generado"
    assert ordered.generated_at == NOW
    assert ordered.title == "Titular El País"


def test_without_excluded_conserva_el_titular_generado():
    articles = [
        _article(1, "abc", "Titular ABC", 0),
        _article(2, "publico", "Titular Público", 5),
    ]
    bundle = _bundle(articles)
    bundle = models.StoryBundle(
        **{
            **bundle.__dict__,
            "generated_title": "Titular generado",
            "generated_at": NOW,
        }
    )

    filtered = ranker._without_excluded(bundle, frozenset({"publico"}))

    assert filtered is not None
    assert filtered.generated_title == "Titular generado"
    assert filtered.generated_at == NOW


# GET/PUT /me/sources --------------------------------------------------------


def test_me_sources_requiere_sesion(tmp_path):
    context = _make(tmp_path)
    anonymous = _client(context)

    assert anonymous.get("/api/v1/me/sources").status_code == 401
    assert (
        anonymous.put(
            "/api/v1/me/sources", json={"excluded": [], "order": {}}
        ).status_code
        == 401
    )


def test_me_sources_guarda_y_devuelve_el_objeto_por_categoria(tmp_path):
    context = _make(tmp_path)
    user = _client(context, "lector", USER_PASSWORD)

    saved = user.put(
        "/api/v1/me/sources",
        json={
            "excluded": ["publico"],
            "order": {
                "general": ["abc", "elpais", "abc", "publico"],
                "deportes": ["marca", "as", "marca"],
            },
        },
    )
    assert saved.status_code == 200
    assert saved.json() == {
        "excluded": ["publico"],
        "order": {
            "general": ["abc", "elpais"],
            "deportes": ["marca", "as"],
        },
    }
    assert user.get("/api/v1/me/sources").json() == saved.json()


def test_me_sources_lista_antigua_se_reparte_por_categoria(tmp_path):
    context = _make(tmp_path)
    user = _client(context, "lector", USER_PASSWORD)

    conn = storage.connect(context.db_path)
    try:
        userdata.set_user_overrides(
            conn,
            context.user_id,
            {
                "source_order": [
                    "marca",
                    "abc",
                    "no-existe",
                    "as",
                    "elpais",
                ]
            },
        )
    finally:
        conn.close()

    assert user.get("/api/v1/me/sources").json() == {
        "excluded": [],
        "order": {
            "general": ["abc", "elpais"],
            "deportes": ["marca", "as"],
        },
    }


def test_me_sources_categoria_desconocida_y_fuente_de_otra_categoria(tmp_path):
    context = _make(tmp_path)
    user = _client(context, "lector", USER_PASSWORD)

    unknown_category = user.put(
        "/api/v1/me/sources",
        json={"excluded": [], "order": {"otra": ["abc"]}},
    )
    assert unknown_category.status_code == 400
    assert unknown_category.json()["error"] == "La categoría 'otra' no existe"

    unknown_source = user.put(
        "/api/v1/me/sources",
        json={"excluded": [], "order": {"general": ["no-existe"]}},
    )
    assert unknown_source.status_code == 400
    assert unknown_source.json()["error"] == "La fuente 'no-existe' no existe"

    wrong_category = user.put(
        "/api/v1/me/sources",
        json={"excluded": [], "order": {"general": ["marca"]}},
    )
    assert wrong_category.status_code == 400
    assert (
        wrong_category.json()["error"]
        == "La fuente 'marca' no es de la categoría 'general'"
    )


def test_me_sources_category_ausente_conserva_la_guardada(tmp_path):
    context = _make(tmp_path)
    user = _client(context, "lector", USER_PASSWORD)

    assert (
        user.put(
            "/api/v1/me/sources",
            json={
                "excluded": [],
                "order": {
                    "general": ["abc", "elpais"],
                    "deportes": ["marca", "as"],
                },
            },
        ).status_code
        == 200
    )

    saved = user.put(
        "/api/v1/me/sources",
        json={"excluded": ["as"], "order": {"general": ["elpais"]}},
    )
    assert saved.json() == {
        "excluded": ["as"],
        "order": {
            "general": ["elpais"],
            "deportes": ["marca"],
        },
    }


def test_me_sources_order_ausente_conserva_todo_filtrado(tmp_path):
    context = _make(tmp_path)
    user = _client(context, "lector", USER_PASSWORD)

    assert (
        user.put(
            "/api/v1/me/sources",
            json={
                "excluded": [],
                "order": {
                    "general": ["abc", "elpais"],
                    "deportes": ["marca", "as"],
                },
            },
        ).status_code
        == 200
    )
    kept = user.put(
        "/api/v1/me/sources",
        json={"excluded": ["publico", "elpais"]},
    )
    assert kept.json() == {
        "excluded": ["elpais", "publico"],
        "order": {
            "general": ["abc"],
            "deportes": ["marca", "as"],
        },
    }

    conn = storage.connect(context.db_path)
    try:
        storage.remove_source(conn, "marca")
    finally:
        conn.close()

    assert user.get("/api/v1/me/sources").json() == {
        "excluded": ["elpais", "publico"],
        "order": {
            "general": ["abc"],
            "deportes": ["as"],
        },
    }


def test_me_sources_incluye_categorias_con_fuentes_desactivadas(tmp_path):
    context = _make(tmp_path)
    user = _client(context, "lector", USER_PASSWORD)

    conn = storage.connect(context.db_path)
    try:
        storage.update_source(
            conn, "marca", enabled=False, cadence_min=None
        )
        storage.update_source(conn, "as", enabled=False, cadence_min=None)
    finally:
        conn.close()

    assert user.get("/api/v1/me/sources").json() == {
        "excluded": [],
        "order": {
            "general": [],
            "deportes": [],
        },
    }


def test_me_sources_ordena_general_primero_y_el_resto_alfabetico(tmp_path):
    sources = [
        _source("arte", "Arte", "cultura"),
        _source("abc", "ABC"),
        _source("as", "As", "deportes"),
    ]
    context = _make(tmp_path, sources)
    user = _client(context, "lector", USER_PASSWORD)

    assert list(user.get("/api/v1/me/sources").json()["order"]) == [
        "general",
        "cultura",
        "deportes",
    ]


# efecto en el feed ----------------------------------------------------------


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


def _seed_article(
    conn, source_id, key, title, position, topic="sociedad", seen=NOW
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
                embedding=np.array([1.0, 0.0], dtype=np.float32),
            )
        ],
    )
    return storage.articles_by_ids(conn, [ids[0]])[0]


def test_build_feed_elige_el_order_de_la_categoria_de_cada_historia(tmp_path):
    conn = storage.connect(tmp_path / "lar.db")
    try:
        storage.sync_sources(conn, _sources())
        abc = _seed_article(conn, "abc", 1, "General ABC", 0)
        elpais = _seed_article(conn, "elpais", 2, "General El País", 5)
        marca = _seed_article(
            conn, "marca", 3, "Deportes Marca", 0, topic="deportes"
        )
        as_ = _seed_article(
            conn, "as", 4, "Deportes As", 5, topic="deportes"
        )
        general_id = storage.create_story(conn, abc)
        storage.assign_story(conn, elpais.id, general_id)
        sports_id = storage.create_story(conn, marca)
        storage.assign_story(conn, as_.id, sports_id)
        user = accounts.create_user(conn, "lector", "lector@example.com")

        orders = {
            "general": ("elpais", "abc"),
            "deportes": ("as", "marca"),
        }
        general_feed = ranker.build_feed(
            conn, Settings(), "general", NOW, 10, 0, user.id,
            source_orders=orders,
        )
        general = next(
            item for item in general_feed if item.bundle.id == general_id
        )
        assert [a.source_id for a in general.bundle.articles] == [
            "elpais",
            "abc",
        ]
        assert general.bundle.title == "General El País"

        sports_feed = ranker.build_feed(
            conn, Settings(), "deportes", NOW, 10, 0, user.id,
            source_orders=orders,
        )
        sports = next(
            item for item in sports_feed if item.bundle.id == sports_id
        )
        assert [a.source_id for a in sports.bundle.articles] == [
            "as",
            "marca",
        ]
        assert sports.bundle.title == "Deportes As"
    finally:
        conn.close()


def test_build_feed_deja_detras_la_fuente_fuera_de_su_lista(tmp_path):
    conn = storage.connect(tmp_path / "lar.db")
    try:
        storage.sync_sources(conn, _sources())
        abc = _seed_article(conn, "abc", 1, "General ABC", 0)
        elpais = _seed_article(conn, "elpais", 2, "General El País", 5)
        publico = _seed_article(conn, "publico", 3, "General Público", 8)
        story_id = storage.create_story(conn, abc)
        storage.assign_story(conn, elpais.id, story_id)
        storage.assign_story(conn, publico.id, story_id)
        user = accounts.create_user(conn, "lector", "lector@example.com")

        without_order = ranker.build_feed(
            conn, Settings(), "general", NOW, 10, 0, user.id
        )
        with_order = ranker.build_feed(
            conn, Settings(), "general", NOW, 10, 0, user.id,
            source_orders={"general": ("elpais",)},
        )

        assert with_order[0].bundle.articles[0].source_id == "elpais"
        assert with_order[0].bundle.title == "General El País"
        assert with_order[0].score == pytest.approx(
            without_order[0].score
        )
    finally:
        conn.close()


def test_stories_usa_el_order_de_cada_categoria_guardado(tmp_path):
    context = _make(tmp_path)
    conn = storage.connect(context.db_path)
    try:
        seen = datetime.now(UTC)
        abc = _seed_article(conn, "abc", 1, "General ABC", 0, seen=seen)
        elpais = _seed_article(
            conn, "elpais", 2, "General El País", 5, seen=seen
        )
        general_id = storage.create_story(conn, abc)
        storage.assign_story(conn, elpais.id, general_id)
    finally:
        conn.close()

    user = _client(context, "lector", USER_PASSWORD)
    assert (
        user.put(
            "/api/v1/me/sources",
            json={
                "excluded": [],
                "order": {"general": ["elpais", "abc"]},
            },
        ).status_code
        == 200
    )
    items = user.get(
        "/api/v1/stories", params={"view": "general"}
    ).json()["items"]
    assert [article["source_id"] for article in items[0]["articles"]] == [
        "elpais",
        "abc",
    ]
    assert items[0]["title"] == "General El País"


def test_story_detail_usa_el_order_de_la_categoria_de_la_historia(tmp_path):
    context = _make(tmp_path)
    conn = storage.connect(context.db_path)
    try:
        seen = datetime.now(UTC)
        marca = _seed_article(
            conn, "marca", 3, "Deportes Marca", 0, topic="deportes", seen=seen
        )
        as_ = _seed_article(
            conn, "as", 4, "Deportes AS", 5, topic="deportes", seen=seen
        )
        abc = _seed_article(conn, "abc", 1, "General ABC", 0, seen=seen)
        elpais = _seed_article(
            conn, "elpais", 2, "General El País", 5, seen=seen
        )
        sports_id = storage.create_story(conn, marca)
        storage.assign_story(conn, as_.id, sports_id)
        general_id = storage.create_story(conn, abc)
        storage.assign_story(conn, elpais.id, general_id)
    finally:
        conn.close()

    user = _client(context, "lector", USER_PASSWORD)
    saved = user.put(
        "/api/v1/me/sources",
        json={
            "excluded": [],
            "order": {
                "general": ["elpais", "abc"],
                "deportes": ["as", "marca"],
            },
        },
    )
    assert saved.status_code == 200, saved.text

    sports = user.get(f"/api/v1/stories/{sports_id}").json()
    assert [article["source_id"] for article in sports["articles"]] == [
        "as",
        "marca",
    ]
    assert sports["title"] == "Deportes AS"

    general = user.get(f"/api/v1/stories/{general_id}").json()
    assert [article["source_id"] for article in general["articles"]] == [
        "elpais",
        "abc",
    ]
    assert general["title"] == "General El País"
