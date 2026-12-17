"""Pruebas del módulo de datos del usuario."""

from datetime import date, datetime, timedelta, timezone

import numpy as np
import pytest

from laredaccion import accounts, models, storage, userdata

UTC = timezone.utc


def _source(source_id="uno", name="Uno"):
    return models.SourceDef(
        id=source_id,
        name=name,
        category="general",
        home_url=f"https://{source_id}.example",
        rss_urls=(),
        scrape_home=False,
        selector=None,
    )


def _item(source_id="uno", url="https://uno.example/a", title="Titular"):
    return models.RawItem(
        source_id=source_id,
        url=url,
        title=title,
        summary=None,
        section=None,
        image=None,
        published_at=None,
        position=None,
        heading_level=None,
    )


def _enrich(article_id, vector, story_id=None):
    return models.Enrichment(
        article_id=article_id,
        topic="sociedad",
        subtopic=None,
        entities=(),
        kind="noticia",
        scope="espana",
        embedding=np.asarray(vector, dtype=np.float32),
    )


def _event(article_id, type="open", ms=100, ts=None):
    return models.NewEvent(
        article_id=article_id,
        type=type,
        ms=ms,
        ts=ts or datetime(2026, 11, 26, 8, 0, tzinfo=UTC),
    )


@pytest.fixture
def conn(tmp_path):
    connection = storage.connect(tmp_path / "datos" / "laredaccion.sqlite")
    yield connection
    connection.close()


def _user(conn):
    existing = accounts.list_users(conn)
    if existing:
        return existing[0].id
    return accounts.create_user(conn, "tester", "tester@example.com").id


def _articles(conn, n=2, now=None):
    now = now or datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    storage.sync_sources(conn, [_source()])
    outcome = models.FetchOutcome(
        ok=True,
        error=None,
        items=tuple(
            _item(url=f"https://uno.example/{i}") for i in range(n)
        ),
    )
    return storage.record_fetch(conn, "uno", outcome, now)


def _tagged_article(conn, url, vector, now=None):
    now = now or datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    storage.sync_sources(conn, [_source()])
    outcome = models.FetchOutcome(
        ok=True, error=None, items=(_item(url=url),)
    )
    article_id = storage.record_fetch(conn, "uno", outcome, now)[0]
    storage.save_enrichment(conn, [_enrich(article_id, vector)])
    return article_id


def test_add_events_descarta_invalidos(conn):
    first, second = _articles(conn)

    inserted = userdata.add_events(
        conn,
        _user(conn),
        [
            _event(first, "open"),
            _event(second, "impression"),
            _event(999, "open"),
            _event(first, "foo"),
        ],
    )

    assert inserted == 2
    assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 2


def test_add_events_recorta_ms_al_maximo(conn):
    (article_id,) = _articles(conn, n=1)

    userdata.add_events(conn, _user(conn), [_event(article_id, ms=10_000_000)])

    stored = userdata.events_since(
        conn, _user(conn), datetime(2026, 1, 1, tzinfo=UTC)
    )
    assert stored[0].ms == 3_600_000
    assert userdata.add_events(conn, _user(conn), [_event(article_id, ms=-1)]) == 0


def test_events_since_filtra_y_ordena(conn):
    (article_id,) = _articles(conn, n=1)
    first = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    second = datetime(2026, 11, 26, 9, 0, tzinfo=UTC)
    third = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)

    userdata.add_events(
        conn,
        _user(conn),
        [
            _event(article_id, "open", 1, third),
            _event(article_id, "open", 2, first),
            _event(article_id, "open", 3, second),
        ],
    )

    result = userdata.events_since(conn, _user(conn), second)
    assert [event.ms for event in result] == [3, 1]


def test_save_and_load_profile(conn):
    vector = np.asarray([0.6, 0.8], dtype=np.float32)
    text_vector = np.asarray([0.0, 1.0], dtype=np.float32)
    profile = models.InterestProfile(
        weights={"topic:tecnologia": 0.7},
        vector=vector,
        text_hash="abc",
        text_vector=text_vector,
        updated_at=datetime(2026, 11, 26, 8, 0, tzinfo=UTC),
    )

    user_id = _user(conn)
    assert userdata.load_profile(conn, user_id) is None
    userdata.save_profile(conn, user_id, profile)
    loaded = userdata.load_profile(conn, user_id)

    assert loaded.weights == {"topic:tecnologia": 0.7}
    assert loaded.text_hash == "abc"
    assert loaded.updated_at == profile.updated_at
    assert np.allclose(loaded.vector, vector, atol=1e-6)
    assert np.allclose(loaded.text_vector, text_vector, atol=1e-6)


def test_overrides_se_fusionan_sin_perder_claves(conn):
    userdata.set_overrides(conn, {"cadence_min": 15})
    userdata.set_overrides(conn, {"weights": {"interest": 0.7}})
    userdata.set_overrides(conn, {"weights": {"editorial": 0.1}})

    overrides = userdata.get_overrides(conn)
    assert overrides["cadence_min"] == 15
    assert overrides["weights"] == {"interest": 0.7, "editorial": 0.1}


def test_crear_vista_repetida_y_borrar_inexistente(conn):
    embedding = np.ones(3, dtype=np.float32)
    view = userdata.create_view(conn, _user(conn), "Ciencia", "Lo importante", embedding)
    assert view.name == "Ciencia"
    assert userdata.list_views(conn, _user(conn))[0].id == view.id

    with pytest.raises(ValueError, match="Ya existe una vista llamada 'ciencia'"):
        userdata.create_view(conn, _user(conn), "ciencia", "Duplicada", embedding)

    with pytest.raises(ValueError, match="La vista necesita un nombre"):
        userdata.create_view(conn, _user(conn), "", "Sin nombre", embedding)

    with pytest.raises(KeyError, match="Vista 999 no existe"):
        userdata.delete_view(conn, 999, _user(conn))


def test_create_view_devuelve_embedding_redondeado_por_blob(conn):
    embedding = np.asarray([0.5, 0.25, 1.0], dtype=np.float32)

    view = userdata.create_view(conn, _user(conn), "Ciencia", "x", embedding)

    assert np.array_equal(
        view.embedding, models.blob_to_vec(models.vec_to_blob(embedding))
    )


def test_delete_view_borra_sus_matches(conn):
    article_id = _tagged_article(conn, "https://uno.example/a", [1.0, 0.0])
    view = userdata.create_view(
        conn, _user(conn), "Ciencia", "x", np.ones(2, dtype=np.float32)
    )
    userdata.save_view_matches(conn, view.id, [(article_id, True)])

    userdata.delete_view(conn, view.id, _user(conn))

    assert conn.execute("SELECT COUNT(*) FROM view_matches").fetchone()[0] == 0


def test_undecided_y_view_story_ids(conn):
    first = _tagged_article(conn, "https://uno.example/a", [1.0, 0.0])
    second = _tagged_article(conn, "https://uno.example/b", [0.0, 1.0])
    first_article, second_article = storage.articles_by_ids(conn, [first, second])
    story_id = storage.create_story(conn, first_article)
    storage.create_story(conn, second_article)

    view = userdata.create_view(
        conn, _user(conn), "Ciencia", "x", np.ones(2, dtype=np.float32)
    )
    since = datetime(2026, 1, 1, tzinfo=UTC)

    undecided = userdata.undecided_articles(conn, view.id, since)
    assert [item.id for item in undecided] == [first, second]

    userdata.save_view_matches(
        conn, view.id, [(first, True), (second, False)]
    )

    assert userdata.undecided_articles(conn, view.id, since) == []
    assert userdata.view_story_ids(conn, view.id) == {story_id}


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
