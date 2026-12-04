"""Pruebas del módulo de resumen diario, sin red (IA falsa)."""

from datetime import date, datetime, timezone

import pytest

from laredaccion import digest, models, storage, userdata
from laredaccion.ai_client import AIError
from laredaccion.config import Settings

UTC = timezone.utc
NOW = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)


def _digest(day):
    return models.Digest(
        id=1,
        day=day,
        text="resumen",
        created_at=datetime(2026, 11, 26, 8, 0, tzinfo=UTC),
    )


def _article(
    article_id,
    source_id,
    title="Titular",
    summary=None,
    published_at=None,
):
    return models.Article(
        id=article_id,
        source_id=source_id,
        url=f"https://{source_id}.example/{article_id}",
        title=title,
        summary=summary,
        section=None,
        image=None,
        published_at=published_at,
        first_seen=NOW,
        last_seen=NOW,
        topic=None,
        subtopic=None,
        entities=(),
        kind=None,
        scope=None,
        embedding=None,
        story_id=None,
    )


def _story(title, articles, source_names, story_id=1, appearances=()):
    bundle = models.StoryBundle(
        id=story_id,
        title=title,
        first_seen=NOW,
        updated_at=NOW,
        articles=tuple(articles),
        appearances=tuple(appearances),
        source_names=dict(source_names),
    )
    return models.RankedStory(bundle=bundle, score=1.0, explanation=())


def _appearance(article, position):
    return models.Appearance(
        article_id=article.id,
        source_id=article.source_id,
        position=position,
        heading_level=None,
    )


class FakeAI:
    """IA simulada que devuelve una respuesta fija o falla."""

    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def chat_json(self, kind, system, user, max_tokens=8000):
        self.calls.append(
            {
                "kind": kind,
                "system": system,
                "user": user,
                "max_tokens": max_tokens,
            }
        )
        if self.error is not None:
            raise self.error
        return self.response


def _sections():
    return {
        "sections": [
            {
                "title": None,
                "items": [{"text": "Una viñeta", "stories": [1]}],
            },
            {
                "title": "Para ti",
                "items": [{"text": "Otra viñeta", "stories": [2]}],
            },
        ]
    }


def _fake_feed(monkeypatch, general=None, mine=None):
    calls = []
    feeds = {"general": list(general or []), "para-mi": list(mine or [])}

    def build_feed(conn, settings, view_key, now, limit, offset, user_id=None):
        calls.append((conn, settings, view_key, now, limit, offset, user_id))
        return feeds[view_key]

    monkeypatch.setattr(digest.ranker, "build_feed", build_feed)
    return calls


def test_digest_due_respeta_hora_y_dia_local():
    early = datetime(2026, 11, 26, 6, 59, tzinfo=digest.TZ)
    on_time = datetime(2026, 11, 26, 7, 0, tzinfo=digest.TZ)
    later = datetime(2026, 11, 26, 9, 0, tzinfo=digest.TZ)

    assert digest.digest_due(early, 7, None) is False
    assert digest.digest_due(on_time, 7, None) is True
    assert digest.digest_due(later, 7, _digest(date(2026, 11, 26))) is False
    assert digest.digest_due(later, 7, _digest(date(2026, 11, 25))) is True


def test_digest_due_usa_hora_local_de_madrid():
    at_seven_thirty = datetime(2026, 11, 26, 6, 30, tzinfo=UTC)
    before = datetime(2026, 11, 26, 5, 30, tzinfo=UTC)

    assert digest.digest_due(at_seven_thirty, 7, None) is True
    assert digest.digest_due(before, 7, None) is False


def test_build_digest_prompt_numera_historias_y_cita_medios():
    general = [
        _story(
            "Apertura general",
            [_article(1, "elpais"), _article(2, "elmundo")],
            {"elpais": "El País", "elmundo": "El Mundo"},
        )
    ]
    mine = [
        _story("Solo para ti", [_article(3, "abc")], {"abc": "ABC"})
    ]

    system, user = digest.build_digest_prompt(general, mine)

    assert "redactor jefe" in system.lower()
    assert "10–15 viñetas" in system
    assert "Para ti" in system
    assert "sections" in system
    assert "stories" in system
    assert "Historias generales:" in user
    assert "1. Apertura general (2 medios: El País, El Mundo)" in user
    assert "Para ti:" in user
    assert "2. Solo para ti (1 medio: ABC)" in user


def test_generate_digest_compone_markdown_y_guarda_detalle(
    tmp_path, monkeypatch
):
    conn = storage.connect(tmp_path / "laredaccion.sqlite")
    try:
        now = datetime(2026, 11, 26, 23, 30, tzinfo=UTC)
        general = [
            _story(
                "Apertura general",
                [
                    _article(1, "elpais", summary="Entradilla"),
                    _article(2, "elmundo"),
                ],
                {"elpais": "El País", "elmundo": "El Mundo"},
            )
        ]
        mine = [
            _story(
                "Solo para ti",
                [_article(3, "abc")],
                {"abc": "ABC"},
                story_id=2,
            )
        ]
        calls = _fake_feed(monkeypatch, general, mine)
        ai = FakeAI(_sections())

        result = digest.generate_digest(conn, ai, Settings(), now)

        assert result.text == "- Una viñeta\n\n### Para ti\n- Otra viñeta"
        assert result.day == date(2026, 11, 27)
        assert result.detail == [
            {
                "title": None,
                "items": [
                    {
                        "text": "Una viñeta",
                        "articles": [
                            {
                                "source_name": "El País",
                                "title": "Titular",
                                "summary": "Entradilla",
                                "url": "https://elpais.example/1",
                            },
                            {
                                "source_name": "El Mundo",
                                "title": "Titular",
                                "summary": None,
                                "url": "https://elmundo.example/2",
                            },
                        ],
                    }
                ],
            },
            {
                "title": "Para ti",
                "items": [
                    {
                        "text": "Otra viñeta",
                        "articles": [
                            {
                                "source_name": "ABC",
                                "title": "Titular",
                                "summary": None,
                                "url": "https://abc.example/3",
                            }
                        ],
                    }
                ],
            },
        ]
        assert userdata.latest_digest(conn) == result
        assert [(c[2], c[4], c[5]) for c in calls] == [
            ("general", 25, 0),
            ("para-mi", 15, 0),
        ]
        assert ai.calls[0]["kind"] == "digest"
        assert ai.calls[0]["max_tokens"] == 4000
    finally:
        conn.close()


def test_detalle_elige_un_articulo_por_medio_y_descarta_numeros_malos():
    first = _article(1, "elpais")
    better = _article(2, "elpais", title="Mejor posición")
    opening = _article(3, "elmundo", title="Abre portada")
    story = _story(
        "Historia",
        [first, opening, better],
        {"elpais": "El País", "elmundo": "El Mundo"},
        appearances=(
            _appearance(first, 3),
            _appearance(opening, 0),
            _appearance(better, 1),
        ),
    )
    last = _story(
        "Última historia",
        [_article(4, "abc", title="No debe entrar")],
        {"abc": "ABC"},
        story_id=2,
    )

    articles = digest._item_articles([1, 1, 99, 0, -1, -2], [story, last])

    assert articles == [
        {
            "source_name": "El País",
            "title": "Mejor posición",
            "summary": None,
            "url": "https://elpais.example/2",
        },
        {
            "source_name": "El Mundo",
            "title": "Abre portada",
            "summary": None,
            "url": "https://elmundo.example/3",
        },
    ]


def test_detalle_desempata_por_el_mas_reciente():
    older = _article(
        1, "elpais", published_at=datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    )
    newer = _article(
        2, "elpais", published_at=datetime(2026, 11, 26, 9, 0, tzinfo=UTC)
    )
    story = _story("Historia", [older, newer], {"elpais": "El País"})

    articles = digest._item_articles([1], [story])

    assert [article["url"] for article in articles] == [
        "https://elpais.example/2"
    ]


@pytest.mark.parametrize(
    "response",
    [
        {},
        {"text": 123},
        None,
        {"sections": []},
        {"sections": [{"items": []}]},
        {"sections": [{"items": [{"text": 1, "stories": []}]}]},
        {"sections": [{"items": [{"text": "ok", "stories": ["1"]}]}]},
    ],
)
def test_generate_digest_sin_sections_validas_lanza_value_error(
    tmp_path, monkeypatch, response
):
    conn = storage.connect(tmp_path / "laredaccion.sqlite")
    try:
        _fake_feed(monkeypatch)
        ai = FakeAI(response)

        with pytest.raises(
            ValueError, match="La IA no devolvió sections válidas"
        ):
            digest.generate_digest(
                conn, ai, Settings(), datetime(2026, 11, 26, 9, 0, tzinfo=UTC)
            )

        assert userdata.latest_digest(conn) is None
    finally:
        conn.close()


def test_generate_digest_propaga_ai_error(tmp_path, monkeypatch):
    conn = storage.connect(tmp_path / "laredaccion.sqlite")
    try:
        _fake_feed(monkeypatch)
        ai = FakeAI(error=AIError("IA caída"))

        with pytest.raises(AIError):
            digest.generate_digest(
                conn, ai, Settings(), datetime(2026, 11, 26, 9, 0, tzinfo=UTC)
            )

        assert userdata.latest_digest(conn) is None
    finally:
        conn.close()
