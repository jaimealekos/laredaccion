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
    assert models.EVENT_TYPES == ("impression", "open", "return", "expand")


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
