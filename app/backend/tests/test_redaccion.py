"""Pruebas de la redacción propia multi-fuente y su extracción."""

from pathlib import Path
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass, replace

import numpy as np
import pytest

from laredaccion import models, ranker, redaccion, serialize, storage
from laredaccion.ai_client import AIError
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
        now=NOW + timedelta(seconds=30),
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
    assert [call["kind"] for call in second_ai.calls] == [
        "redaccion",
        "giro",
    ]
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



def _story_of(conn, source_ids):
    """Historia con un artículo por medio, todos vistos en NOW."""
    storage.sync_sources(conn, [_source(sid, sid) for sid in (*source_ids, "enuevo", "eotro")])
    articles = [
        _insert(
            conn,
            [("a", _unit(1.0 - i * 0.01, i * 0.01), f"Titular {i}")],
            source_id=source_id,
        )[0]
        for i, source_id in enumerate(source_ids)
    ]
    story_id = storage.create_story(conn, articles[0])
    for article in articles[1:]:
        storage.assign_story(conn, article.id, story_id)
    return story_id


def _add_article(conn, story_id, source_id, when):
    article = _insert(
        conn, [("a", _unit(0.8, 0.5), "Titular nuevo")], now=when, source_id=source_id
    )[0]
    storage.assign_story(conn, article.id, story_id)


def test_solo_se_rehace_con_bastantes_medios_nuevos(conn):
    story_id = _story_of(conn, ("euno", "edos", "etres", "ecuatro"))
    fetch = _fetch_ok()[0]
    redaccion.process_pending(conn, FakeAI(_fake_output()), _settings(), NOW, fetch)

    # Un medio nuevo sobre cuatro es el 25 %: no llega al 30 %.
    _add_article(conn, story_id, "enuevo", NOW + timedelta(minutes=5))
    ai = FakeAI(_fake_output("Otro titular"))
    redaccion.process_pending(conn, ai, _settings(), NOW + timedelta(minutes=6), fetch)
    assert ai.calls == []

    _add_article(conn, story_id, "eotro", NOW + timedelta(minutes=7))
    stats = redaccion.process_pending(
        conn, ai, _settings(), NOW + timedelta(minutes=8), fetch
    )
    assert stats.generated == 1
    assert storage.story_redaction(conn, story_id).headline == "Otro titular"


def test_cambiar_el_orden_de_los_medios_no_rehace_la_redaccion(conn):
    story_id = _story_of(conn, ("euno", "edos", "etres"))
    fetch = _fetch_ok()[0]
    settings = _settings(max_fuentes=2)
    redaccion.process_pending(conn, FakeAI(_fake_output()), settings, NOW, fetch)
    before = storage.story_redaction(conn, story_id)

    # El tercero, que no entró en el dosier, pasa a abrir la historia.
    conn.execute(
        "UPDATE articles SET first_seen = ? WHERE source_id = 'etres'",
        ((NOW - timedelta(minutes=10)).isoformat(),),
    )
    conn.commit()
    story = ranker.build_feed(conn, settings, "general", NOW, 1, 0)[0]
    assert story.bundle.articles[0].source_id == "etres"
    ai = FakeAI(_fake_output("Otro titular"))
    redaccion.process_pending(conn, ai, settings, NOW + timedelta(hours=2), fetch)

    assert ai.calls == []
    assert storage.story_redaction(conn, story_id) == before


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


def test_titular_largo_se_corrige_con_una_segunda_llamada(conn):
    story_id, _articles = _story_with_two(conn)
    long_headline = "El Gobierno presenta hoy nuevas medidas sobre la vivienda y el alquiler para todos los jóvenes"
    responses = [
        {
            **_fake_output(),
            "headline": long_headline,
        },
        {"headline": "El Gobierno presenta medidas sobre la vivienda y el alquiler"},
    ]

    class RepairAI:
        ready = True
        chat_model = "modelo-prueba"

        def __init__(self, items):
            self.items = list(items)
            self.calls = []

        def chat_json(self, kind, system, user, max_tokens=8000):
            self.calls.append({"kind": kind, "user": user})
            return self.items.pop(0)

    ai = RepairAI(responses)
    stats = redaccion.process_pending(conn, ai, _settings(), NOW, _fetch_ok()[0])

    assert stats.generated == 1
    assert len(ai.calls) == 2
    assert "15 palabras" in ai.calls[1]["user"]
    assert long_headline in ai.calls[1]["user"]
    saved = storage.story_redaction(conn, story_id)
    assert saved.headline == "El Gobierno presenta medidas sobre la vivienda y el alquiler"


def test_titular_largo_reintenta_correccion_una_vez_mas(conn):
    story_id, _articles = _story_with_two(conn)
    too_long = "El Gobierno presenta hoy nuevas medidas sobre la vivienda y el alquiler para todos los jóvenes"
    responses = [
        {**_fake_output(), "headline": too_long},
        {"headline": too_long},
        {"headline": "El Gobierno amplía las medidas sobre la vivienda y el alquiler"},
    ]

    class AI:
        ready = True
        chat_model = "modelo-prueba"

        def __init__(self):
            self.items = list(responses)
            self.calls = []

        def chat_json(self, kind, system, user, max_tokens=8000):
            self.calls.append(kind)
            return self.items.pop(0)

    ai = AI()
    stats = redaccion.process_pending(conn, ai, _settings(), NOW, _fetch_ok()[0])
    assert stats.generated == 1
    assert len(ai.calls) == 3
    assert storage.story_redaction(conn, story_id).headline == (
        "El Gobierno amplía las medidas sobre la vivienda y el alquiler"
    )


def test_candidata_sin_texto_despues_de_cinco_validas_no_consume_turno(conn):
    from laredaccion import redaccion as r

    class Text:
        def __init__(self, ok=True):
            self.error = None if ok else "fallo"
            self.blocks = (models.TextBlock(kind="parrafo", text="texto"),) if ok else ()
            self.text_hash = "abc" if ok else ""

    class Article:
        def __init__(self, id):
            self.id = id

    candidates = [Article(i) for i in range(1, 7)]
    texts = {i: Text() for i in range(1, 6)}
    assert r._has_pending_candidate(candidates, texts, 5) is False
    assert r._has_pending_candidate(candidates, {1: Text(), 2: Text()}, 5) is True
    assert r._has_pending_candidate(
        candidates, {2: Text(), 3: Text(), 4: Text(), 5: Text(), 6: Text()}, 5
    ) is True
    texts[6] = Text(ok=False)
    assert r._has_pending_candidate(candidates, texts, 5) is False



class SequenceAI:
    """IA falsa con respuestas en orden y llamadas registradas."""

    ready = True
    chat_model = "modelo-prueba"

    def __init__(self, responses=()):
        self.responses = list(responses)
        self.calls = []

    def chat_json(self, kind, system, user, max_tokens=8000):
        self.calls.append({"kind": kind, "system": system, "user": user})
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def test_titular_con_lugar_vago_se_corrige_con_toponimo_del_cuerpo(conn):
    story_id, _articles = _story_with_two(conn)
    bad = {
        **_fake_output(),
        "headline": "El Gobierno presenta medidas en la región",
    }
    ai = SequenceAI(
        [
            bad,
            {"headline": "El Gobierno presenta medidas sobre la vivienda y el alquiler"},
        ]
    )

    stats = redaccion.process_pending(conn, ai, _settings(), NOW, _fetch_ok()[0])

    assert stats.generated == 1
    assert stats.failed == 0
    assert len(ai.calls) == 2
    assert "no concreta el lugar" in ai.calls[1]["user"]
    assert "la región" in ai.calls[1]["user"]
    saved = storage.story_redaction(conn, story_id)
    assert saved.state == "lista"
    assert saved.headline == "El Gobierno presenta medidas sobre la vivienda y el alquiler"


def test_fidelidad_repara_cita_traducida_entre_comillas(conn):
    story_id, _articles = _story_with_two(conn)
    bad = {
        **_fake_output(),
        "standfirst": (
            "El Ejecutivo anuncia «proceso de reimmersión» para la vivienda "
            "y el control del alquiler."
        ),
    }
    ai = SequenceAI([bad, _fake_output()])

    stats = redaccion.process_pending(conn, ai, _settings(), NOW, _fetch_ok()[0])

    assert stats.generated == 1
    assert stats.failed == 0
    assert len(ai.calls) == 2
    assert "cita_no_literal: proceso de reimmersión" in ai.calls[1]["user"]
    saved = storage.story_redaction(conn, story_id)
    assert saved.state == "lista"
    assert "«proceso de reimmersión»" not in saved.standfirst


def test_cita_no_literal_persistente_pasa_a_estilo_indirecto_sin_comillas(conn):
    story_id, _articles = _story_with_two(conn)
    bad = {
        **_fake_output(),
        "standfirst": (
            "El Ejecutivo anuncia «proceso de reimmersión» para la vivienda "
            "y el control del alquiler."
        ),
    }
    ai = FakeAI(bad)

    stats = redaccion.process_pending(conn, ai, _settings(), NOW, _fetch_ok()[0])

    assert stats.generated == 1
    assert stats.failed == 0
    saved = storage.story_redaction(conn, story_id)
    assert saved.state == "lista"
    assert "«proceso de reimmersión»" not in saved.standfirst
    assert "proceso de reimmersión" in saved.standfirst
    assert "citas_no_literales_sin_comillas:1" in saved.warnings


class SequenceAI(FakeAI):
    """Devuelve una respuesta distinta en cada llamada."""

    def chat_json(self, kind, system, user, max_tokens=8000):
        self.calls.append({"kind": kind, "system": system, "user": user})
        reply = self.response[len(self.calls) - 1]
        if isinstance(reply, Exception):
            raise reply
        return reply


def _output_with_answers(**changes):
    return {
        "respuestas": {"que": "Un plan de vivienda", "por_que": "La carestía de los pisos"},
        **_fake_output(),
        **changes,
    }


def _standfirst_after(conn, first, *replies):
    story_id, _articles = _story_with_two(conn)
    ai = SequenceAI([first, *replies])
    redaccion.process_pending(conn, ai, _settings(), NOW, _fetch_ok()[0])
    return ai, storage.story_redaction(conn, story_id)


COMPLETE = "El Ejecutivo anuncia un plan de vivienda por la carestía de los pisos."


def test_la_entradilla_completa_no_gasta_otra_llamada(conn):
    ai, saved = _standfirst_after(conn, _output_with_answers(standfirst=COMPLETE))

    assert saved.standfirst == COMPLETE
    assert len(ai.calls) == 1


def test_si_falta_una_respuesta_se_arregla_la_entradilla(conn):
    ai, saved = _standfirst_after(
        conn, _output_with_answers(), {"standfirst": COMPLETE}
    )

    assert saved.standfirst == COMPLETE
    assert len(ai.calls) == 2
    assert "Falta: por qué." in ai.calls[1]["user"]
    assert "La carestía de los pisos" in ai.calls[1]["user"]


def test_la_entradilla_larga_se_devuelve_para_acortarla(conn):
    long_text = "La carestía de los pisos trae " + "medidas " * 70
    ai, saved = _standfirst_after(
        conn, _output_with_answers(standfirst=long_text), {"standfirst": COMPLETE}
    )

    assert saved.standfirst == COMPLETE
    assert "Tiene 76 palabras" in ai.calls[1]["user"]


def test_un_arreglo_que_no_mejora_no_sustituye_a_la_entradilla(conn):
    worse = {"standfirst": "El Ejecutivo anuncia un plan."}

    ai, saved = _standfirst_after(conn, _output_with_answers(), worse, worse)

    assert saved.standfirst == _fake_output()["standfirst"]
    assert len(ai.calls) == 3


def test_el_arreglo_con_cifras_inventadas_se_descarta(conn):
    invented = {"standfirst": COMPLETE + " Suma 98765 viviendas."}

    ai, saved = _standfirst_after(conn, _output_with_answers(), invented, invented)

    assert saved.state == "lista"
    assert saved.standfirst == _fake_output()["standfirst"]
    assert "cifra_ausente: 98765" in ai.calls[2]["user"]


@pytest.mark.parametrize("reply", [AIError("sin cupo"), {"standfirst": " "}, []])
def test_si_el_arreglo_falla_vale_la_entradilla_original(conn, reply):
    _ai, saved = _standfirst_after(conn, _output_with_answers(), reply)

    assert saved.state == "lista"
    assert saved.standfirst == _fake_output()["standfirst"]


@pytest.mark.parametrize(
    "text, missing",
    [
        ("Lo anunció este viernes.", []),
        ("Lo anunció el 25 de diciembre.", []),
        ("Lo anunció el ministro.", ["cuándo"]),
    ],
)
def test_el_cuando_vale_con_cualquier_referencia_de_tiempo(text, missing):
    answers = {"cuando": "Viernes 25 de diciembre de 2026"}

    assert redaccion._missing_answers(answers, text) == missing


def test_titular_que_no_baja_de_15_palabras_se_admite_hasta_17(conn):
    story_id, _articles = _story_with_two(conn)
    long_headline = "El Gobierno presenta " + " ".join(["medidas"] * 13)
    ai = SequenceAI([_fake_output(long_headline)] + [{"headline": long_headline}] * 4)

    redaccion.process_pending(conn, ai, _settings(), NOW, _fetch_ok()[0])

    saved = storage.story_redaction(conn, story_id)
    assert saved.state == "lista"
    assert saved.headline == long_headline


def test_titular_que_no_baja_de_17_palabras_se_rechaza(conn):
    story_id, _articles = _story_with_two(conn)
    long_headline = "El Gobierno presenta " + " ".join(["medidas"] * 15)
    ai = SequenceAI([_fake_output(long_headline)] + [{"headline": long_headline}] * 4)

    redaccion.process_pending(conn, ai, _settings(), NOW, _fetch_ok()[0])

    assert storage.story_redaction(conn, story_id).state == "fallida"


def test_si_la_correccion_del_titular_falla_vale_el_original_con_margen(conn):
    story_id, _articles = _story_with_two(conn)
    long_headline = "El Gobierno presenta " + " ".join(["medidas"] * 13)
    ai = SequenceAI([_fake_output(long_headline), AIError("sin cupo")])

    redaccion.process_pending(conn, ai, _settings(), NOW, _fetch_ok()[0])

    assert storage.story_redaction(conn, story_id).headline == long_headline


def test_sin_respuestas_no_se_gasta_el_repaso(conn):
    _story_with_two(conn)
    ai = FakeAI({"respuestas": {"que": None, "por_que": None}, **_fake_output()})

    redaccion.process_pending(conn, ai, _settings(), NOW, _fetch_ok()[0])

    assert len(ai.calls) == 1


def test_la_reparacion_de_fidelidad_no_rediscute_un_titular_admitido(conn):
    story_id, _articles = _story_with_two(conn)
    long_headline = "El Gobierno presenta " + " ".join(["medidas"] * 13)
    bad = _fake_output(long_headline)
    bad["paragraphs"] = ["El plan suma 98765 viviendas."]
    ai = SequenceAI(
        [bad] + [{"headline": long_headline}] * 2 + [_fake_output(long_headline)]
    )

    redaccion.process_pending(conn, ai, _settings(), NOW, _fetch_ok()[0])

    assert storage.story_redaction(conn, story_id).state == "lista"
    assert len(ai.calls) == 4


def test_cambiar_prompt_o_modelo_no_rehace_lo_ya_redactado(conn, monkeypatch):
    story_id, _articles = _story_with_two(conn)
    fetch = _fetch_ok()[0]
    redaccion.process_pending(conn, FakeAI(_fake_output()), _settings(), NOW, fetch)
    before = storage.story_redaction(conn, story_id)
    monkeypatch.setattr(redaccion, "prompt_fingerprint", lambda: "prompt-nuevo")
    ai = FakeAI(_fake_output("Otro titular"), chat_model="modelo-nuevo")

    redaccion.process_pending(conn, ai, _settings(), NOW + timedelta(hours=2), fetch)

    assert ai.calls == []
    assert storage.story_redaction(conn, story_id) == before


_TURN_SYSTEM = (
    "Comparas dos versiones de la misma noticia, la de antes y la de ahora. "
    "Hay giro solo si AHORA cuenta un hecho nuevo que cambia el estado del "
    "asunto: una detención, una sentencia, una dimisión, un acuerdo, un "
    "desmentido, un salto importante en una cifra de víctimas, un desenlace. "
    "No hay giro si solo cambian la redacción, el enfoque, los detalles o "
    "las reacciones. Si lo hay, resume el hecho nuevo en una frase de 12 "
    "palabras como mucho, con verbo, sin valoraciones y solo con datos de "
    "AHORA. Responde solo JSON: "
    '{"giro": true o false, "novedad": "frase o vacío"}.'
)


def _primera_redaccion(conn):
    story_id, _articles = _story_with_two(conn)
    first_ai = FakeAI(_fake_output())
    redaccion.process_pending(
        conn, first_ai, _settings(), NOW, _fetch_ok()[0]
    )
    assert [call["kind"] for call in first_ai.calls] == ["redaccion"]
    return story_id


def _anadir_tercera(conn, story_id, source_id="etres", when=None):
    article = _insert(
        conn,
        [("c", _unit(0.98, 0.2), "Titular de portada tres")],
        now=when or NOW + timedelta(seconds=30),
        source_id=source_id,
    )[0]
    storage.assign_story(conn, article.id, story_id)
    return article


def test_primera_redaccion_no_pregunta_por_giro(conn):
    story_id = _primera_redaccion(conn)

    saved = storage.story_redaction(conn, story_id)
    assert saved.state == "lista"
    assert saved.turn_text is None
    assert saved.turn_at is None


def test_giro_aceptado_guarda_novedad_y_usa_el_prompt_literal(conn):
    story_id = _primera_redaccion(conn)
    _anadir_tercera(conn, story_id)
    new_headline = "El Gobierno confirma la dimisión del ministro de Hacienda"
    new_output = _fake_output(new_headline)
    ai = SequenceAI(
        [
            new_output,
            {
                "giro": True,
                # El punto final se quita al guardar.
                "novedad": "El ministro de Hacienda dimite tras la sentencia.",
            },
        ]
    )
    later = NOW + timedelta(minutes=1)

    stats = redaccion.process_pending(
        conn, ai, _settings(), later, _fetch_ok()[0]
    )

    assert stats.generated == 1
    assert [call["kind"] for call in ai.calls] == ["redaccion", "giro"]
    turn_call = ai.calls[1]
    assert turn_call["system"] == _TURN_SYSTEM
    assert turn_call["user"] == (
        "ANTES: El Gobierno presenta medidas sobre la vivienda y el alquiler. "
        "El Ejecutivo anuncia un plan con medidas para el acceso a la "
        "vivienda y el control del alquiler.\n"
        f"AHORA: {new_headline}. "
        "El Ejecutivo anuncia un plan con medidas para el acceso a la "
        "vivienda y el control del alquiler."
    )
    saved = storage.story_redaction(conn, story_id)
    assert saved.headline == new_headline
    assert saved.turn_text == (
        "El ministro de Hacienda dimite tras la sentencia"
    )
    assert saved.turn_at == later


@pytest.mark.parametrize(
    "giro_response",
    [
        {"giro": False, "novedad": "El ministro de Hacienda dimite"},
        {
            "giro": True,
            "novedad": (
                "uno dos tres cuatro cinco seis siete ocho nueve diez "
                "once doce trece catorce quince"
            ),
        },
        {
            "giro": True,
            "novedad": "El ministro dimite por 999 millones",
        },
        {"giro": True, "novedad": ""},
    ],
)
def test_giro_rechazado_no_guarda_nada(conn, giro_response):
    story_id = _primera_redaccion(conn)
    _anadir_tercera(conn, story_id)
    new_headline = "El Gobierno confirma la dimisión del ministro de Hacienda"
    ai = SequenceAI(
        [_fake_output(new_headline), giro_response]
    )

    stats = redaccion.process_pending(
        conn, ai, _settings(), NOW + timedelta(minutes=1), _fetch_ok()[0]
    )

    assert stats.generated == 1
    assert [call["kind"] for call in ai.calls] == ["redaccion", "giro"]
    saved = storage.story_redaction(conn, story_id)
    assert saved.headline == new_headline
    assert saved.turn_text is None
    assert saved.turn_at is None


def test_giro_con_aierror_avisa_y_conserva_la_redaccion(conn, caplog):
    story_id = _primera_redaccion(conn)
    _anadir_tercera(conn, story_id)
    new_headline = "El Gobierno confirma la dimisión del ministro de Hacienda"
    ai = SequenceAI(
        [_fake_output(new_headline), AIError("IA caída")]
    )

    stats = redaccion.process_pending(
        conn, ai, _settings(), NOW + timedelta(minutes=1), _fetch_ok()[0]
    )

    assert stats.generated == 1
    saved = storage.story_redaction(conn, story_id)
    assert saved.state == "lista"
    assert saved.headline == new_headline
    assert saved.turn_text is None
    assert "giro" in caplog.text


def test_redaccion_posterior_sin_giro_conserva_el_anterior(conn):
    story_id = _primera_redaccion(conn)
    _anadir_tercera(conn, story_id)
    first_headline = "El Gobierno confirma la dimisión del ministro"
    later = NOW + timedelta(minutes=1)
    first_ai = SequenceAI(
        [
            _fake_output(first_headline),
            {
                "giro": True,
                "novedad": "El ministro de Hacienda dimite tras la sentencia",
            },
        ]
    )
    redaccion.process_pending(
        conn, first_ai, _settings(), later, _fetch_ok()[0]
    )
    saved = storage.story_redaction(conn, story_id)
    turn_text = saved.turn_text
    turn_at = saved.turn_at
    assert turn_text == "El ministro de Hacienda dimite tras la sentencia"

    storage.sync_sources(
        conn,
        [
            _source("euno", "El Uno"),
            _source("edos", "El Dos"),
            _source("etres", "El Tres"),
            _source("ecuatro", "El Cuatro"),
        ],
    )
    second_later = NOW + timedelta(minutes=2)
    _anadir_tercera(
        conn,
        story_id,
        source_id="ecuatro",
        when=later + timedelta(seconds=30),
    )
    second_headline = "El Gobierno amplía la investigación por el caso"
    second_ai = SequenceAI(
        [
            _fake_output(second_headline),
            {"giro": False, "novedad": ""},
        ]
    )
    stats = redaccion.process_pending(
        conn, second_ai, _settings(), second_later, _fetch_ok()[0]
    )

    assert stats.generated == 1
    saved = storage.story_redaction(conn, story_id)
    assert saved.headline == second_headline
    assert saved.turn_text == turn_text
    assert saved.turn_at == turn_at


def test_la_marca_y_el_producto_se_exigen_si_constan():
    answers = {"producto": "Aceite Picantona, marca Doña Tomasa"}

    vague = redaccion._missing_answers(answers, "Retiran un aceite picante.")
    named = redaccion._missing_answers(
        answers, "Retiran el aceite Picantona, de Doña Tomasa."
    )

    assert vague == ["qué marca y producto"]
    assert named == []


def test_las_fuentes_son_los_articulos_recientes_de_la_historia(conn):
    """Un texto largo de hace días no gana al último artículo del medio."""
    old_time = NOW - timedelta(days=3)
    stale = _insert(
        conn, [("viejo", _unit(1.0), "Retiran unos patés")], old_time, "euno"
    )[0]
    only_old = _insert(
        conn, [("otro", _unit(1.0), "Retiran patés")], old_time, "edos"
    )[0]
    fresh = _insert(
        conn, [("nuevo", _unit(1.0), "Retiran un aceite")], NOW, "euno"
    )[0]
    last = _insert(
        conn, [("tres", _unit(1.0), "Retiran aceite")], NOW, "etres"
    )[0]
    storage.save_article_text(
        conn, stale.id, (models.TextBlock(kind="parrafo", text="x" * 500),),
        "h", "prueba", (), NOW,
    )
    bundle = models.StoryBundle(
        id=1, title="Alerta", first_seen=old_time, updated_at=NOW,
        articles=(only_old, stale, fresh, last), appearances=(),
        source_names={},
    )

    candidates, _texts = redaccion._candidates_for_story(conn, bundle, 5)

    assert [article.id for article in candidates] == [
        fresh.id, last.id, only_old.id,
    ]


def test_lo_reciente_ilegible_no_tapa_el_texto_anterior(conn):
    """Un artículo nuevo de pago no deja a la historia sin su fuente leída."""
    old_time = NOW - timedelta(days=3)
    read = _insert(
        conn, [("libre", _unit(1.0), "Pacto en Konecta")], old_time, "euno"
    )[0]
    paid = _insert(
        conn, [("pago", _unit(1.0), "Konecta cambia")], NOW, "euno"
    )[0]
    storage.save_article_text(
        conn, read.id, (models.TextBlock(kind="parrafo", text="x" * 500),),
        "h", "prueba", (), NOW,
    )
    bundle = models.StoryBundle(
        id=1, title="Konecta", first_seen=old_time, updated_at=NOW,
        articles=(read, paid), appearances=(), source_names={},
    )

    untried, _texts = redaccion._candidates_for_story(conn, bundle, 5)
    storage.mark_article_text_error(
        conn, paid.id, "muro_de_pago", ("muro_de_pago",), NOW
    )
    failed, _texts = redaccion._candidates_for_story(conn, bundle, 5)

    assert [article.id for article in untried] == [paid.id]
    assert [article.id for article in failed] == [read.id]


def test_una_redaccion_hecha_no_se_repite_por_un_articulo_sin_leer(
    conn, monkeypatch
):
    """El único medio con texto publica otro artículo: decide la norma del 30 %."""
    story_id, (first, _second) = _story_with_two(conn)
    storage.save_article_text(
        conn, first.id, (models.TextBlock(kind="parrafo", text="x" * 500),),
        "h", "prueba", (), NOW,
    )
    storage.save_story_redaction(
        conn, story_id, "Titular", "Entradilla.", ("Cuerpo.",), "m", "p", "i",
        (), NOW, source_count=1, lead_source_id="euno", sources=(),
    )
    later = NOW + timedelta(days=2)
    fresh = _insert(
        conn, [("c", _unit(1.0), "Otro titular")], later, "euno"
    )[0]
    storage.assign_story(conn, fresh.id, story_id)
    monkeypatch.setattr(redaccion, "_has_enough_news", lambda *args: False)
    ai = FakeAI(_fake_output())

    stats = redaccion.process_pending(
        conn, ai, _settings(), later, fetch_html=lambda _a: (None, "HTTP 403")
    )

    assert (stats.generated, stats.failed, ai.calls) == (0, 0, [])
