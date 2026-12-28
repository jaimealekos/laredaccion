"""Pruebas del ciclo de fondo del pipeline, sin red."""

import re
import threading
import time
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import numpy as np
import pytest

from laredaccion import fetcher, models, proxy, storage, userdata
from laredaccion.config import (
    AISettings,
    Config,
    ConfigError,
    EditorialPage,
    EditorialPagesConfig,
    FetchSettings,
    RedaccionParams,
    Settings,
)
from laredaccion.pipeline import CycleReport, Pipeline

UTC = timezone.utc
_DIMS = 8
FIXTURES = Path(__file__).parent / "fixtures"
RSS = FIXTURES / "rss"
ARTICULOS = FIXTURES / "articulos"

# id de fuente -> (host, fichero de fixture o None)
_HOSTS = {
    "elmundo": ("www.elmundo.es", "elmundo.xml"),
    "abc": ("www.abc.es", "abc.xml"),
    "okdiario": ("okdiario.com", "okdiario.xml"),
    "caido": ("caido.test", None),
}
_ALL = ("elmundo", "abc", "okdiario")
_FIXED = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)


class Clock:
    """Reloj fijo que solo avanza cuando la prueba lo pide."""

    def __init__(self, value):
        self.value = value

    def __call__(self):
        return self.value

    def advance(self, **kwargs):
        self.value += timedelta(**kwargs)


class FakeAI:
    """IA simulada que responde sin red y puede fallar en una etapa."""

    def __init__(self, fail_on=None):
        self.fail_on = fail_on
        self.ready = True
        self.problem = None

    def chat_json(self, kind, system, user, max_tokens=8000):
        if kind == self.fail_on:
            raise RuntimeError("IA falsa caída")
        if kind == "tag":
            indexes = [
                int(match.group(1))
                for match in re.finditer(r"(?m)^(\d+)\. \[", user)
            ]
            return {
                "items": [
                    {
                        "i": index,
                        "topic": "sociedad",
                        "subtopic": None,
                        "entities": [],
                        "kind": "noticia",
                        "scope": "espana",
                    }
                    for index in indexes
                ]
            }
        if kind in ("cluster", "merge"):
            return {"same": []}
        if kind == "digest":
            return {
                "sections": [
                    {
                        "title": None,
                        "items": [{"text": "Resumen de prueba", "stories": []}],
                    }
                ]
            }
        return {}

    def embed(self, kind, texts):
        if kind == self.fail_on:
            raise RuntimeError("IA falsa caída")
        vectors = np.zeros((len(texts), _DIMS), dtype=np.float32)
        if len(texts):
            vectors[:, 0] = 1.0
        return vectors


def _count_lines(pattern, text):
    return len(re.findall(pattern, text))


def _handler(fail_hosts=()):
    def handle(request):
        host = request.url.host
        if host in fail_hosts:
            return httpx.Response(500)
        for source_host, fixture in _HOSTS.values():
            if host == source_host and fixture is not None:
                if request.url.path == "/rss":
                    return httpx.Response(
                        200, content=(RSS / fixture).read_bytes()
                    )
                return httpx.Response(
                    200,
                    content=b"<html><body>Sin firma</body></html>",
                )
        return httpx.Response(404)

    return handle


def _sources(ids=_ALL):
    result = []
    for source_id in ids:
        host, _fixture = _HOSTS[source_id]
        result.append(
            models.SourceDef(
                id=source_id,
                name=source_id,
                category="general",
                home_url=f"https://{host}",
                rss_urls=(f"https://{host}/rss",),
                scrape_home=False,
                selector=None,
            )
        )
    return result


def _config(sources):
    return Config(
        sources=tuple(sources),
        settings=Settings(redaccion=RedaccionParams(activada=False)),
        ai=AISettings(batch_size=40, max_attempts=3),
        data_dir=Path("."),
        frontend_dir=None,
        ai_disabled=False,
        port=8098,
    )


@contextmanager
def _pipeline(tmp_path, clock, ai, sources=None, fail_hosts=()):
    db_path = tmp_path / "laredaccion.sqlite"
    client = httpx.Client(
        transport=httpx.MockTransport(_handler(fail_hosts))
    )
    pipeline = Pipeline(
        _config(sources or _sources()),
        db_path,
        ai,
        client,
        clock=clock,
        tick_s=30,
    )
    try:
        yield pipeline, db_path
    finally:
        pipeline.stop()
        client.close()


def test_sin_cliente_usa_el_cliente_protegido(tmp_path):
    from laredaccion import netguard

    pipeline = Pipeline(
        _config(_sources()), tmp_path / "protegido.sqlite", None
    )
    try:
        assert isinstance(pipeline._http, netguard.SafeClient)
    finally:
        pipeline.stop()


def test_los_limites_de_fetch_llegan_al_cliente_protegido(tmp_path, monkeypatch):
    from laredaccion import netguard

    received = {}

    def fake_create_client(**kwargs):
        received.update(kwargs)
        return httpx.Client(transport=httpx.MockTransport(_handler()))

    monkeypatch.setattr(netguard, "create_client", fake_create_client)
    config = _config(_sources())
    config = Config(
        sources=config.sources,
        settings=Settings(
            fetch=FetchSettings(max_bytes=1024, total_timeout_s=7.5)
        ),
        ai=config.ai,
        data_dir=config.data_dir,
        frontend_dir=config.frontend_dir,
        ai_disabled=config.ai_disabled,
        port=config.port,
    )
    pipeline = Pipeline(config, tmp_path / "fetch.sqlite", None)
    try:
        assert received == {"max_bytes": 1024, "total_timeout_s": 7.5}
    finally:
        pipeline.stop()


def _wait_for_report(pipeline, timeout=5.0):
    deadline = time.monotonic() + timeout
    while pipeline.last_report is None:
        if time.monotonic() > deadline:
            raise AssertionError("el ciclo de fondo no terminó a tiempo")
        time.sleep(0.01)
    return pipeline.last_report


def _wait_for_new_report(pipeline, previous, timeout=5.0):
    deadline = time.monotonic() + timeout
    while pipeline.last_report is previous:
        if time.monotonic() > deadline:
            raise AssertionError("el trigger no lanzó un ciclo nuevo")
        time.sleep(0.01)
    return pipeline.last_report


# --- criterio 1 ------------------------------------------------------------


def test_primer_ciclo_recoge_etiqueta_y_agrupa(tmp_path):
    clock = Clock(_FIXED)
    with _pipeline(tmp_path, clock, FakeAI()) as (pipeline, db_path):
        report = pipeline.run_cycle()

        assert set(report.fetched) == set(_ALL)
        assert report.failed == ()
        assert report.new_articles > 0
        assert report.errors == ()
        assert report.enrich.tagged > 0
        assert report.cluster.new_stories + report.cluster.joined > 0

        conn = storage.connect(db_path)
        try:
            tagged = conn.execute(
                "SELECT COUNT(*) AS n FROM articles WHERE tagged = 1"
            ).fetchone()["n"]
            grouped = conn.execute(
                "SELECT COUNT(*) AS n FROM articles "
                "WHERE tagged = 1 AND story_id IS NOT NULL"
            ).fetchone()["n"]
        finally:
            conn.close()

        assert tagged > 0
        assert grouped == tagged


# --- criterio 2 ------------------------------------------------------------


def test_segundo_ciclo_inmediato_no_recoge_y_force_si(tmp_path):
    clock = Clock(_FIXED)
    with _pipeline(tmp_path, clock, FakeAI()) as (pipeline, _db_path):
        first = pipeline.run_cycle()
        assert set(first.fetched) == set(_ALL)

        second = pipeline.run_cycle()
        assert second.fetched == ()
        assert second.failed == ()
        assert second.new_articles == 0

        forced = pipeline.run_cycle(force=True)
        assert set(forced.fetched) == set(_ALL)


# --- criterio 3 ------------------------------------------------------------


def test_fuente_con_cadencia_propia_vence_antes(tmp_path):
    clock = Clock(_FIXED)
    with _pipeline(tmp_path, clock, FakeAI()) as (pipeline, db_path):
        conn = storage.connect(db_path)
        try:
            storage.update_source(conn, "elmundo", None, 5)
        finally:
            conn.close()

        pipeline.run_cycle()
        clock.advance(minutes=6)
        report = pipeline.run_cycle()

        assert report.fetched == ("elmundo",)


# --- criterio 4 ------------------------------------------------------------


def test_fuente_desactivada_no_se_recoge(tmp_path):
    clock = Clock(_FIXED)
    with _pipeline(tmp_path, clock, FakeAI()) as (pipeline, db_path):
        conn = storage.connect(db_path)
        try:
            storage.update_source(conn, "abc", False, None)
        finally:
            conn.close()

        report = pipeline.run_cycle()

        assert "abc" not in report.fetched
        assert set(report.fetched) == {"elmundo", "okdiario"}


# --- criterio 5 ------------------------------------------------------------


def test_fuente_caida_va_a_failed_y_las_demas_siguen(tmp_path):
    clock = Clock(_FIXED)
    with _pipeline(
        tmp_path,
        clock,
        FakeAI(),
        sources=_sources(("elmundo", "abc", "caido")),
        fail_hosts={"caido.test"},
    ) as (pipeline, _db_path):
        report = pipeline.run_cycle()

        assert report.failed == ("caido",)
        assert set(report.fetched) == {"elmundo", "abc"}
        assert report.new_articles > 0


# --- criterio 6 ------------------------------------------------------------


def test_error_de_una_etapa_va_al_informe_y_el_ciclo_termina(tmp_path):
    clock = Clock(_FIXED)
    with _pipeline(tmp_path, clock, FakeAI(fail_on="tag")) as (
        pipeline,
        _db_path,
    ):
        report = pipeline.run_cycle()

        assert set(report.fetched) == set(_ALL)
        assert len(report.errors) == 1
        assert report.errors[0].startswith("etiquetado:")
        assert "IA falsa caída" in report.errors[0]
        assert pipeline.last_report is report


# --- criterio 7 ------------------------------------------------------------


def test_sin_ia_recoge_y_guarda_sin_etiquetar(tmp_path):
    clock = Clock(_FIXED)
    with _pipeline(tmp_path, clock, None) as (pipeline, db_path):
        report = pipeline.run_cycle()

        assert set(report.fetched) == set(_ALL)
        assert report.errors == ()
        assert report.new_articles > 0
        assert report.enrich == models.EnrichStats(tagged=0, failed=0)
        assert report.cluster == models.ClusterStats(
            new_stories=0, joined=0, asked_ai=0
        )
        assert report.digest is False

        conn = storage.connect(db_path)
        try:
            tagged = conn.execute(
                "SELECT COUNT(*) AS n FROM articles WHERE tagged = 1"
            ).fetchone()["n"]
        finally:
            conn.close()

        assert tagged == 0


# --- criterio 8 ------------------------------------------------------------


def test_override_de_cadencia_cambia_el_vencimiento(tmp_path):
    clock = Clock(_FIXED)
    with _pipeline(tmp_path, clock, FakeAI()) as (pipeline, db_path):
        first = pipeline.run_cycle()
        assert set(first.fetched) == set(_ALL)

        conn = storage.connect(db_path)
        try:
            userdata.set_overrides(conn, {"cadence_min": 15})
        finally:
            conn.close()

        assert pipeline.settings().cadence_min == 15
        clock.advance(minutes=16)
        report = pipeline.run_cycle()

        assert set(report.fetched) == set(_ALL)


# --- criterio 9 ------------------------------------------------------------


def test_start_trigger_y_stop(tmp_path):
    clock = Clock(_FIXED)
    db_path = tmp_path / "laredaccion.sqlite"
    client = httpx.Client(transport=httpx.MockTransport(_handler()))
    pipeline = Pipeline(
        _config(_sources()),
        db_path,
        FakeAI(),
        client,
        clock=clock,
        tick_s=30,
    )
    try:
        pipeline.start()
        first = _wait_for_report(pipeline)
        assert isinstance(first, CycleReport)

        pipeline.trigger()
        second = _wait_for_new_report(pipeline, first)
        assert second is not first
    finally:
        pipeline.stop()
        client.close()

    assert pipeline._thread is not None
    assert not pipeline._thread.is_alive()


# --- criterio 10 -----------------------------------------------------------


def test_settings_concurrente_mientras_corren_ciclos(tmp_path):
    clock = Clock(_FIXED)
    with _pipeline(tmp_path, clock, FakeAI()) as (pipeline, _db_path):
        stop = threading.Event()
        errors = []

        def read_settings():
            while not stop.is_set():
                try:
                    pipeline.settings()
                except Exception as exc:
                    errors.append(exc)

        readers = [
            threading.Thread(target=read_settings, daemon=True)
            for _ in range(4)
        ]
        for reader in readers:
            reader.start()
        try:
            for _ in range(3):
                pipeline.run_cycle(force=True)
        finally:
            stop.set()
            for reader in readers:
                reader.join()

        assert errors == []


def test_config_error_de_settings_sale_en_el_siguiente_informe(
    tmp_path, monkeypatch
):
    def broken_overrides(_conn):
        raise ConfigError("ajuste roto")

    monkeypatch.setattr(userdata, "get_overrides", broken_overrides)
    clock = Clock(_FIXED)
    with _pipeline(tmp_path, clock, FakeAI()) as (pipeline, _db_path):
        assert pipeline.settings() == pipeline._config.settings

        report = pipeline.run_cycle()

        assert "ajustes: ajuste roto" in report.errors


def test_el_hilo_sobrevive_a_una_excepcion_de_run_cycle(
    tmp_path, monkeypatch
):
    clock = Clock(_FIXED)
    with _pipeline(tmp_path, clock, FakeAI()) as (pipeline, _db_path):
        original = pipeline.run_cycle
        calls = []

        def flaky(force=False):
            calls.append(force)
            if len(calls) == 1:
                raise RuntimeError("fallo simulado")
            return original(force=force)

        monkeypatch.setattr(pipeline, "run_cycle", flaky)
        pipeline.start()
        deadline = time.monotonic() + 5.0
        while not calls:
            if time.monotonic() > deadline:
                raise AssertionError("el primer ciclo no llegó a empezar")
            time.sleep(0.01)
        pipeline.trigger()

        report = _wait_for_report(pipeline)

        assert isinstance(report, CycleReport)
        assert len(calls) >= 2
        assert pipeline._thread is not None
        assert pipeline._thread.is_alive()



def test_paso_de_paginas_sin_ia_descarga_y_guarda_autor_e_imagen(
    tmp_path, monkeypatch
):
    clock = Clock(_FIXED)
    calls = []

    def fake_meta(client, url):
        calls.append(url)
        return fetcher.PageMeta(
            author="Firma de prueba", image="https://img.example/a.jpg"
        )

    monkeypatch.setattr(fetcher, "fetch_page_meta", fake_meta)
    with _pipeline(
        tmp_path, clock, None, sources=_sources(("abc",))
    ) as (pipeline, db_path):
        report = pipeline.run_cycle()

        assert report.fetched == ("abc",)
        assert report.errors == ()

        conn = storage.connect(db_path)
        try:
            rows = conn.execute(
                "SELECT author, image, author_checked, image_checked "
                "FROM articles"
            ).fetchall()
        finally:
            conn.close()

        assert calls
        assert rows
        assert all(row["author"] == "Firma de prueba" for row in rows)
        assert all(row["image"] is not None for row in rows)
        assert all(row["author_checked"] == 1 for row in rows)
        assert all(row["image_checked"] == 1 for row in rows)


def test_author_fetch_max_cero_apaga_el_paso(tmp_path, monkeypatch):
    clock = Clock(_FIXED)
    calls = []

    def fake_meta(client, url):
        calls.append(url)
        return fetcher.PageMeta(author="Firma de prueba", image=None)

    monkeypatch.setattr(fetcher, "fetch_page_meta", fake_meta)
    with _pipeline(
        tmp_path, clock, None, sources=_sources(("abc",))
    ) as (pipeline, db_path):
        conn = storage.connect(db_path)
        try:
            userdata.set_overrides(conn, {"author_fetch_max": 0})
        finally:
            conn.close()

        pipeline.run_cycle()

        assert calls == []



def test_fallo_de_una_pagina_no_corta_el_ciclo(tmp_path, monkeypatch):
    clock = Clock(_FIXED)
    calls = []

    def fake_meta(client, url):
        calls.append(url)
        if len(calls) == 1:
            raise RuntimeError("página caída")
        return fetcher.PageMeta(
            author="Firma de prueba", image="https://img.example/a.jpg"
        )

    monkeypatch.setattr(fetcher, "fetch_page_meta", fake_meta)
    with _pipeline(
        tmp_path, clock, None, sources=_sources(("abc",))
    ) as (pipeline, db_path):
        report = pipeline.run_cycle()

        assert report.errors == ("páginas: 1 páginas sin leer",)

        conn = storage.connect(db_path)
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM articles "
                "WHERE author = 'Firma de prueba'"
            ).fetchone()
            missing = conn.execute(
                "SELECT COUNT(*) AS n FROM articles WHERE author IS NULL"
            ).fetchone()
        finally:
            conn.close()

        assert row["n"] > 0
        assert missing["n"] == 1


def test_caso_theobjective_de_punta_a_punta(tmp_path):
    clock = Clock(_FIXED)
    source = models.SourceDef(
        id="theobjective",
        name="The Objective",
        category="general",
        home_url="https://theobjective.com",
        rss_urls=("https://theobjective.com/feed/",),
        scrape_home=False,
        selector=None,
    )
    target_path = (
        "/espana/politica/2026-11-30/pp-vox-fin-sanchez-mayoria-absoluta"
    )
    target_url = "https://theobjective.com" + target_path
    article_html = (ARTICULOS / "theobjective.html").read_bytes()

    def handler(request):
        if request.url.host != "theobjective.com":
            return httpx.Response(404)
        if request.url.path == "/feed/":
            return httpx.Response(
                200, content=(RSS / "theobjective-20261130.xml").read_bytes()
            )
        if request.url.path == target_path:
            return httpx.Response(200, content=article_html)
        return httpx.Response(200, content=b"<html></html>")

    db_path = tmp_path / "laredaccion.sqlite"
    client = httpx.Client(transport=httpx.MockTransport(handler))
    pipeline = Pipeline(
        _config([source]),
        db_path,
        None,
        client,
        clock=clock,
        tick_s=30,
    )
    try:
        report = pipeline.run_cycle()
        assert report.fetched == ("theobjective",)
        assert report.errors == ()

        conn = storage.connect(db_path)
        try:
            row = conn.execute(
                "SELECT image FROM articles WHERE url = ?", (target_url,)
            ).fetchone()
        finally:
            conn.close()

        assert row["image"] == (
            "https://theobjective.com/wp-content/uploads/2026/11/"
            "lee-gratis-89-1.jpg"
        )
    finally:
        pipeline.stop()
        client.close()


def test_pipeline_no_sustituye_la_imagen_del_rss_por_una_generica(
    tmp_path, monkeypatch
):
    clock = Clock(_FIXED)
    generica = "https://img.example/generica.png"

    with _pipeline(
        tmp_path, clock, None, sources=_sources(("abc",))
    ) as (pipeline, db_path):
        now = datetime.now(UTC)
        conn = storage.connect(db_path)
        try:
            storage.record_fetch(
                conn,
                "abc",
                models.FetchOutcome(
                    ok=True,
                    error=None,
                    items=tuple(
                        models.RawItem(
                            source_id="abc",
                            url=f"https://abc.example/generica-{index}",
                            title=f"Generica {index}",
                            summary=None,
                            section=None,
                            image=generica,
                            published_at=now,
                            position=None,
                            heading_level=None,
                        )
                        for index in range(3)
                    ),
                ),
                now,
            )
            storage.record_fetch(
                conn,
                "abc",
                models.FetchOutcome(
                    ok=True,
                    error=None,
                    items=(
                        models.RawItem(
                            source_id="abc",
                            url="https://abc.example/rss",
                            title="Con imagen del RSS",
                            summary=None,
                            section=None,
                            image="https://img.example/rss.jpg",
                            published_at=now,
                            position=None,
                            heading_level=None,
                        ),
                    ),
                ),
                now,
            )
        finally:
            conn.close()

        def fake_meta(client, url):
            return fetcher.PageMeta(author=None, image=generica)

        monkeypatch.setattr(fetcher, "fetch_page_meta", fake_meta)
        pipeline.run_cycle()

        conn = storage.connect(db_path)
        try:
            row = conn.execute(
                "SELECT image FROM articles WHERE url = ?",
                ("https://abc.example/rss",),
            ).fetchone()
        finally:
            conn.close()

        assert row["image"] == "https://img.example/rss.jpg"


def test_etapa_foto_se_ejecuta_aunque_no_haya_ia(tmp_path):
    clock = Clock(_FIXED)
    with _pipeline(tmp_path, clock, None, sources=_sources(("abc",))) as (
        pipeline,
        db_path,
    ):
        report = pipeline.run_cycle()

        assert report.errors == ()
        conn = storage.connect(db_path)
        try:
            snapshots = storage.list_snapshots(conn)
        finally:
            conn.close()

        assert len(snapshots) == 1


def test_fallo_de_la_foto_va_al_informe_y_no_corta_el_ciclo(
    tmp_path, monkeypatch
):
    def boom(*args, **kwargs):
        raise RuntimeError("foto rota")

    monkeypatch.setattr("laredaccion.pipeline.archive.take_due_snapshot", boom)
    clock = Clock(_FIXED)
    with _pipeline(tmp_path, clock, None, sources=_sources(("abc",))) as (
        pipeline,
        _db_path,
    ):
        report = pipeline.run_cycle()

        assert "foto: foto rota" in report.errors
        assert report.fetched == ("abc",)


# --- Proxy: memoria del automático y salud ----------------------------------

_MEDIO_RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Medio</title>
<item>
  <title>Titular de prueba suficientemente largo</title>
  <link>https://medio.example/nota</link>
</item>
</channel></rss>
"""


def _single_source():
    return models.SourceDef(
        id="medio",
        name="Medio",
        category="general",
        home_url="https://medio.example/",
        rss_urls=("https://medio.example/rss",),
        scrape_home=False,
        selector=None,
    )


def _raw_item(url="https://medio.example/nota"):
    return models.RawItem(
        source_id="medio",
        url=url,
        title="Titular de prueba suficientemente largo",
        summary=None,
        section=None,
        image=None,
        published_at=None,
        position=None,
        heading_level=None,
    )


def test_memoria_del_automatico_dos_fallos_directos_y_vuelta_a_directo(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        "laredaccion.netguard.default_resolver",
        lambda host: ["93.184.216.34"],
    )
    clock = Clock(_FIXED)
    direct_ok = {"value": False}

    def direct(request):
        if direct_ok["value"]:
            return httpx.Response(200, content=_MEDIO_RSS)
        return httpx.Response(403)

    def proxied(request):
        return httpx.Response(200, content=_MEDIO_RSS)

    client = httpx.Client(transport=httpx.MockTransport(direct))
    pipeline = Pipeline(
        _config([_single_source()]),
        tmp_path / "memoria.sqlite",
        None,
        client,
        clock=clock,
        proxy_transport=httpx.MockTransport(proxied),
    )
    try:
        proxy.save_config(
            pipeline._conn,
            url="https://proxy.example:8080",
            username=None,
            password=None,
            enabled=True,
            now=clock(),
        )

        pipeline.run_cycle(force=True)
        state = proxy.source_state(pipeline._conn, "medio")
        assert state.direct_fail_streak == 1
        assert state.proxy_until is None

        pipeline.run_cycle(force=True)
        state = proxy.source_state(pipeline._conn, "medio")
        assert state.direct_fail_streak == 2
        assert state.proxy_until == clock.value + timedelta(hours=6)

        clock.advance(hours=7)
        direct_ok["value"] = True
        pipeline.run_cycle(force=True)
        state = proxy.source_state(pipeline._conn, "medio")
        assert state.direct_fail_streak == 0
        assert state.proxy_until is None
    finally:
        pipeline.stop()
        client.close()


def test_sin_proxy_activo_no_se_suma_la_racha(tmp_path):
    pipeline = Pipeline(
        _config([_single_source()]), tmp_path / "sin-proxy.sqlite", None
    )
    try:
        settings = pipeline.settings()
        source = storage.list_sources(pipeline._conn)[0]
        outcome = models.FetchOutcome(
            ok=False,
            error="HTTP 403",
            items=(),
            direct_blocked=True,
        )
        pipeline._remember_proxy(source, outcome, settings, None, _FIXED)
        pipeline._remember_proxy(source, outcome, settings, None, _FIXED)

        state = proxy.source_state(pipeline._conn, "medio")
        assert state.direct_fail_streak == 0
        assert state.proxy_until is None

        # Configurado pero desactivado tampoco es un proxy activo.
        disabled = proxy.ProxyConfig(
            "https://proxy.example:8080", None, None, False
        )
        pipeline._remember_proxy(source, outcome, settings, disabled, _FIXED)
        state = proxy.source_state(pipeline._conn, "medio")
        assert state.direct_fail_streak == 0
        assert state.proxy_until is None
    finally:
        pipeline.stop()


@pytest.mark.parametrize(
    "error", ["HTTP 403", "HTTP 404", "HTTP 451", "HTTP 500", "HTTP 503"]
)
def test_un_codigo_del_medio_por_el_proxy_no_es_un_fallo_del_proxy(
    tmp_path, error
):
    pipeline = Pipeline(
        _config([_single_source()]), tmp_path / "no-fallo.sqlite", None
    )
    try:
        settings = pipeline.settings()
        source = storage.list_sources(pipeline._conn)[0]
        config = proxy.ProxyConfig(
            "https://proxy.example:8080", None, None, True
        )
        outcome = models.FetchOutcome(
            ok=False, error=error, items=(), via_proxy=True
        )
        pipeline._remember_proxy(source, outcome, settings, config, _FIXED)

        health = proxy.health(pipeline._conn, _FIXED)
        assert health.last_error_at is None
    finally:
        pipeline.stop()


def test_un_fallo_de_red_por_el_proxy_queda_en_su_salud(tmp_path):
    pipeline = Pipeline(
        _config([_single_source()]), tmp_path / "red.sqlite", None
    )
    try:
        settings = pipeline.settings()
        source = storage.list_sources(pipeline._conn)[0]
        config = proxy.ProxyConfig(
            "https://proxy.example:8080", None, None, True
        )
        outcome = models.FetchOutcome(
            ok=False,
            error="ConnectError: sin conexión",
            items=(),
            via_proxy=True,
        )
        pipeline._remember_proxy(source, outcome, settings, config, _FIXED)

        health = proxy.health(pipeline._conn, _FIXED)
        assert health.last_error_at is not None
        assert "ConnectError" in health.last_error
    finally:
        pipeline.stop()


def test_los_errores_del_proxy_al_leer_paginas_van_al_ciclo(
    tmp_path, monkeypatch
):
    clock = Clock(_FIXED)
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=b"<html></html>")
        )
    )
    pipeline = Pipeline(
        _config([_single_source()]),
        tmp_path / "paginas.sqlite",
        None,
        client,
        clock=clock,
    )
    try:
        proxy.save_config(
            pipeline._conn,
            url="https://proxy.example:8080",
            username=None,
            password=None,
            enabled=True,
            now=clock(),
        )
        storage.record_fetch(
            pipeline._conn,
            "medio",
            models.FetchOutcome(
                ok=True, error=None, items=(_raw_item(),)
            ),
            clock(),
        )

        def boom(*args, **kwargs):
            raise RuntimeError("transporte roto")

        monkeypatch.setattr("laredaccion.proxy.build_client", boom)
        errors: list[str] = []
        pipeline._fetch_page_meta(pipeline.settings(), clock(), errors)

        assert any(
            "proxy:" in message and "transporte roto" in message
            for message in errors
        )
    finally:
        pipeline.stop()
        client.close()


def test_los_errores_al_leer_la_configuracion_del_proxy_van_al_ciclo(
    tmp_path, monkeypatch
):
    clock = Clock(_FIXED)
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=b"<html></html>")
        )
    )
    pipeline = Pipeline(
        _config([_single_source()]),
        tmp_path / "config-proxy.sqlite",
        None,
        client,
        clock=clock,
    )
    try:
        storage.record_fetch(
            pipeline._conn,
            "medio",
            models.FetchOutcome(
                ok=True, error=None, items=(_raw_item(),)
            ),
            clock(),
        )

        def boom(_conn):
            raise RuntimeError("config rota")

        monkeypatch.setattr("laredaccion.proxy.get_config", boom)
        errors: list[str] = []
        pipeline._fetch_page_meta(pipeline.settings(), clock(), errors)

        assert any(
            "proxy:" in message and "config rota" in message
            for message in errors
        )
    finally:
        pipeline.stop()
        client.close()


def test_un_403_del_medio_al_leer_una_pagina_no_es_un_fallo_del_proxy(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        "laredaccion.netguard.default_resolver",
        lambda host: ["93.184.216.34"],
    )
    clock = Clock(_FIXED)
    client = httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200))
    )
    proxy_client = httpx.MockTransport(
        lambda request: httpx.Response(403)
    )
    pipeline = Pipeline(
        _config([_single_source()]),
        tmp_path / "pagina-403.sqlite",
        None,
        client,
        clock=clock,
        proxy_transport=proxy_client,
    )
    try:
        proxy.save_config(
            pipeline._conn,
            url="https://proxy.example:8080",
            username=None,
            password=None,
            enabled=True,
            now=clock(),
        )
        storage.update_source(
            pipeline._conn, "medio", True, None, proxy_mode="always"
        )
        storage.record_fetch(
            pipeline._conn,
            "medio",
            models.FetchOutcome(ok=True, error=None, items=(_raw_item(),)),
            clock(),
        )

        errors: list[str] = []
        pipeline._fetch_page_meta(pipeline.settings(), clock(), errors)

        health = proxy.health(pipeline._conn, clock())
        assert health.last_error_at is None
        assert health.last_error is None
    finally:
        pipeline.stop()
        client.close()


def test_un_fallo_por_el_proxy_al_leer_una_pagina_queda_en_su_salud(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        "laredaccion.netguard.default_resolver",
        lambda host: ["93.184.216.34"],
    )
    clock = Clock(_FIXED)
    client = httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(403))
    )

    def proxy_handler(request):
        raise httpx.ConnectError("proxy sin conexión")

    pipeline = Pipeline(
        _config([_single_source()]),
        tmp_path / "pagina-proxy.sqlite",
        None,
        client,
        clock=clock,
        proxy_transport=httpx.MockTransport(proxy_handler),
    )
    try:
        proxy.save_config(
            pipeline._conn,
            url="https://proxy.example:8080",
            username=None,
            password=None,
            enabled=True,
            now=clock(),
        )
        storage.update_source(
            pipeline._conn, "medio", True, None, proxy_mode="always"
        )
        storage.record_fetch(
            pipeline._conn,
            "medio",
            models.FetchOutcome(
                ok=True, error=None, items=(_raw_item(),)
            ),
            clock(),
        )

        errors: list[str] = []
        pipeline._fetch_page_meta(pipeline.settings(), clock(), errors)

        health = proxy.health(pipeline._conn, clock())
        assert health.last_error_at is not None
        assert "ConnectError" in health.last_error
        assert errors == []
    finally:
        pipeline.stop()
        client.close()


def test_redaccion_generada_hace_bump_y_no_vacia_la_cache(tmp_path, monkeypatch):
    from laredaccion import redaccion

    class Cache:
        def __init__(self):
            self.bumps = 0
            self.invalidated = 0

        def bump(self):
            self.bumps += 1
            return self.bumps

        def invalidate_all(self):
            self.invalidated += 1

    class Stats:
        generated = 1
        failed = 0
        extracted = 0

    clock = Clock(_FIXED)
    with _pipeline(tmp_path, clock, FakeAI()) as (pipeline, _db_path):
        monkeypatch.setattr(redaccion, "process_pending", lambda *a, **k: Stats())
        cache = Cache()
        pipeline._cache = cache
        errors = []
        settings = Settings(redaccion=RedaccionParams(activada=True))

        generated = pipeline._run_redaccion(settings, _FIXED, errors)

        assert generated == 1
        assert errors == []
        assert cache.bumps == 1
        assert cache.invalidated == 0


def test_etapa_relevancia_va_entre_agrupado_y_titulares_y_hace_bump(
    tmp_path, monkeypatch
):
    from laredaccion import (
        clusterer,
        debates,
        digest,
        enricher,
        headlines,
        relevance,
    )

    class Cache:
        def __init__(self):
            self.bumps = 0

        def bump(self):
            self.bumps += 1
            return self.bumps

    clock = Clock(_FIXED)
    with _pipeline(tmp_path, clock, FakeAI()) as (pipeline, _db_path):
        events = []
        monkeypatch.setattr(
            enricher,
            "enrich_pending",
            lambda *a, **k: models.EnrichStats(tagged=0, failed=0),
        )
        monkeypatch.setattr(
            clusterer,
            "cluster_pending",
            lambda *a, **k: (
                events.append("agrupado")
                or models.ClusterStats(new_stories=0, joined=0, asked_ai=0)
            ),
        )
        monkeypatch.setattr(
            relevance,
            "score_pending",
            lambda *a, **k: events.append("relevancia") or 1,
        )
        monkeypatch.setattr(
            headlines,
            "generate_titles",
            lambda *a, **k: events.append("titulares") or 0,
        )
        monkeypatch.setattr(debates, "refresh", lambda *a, **k: False)
        monkeypatch.setattr(digest, "digest_due", lambda *a, **k: False)
        cache = Cache()
        pipeline._cache = cache
        errors = []
        settings = Settings(
            redaccion=RedaccionParams(activada=False)
        )

        result = pipeline._ai_stages(settings, _FIXED, errors)

        assert result == (
            models.EnrichStats(tagged=0, failed=0),
            models.ClusterStats(new_stories=0, joined=0, asked_ai=0),
            False,
            False,
        )
        assert events == ["agrupado", "relevancia", "titulares"]
        assert errors == []
        assert cache.bumps == 1

        monkeypatch.setattr(relevance, "score_pending", lambda *a, **k: 0)
        events.clear()
        pipeline._ai_stages(settings, _FIXED, errors)
        assert cache.bumps == 1


# --- criterio 7 de xstories: noticia en X en el mismo ciclo ----------------

def _story_pipeline(tmp_path, *, enabled, x_mode="twikit", frontend_dir=None):
    config = Config(
        sources=(),
        settings=Settings(
            redaccion=RedaccionParams(activada=False),
            x_post_stories=enabled,
        ),
        ai=AISettings(),
        data_dir=tmp_path,
        frontend_dir=frontend_dir,
        ai_disabled=True,
        port=8098,
        x_mode=x_mode,
        x_username="cuenta" if x_mode == "twikit" else None,
        x_password="secreto" if x_mode == "twikit" else None,
    )
    client = httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(404))
    )
    pipeline = Pipeline(
        config,
        tmp_path / "story.sqlite",
        None,
        client,
        clock=Clock(_FIXED),
        tick_s=30,
    )
    return pipeline, client


def test_el_ciclo_encola_y_publica_la_noticia_en_la_misma_pasada(
    tmp_path, monkeypatch
):
    from laredaccion import xbot, xstories

    pipeline, client = _story_pipeline(tmp_path, enabled=True)
    events = []

    def fake_enqueue_next(conn, settings, public_url, now):
        events.append("enqueue")
        return xbot.enqueue(
            conn,
            "Noticia importante",
            xbot.story_link(public_url, 1),
            "noticia",
            now,
        )

    def fake_post_due_twikit(conn, now, **kwargs):
        rows = conn.execute(
            "SELECT id FROM x_queue WHERE status = 'pending'"
        ).fetchall()
        events.append(("post", len(rows)))
        with conn:
            conn.execute(
                "UPDATE x_queue SET status = 'sent', sent_at = ? "
                "WHERE status = 'pending'",
                (now.astimezone(UTC).isoformat(),),
            )
        return len(rows)

    monkeypatch.setattr(xstories, "enqueue_next", fake_enqueue_next)
    monkeypatch.setattr(xbot, "post_due_twikit", fake_post_due_twikit)
    try:
        report = pipeline.run_cycle()
        assert not report.errors
        assert events == ["enqueue", ("post", 1)]
        row = pipeline._conn.execute("SELECT * FROM x_queue").fetchone()
        assert row["origin"] == "noticia"
        assert row["url"] == "http://localhost:8098/historia/1"
        assert row["status"] == "sent"
    finally:
        pipeline.stop()
        client.close()


def test_con_el_ajuste_de_noticias_apagado_no_encola_nada(
    tmp_path, monkeypatch
):
    from laredaccion import xbot, xstories

    pipeline, client = _story_pipeline(tmp_path, enabled=False)
    events = []

    def fake_enqueue_next(*args, **kwargs):
        raise AssertionError("no debe encolar con el ajuste apagado")

    def fake_post_due_twikit(conn, now, **kwargs):
        rows = conn.execute(
            "SELECT id FROM x_queue WHERE status = 'pending'"
        ).fetchall()
        events.append(len(rows))
        return 0

    monkeypatch.setattr(xstories, "enqueue_next", fake_enqueue_next)
    monkeypatch.setattr(xbot, "post_due_twikit", fake_post_due_twikit)
    try:
        report = pipeline.run_cycle()
        assert not report.errors
        assert events == [0]
        assert pipeline._conn.execute("SELECT COUNT(*) AS n FROM x_queue").fetchone()["n"] == 0
    finally:
        pipeline.stop()
        client.close()


def test_etapa_movimiento_va_tras_agrupado_y_tambien_sin_ia(
    tmp_path, monkeypatch
):
    from laredaccion import (
        clusterer,
        debates,
        digest,
        enricher,
        headlines,
        movement,
        relevance,
    )

    clock = Clock(_FIXED)
    with _pipeline(tmp_path, clock, FakeAI()) as (pipeline, _db_path):
        events = []
        monkeypatch.setattr(
            enricher,
            "enrich_pending",
            lambda *a, **k: models.EnrichStats(tagged=0, failed=0),
        )
        monkeypatch.setattr(
            clusterer,
            "cluster_pending",
            lambda *a, **k: (
                events.append("agrupado")
                or models.ClusterStats(new_stories=0, joined=0, asked_ai=0)
            ),
        )
        monkeypatch.setattr(
            movement,
            "record",
            lambda *a, **k: events.append("movimiento") or 1,
        )
        monkeypatch.setattr(relevance, "score_pending", lambda *a, **k: 0)
        monkeypatch.setattr(headlines, "generate_titles", lambda *a, **k: 0)
        monkeypatch.setattr(debates, "refresh", lambda *a, **k: False)
        monkeypatch.setattr(digest, "digest_due", lambda *a, **k: False)
        settings = Settings(redaccion=RedaccionParams(activada=False))
        errors = []

        pipeline._ai_stages(settings, _FIXED, errors)

        assert events == ["agrupado", "movimiento"]
        events.clear()
        pipeline._ai = None
        pipeline._ai_stages(settings, _FIXED, errors)
        assert events == ["movimiento"]
        assert errors == []


# --- cadencia de páginas de editoriales ------------------------------------


def test_pagina_editorial_se_lee_cada_intervalo_y_se_anota_al_intentar(
    tmp_path,
):
    clock = Clock(_FIXED)
    base_handler = _handler()
    page_requests = []

    def handler(request):
        if request.url.path == "/opinion/editorial.html":
            page_requests.append(clock.value)
            return httpx.Response(500)
        return base_handler(request)

    config = replace(
        _config(_sources(("elmundo", "abc"))),
        editorial_pages=EditorialPagesConfig(
            interval_min=60,
            max_age_days=7,
            pages=(
                EditorialPage(
                    source_id="elmundo",
                    url="https://www.elmundo.es/opinion/editorial.html",
                ),
            ),
        ),
    )
    db_path = tmp_path / "editorial.sqlite"
    client = httpx.Client(transport=httpx.MockTransport(handler))
    pipeline = Pipeline(
        config,
        db_path,
        FakeAI(),
        client,
        clock=clock,
        tick_s=30,
    )
    try:
        pipeline.run_cycle()
        assert len(page_requests) == 1

        clock.advance(minutes=31)
        pipeline.run_cycle()
        assert len(page_requests) == 1

        clock.advance(minutes=31)
        pipeline.run_cycle()
        assert len(page_requests) == 2
    finally:
        pipeline.stop()
        client.close()


def test_pagina_editorial_no_se_lee_si_el_medio_no_se_recoge(tmp_path):
    clock = Clock(_FIXED)
    base_handler = _handler()
    page_requests = []

    def handler(request):
        if request.url.path == "/opinion/editorial.html":
            page_requests.append(clock.value)
            return httpx.Response(200, content=b"<html></html>")
        return base_handler(request)

    config = replace(
        _config(_sources(("elmundo",))),
        editorial_pages=EditorialPagesConfig(
            interval_min=10,
            pages=(
                EditorialPage(
                    source_id="elmundo",
                    url="https://www.elmundo.es/opinion/editorial.html",
                ),
            ),
        ),
    )
    db_path = tmp_path / "editorial.sqlite"
    client = httpx.Client(transport=httpx.MockTransport(handler))
    pipeline = Pipeline(
        config,
        db_path,
        FakeAI(),
        client,
        clock=clock,
        tick_s=30,
    )
    try:
        pipeline.run_cycle()
        assert len(page_requests) == 1

        clock.advance(minutes=10)
        pipeline.run_cycle()
        assert len(page_requests) == 1

        clock.advance(minutes=21)
        pipeline.run_cycle()
        assert len(page_requests) == 2
    finally:
        pipeline.stop()
        client.close()
