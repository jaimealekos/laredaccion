"""Pruebas de las funciones puras de fuentes de vídeo y de la configuración."""

import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from laredaccion import videos_sources as vs
from laredaccion.config import load_config

FIXTURES = Path(__file__).parent / "fixtures" / "videos"
CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
UTC = timezone.utc

VIDEO_ID_RE = vs._VIDEO_ID_RE


def _comp():
    return load_config(CONFIG_DIR, {}).videos[0]


def _champions():
    return next(
        comp
        for comp in load_config(CONFIG_DIR, {}).videos
        if comp.id == "champions"
    )


def _md(match_id, stage, kickoff, home="86", away="148"):
    return vs.MatchData(
        id=match_id,
        season="2026-27",
        kickoff=kickoff,
        time_valid=True,
        state="post",
        status="STATUS_FULL_TIME",
        home_id=home,
        home_name="Local",
        home_logo=None,
        away_id=away,
        away_name="Visitante",
        away_logo=None,
        home_score=1,
        away_score=0,
        goals=(),
        stage=stage,
    )


def test_normalize_name_quita_tildes_puntos_y_espacios():
    assert vs.normalize_name("  Atlético  de Madrid. ") == "atletico de madrid"
    assert vs.normalize_name("RCD ESPANYOL de Barcelona") == "rcd espanyol de barcelona"


def test_season_for_y_season_months():
    assert vs.season_for(datetime(2026, 8, 1, tzinfo=UTC), 8) == "2026-27"
    assert vs.season_for(datetime(2027, 7, 31, tzinfo=UTC), 8) == "2026-27"
    assert vs.season_months("2026-27", 8) == (
        "202608", "202609", "202610", "202611", "202612", "202701",
        "202702", "202703", "202704", "202705", "202706",
    )


def test_parse_scoreboard_fixture_real_goles_marcador_y_temporada():
    data = json.loads((FIXTURES / "espn-scoreboard.json").read_text(encoding="utf-8"))
    matches = vs.parse_scoreboard(data, "2026-27")

    assert len(matches) == 10
    assert {m.id for m in matches}.isdisjoint({"748316"})
    for match in matches:
        assert match.state == "post"
        assert match.status == "STATUS_FULL_TIME"
        assert match.time_valid is True
        home_goals = sum(1 for g in match.goals if g["side"] == "home")
        away_goals = sum(1 for g in match.goals if g["side"] == "away")
        assert home_goals == match.home_score
        assert away_goals == match.away_score

    own = next(m for m in matches if m.id == "401882899")
    assert (own.home_name, own.home_score, own.away_name, own.away_score) == (
        "Real Madrid", 4, "Málaga", 0,
    )
    own_goal = next(g for g in own.goals if g["own"])
    assert own_goal["side"] == "home"
    assert own_goal["player"] == "A. Herrero"
    assert own_goal["minute"] == "26'"

    penalty_match = next(m for m in matches if m.id == "401882918")
    penalties = [g for g in penalty_match.goals if g["penalty"]]
    assert len(penalties) == 2
    assert all(g["minute"].endswith("'") for g in penalties)


def test_parse_scoreboard_pre_sin_marcador_y_gol_mal_formado_se_salta(caplog):
    data = json.loads((FIXTURES / "espn-scoreboard.json").read_text(encoding="utf-8"))
    sample = copy.deepcopy(
        next(e for e in data["events"] if e["season"]["year"] == 2026)
    )
    sample["status"]["type"]["state"] = "pre"
    sample["status"]["type"]["name"] = "STATUS_SCHEDULED"
    sample["competitions"][0]["status"]["type"]["state"] = "pre"
    sample["competitions"][0]["status"]["type"]["name"] = "STATUS_SCHEDULED"
    sample["competitions"][0]["details"].append(
        {"scoringPlay": True, "shootout": False, "clock": {}}
    )

    matches = vs.parse_scoreboard({"events": [sample]}, "2026-27")

    assert len(matches) == 1
    assert matches[0].home_score is None
    assert matches[0].away_score is None
    assert "Gol descartado" in caplog.text
    assert len(matches[0].goals) == len(
        [d for d in sample["competitions"][0]["details"] if d.get("scoringPlay")]
    ) - 1


def test_logo_solo_de_espncdn():
    assert vs.espn_logo("96", "https://a.espncdn.com/i/teamlogos/soccer/500/96.png") == (
        "https://a.espncdn.com/combiner/i?img=/i/teamlogos/soccer/500/96.png&h=80&w=80"
    )
    assert vs.espn_logo("96", "https://otro.example/logo.png") is None
    assert vs.espn_logo("96", None) is None


def test_parse_rounds_fixture_resuelve_20_equipos_y_parejas():
    comp = _comp()
    data = json.loads((FIXTURES / "openfootball-2026-27.json").read_text(encoding="utf-8"))
    rounds = vs.parse_rounds(data, comp.teams)

    assert len(rounds) == 380
    assert len({team for pair in rounds for team in pair}) == 20
    # Athletic (93) - Real Betis (244) es la J17; Real Sociedad (89) - Real Madrid (86) la J23.
    assert rounds[("93", "244")] == 17
    assert rounds[("89", "86")] == 23
    # Deportivo (90) no es Deportivo Alavés (96), ni Athletic (93) es Atlético (1068).
    assert ("90", "244") in rounds
    assert ("96", "244") in rounds


def test_parse_standings_fixture_real():
    data = json.loads((FIXTURES / "espn-standings.json").read_text(encoding="utf-8"))
    standings = vs.parse_standings(data)

    assert len(standings) == 20
    assert [s["rank"] for s in standings] == list(range(1, 21))
    first = standings[0]
    assert first == {
        "rank": 1,
        "team_id": "83",
        "team": "Barcelona",
        "logo": "https://a.espncdn.com/combiner/i?img=/i/teamlogos/soccer/500/83.png&h=80&w=80",
        "played": 18,
        "wins": 17,
        "draws": 0,
        "losses": 1,
        "goals_for": 71,
        "goals_against": 18,
        "diff": 53,
        "points": 51,
        "note": "Champions League",
    }
    assert all(s["logo"] is not None for s in standings)


def test_parse_initial_data_y_error_si_falta():
    with pytest.raises(vs.VideoSourceError):
        vs.parse_initial_data("<html>sin datos</html>")


def test_parse_videos_y_playlists_fixture_real():
    search_html = (FIXTURES / "dazn-search.html").read_text(encoding="utf-8")
    videos = vs.parse_videos(search_html)
    assert [v.id for v in videos] == [
        "tKN3hXoQCvc", "UuwipN6Vp8Y", "EaaB6urQ-JU",
        "3LbMlFa3jes", "LnhhhbjCa3c", "mzm4QMQS_54",
    ]
    assert all(VIDEO_ID_RE.fullmatch(v.id) for v in videos)
    assert videos[0].title.startswith("Deportivo Alavés vs Valencia CF (0-1)")

    watch_html = (FIXTURES / "watch-dazn.html").read_text(encoding="utf-8")
    watch_videos = vs.parse_videos(watch_html)
    assert len(watch_videos) == 3
    assert watch_videos[1].id == "4Xh2J4SzQk8"
    assert watch_videos[1].title == "ATHLETIC CLUB 2 - 1 REAL BETIS | RESUMEN LALIGA EA SPORTS"

    playlists_html = (FIXTURES / "laliga-playlists.html").read_text(encoding="utf-8")
    playlists = vs.parse_playlists(playlists_html)
    assert ("PLT5pQyQxOUys", "RESÚMENES J17 | LALIGA EA SPORTS 2026/27") in playlists
    assert ("PLDhbQsJRzqkM", "RESÚMENES J23 | LALIGA EA SPORTS 2026/27") in playlists

    j23_html = (FIXTURES / "laliga-playlist-j23.html").read_text(encoding="utf-8")
    j23 = vs.parse_videos(j23_html)
    assert [(v.id, v.title) for v in j23] == [
        ("PdN0apYhzys", "FC BARCELONA 2 - 1 ATLÉTICO DE MADRID | RESUMEN LALIGA EA SPORTS"),
        ("11YDVphjAog", "REAL SOCIEDAD 0 - 4 REAL MADRID | RESUMEN LALIGA EA SPORTS"),
    ]


def test_parse_videos_descarta_id_invalido_y_acepta_los_tres_renderers():
    html = (
        '<script>var ytInitialData = {"a": ['
        '{"videoRenderer": {"videoId": "malo", "title": {"runs": [{"text": "Malo"}]}}},'
        '{"videoRenderer": {"videoId": "tKN3hXoQCvc", "title": {"runs": [{"text": "Uno"}]}}},'
        '{"playlistVideoRenderer": {"videoId": "UuwipN6Vp8Y", "title": {"simpleText": "Dos"}}},'
        '{"lockupViewModel": {"contentId": "EaaB6urQ-JU", "contentType": "LOCKUP_CONTENT_TYPE_VIDEO",'
        ' "metadata": {"lockupMetadataViewModel": {"title": {"content": "Tres"}}}}},'
        '{"lockupViewModel": {"contentId": "PLT5pQyQxOUys", "contentType": "LOCKUP_CONTENT_TYPE_PLAYLIST"}}'
        ']};</script>'
    )
    videos = vs.parse_videos(html)
    assert [(v.id, v.title) for v in videos] == [
        ("tKN3hXoQCvc", "Uno"), ("UuwipN6Vp8Y", "Dos"), ("EaaB6urQ-JU", "Tres"),
    ]


def test_titulos_dazn_y_laliga_casan_con_sufijo_y_equipos():
    assert vs.match_embed_title(
        "Athletic Club vs Real Betis (2-1) | Resumen y goles | Highlights LALIGA EA SPORTS",
        "Highlights LALIGA EA SPORTS",
    ) == ("Athletic Club", "Real Betis", 2, 1)
    assert vs.match_embed_title(
        "Deportivo Alavés vs Valencia CF (0-1) | Resumen y goles | Highlights LIGA F",
        "Highlights LALIGA EA SPORTS",
    ) is None
    assert vs.match_embed_title(
        "Athletic Club vs Real Betis (2-1) | Goles | Highlights LALIGA EA SPORTS",
        "Highlights LALIGA EA SPORTS",
    ) is None
    assert vs.match_link_title(
        "ATHLETIC CLUB 2 - 1 REAL BETIS | RESUMEN LALIGA EA SPORTS",
        "RESUMEN LALIGA EA SPORTS",
    ) == ("ATHLETIC CLUB", "REAL BETIS", 2, 1)
    assert vs.match_link_title(
        "ATHLETIC CLUB 2 - 1 REAL BETIS | RESUMEN LALIGA EA SPORTS",
        "RESUMEN COPA DEL REY",
    ) is None
    assert vs.match_link_title(
        "ATHLETIC CLUB 2 - 1 REAL BETIS | RESUMEN LALIGA HYPERMOTION",
        "RESUMEN LALIGA EA SPORTS",
    ) is None


def test_match_titles_resuelven_los_20_equipos_del_fixture():
    comp = _comp()
    # ESPN: los nombres de los partidos del fixture resuelven a la configuración.
    data = json.loads((FIXTURES / "espn-scoreboard.json").read_text(encoding="utf-8"))
    espn_matches = vs.parse_scoreboard(data, "2026-27")
    espn_names = {m.home_name for m in espn_matches} | {m.away_name for m in espn_matches}
    normalized = {vs.normalize_name(form) for team in comp.teams for form in team.names}
    assert {vs.normalize_name(name) for name in espn_names} <= normalized

    # LaLiga: los 20 nombres tal como salen en sus títulos (medido el 24/12/2026).
    laliga = (
        "ATHLETIC CLUB|REAL BETIS|RC DEPORTIVO|REAL MADRID|GETAFE CF|LEVANTE UD|"
        "DEPORTIVO ALAVÉS|ELCHE CF|CELTA|ATLÉTICO DE MADRID|RAYO VALLECANO|MÁLAGA CF|"
        "FC BARCELONA|REAL SOCIEDAD|CA OSASUNA|VILLARREAL CF|VALENCIA CF|RCD ESPANYOL|"
        "SEVILLA FC|R. RACING CLUB"
    ).split("|")
    lookup = vs._team_lookup(comp.teams)
    assert {lookup[vs.normalize_name(name)] for name in laliga} == {
        team.id for team in comp.teams
    }


def test_published_at_y_embeddable_con_fixtures_reales():
    watch = (FIXTURES / "watch-dazn.html").read_text(encoding="utf-8")
    assert vs.published_at(watch) == datetime(2026, 12, 21, 22, 28, 3, tzinfo=UTC)
    assert vs.published_at("<html>sin fecha</html>") is None

    assert vs.embeddable((FIXTURES / "embed-dazn-ok.html").read_text(encoding="utf-8")) is True
    assert vs.embeddable((FIXTURES / "embed-laliga-bloqueado.html").read_text(encoding="utf-8")) is False
    assert vs.embeddable("<html></html>") is False


def test_un_aplazado_no_cuenta_como_jugado():
    data = json.loads(
        (FIXTURES / "espn-scoreboard.json").read_text(encoding="utf-8")
    )
    event = next(
        item for item in data["events"] if item["season"]["year"] == 2026
    )
    for holder in (event, event["competitions"][0]):
        holder["status"] = {
            "type": {"name": "STATUS_POSTPONED", "state": "post"}
        }
    match = vs.parse_scoreboard({"events": [event]}, "2026-27")[0]
    assert (match.state, match.status) == ("pre", "STATUS_POSTPONED")
    assert (match.home_score, match.away_score) == (None, None)


def test_eventos_corruptos_se_saltan_sin_perder_el_resto():
    data = json.loads(
        (FIXTURES / "espn-scoreboard.json").read_text(encoding="utf-8")
    )
    good = [e for e in data["events"] if e["season"]["year"] == 2026]
    played = next(
        e for e in good
        if e["competitions"][0]["status"]["type"]["state"] == "post"
    )
    no_score = copy.deepcopy(played)
    no_score["competitions"][0]["competitors"][0]["score"] = "?"
    bad_team = copy.deepcopy(played)
    bad_team["competitions"][0]["competitors"][0]["team"] = "texto"
    events = [no_score, bad_team, "texto", *good]
    assert vs.parse_scoreboard({"events": events}, "2026-27") == (
        vs.parse_scoreboard({"events": good}, "2026-27")
    )


def test_clasificacion_vacia_es_un_error():
    with pytest.raises(vs.VideoSourceError):
        vs.parse_standings({})


def test_parse_scoreboard_guarda_la_fase():
    data = json.loads(
        (FIXTURES / "espn-scoreboard.json").read_text(encoding="utf-8")
    )
    event = next(
        item for item in data["events"] if item["season"]["year"] == 2026
    )
    event["season"]["slug"] = "league-phase"
    match = vs.parse_scoreboard({"events": [event]}, "2026-27")[0]
    assert match.stage == "league-phase"


def _round_dates():
    return {
        1: ["2026-09-08", "2026-09-09", "2026-09-10"],
        2: ["2026-10-13", "2026-10-14"],
        3: ["2026-10-20", "2026-10-21"],
        4: ["2026-11-03", "2026-11-04"],
        5: ["2026-11-24", "2026-11-25"],
        6: ["2026-12-08", "2026-12-09"],
        7: ["2027-01-19", "2027-01-20"],
        8: ["2027-01-27"],
    }


def test_derive_rounds_ocho_jornadas_fechas_reales_y_aplazado():
    stages = (config_stage("league-phase", None, None),)
    matches = []
    for round_no, days in _round_dates().items():
        for index in range(18):
            day = days[index % len(days)]
            hour = 18 + (index % 3)
            kickoff = f"{day}T{hour:02d}:00:00+00:00"
            matches.append(
                _md(f"r{round_no}-{index}", "league-phase", kickoff)
            )
    mapping = vs.derive_rounds(matches, stages)
    assert len(mapping) == 144
    for round_no in range(1, 9):
        for index in range(18):
            assert mapping[f"r{round_no}-{index}"] == round_no

    # Un aplazado suelto entre la J4 y la J5 se une al grupo anterior.
    matches.append(
        _md("aplazado", "league-phase", "2026-11-10T20:00:00+00:00")
    )
    mapping = vs.derive_rounds(matches, stages)
    assert mapping["aplazado"] == 4
    assert mapping["r5-0"] == 5
    assert mapping["r8-0"] == 8


def test_derive_rounds_eliminatorias_por_numero():
    comp = _champions()
    stages = comp.stages
    r16 = next(
        stage for stage in stages if stage.slug == "round-of-16"
    )
    matches = [
        _md("ida", "round-of-16", "2027-02-17T20:00:00+00:00"),
        _md("vuelta", "round-of-16", "2027-03-10T20:00:00+00:00"),
        _md("otra", "quarterfinals", "2027-04-07T20:00:00+00:00"),
    ]
    mapping = vs.derive_rounds(matches, stages)
    assert mapping == {"ida": r16.round, "vuelta": r16.round, "otra": 11}


def test_derive_rounds_por_id_con_cruce_repetido():
    stages = (config_stage("league-phase", None, None),)
    matches = [
        _md("liga-ida", "league-phase", "2026-09-08T20:00:00+00:00"),
        _md(
            "octavos-ida",
            "round-of-16",
            "2027-02-17T20:00:00+00:00",
        ),
    ]
    mapping = vs.derive_rounds(
        matches,
        (
            *stages,
            config_stage("round-of-16", 10, "Octavos"),
        ),
    )
    assert mapping == {"liga-ida": 1, "octavos-ida": 10}


def config_stage(slug, round_no, name):
    from laredaccion.config import VideoStage

    return VideoStage(slug, round_no, name)


def _team_names(comp, team_id):
    return next(team for team in comp.teams if team.id == team_id).names


def test_club_title_tabla_titulos_reales():
    comp = _champions()
    rows = [
        # (título real, equipo dueño, rival, marcador local, visitante, esperado)
        ("RESUMEN | Real Madrid 5-1 PSV | Champions League", "86", "148", 5, 1, "summary"),
        ("RESUMEN | Arsenal 2-4 Real Madrid | Champions League", "86", "359", 2, 4, "summary"),
        ("RESUMEN | Roma 3-4 Real Madrid | Champions League", "86", "104", 3, 4, "summary"),
        ("RESUMEN | Bayern de Múnich 4-3 Real Madrid | Champions League", "86", "132", 4, 3, "summary"),
        ("RESUMEN | Real Madrid 3-0 Manchester City | Champions League", "86", "382", 3, 0, "summary"),
        ("RESUMEN | Real Madrid 2-1 Atlético de Madrid | Champions League", "86", "1068", 2, 1, "summary"),
        ("RESUMEN | FC BARCELONA 5 vs 1 FEYENOORD | UEFA CHAMPIONS LEAGUE 26/27 🔵🔴", "83", "142", 5, 1, "summary"),
        ("RESUMEN | PSG 4 vs 2 FC BARCELONA | UEFA CHAMPIONS LEAGUE 26/27 🔵🔴", "83", "160", 4, 2, "summary"),
        ("RESUMEN | GALATASARAY 1 vs 4 FC BARCELONA | UEFA CHAMPIONS LEAGUE 26/27 🔵🔴", "83", "432", 1, 4, "summary"),
        ("RESUMEN | FC BARCELONA 2 vs 1 MAN CITY | UEFA CHAMPIONS LEAGUE 🔵🔴", "83", "382", 2, 1, "summary"),
        ("😱 4 GOLES EN 17 MINUTOS | Resumen del PSG-Villarreal", "160", "102", 4, 0, "summary"),
        ("PARIS 4-2 BARCELONA | ¡EL RESUMEN DE UN PARTIDAZO!", "160", "83", 4, 2, "summary"),
        ("Aston Villa-PSG: highlights 📺⚽️ #ucl #championsleague #psg", "160", "362", 2, 1, "summary"),
        ("LA DOPPIETTA DEL TORO E IL GOL DI BONNY NON BASTANO | INTER 3-4 CLUB BRUGGE | UEFA CHAMPIONS LEAGUE", "110", "570", 3, 4, "score"),
        ("#UCL | #NapoliBodøGlimt 4-3 | Gli azzurri centrano la prima vittoria europea", "114", "2980", 4, 3, "score"),
        ("Defeat at the Allianz Arena | FC Bayern vs. Slavia Praha 3-5 | Champions League Match Recap", "132", "494", 3, 5, "summary"),
        ("Olise brace in 5-1 vs. Shakhtar Donetsk | Champions League – Highlights", "132", "493", 5, 1, "summary"),
        ("Intense six goal battle | Viking Stavanger vs FC Bayern 3-3 | Champions League Highlights", "132", "510", 3, 3, "summary"),
        ("PSG 2-2 ROMA | UCL HIGHLIGHTS 2026-27", "104", "160", 2, 2, "summary"),
        ("ROMA 2-1 REAL MADRID | CLASSIC MATCH HIGHLIGHTS 2007-08 🟨🟥", "104", "86", 2, 1, "summary"),
        ("Шахтар – АЕК – 3:1. Незабутній вечір Ліги чемпіонів у Лондоні! Голи та огляд матчу (14.10.2026)", "493", "887", 3, 1, "summary"),
        ("ПСВ – Шахтар – 1:1. Повернення Ліги чемпіонів! Голи та огляд матчу (10.09.2026)", "493", "148", 1, 1, "summary"),
        ("Шахтар – Фенербахче. Огляд матчу Ліги чемпіонів (25.11.2026)", "493", "436", 2, 1, "summary"),
        ("ZOSTRIH | PSG – ŠK Slovan Bratislava 6:1", "521", "160", 6, 1, "summary"),
        ("ZOSTRIH | ŠK Slovan Bratislava – VfB Stuttgart 0:3", "521", "134", 0, 3, "summary"),
        # Rechazos
        ("RESUMEN | BAYERN 4 vs 2 FC BARCELONA | UEFA WOMEN'S CHAMPIONS LEAGUE🔵🔴", "83", "132", 4, 2, None),
        ("RESUMEN | REAL MADRID FEMENINO 2-1 BARCELONA | Champions League", "86", "83", 2, 1, None),
        ("HIGHLIGHTS | SLAVIA PRAHA 1-2 VILLARREAL | UYL", "102", "494", 1, 2, None),
        ("inside: Şampiyonlar Ligi'nde Tarihi Zafer! Fenerbahçe 3-2 Liverpool 💛💙", "436", "364", 3, 2, None),
        ("VLOG | Atlético de Madrid 2-0 Viking | ¡Victoria ante el Viking!", "1068", "510", 2, 0, None),
        ("Rueda de prensa y conferencia | Real Madrid 2-1 PSV | Champions League", "86", "148", 2, 1, None),
        ("UEFA Conference | Roma 2-1 Real Madrid", "104", "86", 2, 1, None),
        ("RESUMEN | Real Madrid 2-0 PSV | Champions League", "86", "148", 5, 1, None),
        ("RESUMEN | Real Madrid 5-1 Liverpool | Champions League", "86", "148", 5, 1, None),
    ]
    for title, _owner, rival, home, away, expected in rows:
        result = vs.club_title(
            title, _team_names(comp, rival), home, away
        )
        assert result == expected, title


def test_club_title_conference_league_no_es_exclusion():
    assert vs.club_title(
        "Shakhtar 1-0 Lech | Conference League Highlights",
        ("Lech",),
        1,
        0,
    ) == "summary"


def test_club_title_palabras_excluidas_como_tarea():
    words = (
        "women", "women's", "femenino", "femenina", "femení", "frauen",
        "youth", "uyl", "juvenil", "u19", "inside", "vlog",
        "aftermovie", "throwback", "live", "conferencia", "conferenza",
        "conference", "training", "reaction", "reactions", "preview",
        "previa",
    )
    for word in words:
        title = f"{word} | RESUMEN | Real Madrid 5-1 PSV | Champions League"
        assert vs.club_title(title, ("PSV",), 5, 1) is None, word


def test_published_at_sin_hora_se_detecta():
    date_only = _watch_page("2026-12-21")
    assert vs.published_is_date_only(date_only) is True
    assert vs.published_at(date_only) == datetime(2026, 12, 21, tzinfo=UTC)
    full = _watch_page("2026-12-21T22:28:03+00:00")
    assert vs.published_is_date_only(full) is False


def _watch_page(date):
    return (
        '<!doctype html><script>var ytInitialPlayerResponse = '
        + json.dumps(
            {
                "microformat": {
                    "playerMicroformatRenderer": {"publishDate": date}
                }
            }
        )
        + ";</script>"
    )
