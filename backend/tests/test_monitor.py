"""Pruebas del monitor de estado, sin red."""

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from laredaccion import accounts, models, monitor, proxy, storage
from laredaccion.api import create_app
from laredaccion.config import (
    AISettings,
    Config,
    MonitorSettings,
    Settings,
)
from laredaccion.monitor import overall, report, source_light
from laredaccion.pipeline import Pipeline

UTC = timezone.utc
_NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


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


def _light(**overrides):
    arguments = {
        "enabled": True,
        "cadence_min": 10,
        "now": _NOW,
        "last_ok": _NOW - timedelta(minutes=5),
        "last_ok_items": 60,
        "last_attempt": _NOW - timedelta(minutes=5),
        "last_attempt_ok": True,
        "last_error": None,
        "fail_streak": 0,
        "success_pct": 100.0,
        "median_items": 62,
        "settings": MonitorSettings(),
    }
    arguments.update(overrides)
    return source_light(**arguments)


# --- A3: luz de cada medio -------------------------------------------------


def test_source_light_desactivado():
    assert _light(enabled=False) == ("off", "Desactivado")


def test_source_light_sin_recogida_correcta_o_caducada():
    assert _light(last_ok=None)[0] == "error"
    level, reason = _light(last_ok=_NOW - timedelta(minutes=31))
    assert level == "error"
    assert reason.startswith("Sin datos desde hace")


def test_source_light_justo_en_el_limite_no_esta_caducado():
    level, _reason = _light(last_ok=_NOW - timedelta(minutes=30))
    assert level == "ok"


def test_source_light_fallos_seguidos_ganan_al_ultimo_intento():
    level, reason = _light(
        last_ok=_NOW - timedelta(minutes=5),
        last_attempt=_NOW - timedelta(minutes=1),
        last_attempt_ok=False,
        last_error="HTTP 500",
        fail_streak=3,
    )
    assert level == "error"
    assert reason == "3 fallos seguidos: HTTP 500"


def test_source_light_ultimo_intento_fallido_es_ambar():
    level, reason = _light(
        last_attempt=_NOW - timedelta(minutes=1),
        last_attempt_ok=False,
        last_error="timeout",
        fail_streak=1,
    )
    assert level == "warn"
    assert reason == "Último intento fallido: timeout"


def test_source_light_exito_bajo_en_24_horas_es_ambar():
    level, reason = _light(success_pct=50.0)
    assert level == "warn"
    assert reason == "Solo el 50 % de recogidas correctas en 24 h"


def test_source_light_pocos_titulares_cero_y_por_debajo_de_la_mediana():
    assert _light(last_ok_items=0, median_items=62) == (
        "warn",
        "Pocos titulares: 0 (lo normal, 62)",
    )
    level, reason = _light(last_ok_items=20, median_items=62)
    assert level == "warn"
    assert reason == "Pocos titulares: 20 (lo normal, 62)"


def test_source_light_correcto():
    assert _light() == ("ok", "Correcto")


def test_source_light_limite_exito_24h_es_90():
    assert _light(success_pct=89.9)[0] == "warn"
    assert _light(success_pct=90.0) == ("ok", "Correcto")


def test_source_light_limite_pocos_titulares_ratio_por_mediana():
    assert _light(last_ok_items=29, median_items=60)[0] == "warn"
    assert _light(last_ok_items=30, median_items=60) == (
        "ok",
        "Correcto",
    )


def test_source_light_limite_fallos_seguidos():
    assert _light(fail_streak=2) == ("ok", "Correcto")
    level, reason = _light(fail_streak=3, last_error="HTTP 500")
    assert level == "error"
    assert reason == "3 fallos seguidos: HTTP 500"


def _overall(**overrides):
    arguments = {
        "now": _NOW,
        "collection_enabled": True,
        "last_cycle_at": _NOW - timedelta(minutes=2),
        "last_cycle_errors": (),
        "source_lights": [("ok", "Correcto")],
        "ai_ready": True,
        "ai_problem": None,
        "pending_ai": 0,
        "tag_failed_24h": 0,
        "ai_cost_month": 1.2,
        "budget_usd": None,
        "settings": MonitorSettings(),
    }
    arguments.update(overrides)
    return overall(**arguments)


def _light_by_key(result, key):
    return next(light for light in result.lights if light.key == key)


# --- A4: luces generales ---------------------------------------------------


def test_overall_todo_en_verde():
    result = _overall()
    assert result.level == "ok"
    assert result.title == "Todo funciona"
    assert _light_by_key(result, "recogida").detail.startswith("Hace")


def test_overall_recogida_desactivada_es_gris_y_no_cuenta():
    result = _overall(collection_enabled=False)
    recogida = _light_by_key(result, "recogida")
    assert recogida.level == "off"
    assert result.level == "ok"


def test_overall_recogida_sin_ciclo_o_caducada_es_error():
    assert _light_by_key(_overall(last_cycle_at=None), "recogida").level == (
        "error"
    )
    result = _overall(last_cycle_at=_NOW - timedelta(minutes=6))
    assert _light_by_key(result, "recogida").level == "error"
    assert result.title == "Hay fallos"


def test_overall_recogida_con_errores_es_ambar():
    result = _overall(last_cycle_errors=("resumen: falló",))
    assert _light_by_key(result, "recogida").level == "warn"
    assert result.title == "Hay avisos"


def test_overall_periodicos_peor_luz_y_detalle():
    result = _overall(
        source_lights=[("ok", ""), ("warn", ""), ("error", "")]
    )
    periodicos = _light_by_key(result, "periodicos")
    assert periodicos.level == "error"
    assert periodicos.detail == "1 de 3 correctos"
    assert _light_by_key(_overall(source_lights=[]), "periodicos").level == (
        "warn"
    )


def test_overall_ia_sin_clave_pendientes_fallidos_y_errores():
    result = _overall(ai_ready=False, ai_problem="Falta la clave")
    assert _light_by_key(result, "ia").level == "error"
    assert _light_by_key(result, "gasto").level == "ok"

    pendientes = _overall(pending_ai=201)
    assert _light_by_key(pendientes, "ia").level == "warn"
    assert "201" in _light_by_key(pendientes, "ia").detail

    fallidos = _overall(tag_failed_24h=3)
    assert _light_by_key(fallidos, "ia").level == "warn"

    errores = _overall(last_cycle_errors=("etiquetado: caída",))
    assert _light_by_key(errores, "ia").level == "warn"


def test_overall_gasto_por_porcentajes_del_presupuesto():
    assert _light_by_key(_overall(budget_usd=10), "gasto").level == "ok"
    assert (
        _light_by_key(_overall(ai_cost_month=8, budget_usd=10), "gasto").level
        == "warn"
    )
    result = _overall(ai_cost_month=9.5, budget_usd=10)
    assert _light_by_key(result, "gasto").level == "error"
    assert result.level == "error"


def test_overall_gasto_limites_exactos_75_y_90():
    cases = ((7.49, "ok"), (7.5, "warn"), (8.99, "warn"), (9.0, "error"))
    for spent, expected in cases:
        result = _overall(ai_cost_month=spent, budget_usd=10)
        assert _light_by_key(result, "gasto").level == expected


def test_overall_recogida_limite_exacto_cycle_stale_min():
    justo = _overall(last_cycle_at=_NOW - timedelta(minutes=5))
    assert _light_by_key(justo, "recogida").level == "ok"
    pasado = _overall(last_cycle_at=_NOW - timedelta(minutes=5, seconds=1))
    assert _light_by_key(pasado, "recogida").level == "error"


def test_overall_ia_limite_exacto_pending_ai_warn():
    assert _light_by_key(_overall(pending_ai=200), "ia").level == "ok"
    assert _light_by_key(_overall(pending_ai=201), "ia").level == "warn"


def _report(conn, **overrides):
    arguments = {
        "now": _NOW,
        "settings": MonitorSettings(),
        "cadence_min": 10,
        "collection_enabled": True,
        "ai_ready": True,
        "ai_problem": None,
        "ai_provider": "OpenCode Go",
        "ai_model": "deepseek-v4.1-flash",
        "budget_usd": None,
        "max_tag_attempts": 3,
        "cache_stats": {"entries": 1, "mb": 0.5},
        "last_cycle_at": _NOW,
        "last_cycle_duration_s": 1.0,
        "last_cycle_errors": (),
    }
    arguments.update(overrides)
    return report(conn, **arguments)


def _record(conn, source_id, when, ok, items=0, error=None, title=None):
    return storage.record_fetch(
        conn,
        source_id,
        models.FetchOutcome(
            ok=ok,
            error=error,
            items=tuple(
                models.RawItem(
                    source_id=source_id,
                    url=f"https://{source_id}.example/{when.isoformat()}/{index}",
                    title=title or f"Titular {index}",
                    summary=None,
                    section=None,
                    image=None,
                    published_at=when,
                    position=index,
                    heading_level=None,
                )
                for index in range(items)
            ),
        ),
        when,
    )


# --- A5: forma del informe ------------------------------------------------


def test_informe_hourly_24_horas_con_huecos_a_cero(tmp_path):
    db_path = tmp_path / "monitor.db"
    conn = storage.connect(db_path)
    try:
        sources = [_source_def("medio")]
        storage.sync_sources(conn, sources)
        _record(conn, "medio", _NOW - timedelta(hours=2), True, items=2)
        _record(
            conn,
            "medio",
            _NOW - timedelta(hours=5),
            False,
            error="caída",
        )
        body = _report(conn)
    finally:
        conn.close()

    hourly = body["hourly"]
    assert len(hourly) == 24
    assert hourly[-1]["hour"] == _NOW.isoformat()
    assert sum(bucket["new_articles"] for bucket in hourly) == 2
    assert sum(bucket["fetch_failures"] for bucket in hourly) == 1
    assert any(
        bucket["new_articles"] == 0
        and bucket["fetch_failures"] == 0
        and bucket["ai_cost"] == 0
        for bucket in hourly
    )


def test_informe_timeline_ordenado_y_campos_del_medio(tmp_path):
    db_path = tmp_path / "timeline.db"
    conn = storage.connect(db_path)
    try:
        storage.sync_sources(conn, [_source_def("medio")])
        _record(conn, "medio", _NOW - timedelta(minutes=5), True, items=5)
        _record(conn, "medio", _NOW - timedelta(minutes=3), True, items=4)
        _record(
            conn,
            "medio",
            _NOW - timedelta(minutes=1),
            False,
            error="HTTP 500",
        )
        body = _report(conn)
    finally:
        conn.close()

    source = body["sources"][0]
    stamps = [item["ts"] for item in source["timeline"]]
    assert stamps == sorted(stamps)
    assert [item["ok"] for item in source["timeline"]] == [True, True, False]
    assert source["level"] == "warn"
    assert source["reason"] == "Último intento fallido: HTTP 500"
    assert source["attempts_24h"] == 3
    assert source["success_pct_24h"] == 66.7
    assert source["last_items"] == 4


def test_informe_medios_ordenados_por_gravedad_y_nombre(tmp_path):
    db_path = tmp_path / "orden.db"
    conn = storage.connect(db_path)
    try:
        storage.sync_sources(
            conn,
            [
                _source_def("alfa", "Alfa"),
                _source_def("beta", "Beta"),
                _source_def("gamma", "Gamma"),
            ],
        )
        storage.update_source(conn, "alfa", True, None)
        storage.update_source(conn, "beta", True, None)
        storage.update_source(conn, "gamma", False, None)
        _record(conn, "alfa", _NOW - timedelta(minutes=1), True, items=10)
        _record(
            conn, "beta", _NOW - timedelta(minutes=1), False, error="caída"
        )
        body = _report(conn)
    finally:
        conn.close()

    assert [item["id"] for item in body["sources"]] == [
        "beta",
        "alfa",
        "gamma",
    ]
    assert body["sources"][-1]["level"] == "off"


def test_informe_usa_la_cadencia_propia_frente_a_la_general(tmp_path):
    db_path = tmp_path / "cadencias.db"
    conn = storage.connect(db_path)
    try:
        storage.sync_sources(
            conn, [_source_def("propia", "Propia"), _source_def("general")]
        )
        storage.update_source(conn, "propia", True, 5)
        _record(
            conn, "propia", _NOW - timedelta(minutes=20), True, items=10
        )
        _record(
            conn, "general", _NOW - timedelta(minutes=20), True, items=10
        )
        body = _report(conn, cadence_min=30)
    finally:
        conn.close()

    by_id = {source["id"]: source for source in body["sources"]}
    assert by_id["propia"]["level"] == "error"
    assert by_id["general"]["level"] == "ok"


def test_las_consultas_de_historial_estan_acotadas_por_medio(tmp_path):
    db_path = tmp_path / "historial.db"
    conn = storage.connect(db_path)
    try:
        storage.sync_sources(conn, [_source_def("medio")])
        for minutes in range(1, 51):
            _record(
                conn,
                "medio",
                _NOW - timedelta(minutes=minutes),
                True,
                items=5,
            )
        since = _NOW - timedelta(hours=24)
        statements = []
        conn.set_trace_callback(statements.append)
        monitor._last_attempts(conn)
        monitor._last_oks(conn, since)
        monitor._fail_streaks(conn, 3, since)
        conn.set_trace_callback(None)

        for statement in statements:
            details = [
                row["detail"]
                for row in conn.execute("EXPLAIN QUERY PLAN " + statement)
            ]
            assert not any("SCAN fetches" in detail for detail in details)
            assert not any(
                detail.startswith("SCAN f ") or detail == "SCAN f"
                for detail in details
            )
            assert any(
                "fetches_source_ts" in detail for detail in details
            )
    finally:
        conn.close()


def test_recogida_arrancando_tras_reiniciar_sin_ciclo_en_memoria(tmp_path):
    db_path = tmp_path / "arranque.db"
    conn = storage.connect(db_path)
    try:
        storage.sync_sources(conn, [_source_def("medio")])
        old_start = _NOW - timedelta(hours=2)
        storage.record_cycle(
            conn,
            started=old_start,
            finished=old_start + timedelta(seconds=1),
            fetched=1,
            failed=0,
            new_articles=1,
            tagged=0,
            tag_failed=0,
            new_stories=0,
            joined=0,
            asked_ai=0,
            view_matches=0,
            digest=False,
            purged=0,
            errors=(),
        )
        arrancando = _report(
            conn,
            last_cycle_at=None,
            last_cycle_duration_s=None,
            started_at=_NOW - timedelta(minutes=1),
        )
        pasado = _report(
            conn,
            last_cycle_at=None,
            last_cycle_duration_s=None,
            started_at=_NOW - timedelta(minutes=6),
        )
    finally:
        conn.close()

    recogida = next(
        light for light in arrancando["lights"] if light["key"] == "recogida"
    )
    assert recogida["level"] != "error"
    assert recogida["detail"] == "Arrancando"
    recogida_pasada = next(
        light for light in pasado["lights"] if light["key"] == "recogida"
    )
    assert recogida_pasada["level"] == "error"


def test_hour_key_usa_horas_utc():
    value = datetime(
        2026, 12, 5, 5, 30, tzinfo=timezone(timedelta(hours=5, minutes=30))
    )
    assert monitor._hour_key(value) == (2026, 12, 5, 0)


def test_hourly_etiqueta_las_cubetas_en_utc(tmp_path):
    db_path = tmp_path / "hourly-utc.db"
    conn = storage.connect(db_path)
    try:
        buckets = monitor._hourly(conn, _NOW)
    finally:
        conn.close()

    assert len(buckets) == 24
    assert buckets[-1]["hour"] == _NOW.isoformat()
    assert all(bucket["hour"].endswith("+00:00") for bucket in buckets)


def test_db_size_mb_devuelve_none_ante_oserror(tmp_path, monkeypatch):
    conn = storage.connect(tmp_path / "tamano.db")
    try:
        class _BrokenPath:
            def __init__(self, _path):
                pass

            def stat(self):
                raise OSError("sin acceso")

        monkeypatch.setattr(monitor, "Path", _BrokenPath)
        assert monitor._db_size_mb(conn) is None
    finally:
        conn.close()


def test_informe_db_size_null_ante_oserror(tmp_path, monkeypatch):
    db_path = tmp_path / "tamano-null.db"
    conn = storage.connect(db_path)
    try:
        monkeypatch.setattr(monitor, "_db_size_mb", lambda _conn: None)
        body = _report(conn)
    finally:
        conn.close()

    assert body["kpis"]["db_size_mb"] is None


def test_el_numero_de_consultas_no_crece_con_los_medios(tmp_path):
    def count_queries(source_ids):
        db_path = tmp_path / f"{len(source_ids)}.db"
        conn = storage.connect(db_path)
        try:
            storage.sync_sources(
                conn, [_source_def(source_id) for source_id in source_ids]
            )
            statements = []
            conn.set_trace_callback(statements.append)
            _report(conn)
            conn.set_trace_callback(None)
        finally:
            conn.close()
        return len(statements)

    assert count_queries(["uno"]) == count_queries(
        [f"medio{index}" for index in range(20)]
    )


# --- A1: historial de ciclos y purga --------------------------------------


def _pipeline_config(settings=None):
    return Config(
        sources=(),
        settings=settings or Settings(),
        ai=AISettings(),
        data_dir=Path("."),
        frontend_dir=None,
        ai_disabled=True,
        port=8098,
    )


def test_pipeline_guarda_solo_ciclos_con_actividad(tmp_path):
    db_path = tmp_path / "ciclos.db"
    pipeline = Pipeline(_pipeline_config(), db_path, None)
    try:
        pipeline.run_cycle()

        conn = storage.connect(db_path)
        try:
            empty = conn.execute(
                "SELECT COUNT(*) AS n FROM cycles"
            ).fetchone()["n"]
        finally:
            conn.close()
        assert empty == 0

        def fake_fetch_due(settings, now, force, errors):
            return ("medio",), (), 1

        pipeline._fetch_due = fake_fetch_due
        pipeline.run_cycle()

        conn = storage.connect(db_path)
        try:
            rows = conn.execute("SELECT * FROM cycles").fetchall()
        finally:
            conn.close()
    finally:
        pipeline.stop()

    assert len(rows) == 1
    assert rows[0]["fetched"] == 1
    assert rows[0]["failed"] == 0
    assert rows[0]["new_articles"] == 1
    assert json.loads(rows[0]["errors"]) == []


def test_purga_borra_ciclos_mayores_que_la_retencion(tmp_path):
    db_path = tmp_path / "purga.db"
    conn = storage.connect(db_path)
    try:
        for days in (40, 1):
            started = _NOW - timedelta(days=days)
            storage.record_cycle(
                conn,
                started=started,
                finished=started + timedelta(seconds=1),
                fetched=1,
                failed=0,
                new_articles=1,
                tagged=0,
                tag_failed=0,
                new_stories=0,
                joined=0,
                asked_ai=0,
                view_matches=0,
                digest=False,
                purged=0,
                errors=(),
            )
        storage.purge(
            conn,
            _NOW - timedelta(days=30),
            cycles_before=_NOW - timedelta(days=30),
        )
        rows = conn.execute("SELECT started FROM cycles").fetchall()
    finally:
        conn.close()

    assert len(rows) == 1
    assert rows[0]["started"] == (_NOW - timedelta(days=1)).isoformat()


def test_la_purga_del_pipeline_borra_ciclos_viejos(tmp_path):
    db_path = tmp_path / "purga-pipeline.db"
    settings = Settings(monitor=MonitorSettings(cycles_keep_days=1))
    pipeline = Pipeline(
        _pipeline_config(settings),
        db_path,
        None,
        clock=lambda: _NOW,
    )
    try:
        conn = storage.connect(db_path)
        try:
            for hours in (120, 1):
                started = _NOW - timedelta(hours=hours)
                storage.record_cycle(
                    conn,
                    started=started,
                    finished=started + timedelta(seconds=1),
                    fetched=1,
                    failed=0,
                    new_articles=1,
                    tagged=0,
                    tag_failed=0,
                    new_stories=0,
                    joined=0,
                    asked_ai=0,
                    view_matches=0,
                    digest=False,
                    purged=0,
                    errors=(),
                )
        finally:
            conn.close()

        pipeline.run_cycle()

        conn = storage.connect(db_path)
        try:
            rows = conn.execute("SELECT started FROM cycles").fetchall()
        finally:
            conn.close()
    finally:
        pipeline.stop()

    assert len(rows) == 1
    assert rows[0]["started"] == (_NOW - timedelta(hours=1)).isoformat()


def test_un_fallo_al_guardar_el_ciclo_no_rompe_el_ciclo(
    tmp_path, monkeypatch, caplog
):
    db_path = tmp_path / "ciclo-sin-historial.db"
    pipeline = Pipeline(_pipeline_config(), db_path, None)
    try:
        def fake_fetch_due(settings, now, force, errors):
            return ("medio",), (), 1

        def broken_record_cycle(*args, **kwargs):
            raise RuntimeError("historial roto")

        pipeline._fetch_due = fake_fetch_due
        monkeypatch.setattr(storage, "record_cycle", broken_record_cycle)
        caplog.set_level(logging.ERROR, logger="laredaccion.pipeline")

        report = pipeline.run_cycle()

        assert report.fetched == ("medio",)
        assert any(
            "No se pudo guardar el ciclo en el historial" in record.message
            for record in caplog.records
        )
    finally:
        pipeline.stop()


# --- A5: ruta HTTP ---------------------------------------------------------


class _FakeAI:
    ready = True
    problem = None


class _FakePipeline:
    def __init__(self):
        self.last_report = None
        self.triggered = 0

    def settings(self):
        return Settings()

    def trigger(self):
        self.triggered += 1


def _api(tmp_path):
    db_path = tmp_path / "api.db"
    conn = storage.connect(db_path)
    try:
        storage.sync_sources(conn, [_source_def("medio")])
        _record(conn, "medio", _NOW - timedelta(minutes=1), True, items=3)
        admin = accounts.create_user(
            conn, "admin", "admin@example.com", is_admin=True
        )
        accounts.set_password(conn, admin.id, "admin-secreto")
        lector = accounts.create_user(
            conn, "lector", "lector@example.com", is_admin=False
        )
        accounts.set_password(conn, lector.id, "lector-secreto")
        storage.record_cycle(
            conn,
            started=_NOW - timedelta(seconds=12, minutes=1),
            finished=_NOW - timedelta(minutes=1),
            fetched=1,
            failed=0,
            new_articles=3,
            tagged=3,
            tag_failed=0,
            new_stories=1,
            joined=0,
            asked_ai=0,
            view_matches=0,
            digest=False,
            purged=0,
            errors=(),
        )
    finally:
        conn.close()

    config = Config(
        sources=(_source_def("medio"),),
        settings=Settings(),
        ai=AISettings(),
        data_dir=tmp_path,
        frontend_dir=None,
        ai_disabled=False,
        port=8098,
    )
    app = create_app(config, db_path, _FakePipeline(), _FakeAI())
    return app


def _login(app, user, password):
    client = TestClient(app)
    response = client.post(
        "/api/v1/auth/login", json={"login": user, "password": password}
    )
    assert response.status_code == 200, response.text
    return client


def test_get_monitor_devuelve_la_forma_del_contrato(tmp_path):
    app = _api(tmp_path)
    client = _login(app, "admin", "admin-secreto")

    response = client.get("/api/v1/monitor")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "generated_at",
        "overall",
        "lights",
        "kpis",
        "sources",
        "hourly",
        "cycles",
        "ai",
        "cache",
    }
    assert set(body["overall"]) == {"level", "title", "summary"}
    assert len(body["lights"]) == 5
    assert len(body["hourly"]) == 24
    assert body["cycles"][0]["fetched"] == 1
    assert body["sources"][0]["id"] == "medio"
    assert body["ai"]["provider"] == "OpenCode Go"
    assert body["kpis"]["sources_active"] == 1
    assert body["cache"] == {"entries": 0, "mb": 0.0}


def test_get_monitor_403_para_usuario_normal_y_401_sin_sesion(tmp_path):
    app = _api(tmp_path)

    assert TestClient(app).get("/api/v1/monitor").status_code == 401

    lector = _login(app, "lector", "lector-secreto")
    assert lector.get("/api/v1/monitor").status_code == 403


# --- A5: luz del proxy ------------------------------------------------------


def _proxy_light(conn, **overrides):
    body = _report(conn, **overrides)
    return next(light for light in body["lights"] if light["key"] == "proxy")


def test_luz_proxy_apagada_sin_configurar(tmp_path):
    db_path = tmp_path / "proxy-off.db"
    conn = storage.connect(db_path)
    try:
        light = _proxy_light(conn)
    finally:
        conn.close()

    assert light["level"] == "off"
    assert light["detail"] == "Sin proxy configurado"


def test_luz_proxy_en_rojo_si_el_ultimo_uso_fallo(tmp_path):
    db_path = tmp_path / "proxy-error.db"
    conn = storage.connect(db_path)
    try:
        proxy.save_config(
            conn,
            url="https://proxy.example:8080",
            username=None,
            password=None,
            enabled=True,
            now=_NOW - timedelta(hours=2),
        )
        proxy.record_health(
            conn, ok=True, now=_NOW - timedelta(hours=1), latency_ms=80
        )
        proxy.record_health(
            conn, ok=False, now=_NOW - timedelta(minutes=30), error="caída"
        )
        light = _proxy_light(conn)
    finally:
        conn.close()

    assert light["level"] == "error"
    assert "caída" in light["detail"]


def test_luz_proxy_en_error_si_el_secreto_es_ilegible(tmp_path, monkeypatch):
    db_path = tmp_path / "proxy-secreto.db"
    conn = storage.connect(db_path)

    def boom(_conn):
        raise storage.SecretBoxError(
            "No se pudo descifrar el secreto guardado"
        )

    monkeypatch.setattr(proxy, "get_config", boom)
    try:
        light = _proxy_light(conn)
    finally:
        conn.close()

    assert light["level"] == "error"
    assert "No se pudo descifrar" in light["detail"]


def test_luz_proxy_en_ambar_con_medios_siempre_sin_exito(tmp_path):
    db_path = tmp_path / "proxy-warn.db"
    conn = storage.connect(db_path)
    try:
        storage.sync_sources(conn, [_source_def("medio")])
        storage.update_source(conn, "medio", True, None, proxy_mode="always")
        proxy.save_config(
            conn,
            url="https://proxy.example:8080",
            username=None,
            password=None,
            enabled=True,
            now=_NOW - timedelta(hours=2),
        )
        light = _proxy_light(conn)
    finally:
        conn.close()

    assert light["level"] == "warn"


def test_luz_proxy_en_verde_con_usos_y_latencia(tmp_path):
    db_path = tmp_path / "proxy-ok.db"
    conn = storage.connect(db_path)
    try:
        storage.sync_sources(conn, [_source_def("medio")])
        proxy.save_config(
            conn,
            url="https://proxy.example:8080",
            username=None,
            password=None,
            enabled=True,
            now=_NOW - timedelta(hours=2),
        )
        _record(conn, "medio", _NOW - timedelta(minutes=5), True, items=1)
        conn.execute(
            "UPDATE fetches SET via_proxy = 1 WHERE source_id = 'medio'"
        )
        conn.commit()
        proxy.record_health(
            conn, ok=True, now=_NOW - timedelta(minutes=1), latency_ms=80
        )
        light = _proxy_light(conn)
        body = _report(conn)
    finally:
        conn.close()

    assert light["level"] == "ok"
    assert "1 descargas por proxy en 24 h" in light["detail"]
    assert "80 ms" in light["detail"]
    assert body["kpis"]["proxy_uses_24h"] == 1
