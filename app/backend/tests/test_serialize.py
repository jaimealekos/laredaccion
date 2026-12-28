"""Pruebas de la serialización de imágenes para la API."""

from laredaccion import serialize


def test_imagen_http_se_reescribe_a_https():
    assert serialize.served_image("http://img.example/a.jpg", set()) == (
        "https://img.example/a.jpg"
    )


def test_imagen_https_se_conserva():
    assert serialize.served_image("https://img.example/a.jpg", set()) == (
        "https://img.example/a.jpg"
    )


def test_imagen_generica_o_no_http_es_nula():
    generica = "https://img.example/generica.png"
    assert serialize.served_image(generica, {generica}) is None
    assert serialize.served_image("/files/default.jpg", set()) is None
    assert serialize.served_image(None, set()) is None


from datetime import datetime, timezone

from laredaccion import models

UTC = timezone.utc
NOW = datetime(2026, 12, 13, 10, 0, tzinfo=UTC)


def _article(article_id, source_id, title="Titular", first_seen=NOW):
    return models.Article(
        id=article_id,
        source_id=source_id,
        url=f"https://{source_id}.example/{article_id}",
        title=title,
        summary=None,
        section=None,
        image=None,
        published_at=None,
        first_seen=first_seen,
        last_seen=first_seen,
        topic=None,
        subtopic=None,
        entities=(),
        kind=None,
        scope=None,
        embedding=None,
        story_id=1,
    )


def test_article_marca_titular_cambiado_y_sus_versiones():
    article = _article(1, "uno", title="Titular nuevo")
    versions = [
        {"title": "Titular viejo", "seen_at": NOW},
        {"title": "Titular nuevo", "seen_at": NOW},
    ]

    payload = serialize.article(
        article,
        "Uno",
        None,
        set(),
        versions=versions,
        source_first_seen=NOW,
        ideology="centro",
    )

    assert payload["title_changed"] is True
    assert payload["title_versions"] == [
        {"title": "Titular viejo", "seen_at": NOW.isoformat()},
        {"title": "Titular nuevo", "seen_at": NOW.isoformat()},
    ]
    assert payload["source_first_seen"] == NOW.isoformat()
    assert payload["ideology"] == "centro"


def test_article_sin_cambio_no_incluye_versiones():
    payload = serialize.article(
        _article(1, "uno"),
        "Uno",
        None,
        set(),
        versions=[{"title": "Titular", "seen_at": NOW}],
    )

    assert payload["title_changed"] is False
    assert "title_versions" not in payload


def _source_row(source_id, ideology, category="general", enabled=True, removed=False):
    return models.SourceRow(
        id=source_id,
        name=source_id.title(),
        category=category,
        home_url=f"https://{source_id}.example",
        rss_urls=(),
        scrape_home=True,
        selector=None,
        enabled=enabled,
        cadence_min=None,
        ideology=ideology,
        removed=removed,
    )


def test_coverage_agrupa_presentes_y_ausentes_en_orden():
    bundle = models.StoryBundle(
        id=1,
        title="Historia",
        first_seen=NOW,
        updated_at=NOW,
        articles=(_article(1, "uno"), _article(2, "dos")),
        appearances=(),
        source_names={"uno": "Uno", "dos": "Dos"},
    )
    sources = [
        _source_row("uno", "izquierda"),
        _source_row("dos", "derecha"),
        _source_row("tres", "centroderecha"),
        _source_row("cuatro", None),
        _source_row("cinco", "derecha", enabled=False),
        _source_row("seis", "izquierda", category="deportes"),
    ]

    coverage = serialize.coverage(bundle, sources, "general")

    assert [line["ideology"] for line in coverage] == [
        "izquierda",
        "centroderecha",
        "derecha",
        None,
    ]
    assert coverage[0]["present"] == [
        {"source_id": "uno", "source_name": "Uno"}
    ]
    assert coverage[1]["absent"] == [
        {"source_id": "tres", "source_name": "Tres"}
    ]
    assert coverage[2]["present"] == [
        {"source_id": "dos", "source_name": "Dos"}
    ]
    assert coverage[3]["label"] == "Sin asignar"
    assert coverage[3]["absent"] == [
        {"source_id": "cuatro", "source_name": "Cuatro"}
    ]


def test_el_orden_temporal_se_calcula_con_los_medios_excluidos_por_el_lector():
    from datetime import timedelta

    from laredaccion import ranker
    from laredaccion.config import Settings

    bundle = models.StoryBundle(
        id=1,
        title="Historia",
        first_seen=NOW,
        updated_at=NOW,
        articles=(
            _article(1, "uno", first_seen=NOW),
            _article(2, "dos", first_seen=NOW + timedelta(minutes=30)),
            _article(3, "tres", first_seen=NOW + timedelta(minutes=60)),
            _article(4, "cuatro", first_seen=NOW + timedelta(minutes=90)),
        ),
        appearances=(),
        source_names={"uno": "Uno", "dos": "Dos", "tres": "Tres", "cuatro": "Cuatro"},
    )
    filtered = ranker._without_excluded(bundle, frozenset({"uno"}))

    payload = serialize.story(
        models.RankedStory(bundle=filtered, score=1.0, explanation=()),
        set(),
        Settings(),
    )

    assert "exclusive" not in payload
    assert [a["source_id"] for a in payload["articles"]] == ["dos", "tres", "cuatro"]


def test_feed_bundle_deja_un_articulo_por_medio_y_conserva_apariencias():
    from laredaccion import serialize

    first_a = _article(1, "a", first_seen=NOW)
    second_a = _article(2, "a", first_seen=NOW)
    first_b = _article(3, "b", first_seen=NOW)
    bundle = models.StoryBundle(
        id=9,
        title="Historia",
        first_seen=NOW,
        updated_at=NOW,
        articles=(first_a, first_b, second_a),
        appearances=(
            models.Appearance(article_id=1, source_id="a", position=0, heading_level=1),
            models.Appearance(article_id=3, source_id="b", position=1, heading_level=1),
            models.Appearance(article_id=2, source_id="a", position=2, heading_level=1),
        ),
        source_names={"a": "Alfa", "b": "Beta"},
    )

    trimmed = serialize.feed_bundle(bundle)

    assert [article.id for article in trimmed.articles] == [1, 3]
    assert [appearance.article_id for appearance in trimmed.appearances] == [1, 3]
    assert serialize.feed_bundle(trimmed) is trimmed
    payload = serialize.story(
        models.RankedStory(bundle=trimmed, score=1.0, explanation=()), set()
    )
    assert payload["n_sources"] == 2
    assert [article["source_id"] for article in payload["articles"]] == ["a", "b"]
