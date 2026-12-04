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
