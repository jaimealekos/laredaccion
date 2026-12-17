"""Pruebas de la API HTTP, sin red."""

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from fastapi.testclient import TestClient

from laredaccion import accounts, models, storage, userdata
from laredaccion.api import create_app
from laredaccion.config import AISettings, Config, Settings, apply_overrides
from laredaccion.readcache import ReadCache

UTC = timezone.utc
_DIMS = 1024

_ARTICLE_KEYS = {
    "id",
    "source_id",
    "source_name",
    "title",
    "summary",
    "url",
    "image",
    "section",
    "published_at",
    "first_seen",
    "topic",
    "topic_label",
    "kind",
    "kind_label",
    "scope",
    "entities",
    "position",
    "story_id",
    "author",
    "source_first_seen",
    "ideology",
    "title_changed",
}
_STORY_KEYS = {
    "id",
    "title",
    "score",
    "first_seen",
    "updated_at",
    "n_sources",
    "sources",
    "explanation",
    "lead",
    "articles",
    "summary",
    "generated_title",
    "cadence_min",
}
_OPINION_ITEM_KEYS = _ARTICLE_KEYS | {"score"}
ADMIN_PASSWORD = "admin-secreto"


class FakeAI:
    """IA simulada: no hace red."""

    def __init__(self):
        self.chat_calls = []
        self.embed_calls = []
        self.ready = True
        self.problem = None

    def chat_json(self, kind, system, user, max_tokens=8000):
        self.chat_calls.append(kind)
        return {
            "match": [],
            "sections": [
                {
                    "title": None,
                    "items": [{"text": "Resumen del día", "stories": []}],
                }
            ],
        }

    def embed(self, kind, texts):
        self.embed_calls.append(list(texts))
        return np.zeros((len(texts), _DIMS), dtype=np.float32)


class FakePipeline:
    """Ciclo de fondo falso que lee los ajustes de la base real."""

    def __init__(self, config, db_path):
        self._config = config
        self._db_path = db_path
        self.triggered = 0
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
        self.triggered += 1


def _source_def(source_id, name, category="general"):
    return models.SourceDef(
        id=source_id,
        name=name,
        category=category,
        home_url=f"https://{source_id}.example",
        rss_urls=(),
        scrape_home=True,
        selector=None,
    )


def _item(source_id, index, title, now, image=None):
    return models.RawItem(
        source_id=source_id,
        url=f"https://{source_id}.example/{index}",
        title=title,
        summary="Resumen de prueba",
        section=None,
        image=image,
        published_at=now,
        position=index,
        heading_level=1,
    )


def _vector():
    return np.full(_DIMS, 0.0, dtype=np.float32)


def _config(tmp_path, sources, frontend_dir=None):
    return Config(
        sources=tuple(sources),
        settings=Settings(),
        ai=AISettings(),
        data_dir=tmp_path,
        frontend_dir=frontend_dir,
        ai_disabled=True,
        port=8098,
    )


def _make(
    tmp_path,
    *,
    ai="fake",
    frontend_dir=None,
    source_ids=("elpais", "elmundo"),
    with_story=True,
    custom_view=True,
    read_cache=None,
):
    """Prepara base, app y cliente con dos fuentes y una historia."""
    db_path = tmp_path / "laredaccion.db"
    sources = [_source_def(source_id, source_id.title()) for source_id in source_ids]

    conn = storage.connect(db_path)
    storage.sync_sources(conn, sources)
    admin = accounts.create_user(
        conn, "admin", "admin@example.com", is_admin=True
    )
    accounts.set_password(conn, admin.id, ADMIN_PASSWORD)
    now = datetime.now(UTC)
    article_ids = []
    for source_id in source_ids:
        items = (_item(source_id, 0, f"Titular de {source_id}", now),)
        article_ids += storage.record_fetch(
            conn,
            source_id,
            models.FetchOutcome(ok=True, error=None, items=items),
            now,
        )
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
            for article_id in article_ids
        ],
    )
    articles = storage.articles_by_ids(conn, article_ids)

    story_id = None
    if with_story and len(articles) >= 2:
        story_id = storage.create_story(conn, articles[0])
        for article in articles[1:]:
            storage.assign_story(conn, article.id, story_id)

    view_id = None
    if custom_view:
        view = userdata.create_view(
            conn, admin.id, "Mi vista", "Cosas que me interesan", _vector()
        )
        view_id = view.id
    conn.close()

    config = _config(tmp_path, sources, frontend_dir)
    fake_ai = FakeAI() if ai == "fake" else None
    pipeline = FakePipeline(config, db_path)
    app = create_app(
        config, db_path, pipeline, fake_ai, read_cache=read_cache
    )
    context = SimpleNamespace(
        app=app,
        db_path=db_path,
        article_ids=article_ids,
        story_id=story_id,
        view_id=view_id,
        pipeline=pipeline,
        ai=fake_ai,
        config=config,
        admin_id=admin.id,
        read_cache=read_cache,
    )
    client = TestClient(app)
    login = client.post(
        "/api/v1/auth/login",
        json={"login": "admin", "password": ADMIN_PASSWORD},
    )
    assert login.status_code == 200, login.text
    return client, context


def _add_opinion(db_path, *, source_id="elpais", position=2, age_hours=0):
    now = datetime.now(UTC) - timedelta(hours=age_hours)
    conn = storage.connect(db_path)
    try:
        ids = storage.record_fetch(
            conn,
            source_id,
            models.FetchOutcome(
                ok=True,
                error=None,
                items=(
                    models.RawItem(
                        source_id=source_id,
                        url=f"https://{source_id}.example/opinion/1",
                        title="Firma de opinión",
                        summary="Entradilla de la firma",
                        section="Opinión",
                        image=None,
                        published_at=now,
                        position=position,
                        heading_level=None,
                    ),
                ),
            ),
            now,
        )
        storage.save_enrichment(
            conn,
            [
                models.Enrichment(
                    article_id=ids[0],
                    topic="opinion",
                    subtopic=None,
                    entities=(),
                    kind="opinion",
                    scope="espana",
                    embedding=_vector(),
                )
            ],
        )
    finally:
        conn.close()
    return ids[0]


def test_views_lista_las_tres_fijas_y_la_personalizada(tmp_path):
    client, context = _make(tmp_path)

    response = client.get("/api/v1/views")

    assert response.status_code == 200
    items = response.json()["items"]
    assert [item["key"] for item in items] == [
        "general",
        "deportes",
        "para-mi",
        f"v{context.view_id}",
    ]
    assert [item["name"] for item in items[:3]] == [
        "Portada",
        "Deportes",
        "Para mí",
    ]
    assert all(item["builtin"] is True for item in items[:3])
    assert items[3]["builtin"] is False


def test_stories_general_devuelve_todos_los_campos_y_lead(tmp_path):
    client, _ = _make(tmp_path)

    response = client.get("/api/v1/stories", params={"view": "general"})

    assert response.status_code == 200
    body = response.json()
    assert body["view"]["key"] == "general"
    story = body["items"][0]
    assert set(story) == _STORY_KEYS
    assert set(story["lead"]) == _ARTICLE_KEYS
    assert story["lead"]["id"] == story["articles"][0]["id"]
    assert all(set(article) == _ARTICLE_KEYS for article in story["articles"])
    assert story["articles"][0]["topic_label"] == "Sociedad"
    assert story["articles"][0]["kind_label"] == "Noticia"


def test_stories_vista_inexistente_404_y_limit_cero_400(tmp_path):
    client, _ = _make(tmp_path)

    missing = client.get("/api/v1/stories", params={"view": "v999"})
    assert missing.status_code == 404
    assert "error" in missing.json()

    invalid = client.get(
        "/api/v1/stories", params={"view": "general", "limit": 0}
    )
    assert invalid.status_code == 400
    assert "error" in invalid.json()


def test_stories_detalle_historia_con_dos_medios(tmp_path):
    client, context = _make(tmp_path)

    response = client.get(f"/api/v1/stories/{context.story_id}")

    assert response.status_code == 200
    story = response.json()
    assert story["n_sources"] == 2
    assert len(story["articles"]) == 2
    assert {source["id"] for source in story["sources"]} == {
        "elpais",
        "elmundo",
    }


def test_events_rechaza_texto_plano_y_exige_json(tmp_path):
    client, context = _make(tmp_path)
    payload = {
        "events": [
            {
                "article_id": context.article_ids[0],
                "type": "open",
                "ms": 1200,
                "ts": datetime.now(UTC).isoformat(),
            }
        ]
    }

    response = client.post(
        "/api/v1/events",
        content=json.dumps(payload),
        headers={"Content-Type": "text/plain"},
    )

    assert response.status_code == 415
    assert response.json() == {
        "error": "El cuerpo debe ser application/json"
    }


def test_events_acepta_json_normal(tmp_path):
    client, context = _make(tmp_path)
    payload = {
        "events": [
            {
                "article_id": context.article_ids[0],
                "type": "impression",
                "ms": 0,
                "ts": datetime.now(UTC).isoformat(),
            }
        ]
    }

    response = client.post("/api/v1/events", json=payload)

    assert response.status_code == 200
    assert response.json() == {"accepted": 1}


def test_settings_cadencia_invalida_no_guarda_y_valida_si(tmp_path):
    client, _ = _make(tmp_path)

    rejected = client.patch("/api/v1/settings", json={"cadence_min": 2})
    assert rejected.status_code == 400
    assert "error" in rejected.json()
    assert client.get("/api/v1/settings").json()["cadence_min"] == 30

    accepted = client.patch("/api/v1/settings", json={"cadence_min": 15})
    assert accepted.status_code == 200
    assert accepted.json()["cadence_min"] == 15
    assert client.get("/api/v1/settings").json()["cadence_min"] == 15


def test_settings_incluye_y_guarda_los_ajustes_de_titulares(tmp_path):
    client, _ = _make(tmp_path)

    defaults = client.get("/api/v1/settings").json()
    assert defaults["headline_min_sources"] == 1
    assert defaults["headline_min_interval_min"] == 60
    assert defaults["headline_regen_growth"] == 0.3
    assert defaults["headline_max_per_cycle"] == 40
    assert defaults["headline_batch_size"] == 10
    assert defaults["headline_max_words"] == 18

    response = client.patch(
        "/api/v1/settings",
        json={
            "headline_min_sources": 3,
            "headline_regen_growth": 0.5,
            "headline_max_words": 12,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["headline_min_sources"] == 3
    assert body["headline_regen_growth"] == 0.5
    assert body["headline_max_words"] == 12

    invalid = client.patch(
        "/api/v1/settings", json={"headline_regen_growth": -1}
    )
    assert invalid.status_code == 400


def test_patch_settings_invalida_despues_de_guardar(tmp_path, monkeypatch):
    cache = ReadCache()
    events = []
    original_set_user = userdata.set_user_overrides
    original_invalidate_all = cache.invalidate_all

    def set_user_overrides(conn, user_id, overrides):
        events.append("guardar_usuario")
        return original_set_user(conn, user_id, overrides)

    def invalidate_all():
        events.append("invalidar")
        original_invalidate_all()

    monkeypatch.setattr(userdata, "set_user_overrides", set_user_overrides)
    monkeypatch.setattr(cache, "invalidate_all", invalidate_all)
    client, _ = _make(tmp_path, read_cache=cache)

    response = client.patch(
        "/api/v1/settings",
        json={
            "feed_window_hours": 12,
            "profile_text": "perfil nuevo",
        },
    )

    assert response.status_code == 200
    assert events == ["guardar_usuario", "invalidar"]


def test_sources_actualiza_enabled_y_404_si_no_existe(tmp_path):
    client, _ = _make(tmp_path)

    updated = client.patch(
        "/api/v1/sources/elpais", json={"enabled": False}
    )
    assert updated.status_code == 200
    assert updated.json()["enabled"] is False

    missing = client.patch(
        "/api/v1/sources/inexistente", json={"enabled": False}
    )
    assert missing.status_code == 404
    assert "error" in missing.json()


def test_sources_cadencia_fuera_de_rango_400(tmp_path):
    client, _ = _make(tmp_path)

    response = client.patch(
        "/api/v1/sources/elpais", json={"cadence_min": 3}
    )

    assert response.status_code == 400
    assert "error" in response.json()


def test_views_crear_repetir_y_borrar_fija(tmp_path):
    client, _ = _make(tmp_path)

    created = client.post(
        "/api/v1/views",
        json={"name": "Tecnología", "description": "Gadgets"},
    )
    assert created.status_code == 201
    assert created.json()["key"].startswith("v")
    assert created.json()["builtin"] is False

    repeated = client.post(
        "/api/v1/views",
        json={"name": "Tecnología", "description": "Otra"},
    )
    assert repeated.status_code == 400

    builtin = client.delete("/api/v1/views/general")
    assert builtin.status_code == 400


def test_views_sin_ia_503(tmp_path):
    directory = tmp_path / "sin_ia"
    directory.mkdir()
    client, _ = _make(directory, ai=None)

    response = client.post(
        "/api/v1/views",
        json={"name": "Nueva", "description": "Algo"},
    )

    assert response.status_code == 503
    assert "error" in response.json()


def test_delete_vista_personalizada_204(tmp_path):
    client, context = _make(tmp_path)

    response = client.delete(f"/api/v1/views/v{context.view_id}")

    assert response.status_code == 204
    keys = [item["key"] for item in client.get("/api/v1/views").json()["items"]]
    assert f"v{context.view_id}" not in keys


def test_search_vacio_devuelve_lista_vacia(tmp_path):
    client, _ = _make(tmp_path)

    response = client.get("/api/v1/search", params={"q": ""})

    assert response.status_code == 200
    assert response.json() == {"items": []}


def test_search_con_resultados(tmp_path):
    client, _ = _make(tmp_path)

    response = client.get("/api/v1/search", params={"q": "Titular"})

    assert response.status_code == 200
    items = response.json()["items"]
    assert {item["source_id"] for item in items} == {"elpais", "elmundo"}


def _add_image_cases(db_path):
    """Deja tres artículos con la misma imagen y otros dos con casos límite."""
    generic = "https://img.example/generica.png"
    now = datetime.now(UTC)
    conn = storage.connect(db_path)
    try:
        with conn:
            conn.execute("UPDATE articles SET image = ?", (generic,))
        storage.record_fetch(
            conn,
            "elpais",
            models.FetchOutcome(
                ok=True,
                error=None,
                items=(
                    _item("elpais", "generica", "Titular genérico", now, generic),
                    _item(
                        "elpais",
                        "relativa",
                        "Titular relativo",
                        now,
                        "/files/og_thumbnail/images/default.jpg",
                    ),
                    _item(
                        "elpais",
                        "buena",
                        "Titular bueno",
                        now,
                        "https://img.example/buena.jpg",
                    ),
                ),
            ),
            now,
        )
    finally:
        conn.close()
    return generic


def test_api_sirve_null_para_imagen_generica_y_relativa(tmp_path):
    client, context = _make(tmp_path)
    generic = _add_image_cases(context.db_path)

    response = client.get("/api/v1/search", params={"q": "Titular"})

    assert response.status_code == 200
    by_url = {item["url"]: item for item in response.json()["items"]}
    assert by_url["https://elpais.example/0"]["image"] is None
    assert by_url["https://elmundo.example/0"]["image"] is None
    assert by_url["https://elpais.example/generica"]["image"] is None
    assert by_url["https://elpais.example/relativa"]["image"] is None
    assert by_url["https://elpais.example/buena"]["image"] == (
        "https://img.example/buena.jpg"
    )
    assert generic not in {
        item["image"] for item in response.json()["items"]
    }


def test_api_generic_image_min_articles_cero_apaga_el_filtro(tmp_path):
    client, context = _make(tmp_path)
    generic = _add_image_cases(context.db_path)
    conn = storage.connect(context.db_path)
    try:
        userdata.set_overrides(conn, {"generic_image_min_articles": 0})
    finally:
        conn.close()

    response = client.get("/api/v1/search", params={"q": "Titular"})

    assert response.status_code == 200
    by_url = {item["url"]: item for item in response.json()["items"]}
    assert by_url["https://elpais.example/generica"]["image"] == generic
    assert by_url["https://elpais.example/relativa"]["image"] is None


def test_post_digest_ya_no_existe(tmp_path):
    client, _ = _make(tmp_path)

    response = client.post("/api/v1/digest")

    assert response.status_code in (404, 405)


def test_digests_lista_y_detalle_por_dia(tmp_path):
    client, context = _make(tmp_path)
    conn = storage.connect(context.db_path)
    try:
        userdata.save_digest(conn, date(2026, 11, 25), "ayer")
        userdata.save_digest(conn, date(2026, 11, 26), "hoy")
    finally:
        conn.close()

    listing = client.get("/api/v1/digests")
    assert listing.status_code == 200
    assert [item["day"] for item in listing.json()["items"]] == [
        "2026-11-26",
        "2026-11-25",
    ]

    day = client.get("/api/v1/digests/2026-11-26")
    assert day.status_code == 200
    assert day.json()["text"] == "hoy"
    assert client.get("/api/v1/digests/2026-11-24").status_code == 404
    assert client.get("/api/v1/digests/no-es-fecha").status_code == 400


def test_digest_latest_antiguo_sin_detalle_devuelve_null(tmp_path):
    client, context = _make(tmp_path)
    conn = storage.connect(context.db_path)
    try:
        userdata.save_digest(
            conn, datetime.now(UTC).date(), "Resumen antiguo"
        )
    finally:
        conn.close()

    body = client.get("/api/v1/digest/latest").json()

    assert body["text"] == "Resumen antiguo"
    assert body["detail"] is None


def test_archive_lista_y_detalle_de_fotos(tmp_path):
    client, context = _make(tmp_path)

    slot_late = datetime(2026, 12, 1, 20, 0, tzinfo=models.TZ)
    slot_early = datetime(2026, 12, 1, 8, 0, tzinfo=models.TZ)
    conn = storage.connect(context.db_path)
    try:
        first = storage.save_snapshot(
            conn, slot_early, slot_early + timedelta(minutes=1), []
        )
        second = storage.save_snapshot(
            conn, slot_late, slot_late + timedelta(minutes=2), []
        )
    finally:
        conn.close()

    listing = client.get("/api/v1/archive")

    assert listing.status_code == 200
    items = listing.json()["items"]
    assert [item["id"] for item in items] == [second, first]
    assert items[0]["slot"] == "2026-12-01T20:00:00+01:00"
    assert items[0]["taken_at"] == "2026-12-01T19:02:00+00:00"

    detail = client.get(f"/api/v1/archive/{first}")

    assert detail.status_code == 200
    assert detail.json() == {
        "id": first,
        "slot": "2026-12-01T08:00:00+01:00",
        "taken_at": "2026-12-01T07:01:00+00:00",
        "items": [],
    }

    assert client.get("/api/v1/archive/999").status_code == 404


def test_source_front_con_at_usa_la_ultima_recogida_hasta_esa_hora(tmp_path):
    client, context = _make(tmp_path)

    old = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    new = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)
    conn = storage.connect(context.db_path)
    try:
        storage.record_fetch(
            conn,
            "elpais",
            models.FetchOutcome(
                ok=True,
                error=None,
                items=(
                    models.RawItem(
                        source_id="elpais",
                        url="https://elpais.example/antigua",
                        title="Portada antigua",
                        summary=None,
                        section=None,
                        image=None,
                        published_at=None,
                        position=0,
                        heading_level=1,
                    ),
                ),
            ),
            old,
        )
        storage.record_fetch(
            conn,
            "elpais",
            models.FetchOutcome(
                ok=True,
                error=None,
                items=(
                    models.RawItem(
                        source_id="elpais",
                        url="https://elpais.example/antigua",
                        title="Portada antigua",
                        summary=None,
                        section=None,
                        image=None,
                        published_at=None,
                        position=0,
                        heading_level=1,
                    ),
                    models.RawItem(
                        source_id="elpais",
                        url="https://elpais.example/nueva",
                        title="Portada nueva",
                        summary=None,
                        section=None,
                        image=None,
                        published_at=None,
                        position=1,
                        heading_level=1,
                    ),
                ),
            ),
            new,
        )
    finally:
        conn.close()

    at_old = client.get(
        "/api/v1/sources/elpais/front",
        params={"at": (old + timedelta(minutes=1)).isoformat()},
    ).json()
    assert [item["url"] for item in at_old["items"]] == [
        "https://elpais.example/antigua"
    ]

    at_new = client.get(
        "/api/v1/sources/elpais/front",
        params={"at": (new + timedelta(minutes=1)).isoformat()},
    ).json()
    assert [item["url"] for item in at_new["items"]] == [
        "https://elpais.example/antigua",
        "https://elpais.example/nueva",
    ]

    before = client.get(
        "/api/v1/sources/elpais/front",
        params={"at": (old - timedelta(hours=1)).isoformat()},
    ).json()
    assert before["fetched_at"] is None
    assert before["items"] == []

    assert (
        client.get(
            "/api/v1/sources/elpais/front", params={"at": "no-es-fecha"}
        ).status_code
        == 400
    )
    assert (
        client.get(
            "/api/v1/sources/elpais/front",
            params={"at": "2026-11-26T08:00:00"},
        ).status_code
        == 400
    )


def test_ruta_inexistente_y_metodo_no_permitido_devuelven_error_json(tmp_path):
    client, _ = _make(tmp_path)

    missing = client.get("/api/v1/no-existe")
    assert missing.status_code == 404
    assert "error" in missing.json()

    wrong_method = client.delete("/api/v1/status")
    assert wrong_method.status_code == 405
    assert "error" in wrong_method.json()


def test_error_interno_devuelve_500_generico(tmp_path, monkeypatch):
    _client, context = _make(tmp_path)

    def boom():
        raise RuntimeError("secreto interno")

    monkeypatch.setattr(context.pipeline, "settings", boom)
    client = TestClient(context.app, raise_server_exceptions=False)
    client.post(
        "/api/v1/auth/login",
        json={"login": "admin", "password": ADMIN_PASSWORD},
    )

    response = client.get("/api/v1/settings")

    assert response.status_code == 500
    assert response.json() == {"error": "Error interno del servidor"}


def test_cycle_dispara_el_pipeline_una_vez(tmp_path):
    client, context = _make(tmp_path)

    response = client.post("/api/v1/cycle")

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert context.pipeline.triggered == 1


def test_status_incluye_fuentes_y_consumo_ia(tmp_path):
    client, _ = _make(tmp_path)

    response = client.get("/api/v1/status")

    assert response.status_code == 200
    body = response.json()
    assert [source["id"] for source in body["sources"]] == ["elmundo", "elpais"]
    assert set(body["ai_usage"]) == {"today", "month", "calls_today"}
    assert body["ai_enabled"] is True
    assert body["last_cycle"] is None


def test_status_serializa_el_ultimo_ciclo(tmp_path):
    client, context = _make(tmp_path)
    report = SimpleNamespace(
        started=datetime(2026, 11, 26, 9, 0, tzinfo=UTC),
        finished=datetime(2026, 11, 26, 9, 1, tzinfo=UTC),
        fetched=("elpais",),
        failed=("elmundo",),
        new_articles=3,
        errors=("resumen: falló",),
    )
    context.pipeline.last_report = report

    body = client.get("/api/v1/status").json()

    assert body["last_cycle"] == {
        "started": "2026-11-26T09:00:00+00:00",
        "finished": "2026-11-26T09:01:00+00:00",
        "fetched": ["elpais"],
        "failed": ["elmundo"],
        "new_articles": 3,
        "errors": ["resumen: falló"],
    }


def test_frontend_sirve_index_y_api_sigue_en_json(tmp_path):
    frontend = tmp_path / "web"
    frontend.mkdir()
    (frontend / "index.html").write_text(
        "<html>La Redacción</html>", encoding="utf-8"
    )
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    client, _ = _make(app_dir, frontend_dir=frontend)

    index = client.get("/")
    assert index.status_code == 200
    assert "La Redacción" in index.text
    # Tras un despliegue el navegador debe revalidar y no usar JS viejo.
    assert index.headers["cache-control"] == "no-cache"

    api = client.get("/api/v1/views")
    assert api.status_code == 200
    assert api.headers["content-type"].startswith("application/json")
    assert "items" in api.json()


def test_digest_latest_sin_resumen_404(tmp_path):
    client, _ = _make(tmp_path)

    response = client.get("/api/v1/digest/latest")

    assert response.status_code == 404
    assert "error" in response.json()


def test_interest_sin_perfil_devuelve_vacio(tmp_path):
    client, _ = _make(tmp_path)

    response = client.get("/api/v1/interest")

    assert response.status_code == 200
    assert response.json() == {"weights": [], "updated_at": None}


def test_delete_vista_inexistente_404(tmp_path):
    client, _ = _make(tmp_path)

    response = client.delete("/api/v1/views/v999")

    assert response.status_code == 404
    assert "error" in response.json()



def test_source_front_devuelve_la_ultima_recogida_y_404(tmp_path):
    client, _ = _make(tmp_path)

    response = client.get("/api/v1/sources/elpais/front")

    assert response.status_code == 200
    body = response.json()
    assert body["source"] == {
        "id": "elpais",
        "name": "Elpais",
        "category": "general",
        "home_url": "https://elpais.example",
        "ideology": None,
        "ideology_label": "Sin asignar",
    }
    assert body["fetched_at"] is not None
    assert len(body["items"]) == 1
    item = body["items"][0]
    assert item["position"] == 0
    assert item["heading_level"] == 1
    assert item["author"] is None

    missing = client.get("/api/v1/sources/nope/front")
    assert missing.status_code == 404
    assert "error" in missing.json()


def test_ai_usage_devuelve_dias_meses_y_proyeccion(tmp_path):
    client, context = _make(tmp_path)
    conn = storage.connect(context.db_path)
    try:
        userdata.record_ai_usage(
            conn,
            models.UsageRecord(
                ts=datetime.now(UTC),
                kind="digest",
                model="modelo",
                prompt_tokens=10,
                completion_tokens=5,
                allowance_usd=0.5,
                request_id="api-usage-1",
            ),
        )
    finally:
        conn.close()

    response = client.get("/api/v1/ai/usage")

    assert response.status_code == 200
    body = response.json()
    assert len(body["week"]) == 7
    assert len(body["year"]) == 12
    assert body["by_kind"][0]["key"] == "digest"
    assert body["by_kind_today"][0]["key"] == "digest"
    assert body["by_kind_today"][0]["usd"] == 0.5
    assert body["by_model"][0]["key"] == "modelo"
    assert len(body["month_kinds_by_day"]) >= 28
    today = next(
        day
        for day in body["month_kinds_by_day"]
        if "digest" in day["by_kind"]
    )
    assert today["by_kind"]["digest"]["calls"] == 1
    assert today["by_kind"]["digest"]["prompt_tokens"] == 10
    assert today["by_kind"]["digest"]["completion_tokens"] == 5
    assert today["by_kind"]["digest"]["usd"] == 0.5
    assert set(body["projection"]) == {
        "month",
        "spent_usd",
        "since",
        "elapsed_days",
        "remaining_days",
        "remaining_usd",
        "projected_total_usd",
    }


def test_opinion_devuelve_articulos_con_score_y_position(tmp_path):
    client, context = _make(tmp_path)
    article_id = _add_opinion(context.db_path)

    response = client.get("/api/v1/opinion")

    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 1
    item = items[0]
    assert set(item) == _OPINION_ITEM_KEYS
    assert item["id"] == article_id
    assert item["position"] == 2
    assert isinstance(item["score"], float)


def test_opinion_con_sesion_no_usa_los_ajustes_del_usuario(tmp_path):
    client, context = _make(tmp_path)
    _add_opinion(context.db_path, age_hours=2)
    conn = storage.connect(context.db_path)
    try:
        # Un ajuste guardado como de usuario no debe cambiar Opinión: con
        # sesión se usan los ajustes del pipeline, como antes.
        userdata.set_user_overrides(
            conn, context.admin_id, {"opinion_window_hours": 1}
        )
    finally:
        conn.close()

    response = client.get("/api/v1/opinion")

    assert response.status_code == 200
    assert len(response.json()["items"]) == 1


def test_opinion_limit_fuera_de_rango_400(tmp_path):
    client, _ = _make(tmp_path)

    for limit in (0, 101):
        response = client.get(
            "/api/v1/opinion", params={"limit": limit}
        )
        assert response.status_code == 400
        assert "error" in response.json()


def test_ai_account_sin_clave_devuelve_error_por_proveedor(tmp_path):
    client, _ = _make(tmp_path)

    response = client.get("/api/v1/ai/account")

    assert response.status_code == 200
    body = response.json()
    assert [item["provider"] for item in body["providers"]] == [
        "opencode_go"
    ]
    assert body["providers"][0]["windows"] == []
    assert "Falta la clave" in body["providers"][0]["error"]


def test_cache_anonima_reutiliza_y_bump_sirve_el_viejo_y_recalcula(tmp_path):
    cache = ReadCache(executor=lambda task: task())
    client, context = _make(tmp_path, read_cache=cache)
    anonymous = TestClient(context.app)

    first = anonymous.get("/api/v1/stories", params={"view": "general"})
    assert first.status_code == 200
    lead_id = first.json()["items"][0]["lead"]["id"]

    conn = storage.connect(context.db_path)
    try:
        with conn:
            conn.execute(
                "UPDATE articles SET title = 'Titulo cambiado' WHERE id = ?",
                (lead_id,),
            )
    finally:
        conn.close()

    cached = anonymous.get("/api/v1/stories", params={"view": "general"})
    assert cached.json() == first.json()

    cache.bump()

    still_old = anonymous.get("/api/v1/stories", params={"view": "general"})
    assert still_old.json() == cached.json()

    updated = anonymous.get("/api/v1/stories", params={"view": "general"})
    assert updated.json()["items"][0]["lead"]["title"] == "Titulo cambiado"
    assert updated.json() != cached.json()


def test_las_peticiones_con_sesion_usan_la_cache_de_su_ambito(tmp_path):
    cache = ReadCache()
    client, context = _make(tmp_path, read_cache=cache)
    calls = []
    original = cache.get_or_create

    def recording(key, ttl_s, factory, scope=None):
        calls.append((key, scope))
        return original(key, ttl_s, factory, scope=scope)

    cache.get_or_create = recording

    assert client.get(
        "/api/v1/stories", params={"view": "general"}
    ).status_code == 200
    assert client.get("/api/v1/opinion").status_code == 200

    assert any(
        isinstance(key, tuple)
        and key[0] == "stories"
        and scope == context.admin_id
        for key, scope in calls
    )
    assert any(
        isinstance(key, tuple)
        and key[0] == "opinion"
        and scope == context.admin_id
        for key, scope in calls
    )

    anonymous = TestClient(context.app)
    anonymous.get("/api/v1/stories", params={"view": "general"})

    assert any(
        isinstance(key, tuple)
        and key[0] == "stories"
        and scope is None
        for key, scope in calls
    )


def test_las_escrituras_de_administracion_invalidan_la_cache(tmp_path):
    cache = ReadCache()
    client, context = _make(tmp_path, read_cache=cache)
    anonymous = TestClient(context.app)
    anonymous.get("/api/v1/stories", params={"view": "general"})

    before = cache.version
    created = client.post(
        "/api/v1/sources",
        json={
            "id": "nuevo",
            "name": "Nuevo",
            "category": "general",
            "home_url": "https://nuevo.example",
            "rss_urls": ["https://nuevo.example/rss"],
        },
    )
    assert created.status_code == 201, created.text
    assert cache.version > before

    before = cache.version
    patched = client.patch(
        "/api/v1/sources/nuevo", json={"enabled": False}
    )
    assert patched.status_code == 200
    assert cache.version > before

    before = cache.version
    deleted = client.delete("/api/v1/sources/nuevo")
    assert deleted.status_code == 204
    assert cache.version > before

    before = cache.version
    settings = client.patch(
        "/api/v1/settings", json={"feed_window_hours": 12}
    )
    assert settings.status_code == 200
    assert cache.version > before


def test_patch_sources_ideologia_valida_la_guarda_y_la_puede_borrar(tmp_path):
    client, _ = _make(tmp_path)

    response = client.patch(
        "/api/v1/sources/elpais", json={"ideology": "centroderecha"}
    )
    assert response.status_code == 200
    assert response.json()["ideology"] == "centroderecha"
    assert response.json()["ideology_label"] == "Centroderecha"

    items = client.get("/api/v1/sources").json()["items"]
    source = next(item for item in items if item["id"] == "elpais")
    assert source["ideology"] == "centroderecha"
    assert source["ideology_label"] == "Centroderecha"

    invalid = client.patch(
        "/api/v1/sources/elpais", json={"ideology": "verde"}
    )
    assert invalid.status_code == 400
    assert "error" in invalid.json()

    cleared = client.patch(
        "/api/v1/sources/elpais", json={"ideology": None}
    )
    assert cleared.status_code == 200
    assert cleared.json()["ideology"] is None
    assert cleared.json()["ideology_label"] == "Sin asignar"


def test_story_detail_incluye_coverage_ideologia_y_titular_modificado(tmp_path):
    client, context = _make(tmp_path)
    conn = storage.connect(context.db_path)
    try:
        storage.update_source(conn, "elpais", None, None, ideology="izquierda")
        storage.update_source(conn, "elmundo", None, None, ideology="derecha")
        now = datetime.now(UTC) + timedelta(hours=1)
        storage.record_fetch(
            conn,
            "elpais",
            models.FetchOutcome(
                ok=True,
                error=None,
                items=(
                    models.RawItem(
                        source_id="elpais",
                        url="https://elpais.example/0",
                        title="Titular de elpais cambiado",
                        summary="Resumen de prueba",
                        section=None,
                        image=None,
                        published_at=now,
                        position=0,
                        heading_level=1,
                    ),
                ),
            ),
            now,
        )
    finally:
        conn.close()

    story = client.get(f"/api/v1/stories/{context.story_id}").json()

    assert [line["ideology"] for line in story["coverage"]] == [
        "izquierda",
        "derecha",
    ]
    assert story["coverage"][0]["present"] == [
        {"source_id": "elpais", "source_name": "Elpais"}
    ]
    by_source = {article["source_id"]: article for article in story["articles"]}
    assert by_source["elpais"]["ideology"] == "izquierda"
    assert by_source["elmundo"]["ideology"] == "derecha"
    changed = by_source["elpais"]
    assert changed["title_changed"] is True
    assert [version["title"] for version in changed["title_versions"]] == [
        "Titular de elpais",
        "Titular de elpais cambiado",
    ]


def test_story_detail_incluye_la_hora_de_cada_medio(tmp_path):
    client, context = _make(
        tmp_path, source_ids=("elpais", "elmundo", "abc")
    )
    now = datetime.now(UTC).replace(microsecond=0)
    conn = storage.connect(context.db_path)
    try:
        conn.execute(
            "UPDATE articles SET first_seen = ? WHERE source_id = ?",
            ((now + timedelta(minutes=30)).isoformat(), "elmundo"),
        )
        conn.execute(
            "UPDATE articles SET first_seen = ? WHERE source_id = ?",
            ((now + timedelta(minutes=60)).isoformat(), "abc"),
        )
        conn.execute(
            "UPDATE articles SET first_seen = ? WHERE source_id = ?",
            (now.isoformat(), "elpais"),
        )
        conn.commit()
    finally:
        conn.close()

    story = client.get(f"/api/v1/stories/{context.story_id}").json()

    assert "exclusive" not in story
    source_seen = {
        article["source_id"]: article["source_first_seen"]
        for article in story["articles"]
    }
    assert source_seen == {
        "elpais": now.isoformat(),
        "elmundo": (now + timedelta(minutes=30)).isoformat(),
        "abc": (now + timedelta(minutes=60)).isoformat(),
    }


def test_ranking_publico_devuelve_items_y_valida_parametros(tmp_path):
    _client, context = _make(tmp_path)
    anonymous = TestClient(context.app)

    response = anonymous.get(
        "/api/v1/ranking", params={"period": "week", "offset": 0}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["period"] == "week"
    assert body["start"] and body["end"] and body["label"]
    assert body["cadence_min"] == 30
    assert set(body["items"][0]) == {
        "source_id",
        "source_name",
        "ideology",
        "published",
        "title_changes",
    }
    assert [item["published"] for item in body["items"]] == sorted(
        (item["published"] for item in body["items"]), reverse=True
    )

    assert anonymous.get(
        "/api/v1/ranking", params={"period": "year"}
    ).status_code == 400
    assert anonymous.get(
        "/api/v1/ranking", params={"offset": 13}
    ).status_code == 400
    assert anonymous.get(
        "/api/v1/ranking", params={"offset": -1}
    ).status_code == 400


def test_frontend_sirve_manifest_e_iconos_de_web_app(tmp_path):
    frontend = Path(__file__).resolve().parents[2] / "frontend"
    client, _ = _make(tmp_path, frontend_dir=frontend)

    index = client.get("/")
    assert index.status_code == 200
    assert '<link rel="manifest" href="manifest.webmanifest">' in index.text

    manifest = client.get("/manifest.webmanifest")
    assert manifest.status_code == 200
    assert manifest.headers["content-type"].startswith(
        "application/manifest+json"
    )
    assert manifest.json()["short_name"] == "La Redacción"

    for path, content_type in (
        ("/icons/apple-touch-icon.png", "image/png"),
        ("/icons/icon-192.png", "image/png"),
        ("/favicon.ico", "image/"),
    ):
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.headers["content-type"].startswith(content_type)
        assert response.headers["cache-control"] == "no-cache"
