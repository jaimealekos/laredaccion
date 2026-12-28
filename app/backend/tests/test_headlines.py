"""Pruebas de los titulares generados por IA, sin red."""

import re
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import numpy as np

from laredaccion import models, serialize, storage
from laredaccion.ai_client import AIError
from laredaccion.config import Settings
from laredaccion.headlines import (
    facts,
    generate_titles,
    needs_title,
    parse_titles_response,
    validate,
)

UTC = timezone.utc
_DIMS = 4
_NOW = datetime(2026, 12, 13, 10, 0, tzinfo=UTC)


def _source_def(source_id):
    return models.SourceDef(
        id=source_id,
        name=source_id.title(),
        category="general",
        home_url=f"https://{source_id}.example",
        rss_urls=(),
        scrape_home=False,
        selector=None,
    )


def _item(source_id, index, title, position=None):
    return models.RawItem(
        source_id=source_id,
        url=f"https://{source_id}.example/{index}",
        title=title,
        summary=None,
        section=None,
        image=None,
        published_at=None,
        position=position,
        heading_level=None,
    )


def _vector():
    return np.full(_DIMS, 0.5, dtype=np.float32)


def _db_with_story(tmp_path, titles, now=_NOW):
    conn = storage.connect(tmp_path / "laredaccion.sqlite")
    storage.sync_sources(conn, [_source_def(source) for source in titles])
    ids = []
    for source_id, source_titles in titles.items():
        items = tuple(
            _item(source_id, index, title, position=index)
            for index, title in enumerate(source_titles)
        )
        ids.extend(
            storage.record_fetch(
                conn,
                source_id,
                models.FetchOutcome(ok=True, error=None, items=items),
                now,
            )
        )
    articles = storage.articles_by_ids(conn, ids)
    storage.save_enrichment(
        conn,
        [
            models.Enrichment(
                article_id=article.id,
                topic="sociedad",
                subtopic=None,
                entities=(),
                kind="noticia",
                scope="espana",
                embedding=_vector(),
            )
            for article in articles
        ],
    )
    articles = storage.articles_by_ids(conn, ids)
    story_id = storage.create_story(conn, articles[0])
    for article in articles[1:]:
        storage.assign_story(conn, article.id, story_id)
    return conn, story_id


class FakeAI:
    """IA simulada que responde a los índices del prompt."""

    def __init__(self, titles=None, fail=False):
        self.titles = titles or {}
        self.fail = fail
        self.calls = []

    def chat_json(self, kind, system, user, max_tokens=8000):
        self.calls.append({"kind": kind, "system": system, "user": user})
        if self.fail:
            raise AIError("IA caída")
        indexes = [
            int(match.group(1))
            for match in re.finditer(r"(?m)^(\d+)\.$", user)
        ]
        return {
            "titulares": [
                {"id": index, "titular": self.titles.get(index, "")}
                for index in indexes
            ]
        }


def _candidate(**changes):
    base = models.HeadlineCandidate(
        id=1,
        n_sources=2,
        gen_title=None,
        gen_title_at=None,
        gen_title_sources=None,
        gen_title_facts=(),
        gen_title_tried_at=None,
        sources=(
            models.HeadlineSource("uno", "Uno", "El Barcelona gana 0-6"),
            models.HeadlineSource("dos", "Dos", "El Barcelona vence 0-6"),
        ),
    )
    return replace(base, **changes)


def test_facts_saca_numeros_y_nombres_propios_normalizados():
    assert facts(
        [
            "El Barcelona gana 0-6 al Málaga en 2026",
            "Ángel Ruiz: 12,5 % de apoyo",
        ]
    ) == {"0-6", "2026", "barcelona", "malaga", "ruiz", "12,5"}


def test_facts_ignora_la_primera_palabra_y_las_cortas():
    assert facts(["El barça juega hoy"]) == set()
    assert facts(["Gana el Barça"]) == {"barca"}


def test_validate_limpia_espacios_y_punto_final():
    settings = Settings(headline_max_words=10)
    assert (
        validate(
            "  El Barcelona gana 0-6 al Málaga.  ",
            ["El Barcelona gana 0-6 al Málaga"],
            settings,
        )
        == "El Barcelona gana 0-6 al Málaga"
    )


def test_validate_rechaza_vacio_palabras_comillas_y_preguntas():
    settings = Settings(headline_max_words=3)
    assert validate("   ", ["El Barcelona gana 0-6"], settings) is None
    assert validate("Uno dos tres cuatro", ["Uno"], settings) is None
    assert validate('El "Barça" gana', ["El Barça gana"], settings) is None
    assert validate("¿Quién gana?", ["El Barcelona gana"], settings) is None


def test_validate_rechaza_numeros_que_no_estan_en_los_origenes():
    settings = Settings()
    assert (
        validate(
            "El Barcelona gana 3-0 al Málaga",
            ["El Barcelona gana 0-6 al Málaga"],
            settings,
        )
        is None
    )


def test_needs_title_sin_titular_generado():
    assert needs_title(_candidate(), _NOW, Settings())


def test_needs_title_respeta_el_intervalo():
    state = _candidate(
        gen_title="El Barcelona gana 0-6",
        gen_title_at=_NOW - timedelta(minutes=10),
        gen_title_sources=2,
        gen_title_facts=facts(["El Barcelona gana 0-6", "El Barcelona vence 0-6"]),
    )
    settings = Settings(headline_min_interval_min=60)

    assert not needs_title(state, _NOW, settings)


def test_needs_title_regenera_si_crecen_los_medios():
    state = _candidate(
        n_sources=3,
        gen_title="El Barcelona gana 0-6",
        gen_title_at=_NOW - timedelta(minutes=120),
        gen_title_sources=2,
        gen_title_facts=facts(["El Barcelona gana 0-6"]),
    )
    settings = Settings(headline_min_interval_min=60, headline_regen_growth=0.3)

    assert needs_title(state, _NOW, settings)


def test_needs_title_regenera_si_hay_datos_nuevos():
    state = _candidate(
        gen_title="El Barcelona gana 0-6",
        gen_title_at=_NOW - timedelta(minutes=120),
        gen_title_sources=2,
        gen_title_facts=facts(["El Barcelona gana 0-6"]),
        sources=(
            models.HeadlineSource("uno", "Uno", "El Barcelona gana 0-6"),
            models.HeadlineSource(
                "dos", "Dos", "El Barcelona vence 0-6 al Málaga"
            ),
        ),
    )
    settings = Settings(headline_min_interval_min=60)

    assert needs_title(state, _NOW, settings)


def test_needs_title_no_repite_tras_intento_fallido_reciente():
    state = _candidate(
        n_sources=5,
        gen_title="El Barcelona gana 0-6",
        gen_title_at=_NOW - timedelta(minutes=180),
        gen_title_tried_at=_NOW - timedelta(minutes=10),
        gen_title_sources=2,
        gen_title_facts=facts(["El Barcelona gana 0-6"]),
    )
    settings = Settings(headline_min_interval_min=60)

    assert not needs_title(state, _NOW, settings)


def test_parse_titles_response_ignora_ids_invalidos_y_booleanos():
    data = {
        "titulares": [
            {"id": 0, "titular": "Uno"},
            {"id": True, "titular": "Booleano"},
            {"id": 9, "titular": "Fuera"},
            {"id": 1, "titular": 3},
            {"id": 0, "titular": "Repetido"},
        ]
    }

    assert parse_titles_response(data, 2) == {0: "Uno"}


def test_generate_titles_guarda_titular_factico(tmp_path):
    conn, story_id = _db_with_story(
        tmp_path,
        {
            "uno": ["El Barcelona gana 0-6 al Málaga"],
            "dos": ["El Barcelona vence 0-6"],
        },
    )
    try:
        ai = FakeAI({0: "El Barcelona gana 0-6 al Málaga"})

        saved = generate_titles(conn, ai, Settings(), _NOW)

        assert saved == 1
        assert len(ai.calls) == 1
        call = ai.calls[0]
        assert call["kind"] == "titulares"
        assert "agencia de noticias" in call["system"]
        assert "El Barcelona gana 0-6 al Málaga" in call["user"]
        assert "El Barcelona vence 0-6" in call["user"]
        row = conn.execute(
            "SELECT gen_title, gen_title_at, gen_title_sources, "
            "gen_title_facts, gen_title_tried_at FROM stories WHERE id = ?",
            (story_id,),
        ).fetchone()
        assert row["gen_title"] == "El Barcelona gana 0-6 al Málaga"
        assert row["gen_title_at"] == _NOW.isoformat()
        assert row["gen_title_sources"] == 2
        assert row["gen_title_facts"] == '["0-6", "barcelona", "malaga"]'
        assert row["gen_title_tried_at"] == _NOW.isoformat()
    finally:
        conn.close()


def test_generate_titles_marca_intento_si_el_titular_no_vale(tmp_path):
    conn, story_id = _db_with_story(
        tmp_path,
        {
            "uno": ["El Barcelona gana 0-6 al Málaga"],
            "dos": ["El Barcelona vence 0-6"],
        },
    )
    try:
        ai = FakeAI({0: "El Barcelona gana 3-0 al Málaga"})

        saved = generate_titles(conn, ai, Settings(), _NOW)

        assert saved == 0
        row = conn.execute(
            "SELECT gen_title, gen_title_tried_at FROM stories WHERE id = ?",
            (story_id,),
        ).fetchone()
        assert row["gen_title"] is None
        assert row["gen_title_tried_at"] == _NOW.isoformat()
    finally:
        conn.close()


def test_generate_titles_sin_ia_o_sin_candidatos_no_llama(tmp_path):
    conn, _story_id = _db_with_story(
        tmp_path,
        {
            "uno": ["El Barcelona gana 0-6 al Málaga"],
            "dos": ["El Barcelona vence 0-6"],
        },
    )
    try:
        ai = FakeAI()
        ai.ready = False
        assert generate_titles(conn, ai, Settings(), _NOW) == 0
        assert ai.calls == []
    finally:
        conn.close()


def test_serialize_story_incluye_titular_generado():
    article = models.Article(
        id=1,
        source_id="uno",
        url="https://uno.example/1",
        title="Titular del medio",
        summary=None,
        section=None,
        image=None,
        published_at=None,
        first_seen=_NOW,
        last_seen=_NOW,
        topic=None,
        subtopic=None,
        entities=(),
        kind=None,
        scope=None,
        embedding=None,
        story_id=1,
    )
    bundle = models.StoryBundle(
        id=1,
        title="Titular del medio",
        first_seen=_NOW,
        updated_at=_NOW,
        articles=(article,),
        appearances=(),
        source_names={"uno": "Uno"},
        generated_title="Titular de la IA",
        generated_at=_NOW,
    )

    payload = serialize.story(
        models.RankedStory(bundle=bundle, score=1.0, explanation=()), set()
    )

    assert payload["generated_title"] == {
        "text": "Titular de la IA",
        "generated_at": _NOW.isoformat(),
    }


_TWO_SOURCES = {
    "uno": ["El Barcelona gana 0-6 al Málaga"],
    "dos": ["El Barcelona vence 0-6"],
}


def test_un_primer_intento_fallido_no_se_repite_en_el_ciclo_siguiente(tmp_path):
    conn, _story_id = _db_with_story(tmp_path, _TWO_SOURCES)
    try:
        ai = FakeAI({0: "El Barcelona gana 3-0 al Málaga"})
        generate_titles(conn, ai, Settings(), _NOW)
        generate_titles(conn, ai, Settings(), _NOW + timedelta(minutes=30))
        assert len(ai.calls) == 1

        generate_titles(conn, ai, Settings(), _NOW + timedelta(minutes=61))
        assert len(ai.calls) == 2
    finally:
        conn.close()


def test_si_la_ia_falla_el_lote_no_se_repite_en_cada_ciclo(tmp_path):
    conn, story_id = _db_with_story(tmp_path, _TWO_SOURCES)
    try:
        ai = FakeAI(fail=True)
        assert generate_titles(conn, ai, Settings(), _NOW) == 0
        generate_titles(conn, ai, Settings(), _NOW + timedelta(minutes=30))
        assert len(ai.calls) == 1
        row = conn.execute(
            "SELECT gen_title_tried_at FROM stories WHERE id = ?", (story_id,)
        ).fetchone()
        assert row["gen_title_tried_at"] == _NOW.isoformat()
    finally:
        conn.close()


def test_validate_rechaza_nombres_propios_que_no_estan_en_los_origenes():
    sources = ["El Barcelona gana 0-6 al Málaga", "el barcelona golea en málaga"]
    assert validate("El Barcelona gana 0-6 al Málaga", sources)
    assert validate("Lewandowski lleva al Barcelona al 0-6 en Málaga", sources) is None


def test_validate_quita_puntos_suspensivos_y_saltos_de_linea():
    assert validate("El Barcelona\n gana 0-6...", ["El Barcelona gana 0-6"]) == (
        "El Barcelona gana 0-6"
    )



def test_validate_rechaza_lugar_vago_y_acepta_toponimo():
    settings = Settings()
    assert (
        validate(
            "El temporal provoca 300 incidencias en la región",
            ["El temporal provoca 300 incidencias en la región"],
            settings,
        )
        is None
    )
    assert (
        validate(
            "El temporal provoca 300 incidencias en la Comunidad de Madrid",
            ["El temporal provoca 300 incidencias en la Comunidad de Madrid"],
            settings,
        )
        == "El temporal provoca 300 incidencias en la Comunidad de Madrid"
    )
