"""Pruebas del alta, baja y ocultación de fuentes en SQLite y el ciclo."""

from datetime import datetime, timezone
from pathlib import Path

import httpx

from laredaccion import models, storage
from laredaccion.config import AISettings, Config, Settings
from laredaccion.pipeline import Pipeline

UTC = timezone.utc
FIXTURES = Path(__file__).parent / "fixtures"
RSS = FIXTURES / "rss"


def _source(
    source_id="uno",
    name="Uno",
    category="general",
    home_url="https://uno.example",
    rss_urls=(),
    scrape_home=False,
):
    return models.SourceDef(
        id=source_id,
        name=name,
        category=category,
        home_url=home_url,
        rss_urls=rss_urls,
        scrape_home=scrape_home,
        selector=None,
    )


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


def test_quitada_no_vuelve_con_sync_sources(tmp_path):
    conn = storage.connect(tmp_path / "lar.db")
    try:
        storage.sync_sources(conn, [_source()])
        storage.remove_source(conn, "uno")

        storage.sync_sources(conn, [_source(name="Uno actualizado")])

        assert storage.list_sources(conn) == []
        saved = storage.list_sources(conn, include_removed=True)
        assert [item.id for item in saved] == ["uno"]
        assert saved[0].name == "Uno"
        assert saved[0].removed is True
        assert saved[0].enabled is False
    finally:
        conn.close()


def test_add_source_reactiva_una_quitada_y_falla_si_ya_esta(tmp_path):
    conn = storage.connect(tmp_path / "lar.db")
    try:
        storage.sync_sources(conn, [_source()])
        storage.remove_source(conn, "uno")

        reactivated = storage.add_source(
            conn,
            _source(
                name="Uno nuevo",
                category="deportes",
                home_url="https://nuevo.example",
                rss_urls=("https://nuevo.example/rss",),
                scrape_home=True,
            ),
        )

        assert reactivated.id == "uno"
        assert reactivated.name == "Uno nuevo"
        assert reactivated.category == "deportes"
        assert reactivated.enabled is True
        assert reactivated.origin == "panel"
        assert reactivated.removed is False
        assert [item.id for item in storage.list_sources(conn)] == ["uno"]

        try:
            storage.add_source(conn, _source())
        except ValueError:
            pass
        else:
            raise AssertionError("add_source debía rechazar un id activo")
    finally:
        conn.close()


def test_list_sources_oculta_quitadas(tmp_path):
    conn = storage.connect(tmp_path / "lar.db")
    try:
        storage.sync_sources(conn, [_source("uno"), _source("dos", name="Dos")])
        storage.remove_source(conn, "dos")

        assert [item.id for item in storage.list_sources(conn)] == ["uno"]
        assert len(storage.list_sources(conn, include_removed=True)) == 2

        try:
            storage.remove_source(conn, "dos")
        except KeyError:
            pass
        else:
            raise AssertionError("remove_source debía fallar si ya estaba quitada")
    finally:
        conn.close()


def test_el_ciclo_no_recoge_una_fuente_quitada(tmp_path):
    db_path = tmp_path / "lar.db"
    now = datetime(2026, 12, 3, 8, 0, tzinfo=UTC)
    sources = [
        # El RSS servido es el de ABC: sus enlaces solo se aceptan si la portada
        # del medio está en el mismo dominio.
        _source(
            "uno",
            home_url="https://www.abc.es",
            rss_urls=("https://uno.example/rss",),
        ),
        _source("dos", name="Dos", rss_urls=("https://dos.example/rss",)),
    ]
    conn = storage.connect(db_path)
    try:
        storage.sync_sources(conn, sources)
        storage.remove_source(conn, "dos")
    finally:
        conn.close()

    rss = (RSS / "abc.xml").read_bytes()

    def handler(request):
        if request.url.host == "uno.example" and request.url.path == "/rss":
            return httpx.Response(200, content=rss)
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        pipeline = Pipeline(_config(tmp_path, sources), db_path, None, client, clock=lambda: now)
        try:
            report = pipeline.run_cycle(force=True)
        finally:
            pipeline.stop()

    assert report.fetched == ("uno",)
    assert report.failed == ()

    conn = storage.connect(db_path)
    try:
        assert [item.id for item in storage.list_sources(conn)] == ["uno"]
    finally:
        conn.close()


def test_sync_sources_no_pisa_las_del_panel_y_estado_sin_quitadas(tmp_path):
    conn = storage.connect(tmp_path / "lar.db")
    try:
        storage.add_source(conn, _source("panel", name="Del panel", rss_urls=("https://p.example/rss",)))
        storage.sync_sources(conn, [_source("panel", name="Del yaml", rss_urls=("https://y.example/rss",))])
        row = storage.list_sources(conn)[0]
        assert (row.name, row.rss_urls) == ("Del panel", ("https://p.example/rss",))

        storage.sync_sources(conn, [_source("uno", rss_urls=("https://uno.example/rss",))])
        storage.remove_source(conn, "uno")
        assert [item.source_id for item in storage.source_status(conn)] == ["panel"]
        try:
            storage.update_source(conn, "uno", enabled=True, cadence_min=None)
        except KeyError:
            pass
        else:
            raise AssertionError("update_source debe fallar con una fuente quitada")
    finally:
        conn.close()


def test_fuente_anadida_desde_el_panel_entra_en_el_siguiente_ciclo(tmp_path):
    db_path = tmp_path / "lar.db"
    now = datetime(2026, 12, 3, 8, 0, tzinfo=UTC)
    conn = storage.connect(db_path)
    try:
        storage.add_source(
            conn,
            _source(
                "nueva",
                home_url="https://www.abc.es",
                rss_urls=("https://nueva.example/rss",),
            ),
        )
    finally:
        conn.close()

    rss = (RSS / "abc.xml").read_bytes()

    def handler(request):
        if request.url.host == "nueva.example":
            return httpx.Response(200, content=rss)
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        pipeline = Pipeline(_config(tmp_path, []), db_path, None, client, clock=lambda: now)
        try:
            report = pipeline.run_cycle(force=True)
        finally:
            pipeline.stop()
    assert report.fetched == ("nueva",)
