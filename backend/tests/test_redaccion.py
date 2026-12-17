"""Pruebas de la redacción propia multi-fuente y su extracción."""

from pathlib import Path
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass, replace

import numpy as np
import pytest

from laredaccion import models, ranker, redaccion, serialize, storage
from laredaccion.config import RedaccionParams, Settings
from laredaccion.estilete.extractor import extract_html

UTC = timezone.utc
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
FIXTURES = Path(__file__).parent / "fixtures" / "articulos"


def _unit(x, y=0.0):
    v = np.asarray([x, y], dtype=np.float32)
    return v / np.linalg.norm(v)


def _source(source_id="euno", name="El Uno"):
    return models.SourceDef(
        id=source_id, name=name, category="general",
        home_url=f"https://{source_id}.example",
        rss_urls=(f"https://{source_id}.example/rss",),
        scrape_home=False, selector=None,
    )


def _insert(conn, entries, now=NOW, source_id="euno"):
    items = tuple(
        models.RawItem(
            source_id=source_id, url=f"https://{source_id}.example/{slug}",
            title=title, summary=None, section=None, image=None,
            published_at=None, position=None, heading_level=None,
        )
        for slug, _vec, title in entries
    )
    ids = storage.record_fetch(
        conn, source_id, models.FetchOutcome(ok=True, error=None, items=items), now
    )
    storage.save_enrichment(
        conn,
        [
            models.Enrichment(
                article_id=aid, topic="sociedad", subtopic=None, entities=(),
                kind="noticia", scope="espana",
                embedding=np.asarray(vec, dtype=np.float32),
            )
            for aid, (_s, vec, _t) in zip(ids, entries)
        ],
    )
    return storage.articles_by_ids(conn, ids)


@dataclass
class FakeAI:
    response: dict
    ready: bool = True
    chat_model: str = "modelo-prueba"
    calls: list = None

    def __post_init__(self):
        if self.calls is None:
            self.calls = []

    def chat_json(self, kind, system, user, max_tokens=8000):
        self.calls.append({"kind": kind, "system": system, "user": user})
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def _settings(**kwargs):
    params = RedaccionParams(
        activada=True,
        min_intervalo_min=0,
        max_chars_fuente=8000,
        max_chars_total=30000,
    )
    return Settings(redaccion=replace(params, **kwargs))


@pytest.fixture
def conn(tmp_path):
    connection = storage.connect(tmp_path / "datos" / "laredaccion.sqlite")
    storage.sync_sources(connection, [_source(), _source("edos", "El Dos"), _source("etres", "El Tres")])
    yield connection
    connection.close()


def _story_with_two(conn):
    first = _insert(
        conn, [("a", _unit(1.0), "Titular de portada uno")], source_id="euno"
    )[0]
    second = _insert(
        conn,
        [("b", _unit(0.99, 0.14), "Titular de portada dos")],
        source_id="edos",
    )[0]
    story_id = storage.create_story(conn, first)
    storage.assign_story(conn, second.id, story_id)
    return story_id, [first, second]


def _fake_output(headline="El Gobierno presenta medidas sobre la vivienda y el alquiler"):
    return {
        "headline": headline,
        "standfirst": "El Ejecutivo anuncia un plan con medidas para el acceso a la vivienda y el control del alquiler.",
        "paragraphs": [
            "Las medidas incluyen cambios en la normativa y nuevos programas de ayuda.",
            "La oposición critica el anuncio y pide más concreción.",
        ],
    }


def _fetch_ok():
    calls = []
    html_a = (FIXTURES / "theobjective.html").read_text(encoding="utf-8")
    html_b = (FIXTURES / "okdiario.html").read_text(encoding="utf-8")

    def fetch(article):
        calls.append(article.id)
        return (html_a if article.url.endswith("/a") else html_b), None

    return fetch, calls


def test_extraer_articulo_del_html_real():
    html = (FIXTURES / "abc.html").read_text(encoding="utf-8")
    article = extract_html(html, "https://www.abc.es/ejemplo", medium="ABC")
    assert article.kind in ("noticia", "directo")
    assert article.headline
    assert article.blocks


def test_process_pending_genera_una_redaccion_y_la_cachea(conn):
    story_id, _articles = _story_with_two(conn)
    ai = FakeAI(_fake_output())
    fetch, calls = _fetch_ok()

    stats = redaccion.process_pending(conn, ai, _settings(), NOW, fetch)

    assert stats.generated == 1
    assert stats.extracted == 2
    assert len(calls) == 2
    assert len(ai.calls) == 1
    assert ai.calls[0]["kind"] == "redaccion"
    assert "El Gobierno presenta" in ai.calls[0]["user"] or "[A]" in ai.calls[0]["user"]
    saved = storage.story_redaction(conn, story_id)
    assert saved.state == "lista"
    assert saved.headline == "El Gobierno presenta medidas sobre la vivienda y el alquiler"
    assert saved.standfirst.startswith("El Ejecutivo anuncia")
    assert len(saved.paragraphs) == 2
    assert saved.prompt_hash == redaccion.prompt_fingerprint()
    assert [source.source_name for source in saved.sources] == [
        "El Uno",
        "El Dos",
    ]
    assert storage.article_text(conn, _articles[0].id).blocks
    assert storage.article_text(conn, _articles[1].id).blocks

    again = redaccion.process_pending(
        conn, FakeAI(_fake_output()), _settings(), NOW + timedelta(minutes=1), fetch
    )
    assert again.generated == 0
    assert len(calls) == 2


def test_fidelidad_rechaza_cifra_inventada_y_mantiene_fallback(conn):
    story_id, _articles = _story_with_two(conn)
    bad = _fake_output("El Gobierno presenta 999 medidas sobre la vivienda")
    ai = FakeAI(bad)

    stats = redaccion.process_pending(conn, ai, _settings(), NOW, _fetch_ok()[0])

    assert stats.generated == 0
    assert stats.failed == 1
    saved = storage.story_redaction(conn, story_id)
    assert saved.state == "fallida"
    assert "Fidelidad" in saved.error
    assert any("cifra_ausente" in item for item in saved.warnings)


def test_sin_fuentes_extraibles_marca_fallida_y_no_gasta_ia(conn):
    story_id, _articles = _story_with_two(conn)
    ai = FakeAI(_fake_output())

    def fail(_article):
        return None, "HTTP 403"

    stats = redaccion.process_pending(conn, ai, _settings(), NOW, fail)

    assert stats.generated == 0
    assert stats.failed == 1
    assert ai.calls == []
    saved = storage.story_redaction(conn, story_id)
    assert saved.state == "fallida"
    assert "Sin fuentes con texto completo" in saved.error


def test_generacion_de_una_sola_fuente_permitida(conn):
    articles = _insert(conn, [("a", _unit(1.0), "Titular uno")])
    story_id = storage.create_story(conn, articles[0])
    ai = FakeAI(_fake_output())

    stats = redaccion.process_pending(conn, ai, _settings(), NOW, _fetch_ok()[0])

    assert stats.generated == 1
    assert storage.story_redaction(conn, story_id).state == "lista"


def test_la_redaccion_aparece_en_el_story_serializado(conn):
    story_id, _articles = _story_with_two(conn)
    redaccion.process_pending(conn, FakeAI(_fake_output()), _settings(), NOW, _fetch_ok()[0])
    ranked = ranker.build_feed(conn, _settings(), "general", NOW, 10, 0)
    item = next(entry for entry in ranked if entry.bundle.id == story_id)
    payload = serialize.story(
        item,
        set(),
        _settings(),
        redactions=storage.story_redactions(conn, [story_id]),
    )
    assert payload["redaccion"]["headline"] == (
        "El Gobierno presenta medidas sobre la vivienda y el alquiler"
    )
    assert payload["redaccion"]["paragraphs"]
    assert [source["name"] for source in payload["redaccion"]["sources"]] == [
        "El Uno",
        "El Dos",
    ]


def test_nueva_fuente_invalida_la_redaccion_y_regenera(conn):
    story_id, _articles = _story_with_two(conn)
    settings = _settings(max_por_ciclo=2)
    ai = FakeAI(_fake_output())
    fetch, calls = _fetch_ok()
    redaccion.process_pending(conn, ai, settings, NOW, fetch)
    assert len(ai.calls) == 1

    third = _insert(
        conn,
        [("c", _unit(0.98, 0.2), "Titular de portada tres")],
        source_id="etres",
    )[0]
    storage.assign_story(conn, third.id, story_id)
    second_ai = FakeAI(
        _fake_output("El Gobierno amplía las medidas sobre vivienda y alquiler")
    )
    stats = redaccion.process_pending(
        conn, second_ai, settings, NOW + timedelta(minutes=1), fetch
    )
    assert stats.generated == 1
    assert len(second_ai.calls) == 1
    saved = storage.story_redaction(conn, story_id)
    assert saved.headline == "El Gobierno amplía las medidas sobre vivienda y alquiler"
    assert len(calls) == 3


def test_respeta_el_tope_de_portada(conn):
    first = _insert(conn, [("a", _unit(1.0), "Titular uno")], source_id="euno")[0]
    story_one = storage.create_story(conn, first)
    second = _insert(
        conn, [("b", _unit(0.0, 1.0), "Titular dos")], source_id="euno"
    )[0]
    story_two = storage.create_story(conn, second)
    settings = _settings(portada_top=1)
    ai = FakeAI(_fake_output())

    stats = redaccion.process_pending(conn, ai, settings, NOW, _fetch_ok()[0])

    assert stats.generated == 1
    redactions = storage.story_redactions(conn, [story_one, story_two])
    assert len(redactions) == 1
    assert next(iter(redactions.values())).state == "lista"



def test_crecimiento_menor_del_30_por_ciento_no_regenera_y_el_cambio_de_lider_si(
    conn,
):
    storage.sync_sources(
        conn,
        [
            _source("ecuatro", "El Cuatro"),
            _source("ecinco", "El Cinco"),
        ],
    )
    first_articles = []
    for index, source_id in enumerate(("euno", "edos", "etres", "ecuatro")):
        article = _insert(
            conn,
            [("a", _unit(1.0 - index * 0.01, index * 0.01), f"Titular {index}")],
            source_id=source_id,
        )[0]
        first_articles.append(article)
    story_id = storage.create_story(conn, first_articles[0])
    for article in first_articles[1:]:
        storage.assign_story(conn, article.id, story_id)
    settings = _settings()
    ai = FakeAI(_fake_output())
    fetch, calls = _fetch_ok()
    assert redaccion.process_pending(conn, ai, settings, NOW, fetch).generated == 1
    assert len(ai.calls) == 1
    saved_initial = storage.story_redaction(conn, story_id)
    assert saved_initial.source_count == 4
    assert saved_initial.lead_source_id == "euno"

    fifth = _insert(
        conn,
        [("e", _unit(0.8, 0.5), "Titular cinco")],
        source_id="ecinco",
    )[0]
    storage.assign_story(conn, fifth.id, story_id)
    later = NOW + timedelta(minutes=1)
    second_ai = FakeAI(_fake_output("Titular alternativo"))
    stats = redaccion.process_pending(conn, second_ai, settings, later, fetch)
    # 4 -> 5 fuentes es +25 %, por debajo del 30 %: no se vuelve a redactar.
    assert stats.generated == 0
    assert len(second_ai.calls) == 0
    saved = storage.story_redaction(conn, story_id)
    assert saved.source_count == 4
    assert saved.headline == saved_initial.headline

    # Un cambio de fuente principal (la quinta pasa a abrir la historia) sí
    # invalida la redacción aunque el número de fuentes no cambie.
    earlier = (NOW - timedelta(minutes=10)).isoformat()
    conn.execute(
        "UPDATE articles SET first_seen = ? WHERE id = ?",
        (earlier, fifth.id),
    )
    conn.commit()
    third_ai = FakeAI(_fake_output("Titular con nueva fuente principal"))
    stats = redaccion.process_pending(
        conn, third_ai, settings, NOW + timedelta(minutes=2), fetch
    )
    assert stats.generated == 1
    assert len(third_ai.calls) == 1
    saved = storage.story_redaction(conn, story_id)
    assert saved.source_count == 5
    assert saved.lead_source_id == "ecinco"


def test_una_fuente_fallida_no_bloquea_el_turno_de_otras_historias(conn):
    storage.sync_sources(conn, [_source("etres", "El Tres")])
    first = _insert(
        conn, [("a", _unit(1.0), "Titular de portada uno")], source_id="euno"
    )[0]
    second = _insert(
        conn, [("b", _unit(0.99, 0.14), "Titular de portada dos")], source_id="edos"
    )[0]
    story_one = storage.create_story(conn, first)
    storage.assign_story(conn, second.id, story_one)
    third = _insert(
        conn, [("c", _unit(0.0, 1.0), "Titular de otra historia")], source_id="etres"
    )[0]
    story_two = storage.create_story(conn, third)
    html_ok = (FIXTURES / "theobjective.html").read_text(encoding="utf-8")
    html_other = (FIXTURES / "okdiario.html").read_text(encoding="utf-8")
    calls = []

    def fetch(article):
        calls.append(article.url)
        if "/b" in article.url:
            return None, "HTTP 403"
        return (html_other if "/c" in article.url else html_ok), None

    settings = _settings(max_por_ciclo=1, min_intervalo_min=60)
    ai = FakeAI(_fake_output())
    stats = redaccion.process_pending(conn, ai, settings, NOW, fetch)
    assert stats.generated == 1
    assert storage.story_redaction(conn, story_one).state == "lista"
    assert storage.story_redaction(conn, story_two) is None

    later = NOW + timedelta(hours=2)
    calls_before = len(calls)
    stats = redaccion.process_pending(
        conn, FakeAI(_fake_output("Titular de la tercera historia")), settings, later, fetch
    )
    assert stats.generated == 1
    assert storage.story_redaction(conn, story_two).state == "lista"
    assert len(calls) > calls_before


def test_muro_de_pago_se_registra_como_error_explicito(conn):
    story_id, articles = _story_with_two(conn)
    html_abc = (FIXTURES / "abc.html").read_text(encoding="utf-8")
    ai = FakeAI(_fake_output())

    stats = redaccion.process_pending(
        conn, ai, _settings(), NOW, lambda _article: (html_abc, None)
    )

    assert stats.generated == 0
    assert stats.failed == 1
    assert ai.calls == []
    saved = storage.story_redaction(conn, story_id)
    assert saved.state == "fallida"
    assert saved.error.startswith("Sin fuentes")
    text = storage.article_text(conn, articles[0].id)
    assert text.error == "muro_de_pago"
    assert "muro_de_pago" in text.warnings


def test_verificacion_opcional_apagada_por_defecto_y_activa_si_se_pide(conn):
    story_id, _articles = _story_with_two(conn)
    assert _settings().redaccion.verificar is False

    class SequenceAI:
        ready = True
        chat_model = "modelo-prueba"

        def __init__(self, responses):
            self.responses = list(responses)
            self.calls = []

        def chat_json(self, kind, system, user, max_tokens=8000):
            self.calls.append(kind)
            return self.responses.pop(0)

    ai = SequenceAI(
        [
            _fake_output(),
            {
                "summary": "La redacción se sostiene salvo un matiz.",
                "findings": [
                    {
                        "location": "headline",
                        "sentence": "El Gobierno presenta medidas sobre la vivienda y el alquiler",
                        "problem": "matiz",
                        "severity": "media",
                        "explanation": "La fuente lo atribuye a una propuesta.",
                    }
                ],
            },
        ]
    )
    settings = _settings(verificar=True)
    stats = redaccion.process_pending(
        conn, ai, settings, NOW, _fetch_ok()[0]
    )

    assert stats.generated == 1
    assert ai.calls == ["redaccion", "redaccion_verificacion"]
    saved = storage.story_redaction(conn, story_id)
    assert saved.state == "lista"
    assert any(
        warning.startswith("verificacion:media:matiz:")
        for warning in saved.warnings
    )


def test_fidelidad_acepta_cifra_del_nombre_del_medio_en_la_atribucion(conn):
    storage.sync_sources(conn, [_source("veinte", "20minutos")])
    article = _insert(
        conn,
        [("a", _unit(1.0), "Titular de portada")],
        source_id="veinte",
    )[0]
    story_id = storage.create_story(conn, article)
    ai = FakeAI(
        {
            "headline": "Según 20minutos, el Gobierno anuncia medidas sobre la vivienda",
            "standfirst": "El Ejecutivo presenta un plan con medidas para el acceso a la vivienda y el control del alquiler.",
            "paragraphs": [
                "Las medidas incluyen cambios en la normativa y nuevos programas de ayuda.",
            ],
        }
    )
    stats = redaccion.process_pending(
        conn, ai, _settings(), NOW, lambda _article: ((FIXTURES / "theobjective.html").read_text(encoding="utf-8"), None)
    )
    assert stats.generated == 1
    assert stats.failed == 0
    assert storage.story_redaction(conn, story_id).state == "lista"


def test_redaccion_antigua_completa_sus_fuentes_sin_volver_a_redactar(conn):
    story_id, _articles = _story_with_two(conn)
    ai = FakeAI(_fake_output())
    fetch, _calls = _fetch_ok()
    redaccion.process_pending(conn, ai, _settings(), NOW, fetch)
    conn.execute(
        "UPDATE story_redactions SET sources_json = '[]' WHERE story_id = ?",
        (story_id,),
    )
    conn.commit()
    assert storage.story_redaction(conn, story_id).sources == ()

    other_ai = FakeAI(_fake_output("No debería usarse"))
    stats = redaccion.process_pending(
        conn, other_ai, _settings(), NOW + timedelta(minutes=1), fetch
    )

    assert stats.generated == 0
    assert other_ai.calls == []
    saved = storage.story_redaction(conn, story_id)
    assert [source.source_name for source in saved.sources] == [
        "El Uno",
        "El Dos",
    ]
    assert saved.headline == "El Gobierno presenta medidas sobre la vivienda y el alquiler"


def test_extrae_hasta_cinco_fuentes_aunque_falle_una_anterior(conn):
    ids = ("euno", "edos", "etres", "ecuatro", "ecinco", "eseis")
    storage.sync_sources(
        conn, [_source(source_id, f"El {source_id}") for source_id in ids]
    )
    articles = []
    for index, source_id in enumerate(ids):
        articles.append(
            _insert(
                conn,
                [("a", _unit(1.0 - index * 0.01, index * 0.01), f"Titular {index}")],
                source_id=source_id,
            )[0]
        )
    story_id = storage.create_story(conn, articles[0])
    for article in articles[1:]:
        storage.assign_story(conn, article.id, story_id)
    html = (FIXTURES / "theobjective.html").read_text(encoding="utf-8")
    ai = FakeAI(_fake_output())

    def fetch(article):
        if article.source_id == "euno":
            return None, "HTTP 403"
        return html, None

    stats = redaccion.process_pending(conn, ai, _settings(), NOW, fetch)

    assert stats.generated == 1
    saved = storage.story_redaction(conn, story_id)
    assert saved.source_count == 5
    assert [source.source_id for source in saved.sources] == [
        "edos",
        "etres",
        "ecuatro",
        "ecinco",
        "eseis",
    ]
