"""Pruebas de las fotos de portada y su programación, sin red."""

from datetime import datetime, timezone

from laredaccion import archive, models, storage
from laredaccion.config import Settings

UTC = timezone.utc
MADRID = models.TZ


def _now_madrid(*args):
    return datetime(*args, tzinfo=MADRID)


def test_due_slot_elige_la_ultima_hora_pasada_del_dia():
    now = _now_madrid(2026, 12, 1, 9, 0)

    slot = archive.due_slot(now, (2, 8, 14, 20), 90)

    assert slot == _now_madrid(2026, 12, 1, 8, 0)


def test_due_slot_respeta_la_gracia_y_la_pierde():
    hours = (2, 8, 14, 20)

    assert archive.due_slot(
        _now_madrid(2026, 12, 1, 9, 30), hours, 90
    ) == _now_madrid(2026, 12, 1, 8, 0)
    assert archive.due_slot(
        _now_madrid(2026, 12, 1, 9, 31), hours, 90
    ) is None


def test_due_slot_antes_de_la_primera_hora_usa_ayer():
    now = _now_madrid(2026, 12, 1, 1, 0)

    slot = archive.due_slot(now, (2, 8, 14, 20), 1440)

    assert slot == _now_madrid(2026, 11, 30, 20, 0)


def test_due_slot_sin_horas_no_hay_foto():
    assert archive.due_slot(_now_madrid(2026, 12, 1, 9, 0), (), 90) is None


def test_due_slot_tiene_en_cuenta_el_cambio_de_hora():
    # El 25/10/2026 Madrid pasa de +02:00 a +01:00 a las 03:00.
    now = _now_madrid(2026, 10, 25, 3, 30)

    slot = archive.due_slot(now, (2, 8), 180)

    assert slot == _now_madrid(2026, 10, 25, 2, 0)
    assert slot.utcoffset().total_seconds() == 2 * 3600


def test_due_slot_cambio_de_hora_desde_utc_da_el_mismo_hueco():
    early = datetime(2026, 10, 25, 0, 30, tzinfo=UTC)
    late = datetime(2026, 10, 25, 1, 30, tzinfo=UTC)

    first = archive.due_slot(early, (2, 8), 120)
    second = archive.due_slot(late, (2, 8), 120)

    assert first == second == _now_madrid(2026, 10, 25, 2, 0)
    # 01:30 UTC son 90 min reales tras las 02:00 CEST (00:00 UTC): fuera de 60 min de gracia.
    assert archive.due_slot(late, (2, 8), 60) is None


def _article(article_id=1, source_id="elpais", title="Titular"):
    now = datetime(2026, 12, 1, 7, 0, tzinfo=UTC)
    return models.Article(
        id=article_id,
        source_id=source_id,
        url=f"https://{source_id}.example/{article_id}",
        title=title,
        summary=None,
        section=None,
        image=None,
        published_at=None,
        first_seen=now,
        last_seen=now,
        topic=None,
        subtopic=None,
        entities=(),
        kind=None,
        scope=None,
        embedding=None,
        story_id=None,
    )


def _ranked_story():
    now = datetime(2026, 12, 1, 7, 0, tzinfo=UTC)
    bundle = models.StoryBundle(
        id=7,
        title="Una historia",
        first_seen=now,
        updated_at=now,
        articles=(_article(),),
        appearances=(),
        source_names={"elpais": "El País"},
    )
    return models.RankedStory(bundle=bundle, score=1.0, explanation=())


def test_take_due_snapshot_guarda_una_vez_por_hueco(tmp_path, monkeypatch):
    conn = storage.connect(tmp_path / "laredaccion.sqlite")
    try:
        monkeypatch.setattr(
            archive.ranker,
            "build_feed",
            lambda *args, **kwargs: [_ranked_story()],
        )
        settings = Settings()
        now = _now_madrid(2026, 12, 1, 9, 0)

        assert archive.take_due_snapshot(conn, settings, now) is True
        assert archive.take_due_snapshot(conn, settings, now) is False

        items = storage.list_snapshots(conn)
        assert len(items) == 1
        slot, taken_at, stories = storage.get_snapshot(conn, items[0][0])
        assert slot == _now_madrid(2026, 12, 1, 8, 0)
        assert taken_at == now
        assert len(stories) == 1
        assert stories[0]["id"] == 7
        assert stories[0]["lead"]["source_name"] == "El País"
    finally:
        conn.close()


def test_take_due_snapshot_fuera_de_gracia_no_hace_nada(tmp_path):
    conn = storage.connect(tmp_path / "laredaccion.sqlite")
    try:
        now = _now_madrid(2026, 12, 1, 9, 31)

        assert archive.take_due_snapshot(conn, Settings(), now) is False
        assert storage.list_snapshots(conn) == []
    finally:
        conn.close()
