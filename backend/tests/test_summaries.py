"""Pruebas de la elección de entradilla entre los resúmenes de los medios."""

from types import SimpleNamespace

from laredaccion import summaries


def _article(summary):
    return SimpleNamespace(summary=summary)


def test_descarta_resumenes_cortados_y_usa_el_primero_completo():
    articles = [
        _article("El operador de pagos Redsys ha sufrido un ciberataque que ha dejado expuestos los datos de unas 500.000 tarjetas de […]"),
        _article(None),
        _article("Los hechos tuvieron lugar entre el 27 y el 30 de noviembre, durante el Black Friday y el Cyber Monday."),
        _article("Otro resumen completo de otro medio que no debe ganar al primero completo."),
    ]

    assert summaries.best_summary(articles) == (
        "Los hechos tuvieron lugar entre el 27 y el 30 de noviembre, "
        "durante el Black Friday y el Cyber Monday."
    )


def test_quita_coletillas_de_leer_y_mas_informacion():
    assert summaries.clean_summary(
        "Fuentes financieras aseguran que no hay operaciones fraudulentas "
        "y todos los servicios funcionan con normalidad Leer"
    ) == (
        "Fuentes financieras aseguran que no hay operaciones fraudulentas "
        "y todos los servicios funcionan con normalidad"
    )
    assert summaries.clean_summary(
        "Representa menos del 0,34% del parque doméstico de instrumentos de "
        "pago. Más información: Un fallo técnico impidió cobrar"
    ) == (
        "Representa menos del 0,34% del parque doméstico de instrumentos "
        "de pago."
    )


def test_si_todos_estan_cortados_recorta_el_mas_largo_sin_marcador():
    articles = [
        _article("El operador de pagos Redsys ha sufrido un ciberataque que ha dejado expuestos los datos de unas 500.000 tarjetas de […]"),
        _article("Corto […]"),
        _article(None),
    ]

    result = summaries.best_summary(articles)

    assert result is not None
    assert "…" not in result and "[…]" not in result
    assert result.endswith("tarjetas")


def test_sin_resumenes_devuelve_none():
    assert summaries.best_summary([]) is None
    assert summaries.best_summary([_article(None), _article("")]) is None
    assert summaries.clean_summary("Muy corto") is None
