"""Pruebas del módulo de tipos compartidos."""

import dataclasses
import struct

import numpy as np
import pytest

from laredaccion import models


def test_vec_to_blob_y_blob_to_vec_ida_y_vuelta():
    rng = np.random.default_rng(1234)
    vector = rng.standard_normal(1024).astype(np.float32)

    recovered = models.blob_to_vec(models.vec_to_blob(vector))

    assert recovered.dtype == np.float32
    assert recovered.ndim == 1
    assert np.array_equal(recovered, vector)


def test_vec_to_blob_es_float32_little_endian():
    vector = np.array([1.5], dtype=np.float32)

    assert models.vec_to_blob(vector) == struct.pack("<f", 1.5)


@pytest.mark.parametrize("length", [1, 2, 3, 5, 6, 7, 10])
def test_blob_to_vec_longitud_no_multiplo_de_cuatro(length):
    with pytest.raises(
        ValueError,
        match=f"Blob de vector con longitud {length} no múltiplo de 4: dato corrupto",
    ):
        models.blob_to_vec(b"x" * length)


def test_blob_to_vec_un_elemento_y_escribible():
    recovered = models.blob_to_vec(struct.pack("<f", 2.0))

    assert recovered.tolist() == [2.0]
    recovered /= 2.0
    assert recovered.tolist() == [1.0]


def test_blob_to_vec_vacio_devuelve_array_vacio():
    recovered = models.blob_to_vec(b"")

    assert recovered.dtype == np.float32
    assert recovered.shape == (0,)


def test_todas_las_dataclasses_son_frozen():
    dataclasses_del_modulo = [
        value
        for value in vars(models).values()
        if isinstance(value, type) and dataclasses.is_dataclass(value)
    ]

    assert dataclasses_del_modulo
    for cls in dataclasses_del_modulo:
        assert cls.__dataclass_params__.frozen is True, cls.__name__


def test_asignar_un_campo_lanza_frozen_instance_error():
    source = models.SourceDef(
        id="abc",
        name="ABC",
        category="general",
        home_url="https://abc.es",
        rss_urls=(),
        scrape_home=False,
        selector=None,
    )

    with pytest.raises(dataclasses.FrozenInstanceError):
        source.name = "otro"


def test_tuplas_de_valores_exactos():
    assert models.TOPICS == (
        "politica_nacional",
        "politica_internacional",
        "economia",
        "sociedad",
        "sucesos",
        "tribunales",
        "madrid",
        "cultura",
        "ciencia",
        "tecnologia",
        "salud",
        "educacion",
        "medio_ambiente",
        "deportes",
        "gente",
        "opinion",
        "otros",
    )
    assert models.KINDS == (
        "ultima_hora",
        "noticia",
        "analisis",
        "opinion",
        "entrevista",
        "servicio",
        "deportes",
        "otros",
    )
    assert models.SCOPES == ("madrid", "espana", "internacional")
    assert models.CATEGORIES == ("general", "deportes")


def test_topic_labels_una_clave_por_valor():
    assert set(models.TOPIC_LABELS) == set(models.TOPICS)
    assert models.TOPIC_LABELS["politica_nacional"] == "Política nacional"
    assert models.TOPIC_LABELS["economia"] == "Economía"
    assert models.TOPIC_LABELS["tecnologia"] == "Tecnología"
    assert models.TOPIC_LABELS["educacion"] == "Educación"
    assert models.TOPIC_LABELS["medio_ambiente"] == "Medio ambiente"
    assert models.TOPIC_LABELS["opinion"] == "Opinión"
    assert models.TOPIC_LABELS["madrid"] == "Madrid"
    assert models.TOPIC_LABELS["gente"] == "Gente"
    assert models.TOPIC_LABELS["otros"] == "Otros"


def test_kind_labels_una_clave_por_valor():
    assert set(models.KIND_LABELS) == set(models.KINDS)
    assert models.KIND_LABELS["ultima_hora"] == "Última hora"
    assert models.KIND_LABELS["noticia"] == "Noticia"
    assert models.KIND_LABELS["analisis"] == "Análisis"
    assert models.KIND_LABELS["opinion"] == "Opinión"
    assert models.KIND_LABELS["entrevista"] == "Entrevista"
    assert models.KIND_LABELS["servicio"] == "Servicio"
    assert models.KIND_LABELS["deportes"] == "Deportes"
    assert models.KIND_LABELS["otros"] == "Otros"


def test_scope_labels_una_clave_por_valor():
    assert set(models.SCOPE_LABELS) == set(models.SCOPES)
    assert models.SCOPE_LABELS["madrid"] == "Madrid"
    assert models.SCOPE_LABELS["espana"] == "España"
    assert models.SCOPE_LABELS["internacional"] == "Internacional"


@pytest.mark.parametrize(
    "title",
    [
        "Bonoloto: 28, 30, 36, 42, 44 y 47, números premiados",
        "Bonoloto: Comprueba el resultado del sorteo de hoy, viernes 18 de diciembre de 2026",
        "Comprobar Bonoloto: resultados del viernes 18 de diciembre de 2026",
        "Bonoloto hoy: comprobar resultados del sorteo y números premiados este 18 de diciembre",
        "Comprobar La Primitiva: resultado del sorteo de hoy, jueves 17 de diciembre de 2026",
        "Lista de premios de Lotería Nacional del jueves 10 de diciembre",
        "Euromillones: resultado y números premiados del sorteo",
        "Quiniela: resultados y premios de la jornada",
        "Cupón de la ONCE: resultado del sorteo de hoy",
        "Bonoloto: 3, 12, 19, 27, 33 y 41",
    ],
)
def test_is_lottery_result_title_detecta_resultados_de_sorteo(title):
    assert models.is_lottery_result_title(title)


@pytest.mark.parametrize(
    "title",
    [
        "Gonzalo Bernardos carga contra Loterías y Apuestas del Estado por lo que paga a los loteros",
        "Gana 123 millones de euros en el Euromillones y lo primero que hace devuelve la fe en la humanidad",
        "¿Cuánto sabes de la Lotería de Navidad?",
        "Los loteros coinciden: lo que debes hacer si pierdes un décimo de Lotería de Navidad premiado",
        "Oughourlian recorta su participación en Indra hasta el 1,792%",
        "El Gobierno aprueba la reforma de la ley del juego",
        "",
        None,
    ],
)
def test_is_lottery_result_title_no_confunde_noticias_de_loteria(title):
    assert not models.is_lottery_result_title(title)



def test_vague_place_detecta_lugar_sin_concretar_y_respeta_toponimos():
    assert models.vague_place("El temporal provoca incidencias en la región") == "la region"
    assert models.vague_place("La provincia aprueba el presupuesto") == "la provincia"
    assert models.vague_place("El temporal en la Comunidad de Madrid") is None
    assert models.vague_place("La Región de Murcia aprueba el presupuesto") is None
    assert models.vague_place("El País Vasco activa las alertas") is None
    assert models.vague_place("La Comunidad Valenciana pide ayuda") is None
    assert models.vague_place(None) is None
    assert models.vague_place("") is None


def test_is_routine_match_coverage_detecta_cronicas_y_ligas_menores():
    from types import SimpleNamespace

    def article(title, url, topic="deportes", kind="deportes"):
        return SimpleNamespace(title=title, url=url, topic=topic, kind=kind)

    assert models.is_routine_match_coverage(
        article(
            "AD Ceuta FC 0-2 Eibar | Resumen LaLiga Hypermotion",
            "https://www.marca.com/futbol/segunda-division/2026/12/19/ceuta-eibar-resumen.html",
        )
    )
    assert models.is_routine_match_coverage(
        article(
            "Ceuta - Eibar, en directo",
            "https://as.com/futbol/segunda/ceuta-eibar-en-directo-f202612-n",
        )
    )
    assert models.is_routine_match_coverage(
        article(
            "Previa del partido",
            "https://medio.example/futbol/primera/previa.html",
            kind="servicio",
        )
    )
    assert not models.is_routine_match_coverage(
        article(
            "Simeone pide salud y algún título a los Reyes",
            "https://www.marca.com/futbol/atletico/2026/12/19/simeone-carta.html",
        )
    )
    assert not models.is_routine_match_coverage(
        article(
            "El Illes Balears Palma gana el Torneo Apertura",
            "https://www.marca.com/futbol/futbol-sala/primera-division/torneo.html",
        )
    )
    assert not models.is_routine_match_coverage(
        article(
            "La Policía registra pisos patera",
            "https://medio.example/sucesos/pisos-directo.html",
            topic="sucesos",
        )
    )



@pytest.mark.parametrize(
    "title",
    [
        "Portada del domingo 20 de diciembre",
        "La portada del lunes 1 de diciembre",
        "Portada del 20 de diciembre",
        "Portada de este sábado",
        "Portada de hoy",
    ],
)
def test_is_front_page_summary_title_detecta_la_portada_diaria(title):
    assert models.is_front_page_summary_title(title)


@pytest.mark.parametrize(
    "title",
    [
        "Muere Tracy Marander, musa de Kurt Cobain y autora de la portada del 'Bleach' de Nirvana",
        "José Luis Martín Ovejero analiza la portada del libro de Isabel Díaz Ayuso",
        "El Gobierno lleva a la portada del domingo sus medidas",
        "La portada del periódico amanece con la noticia",
        "",
        None,
    ],
)
def test_is_front_page_summary_title_no_confunde_noticias(title):
    assert not models.is_front_page_summary_title(title)
