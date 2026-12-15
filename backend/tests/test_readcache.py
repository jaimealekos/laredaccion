"""Pruebas de la caché de lectura y de su precalentado (sin red)."""

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import httpx
import numpy as np
from fastapi.testclient import TestClient

from laredaccion import (
    accounts,
    fetcher,
    models,
    storage,
    userdata,
)
from laredaccion.api import create_app
from laredaccion.config import AISettings, Config, Settings
from laredaccion.pipeline import Pipeline
from laredaccion.readcache import ReadCache

UTC = timezone.utc
_FIXED = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)


class Clock:
    """Reloj inyectable que solo avanza cuando la prueba lo pide."""

    def __init__(self, value=0.0):
        self.value = value

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


def _inline(task):
    task()


def test_reutiliza_sin_cambios_y_bump_sirve_el_viejo_y_recalcula():
    cache = ReadCache(executor=_inline)
    calls = []

    def factory():
        calls.append(len(calls) + 1)
        return calls[-1]

    assert cache.get_or_create(("stories", "general"), 10, factory) == 1
    assert cache.get_or_create(("stories", "general"), 10, factory) == 1
    assert calls == [1]

    cache.bump()

    assert cache.get_or_create(("stories", "general"), 10, factory) == 1
    assert cache.get_or_create(("stories", "general"), 10, factory) == 2
    assert calls == [1, 2]


def test_caduca_por_ttl_con_reloj_inyectable():
    clock = Clock()
    cache = ReadCache(clock=clock, executor=_inline)
    calls = []

    def factory():
        calls.append(len(calls) + 1)
        return calls[-1]

    assert cache.get_or_create("k", 10, factory) == 1
    clock.advance(9)
    assert cache.get_or_create("k", 10, factory) == 1
    clock.advance(1)
    assert cache.get_or_create("k", 10, factory) == 1
    assert cache.get_or_create("k", 10, factory) == 2
    assert calls == [1, 2]


def test_descarta_la_entrada_mas_antigua_al_pasar_del_tope_de_memoria():
    cache = ReadCache(max_bytes=25)
    calls = []

    def factory(value):
        def build():
            calls.append(value)
            return value

        return build

    cache.get_or_create("a", 10, factory("a" * 10))
    cache.get_or_create("b", 10, factory("b" * 10))
    cache.get_or_create("c", 10, factory("c" * 10))

    assert cache.get_or_create("b", 10, lambda: "recalculado") == "b" * 10
    assert cache.get_or_create("c", 10, lambda: "recalculado") == "c" * 10
    assert cache.get_or_create("a", 10, factory("a" * 10)) == "a" * 10
    assert calls == ["a" * 10, "b" * 10, "c" * 10, "a" * 10]


def test_un_calculo_durante_un_bump_no_se_guarda():
    cache = ReadCache()

    def bumped_while_computing():
        cache.bump()
        return "viejo"

    assert cache.get_or_create("k", 10, bumped_while_computing) == "viejo"

    assert cache.get_or_create("k", 10, lambda: "nuevo") == "nuevo"


def test_precalienta_portada_deportes_y_opinion_tras_un_ciclo(
    tmp_path, monkeypatch
):
    source = models.SourceDef(
        id="uno",
        name="Uno",
        category="general",
        home_url="https://uno.example",
        rss_urls=("https://uno.example/rss",),
        scrape_home=False,
        selector=None,
    )
    config = Config(
        sources=(source,),
        settings=Settings(author_fetch_max=0),
        ai=AISettings(),
        data_dir=Path(tmp_path),
        frontend_dir=None,
        ai_disabled=True,
        port=8098,
    )
    db_path = tmp_path / "laredaccion.sqlite"
    cache = ReadCache()
    client = httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(404))
    )
    pipeline = Pipeline(
        config,
        db_path,
        None,
        client,
        clock=lambda: _FIXED,
        tick_s=30,
        read_cache=cache,
    )

    def fake_fetch(source, client, min_title_len, plan=None):
        return models.FetchOutcome(
            ok=True,
            error=None,
            items=(
                models.RawItem(
                    source_id=source.id,
                    url="https://uno.example/1",
                    title="Titular de prueba",
                    summary=None,
                    section=None,
                    image=None,
                    published_at=None,
                    position=None,
                    heading_level=None,
                ),
            ),
        )

    monkeypatch.setattr(fetcher, "fetch_source", fake_fetch)
    create_app(config, db_path, pipeline, None, read_cache=cache)
    try:
        report = pipeline.run_cycle()
        assert report.new_articles == 1

        def missing():
            raise AssertionError("la entrada no se precalentó")

        general = json.loads(
            cache.get_or_create(
                ("stories", "general", 40, 0), 600, missing
            )
        )
        sports = json.loads(
            cache.get_or_create(
                ("stories", "deportes", 40, 0), 600, missing
            )
        )
        opinion = json.loads(
            cache.get_or_create(("opinion", 40), 600, missing)
        )

        assert general["view"]["key"] == "general"
        assert sports["view"]["key"] == "deportes"
        assert opinion == {"items": []}
    finally:
        pipeline.stop()
        client.close()


def test_solo_se_guardan_las_paginas_del_frontend():
    from laredaccion.api import _cacheable_page

    assert _cacheable_page(40, 0)
    assert _cacheable_page(40, 360)
    assert not _cacheable_page(40, 400)
    assert not _cacheable_page(39, 0)
    assert not _cacheable_page(40, 7)


def test_una_recogida_sin_articulos_nuevos_tambien_invalida():
    from datetime import datetime, timezone

    from laredaccion import models
    from laredaccion.pipeline import CycleReport, Pipeline

    now = datetime(2026, 12, 4, tzinfo=timezone.utc)

    def report(fetched):
        return CycleReport(
            started=now,
            finished=now,
            fetched=fetched,
            failed=(),
            new_articles=0,
            enrich=models.EnrichStats(tagged=0, failed=0),
            cluster=models.ClusterStats(new_stories=0, joined=0, asked_ai=0),
            view_matches=0,
            digest=False,
            purged=0,
            errors=(),
        )

    assert Pipeline._changed(report(("elpais",)))
    assert not Pipeline._changed(report(()))


_ADMIN_PASSWORD = "admin-secreto"
_USER_PASSWORD = "lector-secreto"


class _FakePipeline:
    """Ciclo falso que solo entrega los ajustes de la configuración."""

    def __init__(self, config):
        self._config = config
        self.last_report = None

    def settings(self):
        return self._config.settings

    def trigger(self):
        pass


def _source_def(source_id, category="general"):
    return models.SourceDef(
        id=source_id,
        name=source_id,
        category=category,
        home_url=f"https://{source_id}.example",
        rss_urls=(),
        scrape_home=True,
        selector=None,
    )


def _article(conn, source_id, title, now, position=0):
    ids = storage.record_fetch(
        conn,
        source_id,
        models.FetchOutcome(
            ok=True,
            error=None,
            items=(
                models.RawItem(
                    source_id=source_id,
                    url=f"https://{source_id}.example/{title}",
                    title=title,
                    summary=None,
                    section=None,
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
                topic="sociedad",
                subtopic=None,
                entities=(),
                kind="noticia",
                scope="espana",
                embedding=np.ones(4, dtype=np.float32),
            )
        ],
    )
    return storage.articles_by_ids(conn, ids)[0]


def _api_context(tmp_path, cache, users=()):
    sources = [_source_def("elpais"), _source_def("elmundo")]
    config = Config(
        sources=tuple(sources),
        settings=Settings(author_fetch_max=0),
        ai=AISettings(),
        data_dir=tmp_path,
        frontend_dir=None,
        ai_disabled=True,
        port=8098,
    )
    db_path = tmp_path / "laredaccion.sqlite"
    # La API usa el reloj real: sembrar con una fecha fija caduca al pasar los días.
    now = datetime.now(UTC)
    conn = storage.connect(db_path)
    try:
        storage.sync_sources(conn, sources)
        admin = accounts.create_user(
            conn, "admin", "admin@example.com", is_admin=True
        )
        accounts.set_password(conn, admin.id, _ADMIN_PASSWORD)
        for name in users:
            user = accounts.create_user(
                conn, name, f"{name}@example.com"
            )
            accounts.set_password(conn, user.id, _USER_PASSWORD)
        for source in sources:
            article = _article(
                conn, source.id, f"Titular de {source.id}", now
            )
            storage.create_story(conn, article)
    finally:
        conn.close()

    pipeline = _FakePipeline(config)
    app = create_app(config, db_path, pipeline, None, read_cache=cache)
    return SimpleNamespace(app=app, db_path=db_path, config=config)


def _login(context, name, password):
    client = TestClient(context.app)
    response = client.post(
        "/api/v1/auth/login",
        json={"login": name, "password": password},
    )
    assert response.status_code == 200, response.text
    return client


def test_los_ambitos_no_comparten_entradas():
    cache = ReadCache(executor=_inline)

    assert cache.get_or_create("k", 10, lambda: "anon", scope=None) == "anon"
    assert cache.get_or_create("k", 10, lambda: "uno", scope=1) == "uno"
    assert cache.get_or_create("k", 10, lambda: "dos", scope=2) == "dos"
    assert cache.get_or_create("k", 10, lambda: "otra", scope=1) == "uno"


def test_tope_de_memoria_descarta_la_entrada_menos_usada():
    cache = ReadCache(max_bytes=20)

    assert cache.get_or_create("a", 10, lambda: b"a" * 10) == b"a" * 10
    assert cache.get_or_create("b", 10, lambda: b"b" * 10) == b"b" * 10
    # "a" vuelve a ser la más reciente; "b" pasa a ser la menos usada.
    assert cache.get_or_create("a", 10, lambda: b"x") == b"a" * 10
    assert cache.get_or_create("c", 10, lambda: b"c" * 10) == b"c" * 10

    assert cache.get_or_create("a", 10, lambda: b"x") == b"a" * 10
    assert cache.get_or_create("c", 10, lambda: b"x") == b"c" * 10
    assert cache.get_or_create("b", 10, lambda: b"b-nueva") == b"b-nueva"


def test_una_clave_solo_esta_una_vez_en_la_cola():
    pending = []
    cache = ReadCache(executor=pending.append)

    assert cache.get_or_create("k", 10, lambda: "uno") == "uno"
    cache.bump()

    assert cache.get_or_create("k", 10, lambda: "dos") == "uno"
    assert cache.get_or_create("k", 10, lambda: "dos") == "uno"
    assert len(pending) == 1

    pending[0]()
    assert cache.get_or_create("k", 10, lambda: "tres") == "dos"


def test_invalidar_un_ambito_no_descarta_lo_de_los_demas():
    pending = []
    cache = ReadCache(executor=pending.append)

    assert cache.get_or_create("k", 10, lambda: "uno", scope=1) == "uno"
    assert cache.get_or_create("k", 10, lambda: "dos", scope=2) == "dos"
    cache.bump()
    assert (
        cache.get_or_create("k", 10, lambda: "nuevo-uno", scope=1) == "uno"
    )
    assert (
        cache.get_or_create("k", 10, lambda: "nuevo-dos", scope=2) == "dos"
    )
    assert (1, "k") in cache._scheduled
    assert (2, "k") in cache._scheduled

    cache.invalidate_scope(1)

    assert (1, "k") not in cache._scheduled
    assert (2, "k") in cache._scheduled
    assert cache.get_or_create("k", 10, lambda: "recien", scope=1) == "recien"
    assert (
        cache.get_or_create("k", 10, lambda: "nuevo-dos", scope=2) == "dos"
    )

    # La tarea vieja del ámbito invalidado no pisa el valor recién calculado.
    pending[0]()
    assert cache.get_or_create("k", 10, lambda: "x", scope=1) == "recien"
    # La tarea del otro ámbito sigue siendo válida.
    pending[1]()
    assert (
        cache.get_or_create("k", 10, lambda: "x", scope=2) == "nuevo-dos"
    )


def test_el_precalentado_de_un_ambito_sobrevive_a_invalidar_otro():
    cache = ReadCache()
    snapshot = cache.snapshot()

    cache.invalidate_scope(1)

    assert cache.put("k", b"dos", scope=2, snapshot=snapshot)
    assert not cache.put("k", b"uno", scope=1, snapshot=snapshot)


def test_tras_un_recalculo_fallido_espera_antes_de_reintentar():
    clock = Clock()
    pending = []
    cache = ReadCache(clock=clock, executor=pending.append)
    assert cache.get_or_create("k", 600, lambda: "viejo") == "viejo"
    cache.bump()
    attempts = []

    def broken():
        attempts.append(1)
        raise RuntimeError("fallo")

    assert cache.get_or_create("k", 600, broken) == "viejo"
    pending.pop()()
    assert attempts == [1]

    # Mientras dura el enfriamiento se sirve el valor viejo y no se encola.
    assert cache.get_or_create("k", 600, lambda: "nuevo") == "viejo"
    assert pending == []

    clock.advance(60)
    assert cache.get_or_create("k", 600, lambda: "nuevo") == "viejo"
    assert len(pending) == 1
    pending.pop()()
    assert cache.get_or_create("k", 600, lambda: "x") == "nuevo"


def test_close_termina_el_hilo_de_trabajo():
    cache = ReadCache()
    assert cache.get_or_create("k", 10, lambda: "uno") == "uno"
    cache.bump()
    assert cache.get_or_create("k", 10, lambda: "dos") == "uno"
    thread = cache._thread
    assert thread is not None
    assert thread.is_alive()

    cache.close()

    assert not thread.is_alive()


def test_invalidacion_dura_de_usuario_no_toca_otros_ambitos(tmp_path):
    cache = ReadCache()
    context = _api_context(tmp_path, cache, users=("uno", "dos"))
    _login(context, "admin", _ADMIN_PASSWORD)
    uno = _login(context, "uno", _USER_PASSWORD)
    dos = _login(context, "dos", _USER_PASSWORD)
    anonymous = TestClient(context.app)

    first = anonymous.get("/api/v1/stories", params={"view": "general"})
    assert first.status_code == 200
    before_uno = uno.get("/api/v1/stories", params={"view": "general"})
    before_dos = dos.get("/api/v1/stories", params={"view": "general"})
    assert before_uno.status_code == 200
    assert before_dos.status_code == 200

    conn = storage.connect(context.db_path)
    try:
        with conn:
            conn.execute(
                "UPDATE articles SET title = 'Titulo nuevo' "
                "WHERE source_id = 'elmundo'"
            )
    finally:
        conn.close()

    changed = uno.put(
        "/api/v1/me/sources", json={"excluded": ["elpais"]}
    )
    assert changed.status_code == 200, changed.text

    after_uno = uno.get("/api/v1/stories", params={"view": "general"})
    assert after_uno.status_code == 200
    assert after_uno.json()["items"][0]["lead"]["title"] == "Titulo nuevo"

    after_dos = dos.get("/api/v1/stories", params={"view": "general"})
    assert after_dos.json() == before_dos.json()
    after_anonymous = anonymous.get(
        "/api/v1/stories", params={"view": "general"}
    )
    assert after_anonymous.json() == first.json()


def test_dos_usuarios_con_exclusiones_distintas_no_comparten_portada(
    tmp_path,
):
    cache = ReadCache()
    context = _api_context(tmp_path, cache, users=("uno", "dos"))
    uno = _login(context, "uno", _USER_PASSWORD)
    dos = _login(context, "dos", _USER_PASSWORD)

    assert uno.put(
        "/api/v1/me/sources", json={"excluded": ["elpais"]}
    ).status_code == 200
    assert dos.put(
        "/api/v1/me/sources", json={"excluded": ["elmundo"]}
    ).status_code == 200

    uno_body = uno.get(
        "/api/v1/stories", params={"view": "general"}
    ).json()
    dos_body = dos.get(
        "/api/v1/stories", params={"view": "general"}
    ).json()

    assert [
        item["lead"]["source_id"] for item in uno_body["items"]
    ] == ["elmundo"]
    assert [
        item["lead"]["source_id"] for item in dos_body["items"]
    ] == ["elpais"]
    assert uno_body != dos_body


def test_invalidacion_dura_global_cambia_la_siguiente_respuesta(tmp_path):
    cache = ReadCache()
    context = _api_context(tmp_path, cache)
    admin = _login(context, "admin", _ADMIN_PASSWORD)
    anonymous = TestClient(context.app)

    first = anonymous.get("/api/v1/stories", params={"view": "general"})
    assert first.status_code == 200
    assert len(first.json()["items"]) == 2

    deleted = admin.delete("/api/v1/sources/elpais")
    assert deleted.status_code == 204, deleted.text

    second = anonymous.get("/api/v1/stories", params={"view": "general"})
    assert second.status_code == 200
    assert len(second.json()["items"]) == 1
    assert second.json() != first.json()


def _preheat_pipeline(
    tmp_path, cache, monkeypatch=None, user_count=0, collection_disabled=False
):
    source = _source_def("uno")
    config = Config(
        sources=(source,),
        settings=Settings(author_fetch_max=0),
        ai=AISettings(),
        data_dir=tmp_path,
        frontend_dir=None,
        ai_disabled=True,
        port=8098,
        collection_disabled=collection_disabled,
    )
    db_path = tmp_path / "laredaccion.sqlite"
    client = httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(404))
    )
    pipeline = Pipeline(
        config,
        db_path,
        None,
        client,
        clock=lambda: _FIXED,
        tick_s=30,
        read_cache=cache,
    )
    now = datetime(2026, 12, 4, 8, 0, tzinfo=UTC)
    conn = storage.connect(db_path)
    try:
        article = _article(conn, "uno", "Titular de precalentado", now)
        storage.create_story(conn, article)
        users = []
        for index in range(user_count):
            user = accounts.create_user(
                conn,
                f"lector{index}",
                f"lector{index}@example.com",
            )
            accounts.create_session(conn, user.id)
            view = userdata.create_view(
                conn,
                user.id,
                f"Vista {index}",
                "Vista de prueba",
                np.ones(4, dtype=np.float32),
            )
            users.append((user, view))
    finally:
        conn.close()

    app = create_app(config, db_path, pipeline, None, read_cache=cache)
    return SimpleNamespace(
        app=app,
        pipeline=pipeline,
        client=client,
        users=users,
        db_path=db_path,
    )


def test_el_arranque_precalienta_la_portada_en_segundo_plano(tmp_path):
    cache = ReadCache()
    # Sin recogida (LAREDACCION_COLLECTION_DISABLED=1), como en main.
    context = _preheat_pipeline(
        tmp_path, cache, collection_disabled=True
    )

    def missing():
        raise AssertionError("la portada no se precalentó")

    try:
        with TestClient(context.app):
            deadline = time.monotonic() + 5.0
            while True:
                try:
                    body = cache.get_or_create(
                        ("stories", "general", 40, 0), 600, missing
                    )
                    break
                except AssertionError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.01)

            assert json.loads(body)["view"]["key"] == "general"
            assert context.pipeline._last_preheat is not None
    finally:
        context.client.close()


def test_el_precalentado_incluye_las_cuentas_con_sesion(tmp_path):
    cache = ReadCache()
    context = _preheat_pipeline(tmp_path, cache, user_count=1)
    try:
        context.pipeline._preheat()
        user, view = context.users[0]

        def missing():
            raise AssertionError("la entrada no se precalentó")

        for key in (
            ("stories", "general", 40, 0),
            ("stories", "deportes", 40, 0),
            ("stories", "para-mi", 40, 0),
            ("stories", f"v{view.id}", 40, 0),
            ("opinion", 40),
        ):
            value = cache.get_or_create(key, 600, missing, scope=user.id)
            assert isinstance(value, bytes)

        anonymous = cache.get_or_create(
            ("stories", "general", 40, 0), 600, missing
        )
        assert isinstance(anonymous, bytes)
    finally:
        context.client.close()


def test_el_memo_de_pasada_monta_una_vez_los_mismos_argumentos(
    tmp_path, monkeypatch
):
    cache = ReadCache()
    context = _preheat_pipeline(tmp_path, cache, user_count=2)
    counts = {}
    original = storage.stories_for_feed

    def counting(conn, since, categories, story_ids, with_embeddings=True):
        key = (
            since,
            None if categories is None else frozenset(categories),
            None if story_ids is None else frozenset(story_ids),
            with_embeddings,
        )
        counts[key] = counts.get(key, 0) + 1
        return original(conn, since, categories, story_ids, with_embeddings)

    monkeypatch.setattr(storage, "stories_for_feed", counting)
    try:
        context.pipeline._preheat()
    finally:
        context.client.close()

    general = [
        key
        for key in counts
        if key[1] == frozenset({"general"})
        and key[2] is None
        and key[3] is False
    ]
    assert len(general) == 1
    assert counts[general[0]] == 1
