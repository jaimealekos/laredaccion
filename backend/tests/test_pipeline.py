"""Pruebas del ciclo de fondo del pipeline, sin red."""

import re
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import numpy as np

from laredaccion import fetcher, models, storage, userdata
from laredaccion.config import (
    AISettings,
    Config,
    ConfigError,
    FetchSettings,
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
        if kind == "cluster":
            return {"same": []}
        if kind == "view":
            return {"match": [False] * _count_lines(r"(?m)^\d+\. ", user)}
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
        settings=Settings(),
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
        assert report.view_matches == 0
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
