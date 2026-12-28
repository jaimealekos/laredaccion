"""Pruebas del movimiento de historias entre portadas, sin red."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from laredaccion import models, movement, ranker, storage
from laredaccion.config import Settings

UTC = timezone.utc
NOW = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)


def _conn(tmp_path, story_ids=range(1, 9)):
    conn = storage.connect(tmp_path / "laredaccion.sqlite")
    for story_id in story_ids:
        conn.execute(
            """
            INSERT INTO stories (id, title, centroid, n_articles, first_seen,
                                 updated_at)
            VALUES (?, 'Historia', ?, 1, ?, ?)
            """,
            (
                story_id,
                models.vec_to_blob(
                    np.array([1.0, 0.0], dtype=np.float32)
                ),
                NOW.isoformat(),
                NOW.isoformat(),
            ),
        )
    conn.commit()
    return conn


def _bundle(story_id, appearances=()):
    return models.StoryBundle(
        id=story_id,
        title="Historia",
        first_seen=NOW,
        updated_at=NOW,
        articles=(),
        appearances=tuple(appearances),
        source_names={},
    )


def _appearance(article_id, source_id, position):
    return models.Appearance(
        article_id=article_id,
        source_id=source_id,
        position=position,
        heading_level=None,
    )


def _measure(conn, story_id, at, fronts):
    conn.execute(
        "INSERT INTO story_movement (story_id, at, fronts) VALUES (?, ?, ?)",
        (story_id, at.isoformat(), fronts),
    )
    conn.commit()


def test_rising_sube_de_5_a_12_y_descarta_el_resto(tmp_path):
    conn = _conn(tmp_path)
    try:
        # Sube: 5 portadas hace 4 h y 12 hace media hora.
        _measure(conn, 1, NOW - timedelta(hours=4), 5)
        _measure(conn, 1, NOW - timedelta(minutes=30), 12)
        # Sin medida anterior: nueva, no sube.
        _measure(conn, 2, NOW - timedelta(minutes=30), 12)
        # De 10 a 13: ni suma 4 ni llega a 1,6 veces.
        _measure(conn, 3, NOW - timedelta(hours=4), 10)
        _measure(conn, 3, NOW - timedelta(minutes=30), 13)
        # La última medida es de hace 3 h: no hay «ahora».
        _measure(conn, 4, NOW - timedelta(hours=6), 5)
        _measure(conn, 4, NOW - timedelta(hours=3), 12)
        # «Antes» es la medida más reciente con 3 a 6 h de antigüedad.
        _measure(conn, 5, NOW - timedelta(hours=4), 5)
        _measure(conn, 5, NOW - timedelta(hours=3), 8)
        _measure(conn, 5, NOW - timedelta(minutes=30), 15)
        # Limite exacto de 1,6 veces: 16 >= 1,6 * 10.
        _measure(conn, 6, NOW - timedelta(hours=4), 10)
        _measure(conn, 6, NOW - timedelta(minutes=30), 16)
        # Menos de 5 portadas ahora, aunque haya subido.
        _measure(conn, 7, NOW - timedelta(hours=4), 0)
        _measure(conn, 7, NOW - timedelta(minutes=30), 4)
        # Diferencia de 3 portadas, aunque llegue a 1,6 veces.
        _measure(conn, 8, NOW - timedelta(hours=4), 5)
        _measure(conn, 8, NOW - timedelta(minutes=30), 8)

        rises = movement.rising(
            conn, [_bundle(story_id) for story_id in range(1, 9)], NOW
        )

        half_hour_ago = NOW - timedelta(minutes=30)
        assert rises == {
            1: (12, 5, half_hour_ago),
            5: (15, 8, half_hour_ago),
            6: (16, 10, half_hour_ago),
        }
    finally:
        conn.close()


def test_rising_sin_ultima_medida_reciente_no_marca(tmp_path):
    conn = _conn(tmp_path, story_ids=[1])
    try:
        _measure(conn, 1, NOW - timedelta(hours=4), 5)
        _measure(conn, 1, NOW - timedelta(hours=2), 20)
        assert movement.rising(conn, [_bundle(1)], NOW) == {}
        assert movement.rising(conn, [], NOW) == {}
    finally:
        conn.close()


def test_record_guarda_portadas_sin_repetir_y_borra_lo_viejo(
    tmp_path, monkeypatch
):
    conn = _conn(tmp_path, story_ids=range(1, 5))
    try:
        old = (NOW - timedelta(hours=25)).isoformat()
        recent = (NOW - timedelta(hours=2)).isoformat()
        conn.execute(
            "INSERT INTO story_movement (story_id, at, fronts) VALUES (1, ?, 9)",
            (old,),
        )
        conn.execute(
            "INSERT INTO story_movement (story_id, at, fronts) VALUES (1, ?, 9)",
            (recent,),
        )
        conn.commit()

        general = [
            models.RankedStory(
                bundle=_bundle(
                    1,
                    [
                        _appearance(1, "a", 0),
                        _appearance(2, "b", None),
                        _appearance(3, "a", 2),
                        _appearance(4, "c", 1),
                    ],
                ),
                score=1.0,
                explanation=(),
            ),
            models.RankedStory(
                bundle=_bundle(2, [_appearance(5, "d", 0)]),
                score=1.0,
                explanation=(),
            ),
        ]
        by_view = {
            ("general", 200): general,
            ("nacional", 120): [
                general[1],
                models.RankedStory(
                    bundle=_bundle(3, [_appearance(6, "e", 3)]),
                    score=1.0,
                    explanation=(),
                ),
            ],
            ("internacional", 120): [],
            ("deportes", 120): [
                models.RankedStory(
                    bundle=_bundle(4, [_appearance(7, "f", None)]),
                    score=1.0,
                    explanation=(),
                )
            ],
        }
        seen_memo = []

        def fake_build_feed(conn, settings, view, now, limit, offset):
            seen_memo.append(ranker._FEED_MEMO.get() is not None)
            return by_view[(view, limit)]

        monkeypatch.setattr(ranker, "build_feed", fake_build_feed)

        saved = movement.record(conn, Settings(), NOW)

        assert saved == 4
        assert seen_memo and all(seen_memo)
        rows = {
            (row["story_id"], row["at"]): row["fronts"]
            for row in conn.execute(
                "SELECT story_id, at, fronts FROM story_movement"
            )
        }
        assert rows[(1, NOW.isoformat())] == 2
        assert rows[(2, NOW.isoformat())] == 1
        assert rows[(3, NOW.isoformat())] == 1
        assert rows[(4, NOW.isoformat())] == 0
        assert (1, old) not in rows
        assert rows[(1, recent)] == 9
        assert len(rows) == 5
    finally:
        conn.close()


def test_monitor_etiqueta_movimiento_de_las_noticias():
    path = (
        Path(__file__).resolve().parents[2]
        / "frontend"
        / "js"
        / "monitor.js"
    )
    text = path.read_text(encoding="utf-8")
    assert 'movimiento: "Movimiento de las noticias"' in text


def test_una_fusion_no_cuenta_como_subida(tmp_path, monkeypatch):
    # Las historias de esta prueba no tienen artículos con que recalcular.
    monkeypatch.setattr(storage, "_recompute_story", lambda *_args: None)
    conn = _conn(tmp_path)
    try:
        _measure(conn, 1, NOW - timedelta(hours=4), 5)
        _measure(conn, 2, NOW - timedelta(hours=4), 7)

        storage.merge_stories(conn, 1, 2)
        _measure(conn, 1, NOW - timedelta(minutes=30), 12)

        assert movement.rising(conn, [_bundle(1)], NOW) == {}
    finally:
        conn.close()
