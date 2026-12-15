"""Pruebas de periódicos por usuario y orden alfabético (criterios A1-A4)."""

from datetime import datetime, timezone
from types import SimpleNamespace

import numpy as np
from fastapi.testclient import TestClient

from laredaccion import accounts, models, ranker, storage, userdata
from laredaccion.api import create_app
from laredaccion.config import AISettings, Config, Settings

UTC = timezone.utc
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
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


def _source(source_id, name):
    return models.SourceDef(
        id=source_id,
        name=name,
        category="general",
        home_url=f"https://{source_id}.example",
        rss_urls=(),
        scrape_home=True,
        selector=None,
    )


def _sources():
    return [
        _source("abc", "ABC"),
        _source("eldiario", "elDiario.es"),
        _source("elpais", "El País"),
        _source("infolibre", "infoLibre"),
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
        user = accounts.create_user(
            conn, "lector", "lector@example.com"
        )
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
    conn,
    source_id,
    key,
    title,
    *,
    kind="noticia",
    topic="sociedad",
    position=0,
    seen=NOW,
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
                kind=kind,
                scope="espana",
                embedding=np.array([1.0, 0.0], dtype=np.float32),
            )
        ],
    )
    return storage.articles_by_ids(conn, [ids[0]])[0]


# A1: orden alfabético real (sin tildes ni mayúsculas). El espacio sigue
# contando, como en el criterio 3: «El País» va antes que «elDiario.es».
def test_list_sources_y_source_status_orden_alfabetico(tmp_path):
    conn = storage.connect(tmp_path / "lar.db")
    try:
        storage.sync_sources(conn, _sources())

        expected = ["ABC", "El País", "elDiario.es", "infoLibre", "Público"]
        assert [source.name for source in storage.list_sources(conn)] == expected
        assert [item.name for item in storage.source_status(conn)] == expected
    finally:
        conn.close()


def test_sort_key_quita_tildes_y_no_distingue_mayusculas():
    assert models.sort_key("Público") == "publico"
    assert models.sort_key("elDiario.es") == "eldiario.es"


# A2: el usuario normal solo ve las activas; el administrador, todas.
def test_sources_visibilidad_por_rol_e_in_feed(tmp_path):
    context = _make(tmp_path)
    conn = storage.connect(context.db_path)
    try:
        storage.update_source(
            conn, "infolibre", enabled=False, cadence_min=None
        )
    finally:
        conn.close()

    anonymous = _client(context)
    user = _client(context, "lector", USER_PASSWORD)
    admin = _client(context, "admin", ADMIN_PASSWORD)

    public_items = anonymous.get("/api/v1/sources").json()["items"]
    assert [item["id"] for item in public_items] == [
        "abc",
        "elpais",
        "eldiario",
        "publico",
    ]
    assert all("in_feed" not in item for item in public_items)

    user_items = user.get("/api/v1/sources").json()["items"]
    assert [item["id"] for item in user_items] == [
        "abc",
        "elpais",
        "eldiario",
        "publico",
    ]
    assert all(item["in_feed"] is True for item in user_items)

    admin_items = admin.get("/api/v1/sources").json()["items"]
    assert [item["id"] for item in admin_items] == [
        "abc",
        "elpais",
        "eldiario",
        "infolibre",
        "publico",
    ]
    assert all(item["in_feed"] is True for item in admin_items)

    assert (
        user.put(
            "/api/v1/me/sources", json={"excluded": ["publico"]}
        ).status_code
        == 200
    )
    user_by_id = {
        item["id"]: item
        for item in user.get("/api/v1/sources").json()["items"]
    }
    assert user_by_id["publico"]["in_feed"] is False
    assert user_by_id["abc"]["in_feed"] is True
    admin_by_id = {
        item["id"]: item
        for item in admin.get("/api/v1/sources").json()["items"]
    }
    assert admin_by_id["publico"]["in_feed"] is True


# A3: PUT/GET me/sources.
def test_me_sources_requiere_sesion_valida_y_ordena(tmp_path):
    context = _make(tmp_path)
    anonymous = _client(context)
    user = _client(context, "lector", USER_PASSWORD)

    assert anonymous.get("/api/v1/me/sources").status_code == 401
    assert (
        anonymous.put(
            "/api/v1/me/sources", json={"excluded": []}
        ).status_code
        == 401
    )

    invalid = user.put(
        "/api/v1/me/sources", json={"excluded": ["no-existe"]}
    )
    assert invalid.status_code == 400
    assert "error" in invalid.json()

    all_ids = [source.id for source in context.sources]
    all_response = user.put(
        "/api/v1/me/sources", json={"excluded": all_ids}
    )
    assert all_response.status_code == 400
    assert all_response.json()["error"] == "Deja al menos un periódico"

    saved = user.put(
        "/api/v1/me/sources",
        json={"excluded": ["publico", "abc", "publico"]},
    )
    assert saved.status_code == 200
    assert saved.json() == {
        "excluded": ["abc", "publico"],
        "order": {"general": []},
    }
    assert user.get("/api/v1/me/sources").json() == {
        "excluded": ["abc", "publico"],
        "order": {"general": []},
    }
    # Guardar la exclusión no rompe los ajustes de la cuenta.
    assert user.get("/api/v1/settings").status_code == 200


# A3: efecto en el feed.
def test_build_feed_excluye_articulos_y_historias_de_la_fuente(tmp_path):
    conn = storage.connect(tmp_path / "lar.db")
    try:
        storage.sync_sources(
            conn, [_source("uno", "Uno"), _source("dos", "Dos")]
        )
        shared_a = _seed_article(conn, "uno", 1, "Historia compartida")
        shared_b = _seed_article(conn, "dos", 2, "Otra versión")
        only_dos = _seed_article(conn, "dos", 3, "Solo Dos")

        shared_id = storage.create_story(conn, shared_a)
        storage.assign_story(conn, shared_b.id, shared_id)
        only_dos_id = storage.create_story(conn, only_dos)

        other_user = accounts.create_user(
            conn, "otro", "otro@example.com"
        )

        excluded_feed = ranker.build_feed(
            conn,
            Settings(),
            "general",
            NOW,
            10,
            0,
            other_user.id,
            frozenset({"dos"}),
        )
        assert [item.bundle.id for item in excluded_feed] == [shared_id]
        bundle = excluded_feed[0].bundle
        assert [article.source_id for article in bundle.articles] == ["uno"]
        assert [app.source_id for app in bundle.appearances] == ["uno"]
        assert bundle.title == "Historia compartida"

        other_feed = ranker.build_feed(
            conn, Settings(), "general", NOW, 10, 0, other_user.id
        )
        assert {item.bundle.id for item in other_feed} == {
            shared_id,
            only_dos_id,
        }
        shared = next(
            item.bundle
            for item in other_feed
            if item.bundle.id == shared_id
        )
        assert {article.source_id for article in shared.articles} == {
            "uno",
            "dos",
        }

        public_feed = ranker.build_feed(
            conn, Settings(), "general", NOW, 10, 0
        )
        assert {item.bundle.id for item in public_feed} == {
            shared_id,
            only_dos_id,
        }
    finally:
        conn.close()


def test_stories_filtra_el_feed_de_la_cuenta(tmp_path):
    context = _make(
        tmp_path, [_source("uno", "Uno"), _source("dos", "Dos")]
    )
    conn = storage.connect(context.db_path)
    # La API filtra por la hora real (ventana del feed): se siembra con ella,
    # no con NOW, para que la prueba no caduque con el calendario.
    seen = datetime.now(UTC)
    try:
        shared_a = _seed_article(conn, "uno", 1, "Historia compartida", seen=seen)
        shared_b = _seed_article(conn, "dos", 2, "Otra versión", seen=seen)
        only_dos = _seed_article(conn, "dos", 3, "Solo Dos", seen=seen)
        shared_id = storage.create_story(conn, shared_a)
        storage.assign_story(conn, shared_b.id, shared_id)
        storage.create_story(conn, only_dos)
    finally:
        conn.close()

    anonymous = _client(context)
    user = _client(context, "lector", USER_PASSWORD)
    assert len(
        anonymous.get(
            "/api/v1/stories", params={"view": "general"}
        ).json()["items"]
    ) == 2

    assert (
        user.put(
            "/api/v1/me/sources", json={"excluded": ["dos"]}
        ).status_code
        == 200
    )
    items = user.get(
        "/api/v1/stories", params={"view": "general"}
    ).json()["items"]
    assert [item["id"] for item in items] == [shared_id]
    assert {
        article["source_id"] for article in items[0]["articles"]
    } == {"uno"}
    assert items[0]["n_sources"] == 1


def test_exclusion_ignora_una_fuente_quitada_sin_error(tmp_path):
    context = _make(
        tmp_path, [_source("uno", "Uno"), _source("dos", "Dos")]
    )
    user = _client(context, "lector", USER_PASSWORD)
    assert (
        user.put(
            "/api/v1/me/sources", json={"excluded": ["dos"]}
        ).status_code
        == 200
    )

    conn = storage.connect(context.db_path)
    try:
        storage.remove_source(conn, "dos")
    finally:
        conn.close()

    assert user.get("/api/v1/sources").status_code == 200
    assert user.get("/api/v1/me/sources").status_code == 200


# A3: efecto en Opinión y búsqueda.
def test_opinion_filtra_los_medios_excluidos(tmp_path):
    context = _make(
        tmp_path, [_source("uno", "Uno"), _source("dos", "Dos")]
    )
    conn = storage.connect(context.db_path)
    seen = datetime.now(UTC)
    try:
        _seed_article(conn, "uno", 1, "Opinión uno", kind="opinion", seen=seen)
        _seed_article(conn, "dos", 2, "Opinión dos", kind="opinion", seen=seen)
    finally:
        conn.close()

    anonymous = _client(context)
    user = _client(context, "lector", USER_PASSWORD)
    assert {
        item["source_id"]
        for item in anonymous.get("/api/v1/opinion").json()["items"]
    } == {"uno", "dos"}

    assert (
        user.put(
            "/api/v1/me/sources", json={"excluded": ["dos"]}
        ).status_code
        == 200
    )
    assert {
        item["source_id"]
        for item in user.get("/api/v1/opinion").json()["items"]
    } == {"uno"}


def test_search_filtra_los_medios_excluidos(tmp_path):
    context = _make(
        tmp_path, [_source("uno", "Uno"), _source("dos", "Dos")]
    )
    conn = storage.connect(context.db_path)
    try:
        _seed_article(conn, "uno", 1, "Noticia de uno")
        _seed_article(conn, "dos", 2, "Noticia de dos")
    finally:
        conn.close()

    anonymous = _client(context)
    user = _client(context, "lector", USER_PASSWORD)
    assert {
        item["source_id"]
        for item in anonymous.get(
            "/api/v1/search", params={"q": "Noticia"}
        ).json()["items"]
    } == {"uno", "dos"}

    assert (
        user.put(
            "/api/v1/me/sources", json={"excluded": ["dos"]}
        ).status_code
        == 200
    )
    assert {
        item["source_id"]
        for item in user.get(
            "/api/v1/search", params={"q": "Noticia"}
        ).json()["items"]
    } == {"uno"}


def test_detalle_y_portada_de_periodico_no_se_filtran_y_admin_deja_uno(tmp_path):
    context = _make(tmp_path, [_source("uno", "Uno"), _source("dos", "Dos")])
    conn = storage.connect(context.db_path)
    try:
        only_dos = _seed_article(conn, "dos", 1, "Solo Dos")
        story_id = storage.create_story(conn, only_dos)
        conn.execute("UPDATE sources SET enabled = 0 WHERE id = 'uno'")
        conn.commit()
    finally:
        conn.close()

    admin = _client(context, "admin", ADMIN_PASSWORD)
    # Con «uno» apagada, excluir «dos» deja al administrador sin periódicos.
    response = admin.put("/api/v1/me/sources", json={"excluded": ["dos"]})
    assert response.status_code == 400
    assert response.json() == {"error": "Deja al menos un periódico"}

    user = _client(context, "lector", USER_PASSWORD)
    conn = storage.connect(context.db_path)
    try:
        conn.execute("UPDATE sources SET enabled = 1 WHERE id = 'uno'")
        conn.commit()
    finally:
        conn.close()
    assert user.put("/api/v1/me/sources", json={"excluded": ["dos"]}).status_code == 200
    detail = user.get(f"/api/v1/stories/{story_id}")
    assert detail.status_code == 200
    assert {a["source_id"] for a in detail.json()["articles"]} == {"dos"}
    assert user.get("/api/v1/sources/dos/front").status_code == 200


def test_patch_settings_de_usuario_no_toca_claves_de_administrador(tmp_path):
    context = _make(tmp_path)
    user = _client(context, "lector", USER_PASSWORD)
    before = user.get("/api/v1/settings").json()
    response = user.patch("/api/v1/settings", json={"cadence_min": 7})
    assert response.status_code == 403
    assert user.get("/api/v1/settings").json() == before
