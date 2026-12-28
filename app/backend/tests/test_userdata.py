"""Pruebas del módulo de datos del usuario."""

from datetime import date, datetime, timedelta, timezone

import pytest

from laredaccion import models, storage, userdata

UTC = timezone.utc


@pytest.fixture
def conn(tmp_path):
    connection = storage.connect(tmp_path / "datos" / "laredaccion.sqlite")
    yield connection
    connection.close()


def test_overrides_se_fusionan_sin_perder_claves(conn):
    userdata.set_overrides(conn, {"cadence_min": 15})
    userdata.set_overrides(conn, {"weights": {"editorial": 0.7}})
    userdata.set_overrides(conn, {"weights": {"freshness": 0.2}})

    overrides = userdata.get_overrides(conn)
    assert overrides["cadence_min"] == 15
    assert overrides["weights"] == {"editorial": 0.7, "freshness": 0.2}


def test_save_digest_sustituye_por_dia(conn):
    first = userdata.save_digest(conn, date(2026, 11, 25), "ayer")
    userdata.save_digest(conn, date(2026, 11, 26), "hoy")
    replaced = userdata.save_digest(conn, date(2026, 11, 26), "hoy mejorado")

    assert first.day == date(2026, 11, 25)
    assert conn.execute("SELECT COUNT(*) FROM digests").fetchone()[0] == 2
    latest = userdata.latest_digest(conn)
    assert latest.id == replaced.id
    assert latest.day == date(2026, 11, 26)
    assert latest.text == "hoy mejorado"


def test_latest_digest_sin_resumenes(conn):
    assert userdata.latest_digest(conn) is None


def test_save_digest_guarda_y_lee_el_detalle(conn):
    detail = [
        {
            "title": None,
            "items": [{"text": "Una viñeta", "articles": []}],
        }
    ]

    saved = userdata.save_digest(
        conn, date(2026, 11, 26), "texto", detail
    )

    assert saved.detail == detail
    assert userdata.latest_digest(conn).detail == detail
    assert userdata.save_digest(
        conn, date(2026, 11, 27), "sin detalle"
    ).detail is None


def test_record_ai_usage_no_duplica_y_resume_por_periodo(conn):
    now = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)
    today = models.UsageRecord(
        ts=datetime(2026, 11, 26, 10, 0, tzinfo=UTC),
        kind="digest",
        model="m",
        prompt_tokens=10,
        completion_tokens=5,
        allowance_usd=0.5,
        request_id="req-1",
    )
    earlier_month = models.UsageRecord(
        ts=datetime(2026, 11, 2, 10, 0, tzinfo=UTC),
        kind="enrich",
        model="m",
        prompt_tokens=10,
        completion_tokens=5,
        allowance_usd=0.25,
        request_id="req-2",
    )

    userdata.record_ai_usage(conn, today)
    userdata.record_ai_usage(conn, today)
    userdata.record_ai_usage(conn, earlier_month)

    assert conn.execute("SELECT COUNT(*) FROM ai_usage").fetchone()[0] == 2

    summary = userdata.ai_usage_summary(conn, now)
    assert summary.today == {"digest": 0.5}
    assert summary.month == {"digest": 0.5, "enrich": 0.25}
    assert summary.calls_today == 1


def test_ai_usage_month_spent_total_suma_todos_los_proveedores(conn):
    now = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)
    for request_id, provider, usd in (
        ("r1", "deepseek", 0.5),
        ("r2", "openrouter", 0.25),
        ("r3", "opencode_go", 0.1),
    ):
        userdata.record_ai_usage(
            conn,
            models.UsageRecord(
                ts=datetime(2026, 11, 26, 10, 0, tzinfo=UTC),
                kind="digest",
                model="m",
                prompt_tokens=10,
                completion_tokens=5,
                allowance_usd=usd,
                request_id=request_id,
                provider=provider,
            ),
        )

    assert userdata.ai_usage_month_spent(
        conn, "deepseek", now
    ) == pytest.approx(0.5)
    assert userdata.ai_usage_month_spent_total(
        conn, now
    ) == pytest.approx(0.85)


def test_ai_usage_summary_normaliza_a_utc_y_cruza_diciembre_enero(conn):
    now = datetime(2026, 1, 1, 0, 30, tzinfo=timezone(timedelta(hours=2)))
    december = models.UsageRecord(
        ts=datetime(2026, 1, 1, 1, 0, tzinfo=timezone(timedelta(hours=2))),
        kind="digest",
        model="m",
        prompt_tokens=10,
        completion_tokens=5,
        allowance_usd=0.5,
        request_id="req-dic",
    )
    january = models.UsageRecord(
        ts=datetime(2026, 1, 1, 2, 0, tzinfo=timezone(timedelta(hours=2))),
        kind="enrich",
        model="m",
        prompt_tokens=10,
        completion_tokens=5,
        allowance_usd=0.7,
        request_id="req-ene",
    )
    userdata.record_ai_usage(conn, december)
    userdata.record_ai_usage(conn, january)

    summary = userdata.ai_usage_summary(conn, now)

    assert summary.today == {"digest": 0.5}
    assert summary.month == {"digest": 0.5}
    assert summary.calls_today == 1



def _usage_record(ts, usd, kind="digest", model="modelo", request_id="r"):
    return models.UsageRecord(
        ts=ts,
        kind=kind,
        model=model,
        prompt_tokens=10,
        completion_tokens=5,
        allowance_usd=usd,
        request_id=request_id,
    )


def test_ai_usage_report_frontera_de_medianoche_de_madrid(conn):
    now = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
    userdata.record_ai_usage(
        conn,
        _usage_record(
            datetime(2026, 11, 26, 23, 30, tzinfo=UTC), 0.5
        ),
    )

    report = userdata.ai_usage_report(conn, now)

    day = {bucket.key: bucket for bucket in report.week}
    assert report.week[-1].key == "2026-11-27"
    assert day["2026-11-27"].usd == 0.5
    assert day["2026-11-26"].usd == 0.0
    month = {bucket.key: bucket for bucket in report.month}
    assert month["2026-11-27"].usd == 0.5


def test_ai_usage_report_mes_con_dias_futuros_a_cero(conn):
    now = datetime(2026, 11, 15, 12, 0, tzinfo=UTC)

    report = userdata.ai_usage_report(conn, now)

    assert len(report.month) == 30
    assert report.month[0].key == "2026-11-01"
    assert report.month[-1].key == "2026-11-30"
    assert all(bucket.usd == 0.0 for bucket in report.month[15:])


def test_ai_usage_report_doce_meses_cruzando_el_año(conn):
    now = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)

    report = userdata.ai_usage_report(conn, now)

    assert len(report.year) == 12
    assert report.year[0].key == "2025-02"
    assert report.year[-1].key == "2026-01"


def test_ai_usage_report_proyeccion_exacta_por_regla_de_tres(conn):
    first = datetime(2026, 11, 1, 0, 0, tzinfo=models.TZ)
    now = datetime(2026, 11, 11, 0, 0, tzinfo=models.TZ)
    userdata.record_ai_usage(conn, _usage_record(first, 2.0))

    projection = userdata.ai_usage_report(conn, now).projection

    assert projection.month == "2026-11"
    assert projection.spent_usd == pytest.approx(2.0)
    assert projection.elapsed_days == pytest.approx(10.0)
    assert projection.remaining_days == pytest.approx(20.0)
    assert projection.remaining_usd == pytest.approx(4.0)
    assert projection.projected_total_usd == pytest.approx(6.0)


def test_ai_usage_report_primer_registro_a_mitad_de_mes(conn):
    first = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
    now = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
    userdata.record_ai_usage(conn, _usage_record(first, 0.5))

    projection = userdata.ai_usage_report(conn, now).projection

    assert projection.since == first
    assert projection.elapsed_days == pytest.approx(10.0)


def test_ai_usage_report_mes_sin_uso(conn):
    now = datetime(2026, 11, 15, 12, 0, tzinfo=UTC)

    report = userdata.ai_usage_report(conn, now)

    assert all(bucket.usd == 0.0 for bucket in report.month)
    assert report.projection.spent_usd == 0.0
    assert report.projection.remaining_usd == 0.0
    assert report.projection.projected_total_usd == 0.0
    assert report.projection.since == datetime(
        2026, 10, 31, 23, 0, tzinfo=UTC
    )


def test_ai_usage_report_por_tipo_y_modelo_ordena_por_gasto(conn):
    now = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
    userdata.record_ai_usage(
        conn, _usage_record(now - timedelta(days=1), 0.2, "tag", "m1", "a")
    )
    userdata.record_ai_usage(
        conn, _usage_record(now - timedelta(days=2), 0.8, "digest", "m2", "b")
    )
    userdata.record_ai_usage(
        conn, _usage_record(now - timedelta(days=3), 0.3, "tag", "m2", "c")
    )

    report = userdata.ai_usage_report(conn, now)

    assert [bucket.key for bucket in report.by_kind] == ["digest", "tag"]
    assert report.by_kind[0].usd == pytest.approx(0.8)
    assert [bucket.key for bucket in report.by_kind_today] == []
    assert [bucket.key for bucket in report.by_model] == ["m2", "m1"]
    assert report.by_model[0].usd == pytest.approx(1.1)


def test_ai_usage_report_desglosa_el_mes_por_dia_y_tipo(conn):
    now = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
    userdata.record_ai_usage(
        conn,
        _usage_record(
            datetime(2026, 11, 19, 10, 0, tzinfo=UTC), 0.5, "titulares",
            request_id="a",
        ),
    )
    userdata.record_ai_usage(
        conn,
        _usage_record(
            datetime(2026, 11, 19, 11, 0, tzinfo=UTC), 0.2, "tag",
            request_id="b",
        ),
    )

    report = userdata.ai_usage_report(conn, now)

    assert len(report.month_kinds_by_day) == 30
    by_day = {day.day: day for day in report.month_kinds_by_day}
    assert by_day["2026-11-19"].by_kind["titulares"].usd == pytest.approx(0.5)
    assert by_day["2026-11-19"].by_kind["titulares"].calls == 1
    assert by_day["2026-11-19"].by_kind["tag"].usd == pytest.approx(0.2)
    assert by_day["2026-11-20"].by_kind == {}


def test_ai_usage_report_separa_el_consumo_de_hoy_por_funcion(conn):
    now = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
    userdata.record_ai_usage(
        conn, _usage_record(now - timedelta(hours=1), 0.4, "redaccion", "m1", "r1")
    )
    userdata.record_ai_usage(
        conn, _usage_record(now - timedelta(hours=2), 0.1, "merge", "m1", "r2")
    )
    userdata.record_ai_usage(
        conn, _usage_record(now - timedelta(days=2), 0.8, "tag", "m1", "r3")
    )

    report = userdata.ai_usage_report(conn, now)

    assert [bucket.key for bucket in report.by_kind_today] == [
        "redaccion",
        "merge",
    ]
    assert report.by_kind_today[0].usd == pytest.approx(0.4)
    assert report.by_kind_today[1].usd == pytest.approx(0.1)
