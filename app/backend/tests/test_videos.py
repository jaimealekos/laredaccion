"""Pruebas de la sección Vídeo: trabajos, API y ciclo, sin red."""

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from laredaccion import models, pipeline, proxy, storage, videos, videos_store
from laredaccion.api import create_app
from laredaccion.config import AISettings, Config, Settings, load_config
from laredaccion.pipeline import CycleReport, Pipeline
from laredaccion.readcache import ReadCache
from laredaccion.videos_sources import MatchData

UTC = timezone.utc
FIXTURES = Path(__file__).parent / "fixtures" / "videos"
CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
EMPTY_PAGE = '<!doctype html><script>var ytInitialData = {"contents":[]};</script>'


def _comp(comp_id="laliga"):
    return next(
        comp
        for comp in load_config(CONFIG_DIR, {}).videos
        if comp.id == comp_id
    )


def _fixture(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


def _server_standings():
    return json.loads(_fixture("espn-standings.json"))


def _server_scoreboard():
    return json.loads(_fixture("espn-scoreboard.json"))


def _server_openfootball():
    return json.loads(_fixture("openfootball-2026-27.json"))


def _page(videos_list):
    renderer = []
    for video_id, title in videos_list:
        renderer.append(
            {
                "videoRenderer": {
                    "videoId": video_id,
                    "title": {"runs": [{"text": title}]},
                }
            }
        )
    return (
        '<!doctype html><script>var ytInitialData = '
        + json.dumps({"contents": renderer}, ensure_ascii=False)
        + ";</script>"
    )


def _watch_page(publish_date):
    return (
        '<!doctype html><script>var ytInitialPlayerResponse = '
        + json.dumps(
            {
                "microformat": {
                    "playerMicroformatRenderer": {"publishDate": publish_date}
                }
            }
        )
        + ";</script>"
    )


class Server:
    def __init__(self):
        self.requests = []
        self.scoreboard_status = 200
        self.standings_status = 200
        self.search_html = EMPTY_PAGE
        self.search_status = 200
        self.search_hook = None
        self.watch_pages = {}
        self.embed_pages = {}
        self.playlists_html = EMPTY_PAGE
        self.playlist_pages = {}
        self.scoreboard_data = _server_scoreboard()
        self.standings_data = _server_standings()
        self.openfootball_data = _server_openfootball()

    def handler(self, request):
        url = str(request.url)
        self.requests.append((url, dict(request.headers)))
        if "site.api.espn.com" in url and "/scoreboard" in url:
            if self.scoreboard_status != 200:
                return httpx.Response(self.scoreboard_status)
            return httpx.Response(200, json=self.scoreboard_data)
        if "site.api.espn.com" in url and "/standings" in url:
            if self.standings_status != 200:
                return httpx.Response(self.standings_status)
            return httpx.Response(200, json=self.standings_data)
        if "raw.githubusercontent.com" in url:
            return httpx.Response(200, json=self.openfootball_data)
        if "youtube.com/@" in url and "/search" in url:
            if self.search_status != 200:
                return httpx.Response(self.search_status)
            if self.search_hook is not None:
                return httpx.Response(200, text=self.search_hook(url))
            return httpx.Response(200, text=self.search_html)
        if "youtube.com/@" in url and "/playlists" in url:
            return httpx.Response(200, text=self.playlists_html)
        if "youtube.com/playlist" in url:
            match = re.search(r"list=([\w-]+)", url)
            playlist_id = match.group(1) if match else ""
            return httpx.Response(
                200, text=self.playlist_pages.get(playlist_id, EMPTY_PAGE)
            )
        if "youtube.com/watch" in url:
            match = re.search(r"v=([\w-]{11})", url)
            video_id = match.group(1) if match else ""
            return httpx.Response(
                200, text=self.watch_pages.get(video_id, EMPTY_PAGE)
            )
        if "youtube-nocookie.com/embed/" in url:
            video_id = url.rsplit("/", 1)[-1]
            return httpx.Response(
                200, text=self.embed_pages.get(video_id, EMPTY_PAGE)
            )
        return httpx.Response(404)

    def urls(self, part):
        return [url for url, _headers in self.requests if part in url]


def _conn(tmp_path):
    return storage.connect(tmp_path / "videos.db")


def _match(match_id="401882765", **overrides):
    base = dict(
        id=match_id,
        season="2026-27",
        kickoff="2026-12-21T20:00:00+00:00",
        time_valid=True,
        state="post",
        status="STATUS_FULL_TIME",
        home_id="93",
        home_name="Athletic Club",
        home_logo=None,
        away_id="244",
        away_name="Real Betis",
        away_logo=None,
        home_score=2,
        away_score=1,
        goals=(),
    )
    base.update(overrides)
    return MatchData(**base)


def _skip_jobs(conn, comp, now, rounds_payload=None):
    for job in ("season", "recent", "rounds", "standings"):
        payload = rounds_payload if job == "rounds" else None
        videos_store.mark_job_ok(conn, comp.id, job, now, payload=payload)


def _close_news(conn, comp, match_id, kickoff):
    videos_store.update_news(
        conn,
        comp.id,
        match_id,
        [],
        kickoff + timedelta(hours=30),
    )


def _seed(conn, comp, match, now, *, skip=True, close_news=True, round_no=None):
    videos_store.upsert_matches(conn, comp.id, match.season, [match])
    if round_no is not None:
        videos_store.update_rounds(
            conn,
            comp.id,
            match.season,
            {(match.home_id, match.away_id): round_no},
        )
    if close_news:
        _close_news(
            conn, comp, match.id, datetime.fromisoformat(match.kickoff)
        )
    if skip:
        _skip_jobs(conn, comp, now)


def _refresh(conn, comp, server, now, site="https://www.laredaccion.org.es/"):
    client = httpx.Client(transport=httpx.MockTransport(server.handler))
    try:
        return videos.refresh(conn, (comp,), client, now, site)
    finally:
        client.close()


def _row(conn, match_id="401882765"):
    return conn.execute(
        "SELECT * FROM video_matches WHERE id = ?", (match_id,)
    ).fetchone()


# --- Criterio 3: fecha de publicación -------------------------------------


def test_video_con_mismos_equipos_y_marcador_gana_el_de_la_fecha(tmp_path):
    comp = _comp()
    conn = _conn(tmp_path)
    try:
        match = _match()
        _seed(conn, comp, match, NOW, round_no=17)
        title = (
            "Athletic Club vs Real Betis (2-1) | Resumen y goles | "
            "Highlights LALIGA EA SPORTS"
        )
        server = Server()
        server.search_html = _page([("oldVid12345", title), ("UguBsuIBthE", title)])
        server.watch_pages = {
            "oldVid12345": _watch_page("2025-05-01T12:00:00+00:00"),
            "UguBsuIBthE": _fixture("watch-dazn.html"),
        }
        server.embed_pages = {"UguBsuIBthE": _fixture("embed-dazn-ok.html")}

        stats = _refresh(conn, comp, server, NOW)

        assert stats.errors == ()
        assert stats.changed is True
        assert _row(conn)["embed_id"] == "UguBsuIBthE"
        assert len(server.urls("watch?v=")) == 2
    finally:
        conn.close()


def test_si_solo_esta_el_video_viejo_no_se_asigna(tmp_path):
    comp = _comp()
    conn = _conn(tmp_path)
    try:
        _seed(conn, comp, _match(), NOW, round_no=17)
        title = (
            "Athletic Club vs Real Betis (2-1) | Resumen y goles | "
            "Highlights LALIGA EA SPORTS"
        )
        server = Server()
        server.search_html = _page([("oldVid12345", title)])
        server.watch_pages = {
            "oldVid12345": _watch_page("2025-05-01T12:00:00+00:00"),
        }
        server.embed_pages = {"oldVid12345": _fixture("embed-dazn-ok.html")}

        _refresh(conn, comp, server, NOW)

        row = _row(conn)
        assert row["embed_id"] is None
        assert row["video_tries"] == 1
        assert row["video_next"] is not None
        assert server.urls("youtube-nocookie.com/embed") == []
    finally:
        conn.close()


# --- Criterio 4: títulos de otras competiciones y no incrustables ----------


def test_titulos_de_liga_f_copa_o_hypermotion_no_casan():
    from laredaccion import videos_sources as vs

    for suffix in ("Highlights Liga F", "Highlights Copa del Rey", "Highlights Hypermotion"):
        assert vs.match_embed_title(
            f"Deportivo Alavés vs Valencia CF (0-1) | Resumen y goles | {suffix}",
            "Highlights LALIGA EA SPORTS",
        ) is None
    for title in (
        "ATHLETIC CLUB 2 - 1 REAL BETIS | RESUMEN LIGA F",
        "ATHLETIC CLUB 2 - 1 REAL BETIS | RESUMEN COPA DEL REY",
        "ATHLETIC CLUB 2 - 1 REAL BETIS | RESUMEN HYPERMOTION",
    ):
        assert vs.match_link_title(title, "RESUMEN LALIGA EA SPORTS") is None


def test_video_no_incrustable_no_se_guarda_como_embed(tmp_path):
    comp = _comp()
    conn = _conn(tmp_path)
    try:
        _seed(conn, comp, _match(), NOW, round_no=None)
        title = (
            "Athletic Club vs Real Betis (2-1) | Resumen y goles | "
            "Highlights LALIGA EA SPORTS"
        )
        server = Server()
        server.search_html = _page([("UguBsuIBthE", title)])
        server.watch_pages = {"UguBsuIBthE": _fixture("watch-dazn.html")}
        server.embed_pages = {
            "UguBsuIBthE": _fixture("embed-laliga-bloqueado.html")
        }

        _refresh(conn, comp, server, NOW)

        row = _row(conn)
        assert row["embed_id"] is None
        assert row["video_tries"] == 1
        assert len(server.urls("youtube-nocookie.com/embed/UguBsuIBthE")) == 1
    finally:
        conn.close()


# --- Criterio 5: enlace de LaLiga y después DAZN ---------------------------


def test_sin_dazn_sale_link_id_y_despues_embed_gana_conservando_link(tmp_path):
    comp = _comp()
    conn = _conn(tmp_path)
    now1 = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
    try:
        match = _match(
            "401882700",
            kickoff="2026-12-02T20:30:00+00:00",
            home_id="83",
            home_name="Barcelona",
            away_id="1068",
            away_name="Atlético Madrid",
            home_score=2,
            away_score=1,
        )
        _seed(conn, comp, match, now1, round_no=23)
        server = Server()
        server.search_html = EMPTY_PAGE
        server.playlists_html = _fixture("laliga-playlists.html")
        server.playlist_pages = {
            "PLDhbQsJRzqkM": _fixture("laliga-playlist-j23.html")
        }

        first = _refresh(conn, comp, server, now1)

        assert first.errors == ()
        assert first.changed is True
        row = _row(conn, "401882700")
        assert row["embed_id"] is None
        assert row["link_id"] == "PdN0apYhzys"
        assert row["video_tries"] == 1
        # Las listas se piden una sola vez.
        assert len(server.urls("/@LaLiga/playlists")) == 1
        assert len(server.urls("youtube.com/playlist?list=PLDhbQsJRzqkM")) == 1

        now2 = now1 + timedelta(minutes=31)
        _skip_jobs(conn, comp, now2)
        server.search_html = _page(
            [
                (
                    "UguBsuIBthE",
                    "FC Barcelona vs Atlético de Madrid (2-1) | Resumen y goles | "
                    "Highlights LALIGA EA SPORTS",
                )
            ]
        )
        server.watch_pages = {
            "UguBsuIBthE": _watch_page("2026-12-03T01:00:00+00:00")
        }
        server.embed_pages = {"UguBsuIBthE": _fixture("embed-dazn-ok.html")}

        second = _refresh(conn, comp, server, now2)

        assert second.errors == ()
        row = _row(conn, "401882700")
        assert row["embed_id"] == "UguBsuIBthE"
        assert row["link_id"] == "PdN0apYhzys"
        # La lista no se vuelve a pedir para otro partido de la misma vuelta
        # si ya estaba en caché; aquí solo hubo un partido.
        assert len(server.urls("/@LaLiga/playlists")) == 1
    finally:
        conn.close()


# --- Criterio 6: reintentos, topes y errores de red -------------------------


def test_maximo_ocho_videos_por_vuelta(tmp_path):
    comp = _comp()
    conn = _conn(tmp_path)
    try:
        base_kickoff = NOW - timedelta(days=5)
        matches = [
            _match(
                f"m{i}",
                kickoff=(base_kickoff + timedelta(hours=i)).isoformat(),
            )
            for i in range(9)
        ]
        videos_store.upsert_matches(conn, comp.id, "2026-27", matches)
        for match in matches:
            _close_news(conn, comp, match.id, datetime.fromisoformat(match.kickoff))
        _skip_jobs(conn, comp, NOW)
        server = Server()
        server.search_html = EMPTY_PAGE

        stats = _refresh(conn, comp, server, NOW)

        assert stats.errors == ()
        searches = server.urls("/@DAZNES/search")
        assert len(searches) == 8
        rows = conn.execute(
            "SELECT video_tries FROM video_matches ORDER BY id"
        ).fetchall()
        assert sorted(row["video_tries"] for row in rows) == [0] + [1] * 8
    finally:
        conn.close()


def test_espaciado_y_cierre_tras_siete_dias(tmp_path):
    comp = _comp()
    conn = _conn(tmp_path)
    try:
        kickoff = datetime(2026, 12, 20, 20, 0, tzinfo=UTC)
        match = _match("m1", kickoff=kickoff.isoformat())
        _seed(conn, comp, match, kickoff + timedelta(hours=3), round_no=3)
        now1 = kickoff + timedelta(hours=3)
        _skip_jobs(conn, comp, now1)
        server = Server()
        server.search_html = EMPTY_PAGE

        _refresh(conn, comp, server, now1)
        row = _row(conn, "m1")
        assert row["video_tries"] == 1
        assert row["video_next"] == (now1 + timedelta(minutes=30)).isoformat()
        _skip_jobs(conn, comp, now1 + timedelta(minutes=10))
        assert _refresh(conn, comp, server, now1 + timedelta(minutes=10)).errors == ()
        assert len(server.urls("/@DAZNES/search")) == 1

        now2 = kickoff + timedelta(hours=30)
        _skip_jobs(conn, comp, now2)
        _refresh(conn, comp, server, now2)
        row = _row(conn, "m1")
        assert row["video_tries"] == 2
        assert row["video_next"] == (now2 + timedelta(hours=6)).isoformat()

        now3 = kickoff + timedelta(days=8)
        _skip_jobs(conn, comp, now3)
        _refresh(conn, comp, server, now3)
        row = _row(conn, "m1")
        assert row["video_tries"] == 3
        assert row["video_next"] == "9999-12-31T00:00:00+00:00"
    finally:
        conn.close()


def test_temporada_recien_instalada_busca_una_vez_partido_viejo(tmp_path):
    comp = _comp()
    conn = _conn(tmp_path)
    try:
        kickoff = datetime(2026, 9, 1, 20, 0, tzinfo=UTC)
        match = _match("viejo", kickoff=kickoff.isoformat())
        _seed(conn, comp, match, NOW, round_no=3)
        server = Server()
        server.search_html = EMPTY_PAGE

        _refresh(conn, comp, server, NOW)

        row = _row(conn, "viejo")
        assert row["video_tries"] == 1
        assert row["video_next"] == "9999-12-31T00:00:00+00:00"
        assert len(server.urls("/@DAZNES/search")) == 1
    finally:
        conn.close()


def test_error_de_red_no_suma_intento_y_dos_seguidos_cortan(tmp_path):
    comp = _comp()
    conn = _conn(tmp_path)
    try:
        base = datetime(2026, 12, 23, 20, 0, tzinfo=UTC)
        matches = [
            _match(f"m{i}", kickoff=(base + timedelta(hours=i)).isoformat())
            for i in range(3)
        ]
        videos_store.upsert_matches(conn, comp.id, "2026-27", matches)
        for match in matches:
            _close_news(conn, comp, match.id, datetime.fromisoformat(match.kickoff))
        _skip_jobs(conn, comp, NOW)
        server = Server()
        server.search_status = 500

        stats = _refresh(conn, comp, server, NOW)

        assert len(server.urls("/@DAZNES/search")) == 2
        assert len(stats.errors) == 2
        for match in matches:
            row = _row(conn, match.id)
            assert row["video_tries"] == 0
        assert _row(conn, "m2")["video_next"] == (NOW + timedelta(minutes=30)).isoformat()
        assert _row(conn, "m1")["video_next"] == (NOW + timedelta(minutes=30)).isoformat()
        assert _row(conn, "m0")["video_next"] is None
    finally:
        conn.close()


# --- Criterio 7 cubierto arriba: partido viejo se busca al menos una vez ---


# --- Criterio 9: crónicas ---------------------------------------------------


def _source_def(source_id):
    return models.SourceDef(
        id=source_id,
        name=source_id.title(),
        category="general",
        home_url=f"https://{source_id}.example",
        rss_urls=(),
        scrape_home=True,
        selector=None,
    )


def _seed_news(conn, source_id, key, seen, title):
    item = models.RawItem(
        source_id=source_id,
        url=f"https://{source_id}.example/{key}",
        title=title,
        summary=None,
        section=None,
        image=None,
        published_at=None,
        position=None,
        heading_level=None,
    )
    storage.record_fetch(
        conn,
        source_id,
        models.FetchOutcome(ok=True, error=None, items=(item,)),
        seen,
    )


def test_cronicas_dos_equipos_ventana_medio_exclusiones_y_maximo(tmp_path):
    comp = _comp()
    conn = _conn(tmp_path)
    try:
        kickoff = datetime(2026, 12, 20, 20, 0, tzinfo=UTC)
        match = _match(
            "401882899",
            kickoff=kickoff.isoformat(),
            home_id="86",
            home_name="Real Madrid",
            away_id="99",
            away_name="Málaga",
            home_score=4,
            away_score=0,
        )
        source_ids = (
            [f"medio{i}" for i in range(9)]
            + ["otro", "quinto", "sexto", "setimo", "octavo", "noveno"]
        )
        storage.sync_sources(
            conn, [_source_def(source_id) for source_id in source_ids]
        )
        videos_store.upsert_matches(conn, comp.id, "2026-27", [match])
        _skip_jobs(conn, comp, NOW)
        videos_store.set_video_next(conn, comp.id, match.id, "9999-12-31T00:00:00+00:00")

        in_window = kickoff + timedelta(hours=2)
        _seed_news(conn, "medio0", "ok0", in_window,
                   "El Real Madrid golea al Málaga en el Bernabéu")
        _seed_news(conn, "medio0", "ok0b", in_window + timedelta(minutes=5),
                   "Málaga cae ante el Real Madrid")
        _seed_news(conn, "medio1", "atleti", in_window + timedelta(minutes=10),
                   "El Atlético de Madrid se pasea y el Málaga cae")
        _seed_news(conn, "medio2", "fem", in_window + timedelta(minutes=15),
                   "El Real Madrid y el Málaga, en femenino")
        _seed_news(conn, "medio3", "copa", in_window + timedelta(minutes=20),
                   "Real Madrid y Málaga en la Copa del Rey")
        _seed_news(conn, "medio4", "juve", in_window + timedelta(minutes=25),
                   "Real Madrid y Málaga juvenil")
        _seed_news(conn, "medio5", "early", kickoff + timedelta(minutes=100),
                   "Real Madrid y Málaga antes de la ventana")
        _seed_news(conn, "medio6", "late", kickoff + timedelta(hours=31),
                   "Real Madrid y Málaga tarde")
        _seed_news(conn, "medio7", "ok1", in_window + timedelta(minutes=30),
                   "El Málaga no puede con el Real Madrid")
        _seed_news(conn, "medio8", "ok2", in_window + timedelta(minutes=35),
                   "Real Madrid 4-0 Málaga")
        _seed_news(conn, "otro", "ok3", in_window + timedelta(minutes=40),
                   "Real Madrid y Málaga")
        _seed_news(conn, "quinto", "ok4", in_window + timedelta(minutes=45),
                   "Real Madrid y Málaga")
        _seed_news(conn, "sexto", "ok5", in_window + timedelta(minutes=50),
                   "Real Madrid y Málaga")
        _seed_news(conn, "setimo", "ok6", in_window + timedelta(minutes=55),
                   "Real Madrid y Málaga")
        _seed_news(conn, "octavo", "ok7", in_window + timedelta(minutes=56),
                   "Real Madrid y Málaga")
        _seed_news(conn, "noveno", "ok8", in_window + timedelta(minutes=57),
                   "Real Madrid y Málaga")
        conn.execute("UPDATE sources SET enabled = 0 WHERE id = 'otro'")
        conn.execute("UPDATE sources SET removed = 1 WHERE id = 'quinto'")
        conn.commit()

        server = Server()
        stats = _refresh(conn, comp, server, kickoff + timedelta(hours=31))

        assert stats.errors == ()
        news = json.loads(_row(conn, "401882899")["news_json"])
        titles = [item["title"] for item in news]
        assert titles[0] == "El Real Madrid golea al Málaga en el Bernabéu"
        assert "Málaga cae ante el Real Madrid" not in titles
        assert not any("Atlético de Madrid" in title for title in titles)
        assert not any("femenino" in title for title in titles)
        assert not any("Copa del Rey" in title for title in titles)
        assert not any("juvenil" in title for title in titles)
        assert not any("antes de la ventana" in title for title in titles)
        assert not any("tarde" in title for title in titles)
        assert len(news) == 6
        assert len({item["source_name"] for item in news}) == len(news)
        assert _row(conn, "401882899")["news_until"] == (
            kickoff + timedelta(hours=30)
        ).isoformat()
    finally:
        conn.close()


def test_cronicas_se_recalculan_cada_30_min(tmp_path):
    comp = _comp()
    conn = _conn(tmp_path)
    try:
        kickoff = NOW - timedelta(hours=5)
        match = _match(
            "401882899",
            kickoff=kickoff.isoformat(),
            home_id="86",
            home_name="Real Madrid",
            away_id="99",
            away_name="Málaga",
            home_score=4,
            away_score=0,
        )
        storage.sync_sources(conn, [_source_def("medio")])
        videos_store.upsert_matches(conn, comp.id, "2026-27", [match])
        _skip_jobs(conn, comp, NOW)
        videos_store.set_video_next(conn, comp.id, match.id, "9999-12-31T00:00:00+00:00")
        server = Server()

        first = _refresh(conn, comp, server, NOW)
        assert first.errors == ()
        assert json.loads(_row(conn, "401882899")["news_json"]) == []

        _seed_news(conn, "medio", "n1", NOW + timedelta(minutes=1),
                   "Real Madrid golea al Málaga")
        _skip_jobs(conn, comp, NOW + timedelta(minutes=10))
        _refresh(conn, comp, server, NOW + timedelta(minutes=10))
        assert json.loads(_row(conn, "401882899")["news_json"]) == []

        later = NOW + timedelta(minutes=31)
        _skip_jobs(conn, comp, later)
        _refresh(conn, comp, server, later)
        news = json.loads(_row(conn, "401882899")["news_json"])
        assert len(news) == 1
        assert news[0]["title"] == "Real Madrid golea al Málaga"
    finally:
        conn.close()


# --- Criterio 10: fallo de ESPN --------------------------------------------


def test_fallo_de_espn_aisla_trabajos_y_no_se_repite_en_30_min(tmp_path):
    comp = _comp()
    conn = _conn(tmp_path)
    try:
        kickoff = NOW - timedelta(hours=3)
        match = _match("m1", kickoff=kickoff.isoformat())
        _seed(conn, comp, match, NOW, skip=False, round_no=None)
        _skip_jobs(conn, comp, NOW - timedelta(days=2))
        server = Server()
        server.scoreboard_status = 500

        stats = _refresh(conn, comp, server, NOW)

        assert any("season" in error for error in stats.errors)
        assert any("recent" in error for error in stats.errors)
        assert videos_store.get_job(conn, comp.id, "standings")["ok"] == 1
        assert _row(conn, "m1")["video_tries"] == 1
        count = len(server.urls("/scoreboard"))
        assert count >= 2

        _refresh(conn, comp, server, NOW + timedelta(minutes=10))
        assert len(server.urls("/scoreboard")) == count
    finally:
        conn.close()


# --- Criterio 11: API y CSP -------------------------------------------------


def _api_config():
    return Config(
        sources=(),
        settings=Settings(),
        ai=AISettings(),
        data_dir=Path("."),
        frontend_dir=None,
        ai_disabled=True,
        port=8098,
        videos=(_comp(),),
    )


class FakePipeline:
    def __init__(self, config):
        self._config = config
        self.last_report = None

    def settings(self):
        return self._config.settings

    def trigger(self):
        pass


def _populate_full(tmp_path):
    comp = _comp()
    db_path = tmp_path / "api.db"
    conn = storage.connect(db_path)
    try:
        server = Server()
        server.search_html = EMPTY_PAGE
        client = httpx.Client(transport=httpx.MockTransport(server.handler))
        try:
            stats = videos.refresh(
                conn,
                (comp,),
                client,
                NOW,
                "https://www.laredaccion.org.es/",
            )
        finally:
            client.close()
        assert stats.errors == ()
    finally:
        conn.close()
    return db_path


def test_api_videos_lista_y_competencia_forma_exacta_y_404(tmp_path):
    db_path = _populate_full(tmp_path)
    config = _api_config()
    app = create_app(config, db_path, FakePipeline(config), None)
    client = TestClient(app)

    listed = client.get("/api/v1/videos")
    assert listed.status_code == 200
    assert listed.json() == {"competitions": [{"id": "laliga", "name": "La Liga"}]}

    response = client.get("/api/v1/videos/laliga")
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {
        "id", "name", "season", "current_round", "round_names",
        "embed_label", "link_label", "teams", "standings", "matches",
    }
    assert payload["id"] == "laliga"
    assert payload["name"] == "La Liga"
    assert payload["season"] == "2026-27"
    assert payload["current_round"] == 17
    assert payload["round_names"] == {}
    assert payload["embed_label"] == "DAZN"
    assert payload["link_label"] == "LALIGA"
    assert len(payload["teams"]) == 20
    assert set(payload["teams"][0]) == {"id", "name", "logo", "featured"}
    assert all(team["featured"] is False for team in payload["teams"])
    names = [team["name"] for team in payload["teams"]]
    assert names == sorted(names, key=lambda n: videos.videos_sources.normalize_name(n))
    assert len(payload["standings"]) == 20
    assert set(payload["standings"][0]) == {
        "rank", "team_id", "team", "logo", "played", "wins", "draws",
        "losses", "goals_for", "goals_against", "diff", "points", "note",
    }
    assert len(payload["matches"]) == 10
    assert set(payload["matches"][0]) == {
        "id", "round", "kickoff", "time_valid", "state", "status",
        "home_id", "away_id", "home_score", "away_score", "goals",
        "embed_id", "link_id", "news",
    }
    rounds = [m["round"] for m in payload["matches"] if m["round"] is not None]
    assert rounds == sorted(rounds)

    missing = client.get("/api/v1/videos/nope")
    assert missing.status_code == 404
    assert "error" in missing.json()

    assert "frame-src https://www.youtube-nocookie.com" in response.headers[
        "content-security-policy"
    ]
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["x-frame-options"] == "DENY"


# --- Criterio 12: ciclo -----------------------------------------------------


def _pipeline_config(videos_tuple):
    return Config(
        sources=(),
        settings=Settings(author_fetch_max=0, digest_hour=23),
        ai=AISettings(),
        data_dir=Path("."),
        frontend_dir=None,
        ai_disabled=True,
        port=8098,
        videos=videos_tuple,
    )


def test_ciclo_sin_competiciones_no_hace_peticiones(tmp_path):
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, json={})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    config = _pipeline_config(())
    p = Pipeline(
        config,
        tmp_path / "cycle.db",
        None,
        client,
        clock=lambda: NOW,
        tick_s=30,
        read_cache=ReadCache(),
    )
    try:
        report = p.run_cycle()
        assert report.videos is False
        assert seen == []
    finally:
        p.stop()
        client.close()


def test_ciclo_con_proxy_lo_usa_lo_cierra_prefija_errores_y_bump(
    tmp_path, monkeypatch
):
    comp = _comp()
    config = _pipeline_config((comp,))
    direct = httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(500)
        )
    )
    cache = ReadCache()
    db_path = tmp_path / "cycle.db"
    p = Pipeline(
        config,
        db_path,
        None,
        direct,
        clock=lambda: NOW,
        tick_s=30,
        read_cache=cache,
    )
    try:
        conn = storage.connect(db_path)
        conn.execute(
            """
            INSERT INTO proxy_config (id, url, username, password, enabled, updated_at)
            VALUES (1, 'http://proxy.example:3128', NULL, NULL, 1, ?)
            """,
            (NOW.isoformat(),),
        )
        conn.commit()
        conn.close()

        class FakeProxyClient:
            def __init__(self):
                self.closed = False

            def close(self):
                self.closed = True

        proxy_client = FakeProxyClient()
        monkeypatch.setattr(
            proxy, "build_client", lambda *args, **kwargs: proxy_client
        )
        calls = []

        def fake_refresh(conn, competitions, http, now, site_url):
            calls.append((competitions, http, now, site_url))
            return videos.RefreshStats(True, ("aviso de prueba",))

        monkeypatch.setattr(
            "laredaccion.pipeline.videos.refresh", fake_refresh
        )
        before = cache.version
        report = p.run_cycle()

        assert len(calls) == 1
        assert calls[0][1] is proxy_client
        assert proxy_client.closed is True
        assert calls[0][3] == "http://localhost:8098/"
        assert report.videos is True
        assert "vídeos: aviso de prueba" in report.errors
        assert cache.version > before
    finally:
        p.stop()
        direct.close()


def test_liga_f_se_descarta_solo_como_palabras():
    assert videos._news_excluded("Barça - Madrid de la Liga F", "")
    assert videos._news_excluded("Barça - Madrid", "https://x.es/liga-f/1")
    assert not videos._news_excluded("La Liga fija el Barça - Madrid", "")


def test_la_clasificacion_usa_el_nombre_configurado(tmp_path):
    conn = _conn(tmp_path)
    comp = _comp()
    videos_store.mark_job_ok(
        conn, comp.id, "standings", datetime(2026, 12, 23, tzinfo=timezone.utc),
        payload=[{"rank": 1, "team_id": "1068", "team": "Atlético Madrid", "logo": None}],
    )
    data = videos.build_competition(
        conn, comp, datetime(2026, 12, 23, tzinfo=timezone.utc)
    )
    assert data["standings"][0]["team"] == "Atlético"


def test_la_clasificacion_se_pide_si_cambio_un_partido_despues_de_la_ultima(
    tmp_path,
):
    conn = _conn(tmp_path)
    comp = _comp()
    start = datetime(2026, 12, 23, 20, tzinfo=timezone.utc)
    videos_store.mark_job_ok(conn, comp.id, "standings", start, payload=[])

    def outdated():
        return videos._CompetitionSchedule(
            conn, comp, None, start, "", [], None
        )._standings_outdated()

    videos_store.mark_job_ok(
        conn, comp.id, "matches_changed", start - timedelta(hours=1)
    )
    assert not outdated()
    videos_store.mark_job_ok(
        conn, comp.id, "matches_changed", start + timedelta(minutes=10)
    )
    assert outdated()


def test_sin_jornada_no_se_cierra_la_busqueda_del_enlace():
    now = datetime(2026, 12, 23, tzinfo=timezone.utc)
    schedule = videos._CompetitionSchedule(None, _comp(), None, now, "", [], None)
    old = now - timedelta(days=60)
    assert schedule._next_video_time({"round": None}, old).startswith("2026-12-23T06")
    assert schedule._next_video_time({"round": 3}, old).startswith("9999")


# --- Champions: vídeos de club, fases, crónicas y API ---------------------


def _champions_match(match_id="club1", **overrides):
    base = dict(
        id=match_id,
        season="2026-27",
        kickoff="2026-12-21T20:00:00+00:00",
        time_valid=True,
        state="post",
        status="STATUS_FULL_TIME",
        home_id="86",
        home_name="Real Madrid",
        home_logo=None,
        away_id="148",
        away_name="PSV",
        away_logo=None,
        home_score=5,
        away_score=1,
        goals=(),
    )
    base.update(overrides)
    return MatchData(**base)


def _row_of(conn, competition, match_id):
    return conn.execute(
        "SELECT * FROM video_matches WHERE competition = ? AND id = ?",
        (competition, match_id),
    ).fetchone()


def test_canal_featured_primero_y_gana_el_incrustable(tmp_path):
    comp = _comp("champions")
    conn = _conn(tmp_path)
    try:
        kickoff = NOW - timedelta(hours=3)
        match = _champions_match(
            "club1",
            kickoff=kickoff.isoformat(),
            home_id="359",
            home_name="Arsenal",
            away_id="86",
            away_name="Real Madrid",
            home_score=2,
            away_score=4,
        )
        _seed(conn, comp, match, NOW, round_no=1)
        published = (kickoff + timedelta(hours=2)).isoformat()
        title = "RESUMEN | Arsenal 2-4 Real Madrid | Champions League"

        def search(url):
            if "/@realmadrid/" in url:
                return _page([("featVid1234", title)])
            return _page([("localVid123", title)])

        server = Server()
        server.search_hook = search
        server.watch_pages = {
            "featVid1234": _watch_page(published),
            "localVid123": _watch_page(published),
        }
        server.embed_pages = {
            "featVid1234": _fixture("embed-laliga-bloqueado.html"),
            "localVid123": _fixture("embed-dazn-ok.html"),
        }

        stats = _refresh(conn, comp, server, NOW)

        assert stats.errors == ()
        searches = server.urls("/search")
        assert len(searches) == 2
        assert "/@realmadrid/" in searches[0]
        assert "/@arsenal/" in searches[1]
        assert _row_of(conn, comp.id, "club1")["embed_id"] == "localVid123"
    finally:
        conn.close()


def test_sin_incrustable_en_ninguno_guarda_link_id_del_primero(tmp_path):
    comp = _comp("champions")
    conn = _conn(tmp_path)
    try:
        kickoff = NOW - timedelta(hours=3)
        match = _champions_match(
            "club1",
            kickoff=kickoff.isoformat(),
            home_id="359",
            home_name="Arsenal",
            away_id="86",
            away_name="Real Madrid",
            home_score=2,
            away_score=4,
        )
        _seed(conn, comp, match, NOW, round_no=1)
        published = (kickoff + timedelta(hours=2)).isoformat()
        title = "RESUMEN | Arsenal 2-4 Real Madrid | Champions League"

        def search(url):
            if "/@realmadrid/" in url:
                return _page([("featVid1234", title)])
            return _page([("localVid123", title)])

        server = Server()
        server.search_hook = search
        server.watch_pages = {
            "featVid1234": _watch_page(published),
            "localVid123": _watch_page(published),
        }
        server.embed_pages = {
            "featVid1234": _fixture("embed-laliga-bloqueado.html"),
            "localVid123": _fixture("embed-laliga-bloqueado.html"),
        }

        stats = _refresh(conn, comp, server, NOW)

        assert stats.errors == ()
        row = _row_of(conn, comp.id, "club1")
        assert row["embed_id"] is None
        assert row["link_id"] == "featVid1234"
        assert row["video_tries"] == 1
    finally:
        conn.close()


def test_video_de_club_de_otra_temporada_no_se_asigna(tmp_path):
    comp = _comp("champions")
    conn = _conn(tmp_path)
    try:
        kickoff = NOW - timedelta(hours=3)
        match = _champions_match("club1", kickoff=kickoff.isoformat())
        _seed(conn, comp, match, NOW, round_no=1)
        server = Server()
        server.search_html = _page(
            [
                (
                    "oldClubVid1",
                    "RESUMEN | Real Madrid 5-1 PSV | Champions League",
                )
            ]
        )
        server.watch_pages = {
            "oldClubVid1": _watch_page("2025-05-01T12:00:00+00:00")
        }
        server.embed_pages = {"oldClubVid1": _fixture("embed-dazn-ok.html")}

        stats = _refresh(conn, comp, server, NOW)

        assert stats.errors == ()
        row = _row_of(conn, comp.id, "club1")
        assert row["embed_id"] is None
        assert row["link_id"] is None
        assert row["video_tries"] == 1
        assert server.urls("youtube-nocookie.com/embed") == []
    finally:
        conn.close()


def test_video_de_club_fecha_sin_hora_por_dia_del_partido(tmp_path):
    comp = _comp("champions")
    conn = _conn(tmp_path)
    try:
        kickoff = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)
        match = _champions_match("club1", kickoff=kickoff.isoformat())
        _seed(conn, comp, match, NOW, round_no=1)
        server = Server()
        title = "RESUMEN | Real Madrid 5-1 PSV | Champions League"
        server.search_html = _page(
            [("oldDate1234", title), ("todayDat123", title)]
        )
        server.watch_pages = {
            "oldDate1234": _watch_page("2026-12-28"),
            "todayDat123": _watch_page("2026-12-24"),
        }
        server.embed_pages = {
            "oldDate1234": _fixture("embed-dazn-ok.html"),
            "todayDat123": _fixture("embed-dazn-ok.html"),
        }

        stats = _refresh(conn, comp, server, NOW)

        assert stats.errors == ()
        assert _row_of(conn, comp.id, "club1")["embed_id"] == "todayDat123"
    finally:
        conn.close()


def test_video_de_club_sin_canales_se_cierra(tmp_path):
    comp = _comp("champions")
    conn = _conn(tmp_path)
    try:
        kickoff = NOW - timedelta(hours=3)
        match = _champions_match(
            "club1",
            kickoff=kickoff.isoformat(),
            home_id="887",
            home_name="AEK Atenas",
            away_id="437",
            away_name="FC Porto",
            home_score=1,
            away_score=0,
        )
        _seed(conn, comp, match, NOW, round_no=1)
        server = Server()
        stats = _refresh(conn, comp, server, NOW)
        assert stats.errors == ()
        row = _row_of(conn, comp.id, "club1")
        assert row["video_next"] == "9999-12-31T00:00:00+00:00"
    finally:
        conn.close()


def test_cronica_con_champions_entra_en_champions_y_no_en_laliga(tmp_path):
    laliga = _comp("laliga")
    champions = _comp("champions")
    conn = _conn(tmp_path)
    try:
        kickoff = NOW - timedelta(hours=5)
        laliga_match = _match(
            "news-laliga",
            kickoff=kickoff.isoformat(),
            home_id="86",
            home_name="Real Madrid",
            away_id="83",
            away_name="Barcelona",
            home_score=2,
            away_score=1,
        )
        champions_match = _match(
            "news-champ",
            kickoff=kickoff.isoformat(),
            home_id="86",
            home_name="Real Madrid",
            away_id="83",
            away_name="Barcelona",
            home_score=2,
            away_score=1,
        )
        storage.sync_sources(conn, [_source_def("medio")])
        _seed_news(
            conn,
            "medio",
            "champions",
            kickoff + timedelta(hours=2),
            "Real Madrid y Barcelona se citan en la Champions",
        )
        _seed(conn, laliga, laliga_match, NOW, close_news=False)
        _seed(conn, champions, champions_match, NOW, close_news=False)
        videos_store.set_video_next(
            conn, laliga.id, laliga_match.id, "9999-12-31T00:00:00+00:00"
        )
        videos_store.set_video_next(
            conn,
            champions.id,
            champions_match.id,
            "9999-12-31T00:00:00+00:00",
        )
        server = Server()
        stats = videos.refresh(
            conn,
            (laliga, champions),
            httpx.Client(transport=httpx.MockTransport(server.handler)),
            NOW,
            "https://www.laredaccion.org.es/",
        )

        assert stats.errors == ()
        assert json.loads(
            _row_of(conn, laliga.id, "news-laliga")["news_json"]
        ) == []
        news = json.loads(
            _row_of(conn, champions.id, "news-champ")["news_json"]
        )
        assert len(news) == 1
        assert "Champions" in news[0]["title"]
    finally:
        conn.close()


def test_news_excluded_por_competicion_y_youth_league():
    assert not videos._news_excluded(
        "Real Madrid y Barcelona se citan en la Champions", ""
    )
    assert videos._news_excluded(
        "Real Madrid y Barcelona se citan en la Champions",
        "",
        ("champions",),
    )
    assert videos._news_excluded(
        "Real Madrid y Barcelona, en la Youth League", ""
    )
    assert not videos._news_excluded(
        "Real Madrid y Barcelona se citan en La Liga fija",
        "",
        ("champions",),
    )


def _espn_event(
    event_id,
    stage,
    home_id,
    home_name,
    away_id,
    away_name,
    *,
    state="post",
    home_score=2,
    away_score=1,
    kickoff="2026-12-21T20:00:00+00:00",
):
    status_name = (
        "STATUS_FULL_TIME" if state == "post" else "STATUS_SCHEDULED"
    )
    status = {
        "type": {"state": state, "name": status_name}
    }
    competitors = [
        {
            "homeAway": "home",
            "id": home_id,
            "team": {"id": home_id, "displayName": home_name},
            "score": str(home_score) if state == "post" else None,
        },
        {
            "homeAway": "away",
            "id": away_id,
            "team": {"id": away_id, "displayName": away_name},
            "score": str(away_score) if state == "post" else None,
        },
    ]
    return {
        "id": event_id,
        "date": kickoff,
        "season": {"year": 2026, "slug": stage},
        "status": status,
        "competitions": [
            {
                "status": status,
                "date": kickoff,
                "timeValid": True,
                "competitors": competitors,
                "details": [],
            }
        ],
    }


def test_fases_descartan_no_listadas_y_avisan_del_equipo_ya_jugado(
    tmp_path,
):
    comp = _comp("champions")
    conn = _conn(tmp_path)
    try:
        events = [
            _espn_event(
                "ok-liga", "league-phase", "86", "Real Madrid",
                "148", "PSV", kickoff="2026-12-21T20:00:00+00:00",
            ),
            _espn_event(
                "pre-raro", "league-phase", "86", "Real Madrid",
                "9999", "Rival Por Decidir", state="pre",
                kickoff="2026-12-22T20:00:00+00:00",
            ),
            _espn_event(
                "post-raro", "round-of-16", "86", "Real Madrid",
                "8888", "Rival Sin Configurar",
                kickoff="2026-12-23T20:00:00+00:00",
            ),
            _espn_event(
                "ok-repesca", "knockout-round-playoffs", "86",
                "Real Madrid", "359", "Arsenal",
                kickoff="2026-12-23T20:00:00+00:00",
            ),
            _espn_event(
                "fuera-fase", "ronda-inventada", "86", "Real Madrid",
                "359", "Arsenal", kickoff="2026-12-23T21:00:00+00:00",
            ),
        ]
        server = Server()
        server.scoreboard_data = {"events": events}
        for job in ("recent", "rounds", "standings"):
            videos_store.mark_job_ok(conn, comp.id, job, NOW)

        stats = _refresh(conn, comp, server, NOW)

        # Avisa del partido jugado; no de la previa ni de la fase no listada.
        assert len(stats.errors) == 1
        assert "Rival Sin Configurar" in stats.errors[0]
        rows = conn.execute(
            "SELECT id, round FROM video_matches WHERE competition = ?",
            (comp.id,),
        ).fetchall()
        by_id = {row["id"]: row["round"] for row in rows}
        assert by_id == {"ok-liga": 1, "ok-repesca": 9}
        assert server.urls("raw.githubusercontent.com") == []
    finally:
        conn.close()


def test_recent_solo_aplica_fases_con_round(tmp_path):
    comp = _comp("champions")
    conn = _conn(tmp_path)
    try:
        events = [
            _espn_event(
                "liga", "league-phase", "86", "Real Madrid",
                "148", "PSV", kickoff="2026-12-24T11:00:00+00:00",
            ),
            _espn_event(
                "octavos", "round-of-16", "86", "Real Madrid",
                "148", "PSV", kickoff="2026-12-24T11:00:00+00:00",
            ),
        ]
        server = Server()
        server.scoreboard_data = {"events": events}
        for job in ("season", "rounds", "standings"):
            videos_store.mark_job_ok(conn, comp.id, job, NOW)

        stats = _refresh(conn, comp, server, NOW)

        assert stats.errors == ()
        rows = conn.execute(
            "SELECT id, round FROM video_matches WHERE competition = ?",
            (comp.id,),
        ).fetchall()
        by_id = {row["id"]: row["round"] for row in rows}
        assert by_id == {"liga": None, "octavos": 10}
    finally:
        conn.close()


def test_api_champions_round_names_featured_y_jornada_actual(tmp_path):
    comp = _comp("champions")
    conn = _conn(tmp_path)
    try:
        matches = []
        for index in range(8):
            matches.append(
                _match(
                    f"j5-{index}",
                    kickoff=(
                        datetime(2026, 12, 1, 20, tzinfo=UTC)
                        + timedelta(hours=index)
                    ).isoformat(),
                )
            )
        for index in range(8):
            pre = index >= 6
            matches.append(
                _match(
                    f"j6-{index}",
                    kickoff=(
                        datetime(2026, 12, 10, 20, tzinfo=UTC)
                        + timedelta(hours=index)
                    ).isoformat(),
                    state="pre" if pre else "post",
                    status="STATUS_SCHEDULED" if pre else "STATUS_FULL_TIME",
                    home_score=None if pre else 2,
                    away_score=None if pre else 1,
                )
            )
        videos_store.upsert_matches(conn, comp.id, "2026-27", matches)
        videos_store.update_rounds_by_id(
            conn,
            comp.id,
            "2026-27",
            {
                **{f"j5-{i}": 5 for i in range(8)},
                **{f"j6-{i}": 6 for i in range(8)},
            },
        )

        payload = videos.build_competition(conn, comp, NOW)

        assert payload["round_names"] == {
            "9": "Repesca",
            "10": "Octavos",
            "11": "Cuartos",
            "12": "Semifinales",
            "13": "Final",
        }
        assert payload["embed_label"] is None
        assert payload["link_label"] is None
        assert payload["current_round"] == 6
        teams = {team["id"]: team for team in payload["teams"]}
        assert teams["86"]["featured"] is True
        assert teams["887"]["featured"] is False
    finally:
        conn.close()
