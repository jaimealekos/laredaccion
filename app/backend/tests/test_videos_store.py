"""Pruebas del acceso a SQL de la sección Vídeo."""

from datetime import datetime, timezone

from laredaccion import storage, videos_store
from laredaccion.videos_sources import MatchData

UTC = timezone.utc
NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)


def _conn(tmp_path):
    return storage.connect(tmp_path / "videos.db")


def _match(**overrides):
    base = dict(
        id="401882765",
        season="2026-27",
        kickoff="2026-12-21T20:00:00+00:00",
        time_valid=True,
        state="post",
        status="STATUS_FULL_TIME",
        home_id="93",
        home_name="Athletic Club",
        home_logo="https://a.espncdn.com/combiner/i?img=/i/teamlogos/soccer/500/93.png&h=80&w=80",
        away_id="244",
        away_name="Real Betis",
        away_logo=None,
        home_score=2,
        away_score=1,
        goals=(
            {"minute": "10'", "player": "A", "side": "home", "penalty": False, "own": False},
        ),
    )
    base.update(overrides)
    return MatchData(**base)


def test_connect_crea_las_tablas_de_videos(tmp_path):
    conn = _conn(tmp_path)
    try:
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert {"video_matches", "video_state"} <= tables
        columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(video_matches)")
        }
        assert {"competition", "id", "season", "round", "kickoff", "time_valid",
                "state", "status", "home_id", "home_name", "home_logo",
                "away_id", "away_name", "away_logo", "home_score", "away_score",
                "goals_json", "embed_id", "link_id", "video_tries", "video_next",
                "news_json", "news_until"} <= columns
    finally:
        conn.close()


def test_upsert_inserta_y_un_upsert_identico_no_cambia(tmp_path):
    conn = _conn(tmp_path)
    try:
        assert videos_store.upsert_matches(conn, "laliga", "2026-27", [_match()]) is True
        row = conn.execute("SELECT * FROM video_matches").fetchone()
        assert row["id"] == "401882765"
        assert row["round"] is None
        assert row["video_tries"] == 0
        assert row["news_json"] == "[]"
        assert videos_store.upsert_matches(conn, "laliga", "2026-27", [_match()]) is False
    finally:
        conn.close()


def test_upsert_conserva_jornada_videos_y_cronicas(tmp_path):
    conn = _conn(tmp_path)
    try:
        videos_store.upsert_matches(conn, "laliga", "2026-27", [_match()])
        conn.execute(
            """
            UPDATE video_matches SET round = 17, embed_id = 'UguBsuIBthE',
              link_id = '4Xh2J4SzQk8', video_tries = 3,
              video_next = '2026-12-24T12:30:00+00:00',
              news_json = '[{"source_name":"Medio","title":"T","url":"https://m.example/1"}]',
              news_until = '2026-12-23T02:00:00+00:00'
            """
        )
        conn.commit()

        changed = videos_store.upsert_matches(
            conn,
            "laliga",
            "2026-27",
            [_match(home_name="Athletic", state="in", home_score=3)],
        )

        assert changed is True
        row = conn.execute("SELECT * FROM video_matches").fetchone()
        assert row["round"] == 17
        assert row["embed_id"] == "UguBsuIBthE"
        assert row["link_id"] == "4Xh2J4SzQk8"
        assert row["video_tries"] == 3
        assert row["video_next"] == "2026-12-24T12:30:00+00:00"
        assert "Medio" in row["news_json"]
        assert row["news_until"] == "2026-12-23T02:00:00+00:00"
        assert row["state"] == "in"
        assert row["home_name"] == "Athletic"
    finally:
        conn.close()


def test_cambio_de_marcador_en_partido_terminado_reinicia_videos(tmp_path):
    conn = _conn(tmp_path)
    try:
        videos_store.upsert_matches(conn, "laliga", "2026-27", [_match()])
        conn.execute(
            """
            UPDATE video_matches SET round = 17, embed_id = 'UguBsuIBthE',
              link_id = '4Xh2J4SzQk8', video_tries = 4,
              video_next = '9999-12-31T00:00:00+00:00',
              news_json = '[{"source_name":"Medio","title":"T","url":"https://m.example/1"}]',
              news_until = '2026-12-23T02:00:00+00:00'
            """
        )
        conn.commit()

        changed = videos_store.upsert_matches(
            conn,
            "laliga",
            "2026-27",
            [_match(home_score=2, away_score=2)],
        )

        assert changed is True
        row = conn.execute("SELECT * FROM video_matches").fetchone()
        assert row["home_score"] == 2 and row["away_score"] == 2
        assert row["round"] == 17
        assert row["embed_id"] is None
        assert row["link_id"] is None
        assert row["video_tries"] == 0
        assert row["video_next"] is None
        assert "Medio" in row["news_json"]
    finally:
        conn.close()


def test_update_rounds_by_id_distingue_cruce_repetido_y_no_pisa_jornada(tmp_path):
    conn = _conn(tmp_path)
    try:
        videos_store.upsert_matches(
            conn,
            "champions",
            "2026-27",
            [
                _match(id="liga-ida"),
                _match(id="octavos-ida"),
            ],
        )
        assert videos_store.update_rounds_by_id(
            conn,
            "champions",
            "2026-27",
            {"liga-ida": 1, "octavos-ida": 10},
        ) is True
        rows = {
            row["id"]: row["round"]
            for row in conn.execute(
                "SELECT id, round FROM video_matches"
            )
        }
        assert rows == {"liga-ida": 1, "octavos-ida": 10}
        # Una jornada ya puesta no cambia.
        assert videos_store.update_rounds_by_id(
            conn,
            "champions",
            "2026-27",
            {"liga-ida": 5, "octavos-ida": 11},
        ) is False
        rows = {
            row["id"]: row["round"]
            for row in conn.execute(
                "SELECT id, round FROM video_matches"
            )
        }
        assert rows == {"liga-ida": 1, "octavos-ida": 10}
    finally:
        conn.close()


def test_estado_de_trabajo_conserva_payload_al_fallar(tmp_path):
    conn = _conn(tmp_path)
    try:
        videos_store.mark_job_ok(conn, "laliga", "standings", NOW, payload=[{"rank": 1}])
        assert videos_store.job_payload(conn, "laliga", "standings") == [{"rank": 1}]
        assert videos_store.get_job(conn, "laliga", "standings")["ok"] == 1

        videos_store.mark_job_failed(conn, "laliga", "standings", NOW)
        row = videos_store.get_job(conn, "laliga", "standings")
        assert row["ok"] == 0
        assert row["attempted_at"] == "2026-12-24T12:00:00+00:00"
        assert videos_store.job_payload(conn, "laliga", "standings") == [{"rank": 1}]
    finally:
        conn.close()


def test_cronicas_avisan_solo_si_cambia_la_lista(tmp_path):
    conn = _conn(tmp_path)
    try:
        videos_store.upsert_matches(conn, "laliga", "2026-27", [_match()])
        until = datetime(2026, 12, 23, 2, 0, tzinfo=UTC)
        item = [{"source_name": "Medio", "title": "T", "url": "https://m.example/1"}]
        assert videos_store.update_news(conn, "laliga", "401882765", item, until) is True
        assert videos_store.update_news(conn, "laliga", "401882765", item, until) is False
        assert videos_store.matches_for_news(
            conn, "laliga", datetime(2026, 12, 1, tzinfo=UTC), NOW
        )
    finally:
        conn.close()
