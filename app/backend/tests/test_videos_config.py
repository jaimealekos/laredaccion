"""Pruebas de la configuración de la sección Vídeo (config/videos.yaml)."""

from pathlib import Path

import pytest

from laredaccion import config

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_ROOT / "config"
SOURCES = (
    "sources:\n"
    "  - {id: abc, name: ABC, category: general, home_url: \"https://www.abc.es\","
    " rss_urls: [\"https://www.abc.es/rss/\"], scrape_home: false}\n"
)
SETTINGS = "settings: {}\nai: {}\n"

VIDEOS = """
competitions:
  - id: laliga
    name: La Liga
    espn: esp.1
    first_month: 8
    rounds_url: https://raw.githubusercontent.com/openfootball/football.json/master/{season}/es.1.json
    embed: {handle: DAZNES, label: DAZN, suffix: Highlights LALIGA EA SPORTS}
    link:
      handle: LaLiga
      label: LALIGA
      suffix: RESUMEN LALIGA EA SPORTS
      playlist: "RESÚMENES J{round} | LALIGA EA SPORTS {season}"
    teams:
      "86": {name: Real Madrid, names: [Real Madrid, Real Madrid CF], press: [Real Madrid, Madrid]}
      "1068": {name: Atlético, names: [Atlético Madrid, Atlético de Madrid], press: [Atlético]}
"""


def _write(tmp_path, videos=None):
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "sources.yaml").write_text(SOURCES, encoding="utf-8")
    (config_dir / "settings.yaml").write_text(SETTINGS, encoding="utf-8")
    if videos is not None:
        (config_dir / "videos.yaml").write_text(videos, encoding="utf-8")
    return config_dir


def test_sin_videos_yaml_la_tupla_es_vacia(tmp_path):
    cfg = config.load_config(_write(tmp_path), {})

    assert cfg.videos == ()


def test_config_del_repositorio_trae_laliga_y_champions():
    cfg = config.load_config(CONFIG_DIR, {})

    assert [comp.id for comp in cfg.videos] == ["laliga", "champions"]
    comp = cfg.videos[0]
    assert comp.id == "laliga"
    assert comp.name == "La Liga"
    assert comp.espn == "esp.1"
    assert comp.first_month == 8
    assert comp.rounds_url is not None
    assert comp.stages == ()
    assert comp.news_exclude == ("champions",)
    assert comp.embed == config.VideoChannel(
        handle="DAZNES",
        label="DAZN",
        suffix="Highlights LALIGA EA SPORTS",
        playlist=None,
    )
    assert comp.link is not None
    assert comp.link.handle == "LaLiga"
    assert comp.link.label == "LALIGA"
    assert comp.link.playlist == "RESÚMENES J{round} | LALIGA EA SPORTS {season}"
    assert len(comp.teams) == 20
    by_id = {team.id: team for team in comp.teams}
    assert by_id["96"] == config.VideoTeam(
        id="96",
        name="Alavés",
        names=("Alavés", "Deportivo Alavés"),
        press=("Alavés",),
        channel=None,
        featured=False,
    )
    assert by_id["86"].names == ("Real Madrid", "Real Madrid CF")
    assert by_id["86"].press == ("Real Madrid", "Madrid")

    champions = cfg.videos[1]
    assert champions.id == "champions"
    assert champions.name == "Champions League"
    assert champions.espn == "uefa.champions"
    assert champions.first_month == 9
    assert champions.rounds_url is None
    assert champions.embed is None
    assert champions.news_exclude == ()
    assert len(champions.teams) == 36
    assert champions.stages == (
        config.VideoStage("league-phase", None, None),
        config.VideoStage("knockout-round-playoffs", 9, "Repesca"),
        config.VideoStage("round-of-16", 10, "Octavos"),
        config.VideoStage("quarterfinals", 11, "Cuartos"),
        config.VideoStage("semifinals", 12, "Semifinales"),
        config.VideoStage("final", 13, "Final"),
    )
    champions_by_id = {team.id: team for team in champions.teams}
    assert champions_by_id["86"].channel == "realmadrid"
    assert champions_by_id["86"].featured is True
    assert champions_by_id["887"].channel is None
    assert champions_by_id["887"].featured is False


def test_campo_ausente_en_competicion_dice_cual(tmp_path):
    videos = VIDEOS.replace("    espn: esp.1\n", "")
    with pytest.raises(config.ConfigError, match="laliga.*falta 'espn'"):
        config.load_config(_write(tmp_path, videos), {})


def test_campo_ausente_en_equipo_dice_cual(tmp_path):
    videos = VIDEOS.replace(
        'press: [Real Madrid, Madrid]', "press: []"
    )
    with pytest.raises(
        config.ConfigError, match="equipo '86'.*'press'"
    ):
        config.load_config(_write(tmp_path, videos), {})


def test_id_de_competicion_repetido_lanza_config_error(tmp_path):
    videos = VIDEOS + VIDEOS.replace(
        "  - id: laliga", "  - id: laliga", 1
    ).split("competitions:\n", 1)[1]
    # Dos competencias con el mismo id.
    videos = "competitions:\n" + VIDEOS.split("competitions:\n", 1)[1]
    videos += VIDEOS.split("competitions:\n", 1)[1]
    with pytest.raises(config.ConfigError, match="Id de competición repetido: laliga"):
        config.load_config(_write(tmp_path, videos), {})


def test_mismo_nombre_normalizado_en_dos_equipos_lanza_config_error(tmp_path):
    videos = VIDEOS.replace(
        '"1068": {name: Atlético, names: [Atlético Madrid, Atlético de Madrid], press: [Atlético]}',
        '"1068": {name: Atlético, names: ["athletico  madrid."], press: [Atlético]}',
    )
    videos = videos.replace(
        "names: [Real Madrid, Real Madrid CF]",
        "names: [Real Madrid, \"Athletico Madrid\"]",
    )
    with pytest.raises(
        config.ConfigError, match="athletico  madrid.*equipo '86'"
    ):
        config.load_config(_write(tmp_path, videos), {})


def test_yaml_de_videos_sin_lista_competiciones_es_error(tmp_path):
    with pytest.raises(config.ConfigError, match="falta 'competitions'"):
        config.load_config(_write(tmp_path, "otra_cosa: 1\n"), {})


CHAMPIONS = """
competitions:
  - id: champions
    name: Champions League
    espn: uefa.champions
    first_month: 9
    stages:
      - {slug: league-phase}
      - {slug: round-of-16, round: 10, name: Octavos}
    teams:
      "86": {name: Real Madrid, names: [Real Madrid], press: [Real Madrid], channel: realmadrid, featured: true}
"""


def test_falta_rounds_url_y_stages(tmp_path):
    videos = VIDEOS.replace(
        "    rounds_url: https://raw.githubusercontent.com/openfootball/"
        "football.json/master/{season}/es.1.json\n",
        "",
    )
    with pytest.raises(
        config.ConfigError, match="falta 'rounds_url' o 'stages'"
    ):
        config.load_config(_write(tmp_path, videos), {})


def test_rounds_url_y_stages_juntos(tmp_path):
    videos = CHAMPIONS.replace(
        "    stages:\n",
        "    rounds_url: https://example.com/{season}.json\n    stages:\n",
    )
    with pytest.raises(
        config.ConfigError, match="'rounds_url' y 'stages' no pueden ir juntos"
    ):
        config.load_config(_write(tmp_path, videos), {})


def test_fase_con_round_sin_name(tmp_path):
    videos = CHAMPIONS.replace(", name: Octavos", "")
    with pytest.raises(
        config.ConfigError, match="una fase con 'round' necesita 'name'"
    ):
        config.load_config(_write(tmp_path, videos), {})


def test_slug_de_fase_repetido(tmp_path):
    videos = CHAMPIONS.replace("{slug: round-of-16", "{slug: league-phase")
    with pytest.raises(config.ConfigError, match="slug de fase repetido"):
        config.load_config(_write(tmp_path, videos), {})


def test_round_de_fase_repetido(tmp_path):
    videos = CHAMPIONS.replace(
        "      - {slug: round-of-16, round: 10, name: Octavos}",
        "      - {slug: round-of-16, round: 10, name: Octavos}\n"
        "      - {slug: quarterfinals, round: 10, name: Cuartos}",
    )
    with pytest.raises(config.ConfigError, match="round de fase repetido"):
        config.load_config(_write(tmp_path, videos), {})


def test_mas_de_una_fase_sin_round(tmp_path):
    videos = CHAMPIONS.replace(
        "      - {slug: league-phase}",
        "      - {slug: league-phase}\n      - {slug: qualifiers}",
    )
    with pytest.raises(
        config.ConfigError, match="solo puede haber una fase sin 'round'"
    ):
        config.load_config(_write(tmp_path, videos), {})


def test_sin_embed_y_sin_canal_de_equipo(tmp_path):
    videos = CHAMPIONS.replace(", channel: realmadrid", "")
    with pytest.raises(
        config.ConfigError,
        match="sin 'embed' y sin ningún equipo con 'channel'",
    ):
        config.load_config(_write(tmp_path, videos), {})


def test_champions_minimo_carga(tmp_path):
    cfg = config.load_config(_write(tmp_path, CHAMPIONS), {})
    comp = cfg.videos[0]
    assert comp.rounds_url is None
    assert comp.embed is None
    assert len(comp.stages) == 2
    assert comp.teams[0].channel == "realmadrid"
    assert comp.teams[0].featured is True
