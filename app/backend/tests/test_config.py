"""Pruebas del módulo de configuración."""

from pathlib import Path

import pytest
import yaml

from laredaccion import config
from laredaccion.models import SourceDef

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_ROOT / "config"

SOURCE_ABC = (
    "sources:\n"
    "  - {id: abc, name: ABC, category: general, home_url: \"https://www.abc.es\","
    " rss_urls: [\"https://www.abc.es/rss/\"], scrape_home: false}\n"
)
SETTINGS_VACIOS = "settings: {}\nai: {}\n"
AI_KEY = {"LAREDACCION_AI_KEY": "x"}

IDS_REPOSITORIO = {
    "elindependiente",
    "libertaddigital",
    "infolibre",
    "lavanguardia",
    "larazon",
    "elpais",
    "elmundo",
    "abc",
    "elespanol",
    "eldiario",
    "theobjective",
    "vozpopuli",
    "telemadrid",
    "madridiario",
    "elplural",
    "publico",
    "okdiario",
    "eldebate",
    "elconfidencial",
    "marca",
    "as",
    "efe",
    "europapress",
    "mundodeportivo",
    "sport",
    "elperiodico",
    "rtve",
    "cope",
    "ondacero",
    "expansion",
    "lasexta",
    "antena3",
    "cadenaser",
    "articulo14",
    "elnacional",
    "cincodias",
    "huffpost",
    "gaceta",
    "eleconomista",
    "diariored",
    "ctxt",
    "periodistadigital",
    "esdiario",
}


def _write_config(tmp_path, sources=SOURCE_ABC, settings=SETTINGS_VACIOS):
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "sources.yaml").write_text(sources, encoding="utf-8")
    (config_dir / "settings.yaml").write_text(settings, encoding="utf-8")
    return config_dir


# Criterio 1
def test_load_config_del_repositorio_devuelve_43_fuentes_y_valores_por_defecto():
    cfg = config.load_config(CONFIG_DIR, AI_KEY)

    assert len(cfg.sources) == 43
    assert {source.id for source in cfg.sources} == IDS_REPOSITORIO
    assert cfg.sources[0] == SourceDef(
        id="elpais",
        name="El País",
        category="general",
        home_url="https://elpais.com",
        rss_urls=(
            "https://feeds.elpais.com/mrss-s/pages/ep/site/elpais.com/portada",
        ),
        scrape_home=False,
        selector=None,
    )
    by_id = {source.id: source for source in cfg.sources}
    assert by_id["efe"].rss_urls == ()
    assert by_id["efe"].wp_json_urls == (
        "https://efe.com/wp-json/wp/v2/posts?per_page=100"
        "&_fields=link,title,date_gmt,excerpt",
    )
    assert by_id["europapress"].rss_urls == (
        "https://www.europapress.es/rss/rss.aspx",
    )
    assert by_id["europapress"].scrape_home is True
    assert by_id["europapress"].selector == 'a[href*="/noticia-"]'
    assert cfg.settings == config.Settings()
    assert cfg.ai.default_chat_provider == "opencode_go"
    assert cfg.ai.default_chat_model == "deepseek-v4.1-flash"
    assert cfg.ai.default_embed_provider == "opencode_go"
    assert cfg.ai.embed_dims == 1024
    assert cfg.ai.deepseek_peak == config.AISettings().deepseek_peak
    assert cfg.provider_env_keys == {"opencode_go": "x"}
    assert cfg.ai_disabled is False
    assert cfg.data_dir == Path("data")
    assert cfg.port == 8098


# Criterio 2
def test_settings_yaml_sin_clave_settings_usa_los_valores_por_defecto(tmp_path):
    config_dir = _write_config(tmp_path, settings="ai: {}\n")

    cfg = config.load_config(config_dir, AI_KEY)

    assert cfg.settings == config.Settings()


# Criterio 3
def test_category_invalida_lanza_config_error_que_nombra_la_fuente(tmp_path):
    config_dir = _write_config(
        tmp_path, sources=SOURCE_ABC.replace("category: general", "category: tele")
    )

    with pytest.raises(
        config.ConfigError,
        match="Fuente 'abc': category 'tele' no válida; usa general o deportes",
    ):
        config.load_config(config_dir, AI_KEY)


# Criterio 4
def test_ids_de_fuente_repetidos_lanza_config_error(tmp_path):
    fuente_repetida = SOURCE_ABC.split("sources:\n", 1)[1]
    config_dir = _write_config(
        tmp_path, sources="sources:\n" + fuente_repetida + fuente_repetida
    )

    with pytest.raises(config.ConfigError, match="Id de fuente repetido: abc"):
        config.load_config(config_dir, AI_KEY)


# Criterio 5
def test_fuente_sin_rss_y_sin_scrape_home_lanza_config_error(tmp_path):
    sources = SOURCE_ABC.replace('rss_urls: ["https://www.abc.es/rss/"]', "rss_urls: []")
    config_dir = _write_config(tmp_path, sources=sources)

    with pytest.raises(config.ConfigError, match="Fuente 'abc'"):
        config.load_config(config_dir, AI_KEY)


def test_fuente_solo_con_feed_json_es_valida(tmp_path):
    sources = (
        "sources:\n"
        "  - {id: efe, name: EFE, category: general, home_url: \"https://efe.com\","
        " rss_urls: [], wp_json_urls: [\"https://efe.com/wp-json/wp/v2/posts\"],"
        " scrape_home: false}\n"
    )
    config_dir = _write_config(tmp_path, sources=sources)

    cfg = config.load_config(config_dir, AI_KEY)

    assert cfg.sources[0].wp_json_urls == ("https://efe.com/wp-json/wp/v2/posts",)


# Criterio 6
def test_sin_clave_de_ia_arranca_y_no_deja_claves(tmp_path):
    config_dir = _write_config(tmp_path)

    cfg = config.load_config(config_dir, {})

    assert cfg.provider_env_keys == {}
    assert cfg.ai_disabled is False


def test_ia_deshabilitada_conserva_la_marca(tmp_path):
    config_dir = _write_config(tmp_path)

    cfg = config.load_config(
        config_dir, {"LAREDACCION_AI_DISABLED": "1", "LAREDACCION_AI_KEY": "x"}
    )

    assert cfg.provider_env_keys == {"opencode_go": "x"}
    assert cfg.ai_disabled is True


# Criterio 7
def test_apply_overrides_mezcla_pesos_parciales_y_no_muta_el_original():
    original = config.Settings()

    cambiado = config.apply_overrides(
        original, {"cadence_min": 15, "weights": {"editorial": 0.7}}
    )

    assert cambiado.cadence_min == 15
    assert cambiado.weights.editorial == 0.7
    assert cambiado.weights.freshness == 0.4
    assert original == config.Settings()


# Criterio 8
@pytest.mark.parametrize(
    "overrides,mensaje",
    [
        ({"cadence_min": 2}, "cadence_min=2 fuera de rango 5..1440"),
        ({"cadence_min": 1441}, "cadence_min=1441 fuera de rango 5..1440"),
        ({"retention_days": 0}, "retention_days=0 fuera de rango 1..365"),
        ({"retention_days": 366}, "retention_days=366 fuera de rango 1..365"),
        ({"digest_hour": -1}, "digest_hour=-1 fuera de rango 0..23"),
        ({"digest_hour": 24}, "digest_hour=24 fuera de rango 0..23"),
        ({"feed_window_hours": 0}, "feed_window_hours=0 fuera de rango 1..168"),
        ({"feed_window_hours": 169}, "feed_window_hours=169 fuera de rango 1..168"),
        (
            {"opinion_window_hours": 0},
            "opinion_window_hours=0 fuera de rango 1..168",
        ),
        (
            {"opinion_window_hours": 169},
            "opinion_window_hours=169 fuera de rango 1..168",
        ),
        (
            {"opinion_per_source_max": 0},
            "opinion_per_source_max=0 fuera de rango 1..20",
        ),
        (
            {"opinion_per_source_max": 21},
            "opinion_per_source_max=21 fuera de rango 1..20",
        ),
        ({"author_fetch_max": -1}, "author_fetch_max=-1 fuera de rango 0..1000"),
        ({"author_fetch_max": 1001}, "author_fetch_max=1001 fuera de rango 0..1000"),
        (
            {"generic_image_min_articles": -1},
            "generic_image_min_articles=-1 fuera de rango 0..1000",
        ),
        (
            {"generic_image_min_articles": 1001},
            "generic_image_min_articles=1001 fuera de rango 0..1000",
        ),
        ({"foo": 1}, "Ajuste desconocido: foo"),
    ],
)
def test_apply_overrides_rechaza_ajustes_invalidos(overrides, mensaje):
    with pytest.raises(config.ConfigError, match=mensaje):
        config.apply_overrides(config.Settings(), overrides)


def test_apply_overrides_rechaza_pesos_negativos():
    with pytest.raises(config.ConfigError):
        config.apply_overrides(config.Settings(), {"weights": {"editorial": -0.1}})


def test_apply_overrides_rechaza_suma_de_pesos_cero():
    with pytest.raises(config.ConfigError):
        config.apply_overrides(
            config.Settings(),
            {"weights": {"editorial": 0.0, "freshness": 0.0}},
        )


# Criterio 9
def test_apply_overrides_con_settings_to_dict_es_idempotente():
    settings = config.apply_overrides(
        config.Settings(),
        {
            "cadence_min": 15,
            "weights": {"editorial": 0.6},
            "retention_days": 10,
            "digest_hour": 8,
            "feed_window_hours": 12,
            "author_fetch_max": 200,
            "generic_image_min_articles": 5,
        },
    )

    assert config.apply_overrides(settings, config.settings_to_dict(settings)) == settings
    assert set(config.settings_to_dict(settings)) == {
        "cadence_min",
        "weights",
        "retention_days",
        "digest_hour",
        "feed_window_hours",
        "opinion_window_hours",
        "opinion_per_source_max",
                "author_fetch_max",
                "generic_image_min_articles",
                "alerts_email",
                "x_post_digest",
                "x_post_weekly",
                "x_post_stories",
                "redaccion_segunda",
                "x_story_min_sources",
                "headline_min_sources",
                "headline_min_interval_min",
                "headline_regen_growth",
                "headline_max_per_cycle",
                "headline_batch_size",
                "headline_max_words",
                "public_api_rate_per_hour",
            }


# Criterio 10
def test_frontend_dir_es_none_si_la_carpeta_no_existe(tmp_path):
    config_dir = _write_config(tmp_path)

    cfg = config.load_config(config_dir, AI_KEY)

    assert cfg.frontend_dir is None


def test_frontend_dir_apunta_a_la_carpeta_hermana_si_existe(tmp_path):
    config_dir = _write_config(tmp_path)
    (tmp_path / "frontend").mkdir()

    cfg = config.load_config(config_dir, AI_KEY)

    assert cfg.frontend_dir == tmp_path / "frontend"


# Errores explícitos del contrato
def test_falta_sources_yaml_lanza_config_error(tmp_path):
    config_dir = tmp_path / "config"
    config_dir.mkdir()

    with pytest.raises(config.ConfigError, match="Falta config/sources.yaml en"):
        config.load_config(config_dir, AI_KEY)


def test_id_de_fuente_con_caracteres_no_validos_lanza_config_error(tmp_path):
    config_dir = _write_config(tmp_path, sources=SOURCE_ABC.replace("id: abc", "id: ABC"))

    with pytest.raises(config.ConfigError):
        config.load_config(config_dir, AI_KEY)


# Hallazgo 1: campos obligatorios de las fuentes
FUENTE_BASE = {
    "id": "abc",
    "name": "ABC",
    "category": "general",
    "home_url": "https://www.abc.es",
    "rss_urls": ["https://www.abc.es/rss/"],
}


@pytest.mark.parametrize("campo", ["id", "name", "category", "home_url"])
def test_fuente_sin_campo_obligatorio_lanza_config_error(tmp_path, campo):
    fuente = dict(FUENTE_BASE)
    del fuente[campo]
    sources = yaml.safe_dump({"sources": [fuente]})
    config_dir = _write_config(tmp_path, sources=sources)

    with pytest.raises(config.ConfigError, match=f"Fuente 1: falta '{campo}'"):
        config.load_config(config_dir, AI_KEY)


def test_fuente_que_no_es_mapa_lanza_config_error(tmp_path):
    config_dir = _write_config(tmp_path, sources=yaml.safe_dump({"sources": ["abc"]}))

    with pytest.raises(config.ConfigError, match="Fuente 1: falta 'id'"):
        config.load_config(config_dir, AI_KEY)


# Hallazgo 2: pesos con forma o tipos inválidos
@pytest.mark.parametrize("pesos", [5, {"editorial": "a"}])
def test_apply_overrides_rechaza_pesos_invalidos(pesos):
    with pytest.raises(config.ConfigError):
        config.apply_overrides(config.Settings(), {"weights": pesos})


# Hallazgo 3: profile_text ya no es un ajuste conocido
def test_apply_overrides_rechaza_profile_text_como_desconocido():
    with pytest.raises(config.ConfigError, match="profile_text"):
        config.apply_overrides(config.Settings(), {"profile_text": "x"})


# Hallazgo 4: tipos de ai/cluster y orden de umbrales
@pytest.mark.parametrize(
    "seccion,campo,valor",
    [
        ("ai", "embed_dims", '"muchos"'),
        ("cluster", "same_threshold", '"alta"'),
    ],
)
def test_settings_yaml_valida_tipos_de_secciones(tmp_path, seccion, campo, valor):
    if seccion == "ai":
        settings = f"ai:\n  {campo}: {valor}\n"
    else:
        settings = f"settings:\n  {seccion}:\n    {campo}: {valor}\n"
    config_dir = _write_config(tmp_path, settings=settings)

    with pytest.raises(config.ConfigError, match=f"{seccion}.{campo}"):
        config.load_config(config_dir, AI_KEY)


def test_cluster_rechaza_doubt_threshold_mayor_que_same_threshold(tmp_path):
    settings = (
        "settings:\n"
        "  cluster:\n"
        "    same_threshold: 0.5\n"
        "    doubt_threshold: 0.7\n"
    )
    config_dir = _write_config(tmp_path, settings=settings)

    with pytest.raises(config.ConfigError, match="doubt_threshold"):
        config.load_config(config_dir, AI_KEY)


@pytest.mark.parametrize("valor", [-0.1, 1.2])
def test_cluster_rechaza_min_coherence_fuera_de_rango(tmp_path, valor):
    settings = (
        "settings:\n"
        "  cluster:\n"
        f"    min_coherence: {valor}\n"
    )
    config_dir = _write_config(tmp_path, settings=settings)

    with pytest.raises(config.ConfigError, match="min_coherence"):
        config.load_config(config_dir, AI_KEY)


# Hallazgo 5: variables de entorno y claves desconocidas
def test_port_por_defecto_es_8098(tmp_path):
    cfg = config.load_config(_write_config(tmp_path), AI_KEY)

    assert cfg.port == 8098


def test_port_no_numerico_lanza_config_error(tmp_path):
    env = {**AI_KEY, "LAREDACCION_PORT": "abc"}

    with pytest.raises(config.ConfigError, match="LAREDACCION_PORT"):
        config.load_config(_write_config(tmp_path), env)


def test_data_dir_desde_entorno(tmp_path):
    datos = tmp_path / "datos"
    cfg = config.load_config(
        _write_config(tmp_path), {**AI_KEY, "LAREDACCION_DATA_DIR": str(datos)}
    )

    assert cfg.data_dir == datos


def test_frontend_dir_desde_entorno(tmp_path):
    frontend = tmp_path / "frontend_externo"
    frontend.mkdir()
    cfg = config.load_config(
        _write_config(tmp_path), {**AI_KEY, "LAREDACCION_FRONTEND_DIR": str(frontend)}
    )

    assert cfg.frontend_dir == frontend


def test_clave_desconocida_en_weights_lanza_config_error(tmp_path):
    settings = "settings:\n  weights:\n    foo: 0.1\n"
    config_dir = _write_config(tmp_path, settings=settings)

    with pytest.raises(config.ConfigError, match=r"weights\.foo"):
        config.load_config(config_dir, AI_KEY)


def test_clave_desconocida_en_ai_lanza_config_error(tmp_path):
    config_dir = _write_config(tmp_path, settings="ai:\n  foo: 1\n")

    with pytest.raises(config.ConfigError, match=r"ai\.foo"):
        config.load_config(config_dir, AI_KEY)



def test_author_fetch_max_por_defecto_y_editable(tmp_path):
    cfg = config.load_config(CONFIG_DIR, AI_KEY)

    assert cfg.settings.author_fetch_max == 150
    assert config.apply_overrides(
        cfg.settings, {"author_fetch_max": 0}
    ).author_fetch_max == 0


def test_generic_image_min_articles_por_defecto_y_editable(tmp_path):
    cfg = config.load_config(CONFIG_DIR, AI_KEY)

    assert cfg.settings.generic_image_min_articles == 3
    assert config.apply_overrides(
        cfg.settings, {"generic_image_min_articles": 0}
    ).generic_image_min_articles == 0


def test_fetch_por_defecto_y_desde_settings_yaml(tmp_path):
    cfg = config.load_config(CONFIG_DIR, AI_KEY)
    assert cfg.settings.fetch.max_bytes == 5 * 1024 * 1024
    assert cfg.settings.fetch.total_timeout_s == 30.0

    config_dir = _write_config(
        tmp_path,
        settings=(
            "settings:\n"
            "  fetch:\n"
            "    max_bytes: 1048576\n"
            "    total_timeout_s: 12.5\n"
            "ai: {}\n"
        ),
    )
    changed = config.load_config(config_dir, AI_KEY)
    assert changed.settings.fetch.max_bytes == 1024 * 1024
    assert changed.settings.fetch.total_timeout_s == 12.5


def test_opinion_settings_por_defecto_editables_y_serializados(tmp_path):
    cfg = config.load_config(CONFIG_DIR, AI_KEY)

    assert cfg.settings.opinion_window_hours == 48
    assert cfg.settings.opinion_per_source_max == 3
    assert config.settings_to_dict(cfg.settings)["opinion_window_hours"] == 48
    assert config.settings_to_dict(cfg.settings)["opinion_per_source_max"] == 3

    changed = config.apply_overrides(
        cfg.settings,
        {"opinion_window_hours": 24, "opinion_per_source_max": 5},
    )

    assert changed.opinion_window_hours == 24
    assert changed.opinion_per_source_max == 5


def test_claves_de_proveedores_desde_el_entorno(tmp_path):
    config_dir = _write_config(tmp_path)

    cfg = config.load_config(
        config_dir,
        {
            "LAREDACCION_AI_KEY": "go",
            "LAREDACCION_ANTHROPIC_KEY": "anthropic",
            "LAREDACCION_DEEPSEEK_KEY": "deepseek",
            "LAREDACCION_OPENROUTER_KEY": "openrouter",
        },
    )

    assert cfg.provider_env_keys == {
        "opencode_go": "go",
        "anthropic": "anthropic",
        "deepseek": "deepseek",
        "openrouter": "openrouter",
    }

    only_one = config.load_config(
        config_dir, {"LAREDACCION_DEEPSEEK_KEY": "d"}
    )
    assert only_one.provider_env_keys == {"deepseek": "d"}


def test_precios_solo_en_settings_y_hora_punta_por_defecto(tmp_path):
    config_dir = _write_config(tmp_path)

    sin_tabla = config.load_config(config_dir, AI_KEY)

    assert sin_tabla.ai.prices == {}
    assert sin_tabla.ai.deepseek_peak == {
        "factor": 2,
        "weekdays": [0, 1, 2, 3, 4],
        "hours_utc": [[1, 4], [6, 10]],
    }

    con_tabla = config.load_config(CONFIG_DIR, AI_KEY)

    assert con_tabla.ai.prices["deepseek"]["deepseek-flash"] == {
        "input": 0.15,
        "cache_read": 0.003,
        "output": 0.6,
    }
    assert con_tabla.ai.prices["anthropic"]["claude-sonnet-5-5"] == {
        "input": 2,
        "output": 10,
    }


def test_snapshot_por_defecto_y_desde_yaml(tmp_path):
    cfg = config.load_config(CONFIG_DIR, AI_KEY)
    assert cfg.settings.snapshot_hours == (2, 8, 14, 20)
    assert cfg.settings.snapshot_grace_min == 90
    assert cfg.settings.snapshot_limit == 60
    assert "snapshot_hours" not in config.settings_to_dict(cfg.settings)

    settings = (
        "settings:\n"
        "  snapshot_hours: [6, 18]\n"
        "  snapshot_grace_min: 30\n"
        "  snapshot_limit: 20\n"
    )
    changed = config.load_config(_write_config(tmp_path, settings=settings), AI_KEY)
    assert changed.settings.snapshot_hours == (6, 18)
    assert changed.settings.snapshot_grace_min == 30
    assert changed.settings.snapshot_limit == 20


@pytest.mark.parametrize(
    "settings,mensaje",
    [
        ("settings:\n  snapshot_hours: [24]\n", "snapshot_hours"),
        ("settings:\n  snapshot_hours: [8, 8]\n", "repetidas"),
        ("settings:\n  snapshot_grace_min: 0\n", "snapshot_grace_min"),
        ("settings:\n  snapshot_grace_min: 1441\n", "snapshot_grace_min"),
        ("settings:\n  snapshot_limit: 0\n", "snapshot_limit"),
        ("settings:\n  snapshot_limit: 201\n", "snapshot_limit"),
    ],
)
def test_snapshot_rechaza_valores_invalidos(tmp_path, settings, mensaje):
    with pytest.raises(config.ConfigError, match=mensaje):
        config.load_config(_write_config(tmp_path, settings=settings), AI_KEY)


def test_snapshot_no_se_configura_desde_la_api():
    with pytest.raises(config.ConfigError, match="Ajuste desconocido"):
        config.apply_overrides(
            config.Settings(), {"snapshot_hours": [2, 8]}
        )


def test_collection_disabled_por_variable(tmp_path):
    """La recogida está encendida por defecto y se apaga con LAREDACCION_COLLECTION_DISABLED=1."""
    config_dir = _write_config(tmp_path)
    assert config.load_config(config_dir, {}).collection_disabled is False
    apagada = config.load_config(config_dir, {"LAREDACCION_COLLECTION_DISABLED": "1"})
    assert apagada.collection_disabled is True


def test_los_informes_en_x_se_activan_y_validan():
    settings = config.apply_overrides(
        config.Settings(), {"x_post_digest": True, "x_post_weekly": True}
    )

    assert settings.x_post_digest is True
    assert settings.x_post_weekly is True
    assert config.settings_to_dict(settings)["x_post_digest"] is True

    with pytest.raises(config.ConfigError):
        config.apply_overrides(
            config.Settings(), {"x_post_digest": "sí"}
        )


def test_la_redaccion_de_la_segunda_portada_se_apaga():
    defaults = config.Settings()
    assert defaults.redaccion_segunda is True
    assert defaults.redaccion_top == 80

    settings = config.apply_overrides(defaults, {"redaccion_segunda": False})
    assert settings.redaccion_top == 40
    assert config.override_role("redaccion_segunda") == "admin"
    assert config.settings_to_dict(settings)["redaccion_segunda"] is False

    with pytest.raises(config.ConfigError, match="redaccion_segunda"):
        config.apply_overrides(defaults, {"redaccion_segunda": "no"})


def test_las_noticias_en_x_se_activan_y_validan():
    defaults = config.Settings()
    assert defaults.x_post_stories is False
    assert defaults.x_story_min_sources == 1

    settings = config.apply_overrides(
        defaults,
        {"x_post_stories": True, "x_story_min_sources": 12},
    )
    assert settings.x_post_stories is True
    assert settings.x_story_min_sources == 12
    assert config.override_role("x_post_stories") == "admin"
    assert config.override_role("x_story_min_sources") == "admin"
    serialized = config.settings_to_dict(settings)
    assert serialized["x_post_stories"] is True
    assert serialized["x_story_min_sources"] == 12

    for value in (1, 100):
        assert (
            config.apply_overrides(
                defaults, {"x_story_min_sources": value}
            ).x_story_min_sources
            == value
        )
    for value in (0, 101):
        with pytest.raises(config.ConfigError, match="x_story_min_sources"):
            config.apply_overrides(
                defaults, {"x_story_min_sources": value}
            )
    with pytest.raises(config.ConfigError):
        config.apply_overrides(
            defaults, {"x_post_stories": "sí"}
        )


def test_editorial_pages_del_repositorio():
    cfg = config.load_config(CONFIG_DIR, AI_KEY)
    editorial = cfg.editorial_pages

    assert editorial.interval_min == 60
    assert editorial.max_age_days == 7
    pages = {page.source_id: page for page in editorial.pages}
    assert set(pages) == {
        "elmundo",
        "elespanol",
        "eldebate",
        "lavanguardia",
        "larazon",
        "expansion",
        "cope",
        "okdiario",
        "libertaddigital",
    }
    assert pages["elmundo"].url == "https://www.elmundo.es/opinion/editorial.html"
    assert pages["elespanol"].url == "https://www.elespanol.com/opinion/editoriales/"
    assert pages["eldebate"].url == "https://www.eldebate.com/opinion/editoriales/"
    assert pages["lavanguardia"].url == "https://www.lavanguardia.com/opinion/editorial"
    assert pages["larazon"].url == "https://www.larazon.es/editoriales/"
    assert pages["expansion"].url == "https://www.expansion.com/opinion/editorial.html"
    assert pages["expansion"].all_editorial is True
    assert sum(1 for page in editorial.pages if page.all_editorial) == 1
    assert pages["cope"].url == "https://www.cope.es/actualidad/linea-editorial"
    assert pages["okdiario"].url == "https://okdiario.com/opinion/editoriales/feed"
    assert pages["okdiario"].kind == "rss"
    assert all(
        page.kind == "html"
        for source_id, page in pages.items()
        if source_id != "okdiario"
    )
    assert pages["libertaddigital"].url == "https://www.libertaddigital.com/autores/editorial/"


def test_editorial_pages_ausente_o_lista_vacia_no_lee_paginas(tmp_path):
    ausente = config.load_config(_write_config(tmp_path), AI_KEY)
    assert ausente.editorial_pages.pages == ()
    assert ausente.editorial_pages.interval_min == 60
    assert ausente.editorial_pages.max_age_days == 7

    (tmp_path / "vacia").mkdir()
    vacia_dir = _write_config(
        tmp_path / "vacia",
        settings="editorial_pages:\n  interval_min: 15\n  max_age_days: 3\n  pages: []\n",
    )
    vacia = config.load_config(vacia_dir, AI_KEY)
    assert vacia.editorial_pages.pages == ()
    assert vacia.editorial_pages.interval_min == 15
    assert vacia.editorial_pages.max_age_days == 3


def _editorial_settings(entries):
    return "editorial_pages:\n  pages:\n" + "".join(f"    - {entry}\n" for entry in entries)


def test_editorial_pages_valida_campos(tmp_path):
    (tmp_path / "good").mkdir()
    good = _write_config(
        tmp_path / "good",
        settings=_editorial_settings(
            [
                "{source_id: elmundo, url: \"https://www.elmundo.es/opinion/editorial.html\"}",
                "{source_id: okdiario, url: \"https://okdiario.com/feed\", kind: rss, all_editorial: true}",
            ]
        ),
    )
    cfg = config.load_config(good, AI_KEY)
    assert [page.source_id for page in cfg.editorial_pages.pages] == [
        "elmundo",
        "okdiario",
    ]
    assert cfg.editorial_pages.pages[0].kind == "html"
    assert cfg.editorial_pages.pages[0].all_editorial is False
    assert cfg.editorial_pages.pages[1].kind == "rss"
    assert cfg.editorial_pages.pages[1].all_editorial is True


@pytest.mark.parametrize(
    "entries,patron",
    [
        (
            [
                "{source_id: \"\", url: \"https://a.example/p\"}",
            ],
            "source_id",
        ),
        (
            [
                "{source_id: elmundo, url: \"https://a.example/p\"}",
                "{source_id: elmundo, url: \"https://b.example/p\"}",
            ],
            "repetido",
        ),
        (
            ["{source_id: elmundo, url: \"ftp://a.example/p\"}"],
            "url",
        ),
        (
            ["{source_id: elmundo, url: \"/opinion/editorial\"}"],
            "url",
        ),
        (
            ["{source_id: elmundo, url: \"https://a.example/p\", kind: xml}"],
            "kind",
        ),
    ],
)
def test_editorial_pages_rechaza_paginas_invalidas(tmp_path, entries, patron):
    (tmp_path / "mal").mkdir()
    config_dir = _write_config(
        tmp_path / "mal", settings=_editorial_settings(entries)
    )
    with pytest.raises(config.ConfigError, match=patron):
        config.load_config(config_dir, AI_KEY)


@pytest.mark.parametrize(
    "extra,patron",
    [
        ("interval_min: 9", "interval_min"),
        ("interval_min: 1441", "interval_min"),
        ("max_age_days: 0", "max_age_days"),
        ("max_age_days: 31", "max_age_days"),
    ],
)
def test_editorial_pages_valida_rangos(tmp_path, extra, patron):
    (tmp_path / "rango").mkdir()
    config_dir = _write_config(
        tmp_path / "rango",
        settings=f"editorial_pages:\n  {extra}\n  pages: []\n",
    )
    with pytest.raises(config.ConfigError, match=patron):
        config.load_config(config_dir, AI_KEY)
