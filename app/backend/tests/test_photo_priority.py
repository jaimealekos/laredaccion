"""Pruebas de la prioridad de las fotos, sin red.

Cubre la regla de orden, la validación y la API, incluidos los casos límite
del contrato (etiquetas por palabra completa, lista vacía, fotos recortadas
por el feed y permisos).
"""

from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from laredaccion import accounts, archive, models, photo_priority, serialize, storage
from laredaccion.api import create_app
from laredaccion.config import AISettings, Config, Settings

UTC = timezone.utc
ADMIN_PASSWORD = "admin-secreto"
USER_PASSWORD = "usuario-secreto"
_DIMS = 1024


class FakePipeline:
    """Ciclo de fondo falso que lee los ajustes de la base real."""

    def __init__(self, config):
        self._config = config
        self.triggered = 0
        self.last_report = None

    def settings(self):
        return Settings()

    def trigger(self):
        self.triggered += 1


def _config(tmp_path):
    return Config(
        sources=(),
        settings=Settings(),
        ai=AISettings(),
        data_dir=tmp_path,
        frontend_dir=None,
        ai_disabled=True,
        port=8098,
    )


def _source_def(source_id, name=None):
    return models.SourceDef(
        id=source_id,
        name=name or source_id.title(),
        category="general",
        home_url=f"https://{source_id}.example",
        rss_urls=(),
        scrape_home=True,
        selector=None,
    )


def _vector():
    return np.full(_DIMS, 0.0, dtype=np.float32)


def _article(article_id, source_id, image, credit=None, title="Titular"):
    now = datetime(2026, 12, 1, 7, 0, tzinfo=UTC)
    return models.Article(
        id=article_id,
        source_id=source_id,
        url=f"https://{source_id}.example/{article_id}",
        title=title,
        summary=None,
        section=None,
        image=image,
        published_at=None,
        first_seen=now,
        last_seen=now,
        topic=None,
        subtopic=None,
        entities=(),
        kind=None,
        scope=None,
        embedding=None,
        story_id=1,
        image_credit=credit,
    )


def _photo(url, source_id, credit=None, source_name=None):
    return {
        "url": url,
        "credit": credit,
        "source_id": source_id,
        "source_name": source_name or source_id.title(),
    }


def _make_context(tmp_path, stories, source_ids):
    """Base con las historias descritas y clientes de admin, usuario y anónimo."""
    db_path = tmp_path / "laredaccion.db"
    conn = storage.connect(db_path)
    try:
        storage.sync_sources(
            conn, [_source_def(source_id) for source_id in source_ids]
        )
        admin = accounts.create_user(
            conn, "admin", "admin@example.com", is_admin=True
        )
        accounts.set_password(conn, admin.id, ADMIN_PASSWORD)
        user = accounts.create_user(
            conn, "usuario", "usuario@example.com", is_admin=False
        )
        accounts.set_password(conn, user.id, USER_PASSWORD)

        now = datetime.now(UTC)
        specs = []
        for story_index, story_specs in enumerate(stories):
            for position, spec in enumerate(story_specs):
                specs.append(
                    {
                        **spec,
                        "story": story_index,
                        "position": position,
                    }
                )
        by_source: dict[str, list[dict]] = {}
        for spec in specs:
            by_source.setdefault(spec["source"], []).append(spec)
        for source_id, items in by_source.items():
            raw_items = tuple(
                models.RawItem(
                    source_id=source_id,
                    url=spec["url"],
                    title=spec.get("title", f"Titular de {source_id}"),
                    summary="Resumen de prueba",
                    section=None,
                    image=spec.get("image"),
                    published_at=now,
                    position=spec["position"],
                    heading_level=1,
                )
                for spec in items
            )
            storage.record_fetch(
                conn,
                source_id,
                models.FetchOutcome(ok=True, error=None, items=raw_items),
                now,
            )
        ids_by_url = {
            row["url"]: row["id"]
            for row in conn.execute("SELECT id, url FROM articles").fetchall()
        }
        for spec in specs:
            if "credit" in spec:
                with conn:
                    conn.execute(
                        "UPDATE articles SET image_credit = ? WHERE url = ?",
                        (spec["credit"], spec["url"]),
                    )
        all_ids = [ids_by_url[spec["url"]] for spec in specs]
        storage.save_enrichment(
            conn,
            [
                models.Enrichment(
                    article_id=article_id,
                    topic="sociedad",
                    subtopic=None,
                    entities=("Entidad",),
                    kind="noticia",
                    scope="espana",
                    embedding=_vector(),
                )
                for article_id in all_ids
            ],
        )
        story_ids = []
        for story_index, story_specs in enumerate(stories):
            ids = [
                ids_by_url[spec["url"]]
                for spec in specs
                if spec["story"] == story_index
            ]
            articles = storage.articles_by_ids(conn, ids)
            if len(articles) >= 2:
                story_id = storage.create_story(conn, articles[0])
                for item in articles[1:]:
                    storage.assign_story(conn, item.id, story_id)
            else:
                story_id = None
            story_ids.append(story_id)
    finally:
        conn.close()

    config = _config(tmp_path)
    app = create_app(config, db_path, FakePipeline(config), None)
    admin_client = TestClient(app)
    assert admin_client.post(
        "/api/v1/auth/login",
        json={"login": "admin", "password": ADMIN_PASSWORD},
    ).status_code == 200
    user_client = TestClient(app)
    assert user_client.post(
        "/api/v1/auth/login",
        json={"login": "usuario", "password": USER_PASSWORD},
    ).status_code == 200
    return SimpleNamespace(
        db_path=db_path,
        app=app,
        admin=admin_client,
        user=user_client,
        anon=TestClient(app),
        story_ids=story_ids,
    )


def _save_priority(client, items):
    return client.put("/api/v1/photo-priority", json={"items": items})


# ---------- regla de orden ----------


def test_order_photos_etiqueta_y_medio_conservan_la_prioridad():
    entries = [
        {"type": "tag", "text": "Reuters"},
        {"type": "source", "id": "b"},
    ]
    photos = [
        _photo("https://img.test/a.jpg", "a"),
        _photo("https://img.test/b.jpg", "b"),
        _photo("https://img.test/c.jpg", "c", "X / REUTERS"),
    ]

    ordered = photo_priority.order_photos(photos, entries)

    assert [photo["url"] for photo in ordered] == [
        "https://img.test/c.jpg",
        "https://img.test/b.jpg",
        "https://img.test/a.jpg",
    ]


def test_order_photos_el_medio_va_antes_si_esta_antes_que_la_etiqueta():
    entries = [
        {"type": "source", "id": "b"},
        {"type": "tag", "text": "Reuters"},
    ]
    photos = [
        _photo("https://img.test/c.jpg", "c", "X / REUTERS"),
        _photo("https://img.test/b.jpg", "b"),
        _photo("https://img.test/a.jpg", "a"),
    ]

    ordered = photo_priority.order_photos(photos, entries)

    assert [photo["source_id"] for photo in ordered] == ["b", "c", "a"]
    assert [photo["url"] for photo in ordered][:2] == [
        "https://img.test/b.jpg",
        "https://img.test/c.jpg",
    ]


def test_order_photos_etiqueta_por_palabra_completa_sin_tildes():
    entries = [{"type": "tag", "text": "AP"}]
    photos = [
        _photo("https://img.test/capa.jpg", "a", "Capa"),
        _photo("https://img.test/papa.jpg", "b", "Papa"),
        _photo("https://img.test/yonhap.jpg", "e", "Yonhap"),
        _photo("https://img.test/ap.jpg", "c", "AP Photo/X"),
        _photo("https://img.test/ap2.jpg", "d", "X / AP"),
    ]

    ordered = photo_priority.order_photos(photos, entries)

    assert [photo["url"] for photo in ordered] == [
        "https://img.test/ap.jpg",
        "https://img.test/ap2.jpg",
        "https://img.test/capa.jpg",
        "https://img.test/papa.jpg",
        "https://img.test/yonhap.jpg",
    ]
    assert photo_priority.order_photos(
        [_photo("https://img.test/e.jpg", "e", "Associated Press")],
        [{"type": "tag", "text": "associated press"}],
    )[0]["url"] == "https://img.test/e.jpg"


def test_order_photos_lista_vacia_conserva_el_orden_de_hoy():
    photos = [
        _photo("https://img.test/1.jpg", "a"),
        _photo("https://img.test/2.jpg", "b"),
        _photo("https://img.test/3.jpg", "c"),
    ]

    assert photo_priority.order_photos(photos, []) == photos


def test_order_photos_une_direcciones_repetidas_y_elige_autor():
    entries = [{"type": "source", "id": "b"}]
    photos = [
        _photo("https://img.test/repe.jpg", "c", None, "Equis"),
        _photo("https://img.test/otra.jpg", "a", None, "Alfa"),
        _photo("https://img.test/repe.jpg", "b", "REUTERS", "Beta"),
    ]

    ordered = photo_priority.order_photos(photos, entries)

    assert [photo["url"] for photo in ordered] == [
        "https://img.test/repe.jpg",
        "https://img.test/otra.jpg",
    ]
    assert ordered[0] == {
        "url": "https://img.test/repe.jpg",
        "credit": "REUTERS",
        "source_id": "b",
        "source_name": "Beta",
    }


# ---------- almacenamiento y validación ----------


def _conn(tmp_path):
    conn = storage.connect(tmp_path / "lar.db")
    storage.sync_sources(conn, [_source_def("a"), _source_def("b")])
    return conn


def test_get_entries_usa_las_etiquetas_por_defecto_y_la_lista_vacia_es_vacia(
    tmp_path,
):
    conn = _conn(tmp_path)
    try:
        assert photo_priority.get_entries(conn) == [
            {"type": "tag", "text": text}
            for text in photo_priority.DEFAULT_TAGS
        ]

        now = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
        photo_priority.save_entries(conn, [], now)

        assert photo_priority.get_entries(conn) == []
        raw = conn.execute(
            "SELECT entries FROM photo_priority WHERE id = 1"
        ).fetchone()["entries"]
        assert raw == "[]"
    finally:
        conn.close()


def test_save_entries_limpia_repetidos_y_texto(tmp_path):
    conn = _conn(tmp_path)
    try:
        entries = [
            {"type": "tag", "text": "  Associated   Press  "},
            {"type": "source", "id": "b"},
            {"type": "tag", "text": "associated press"},
            {"type": "tag", "text": "  AFP "},
            {"type": "tag", "text": "Afp"},
            {"type": "source", "id": "b"},
        ]

        saved = photo_priority.save_entries(
            conn, entries, datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
        )

        assert saved == [
            {"type": "tag", "text": "Associated Press"},
            {"type": "source", "id": "b"},
            {"type": "tag", "text": "AFP"},
        ]
        assert photo_priority.get_entries(conn) == saved
    finally:
        conn.close()


@pytest.mark.parametrize(
    "entry",
    [
        {"type": "otro", "id": "a"},
        {"type": "source", "id": "no-existe"},
        {"type": "tag", "text": "a"},
        {"type": "tag", "text": "x" * 61},
        {"type": "tag", "text": "!!"},
        "no es un objeto",
    ],
)
def test_save_entries_rechaza_entradas_invalidas(tmp_path, entry):
    conn = _conn(tmp_path)
    try:
        with pytest.raises(photo_priority.PhotoPriorityError):
            photo_priority.save_entries(
                conn, [entry], datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
            )
        assert conn.execute(
            "SELECT 1 FROM photo_priority WHERE id = 1"
        ).fetchone() is None
    finally:
        conn.close()


def test_save_entries_rechaza_mas_de_50_etiquetas_y_medio_quitado(tmp_path):
    conn = _conn(tmp_path)
    try:
        now = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
        too_many = [
            {"type": "tag", "text": f"Etiqueta {index}"}
            for index in range(51)
        ]
        with pytest.raises(photo_priority.PhotoPriorityError):
            photo_priority.save_entries(conn, too_many, now)

        storage.remove_source(conn, "b")
        with pytest.raises(photo_priority.PhotoPriorityError):
            photo_priority.save_entries(
                conn, [{"type": "source", "id": "b"}], now
            )
    finally:
        conn.close()


def test_get_entries_descarta_medios_quitados_despues(tmp_path):
    conn = _conn(tmp_path)
    try:
        now = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
        photo_priority.save_entries(
            conn,
            [{"type": "source", "id": "b"}, {"type": "tag", "text": "AFP"}],
            now,
        )
        storage.remove_source(conn, "b")

        assert photo_priority.get_entries(conn) == [
            {"type": "tag", "text": "AFP"}
        ]
    finally:
        conn.close()


# ---------- API ----------


def _story_specs():
    return [
        [
            {
                "source": "a",
                "url": "https://a.example/1",
                "title": "Titular de A",
                "image": "https://img.test/a.jpg",
                "credit": None,
            },
            {
                "source": "b",
                "url": "https://b.example/1",
                "title": "Titular de B",
                "image": "https://img.test/b.jpg",
                "credit": None,
            },
            {
                "source": "c",
                "url": "https://c.example/1",
                "title": "Titular de C",
                "image": "https://img.test/c.jpg",
                "credit": "X / REUTERS",
            },
        ]
    ]


def test_foto_prioritaria_va_primero_pero_el_titular_sigue_siendo_el_de_a(
    tmp_path,
):
    context = _make_context(tmp_path, _story_specs(), ("a", "b", "c"))
    saved = _save_priority(
        context.admin,
        [
            {"type": "tag", "text": "Reuters"},
            {"type": "source", "id": "b"},
        ],
    )
    assert saved.status_code == 200, saved.text

    response = context.anon.get(
        "/api/v1/stories", params={"view": "general", "limit": 40}
    )

    assert response.status_code == 200, response.text
    story = response.json()["items"][0]
    assert story["lead"]["source_id"] == "a"
    assert story["title"] == "Titular de A"
    assert [photo["source_id"] for photo in story["photos"]] == [
        "c",
        "b",
        "a",
    ]
    assert story["photos"][0]["credit"] == "X / REUTERS"


def test_feed_recortado_guarda_articulos_completos_para_las_fotos(tmp_path):
    context = _make_context(
        tmp_path, _feed_reordered_specs(), ("a", "b")
    )
    assert _save_priority(
        context.admin, [{"type": "tag", "text": "Reuters"}]
    ).status_code == 200

    feed_response = context.anon.get(
        "/api/v1/stories", params={"view": "general", "limit": 40}
    )
    detail_response = context.anon.get(
        f"/api/v1/stories/{context.story_ids[0]}"
    )

    assert feed_response.status_code == 200, feed_response.text
    assert detail_response.status_code == 200, detail_response.text
    feed_story = feed_response.json()["items"][0]
    detail_story = detail_response.json()
    assert "https://img.test/reuters.jpg" not in [
        article["image"] for article in feed_story["articles"]
    ]
    assert feed_story["photos"][0]["url"] == "https://img.test/reuters.jpg"
    assert detail_story["photos"][0]["url"] == "https://img.test/reuters.jpg"
    assert [photo["url"] for photo in feed_story["photos"]] == [
        photo["url"] for photo in detail_story["photos"]
    ]


def _feed_reordered_specs():
    return [
        [
            {
                "source": "a",
                "url": "https://a.example/1",
                "title": "Titular de A",
                "image": "https://img.test/lead.jpg",
                "credit": "Foto A",
            },
            {
                "source": "b",
                "url": "https://b.example/1",
                "title": "Titular de B",
                "image": "https://img.test/b.jpg",
                "credit": None,
            },
            {
                "source": "a",
                "url": "https://a.example/2",
                "title": "Titular de A bis",
                "image": "https://img.test/reuters.jpg",
                "credit": "REUTERS",
            },
        ]
    ]


def test_prioridad_permisos_y_validacion_sin_guardar(tmp_path):
    context = _make_context(tmp_path, _story_specs(), ("a", "b", "c"))

    assert context.anon.get("/api/v1/photo-priority").status_code == 401
    assert _save_priority(context.anon, []).status_code == 401
    assert context.user.get("/api/v1/photo-priority").status_code == 403
    assert _save_priority(context.user, []).status_code == 403

    initial = context.admin.get("/api/v1/photo-priority")
    assert initial.status_code == 200
    assert initial.json() == {
        "items": [
            {"type": "tag", "text": text}
            for text in photo_priority.DEFAULT_TAGS
        ]
    }

    invalid = _save_priority(
        context.admin, [{"type": "source", "id": "no-existe"}]
    )
    assert invalid.status_code == 400
    assert "error" in invalid.json()
    assert context.admin.get("/api/v1/photo-priority").json() == initial.json()


def test_put_y_get_devuelven_medio_con_nombre_y_cache_invalidada(
    tmp_path, monkeypatch
):
    context = _make_context(tmp_path, _story_specs(), ("a", "b", "c"))
    invalidations = []
    from laredaccion.readcache import ReadCache

    original_invalidate = ReadCache.invalidate_all

    def spy(self):
        invalidations.append(True)
        return original_invalidate(self)

    monkeypatch.setattr(ReadCache, "invalidate_all", spy)

    saved = _save_priority(
        context.admin,
        [
            {"type": "source", "id": "b"},
            {"type": "tag", "text": "Reuters"},
        ],
    )
    assert saved.status_code == 200, saved.text
    assert saved.json() == {
        "items": [
            {"type": "source", "id": "b", "name": "B"},
            {"type": "tag", "text": "Reuters"},
        ]
    }
    assert context.admin.get("/api/v1/photo-priority").json() == saved.json()
    assert invalidations

    empty = _save_priority(context.admin, [])
    assert empty.status_code == 200
    assert empty.json() == {"items": []}
    assert context.admin.get("/api/v1/photo-priority").json() == {"items": []}


def test_feed_recorta_a_seis_fotos_y_la_ficha_las_trae_todas(tmp_path):
    specs = [
        [
            {
                "source": "a",
                "url": f"https://a.example/{index}",
                "title": f"Titular {index}",
                "image": f"https://img.test/{index}.jpg",
                "credit": None,
            }
            for index in range(8)
        ]
    ]
    context = _make_context(tmp_path, specs, ("a",))
    assert _save_priority(context.admin, []).status_code == 200

    feed_response = context.anon.get(
        "/api/v1/stories", params={"view": "general", "limit": 40}
    )
    detail_response = context.anon.get(
        f"/api/v1/stories/{context.story_ids[0]}"
    )

    assert feed_response.status_code == 200, feed_response.text
    assert detail_response.status_code == 200, detail_response.text
    feed_story = feed_response.json()["items"][0]
    detail_story = detail_response.json()
    assert len(feed_story["photos"]) == photo_priority.FEED_MAX_PHOTOS == 6
    assert len(detail_story["photos"]) == 8
    assert [photo["url"] for photo in feed_story["photos"]] == [
        photo["url"] for photo in detail_story["photos"][:6]
    ]


def test_la_prioridad_se_lee_una_vez_por_peticion(tmp_path, monkeypatch):
    stories = [
        [
            {"source": "a", "url": "https://a.example/1", "image": "https://img.test/a.jpg"},
            {"source": "b", "url": "https://b.example/1", "image": "https://img.test/b.jpg"},
        ],
        [
            {"source": "c", "url": "https://c.example/1", "image": "https://img.test/c.jpg"},
            {"source": "d", "url": "https://d.example/1", "image": "https://img.test/d.jpg"},
        ],
    ]
    context = _make_context(tmp_path, stories, ("a", "b", "c", "d"))
    calls = []
    original = photo_priority.get_entries

    def counting(conn):
        calls.append(True)
        return original(conn)

    monkeypatch.setattr(photo_priority, "get_entries", counting)

    response = context.anon.get(
        "/api/v1/stories", params={"view": "general", "limit": 40}
    )

    assert response.status_code == 200, response.text
    assert len(response.json()["items"]) == 2
    assert len(calls) == 1


def test_instantanea_nueva_del_archivo_guarda_como_mucho_seis_fotos(
    tmp_path, monkeypatch
):
    conn = storage.connect(tmp_path / "lar.db")
    try:
        articles = tuple(
            _article(
                index + 1,
                "a",
                f"https://img.test/{index}.jpg",
            )
            for index in range(8)
        )
        bundle = models.StoryBundle(
            id=7,
            title="Historia",
            first_seen=datetime(2026, 12, 1, 7, 0, tzinfo=UTC),
            updated_at=datetime(2026, 12, 1, 7, 0, tzinfo=UTC),
            articles=articles,
            appearances=(),
            source_names={"a": "Alfa"},
        )
        ranked = models.RankedStory(
            bundle=bundle, score=1.0, explanation=()
        )
        monkeypatch.setattr(
            archive.ranker,
            "build_feed",
            lambda *args, **kwargs: [ranked],
        )
        now = datetime(2026, 12, 1, 9, 0, tzinfo=models.TZ)

        assert archive.take_due_snapshot(conn, Settings(), now) is True

        items = storage.list_snapshots(conn)
        _slot, _taken_at, stories = storage.get_snapshot(conn, items[0][0])
        assert len(stories[0]["photos"]) == photo_priority.FEED_MAX_PHOTOS
    finally:
        conn.close()


def test_las_fotos_de_opinion_van_detras_aunque_su_medio_tenga_prioridad():
    now = datetime(2026, 12, 1, 7, 0, tzinfo=UTC)
    column = replace(
        _article(1, "a", "https://img.test/retrato.jpg"), kind="opinion"
    )
    bundle = models.StoryBundle(
        id=1,
        title="Titular",
        first_seen=now,
        updated_at=now,
        articles=(column, _article(2, "b", "https://img.test/noticia.jpg")),
        appearances=(),
        source_names={"a": "A", "b": "B"},
    )

    payload = serialize.story(
        models.RankedStory(bundle=bundle, score=1.0, explanation=()),
        set(),
        photo_entries=[{"type": "source", "id": "a"}],
    )

    assert [photo["url"] for photo in payload["photos"]] == [
        "https://img.test/noticia.jpg",
        "https://img.test/retrato.jpg",
    ]
