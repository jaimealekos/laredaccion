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


def test_si_todos_estan_cortados_sin_frase_completa_devuelve_none():
    articles = [
        _article("El operador de pagos Redsys ha sufrido un ciberataque que ha dejado expuestos los datos de unas 500.000 tarjetas de […]"),
        _article("Corto […]"),
        _article(None),
    ]

    assert summaries.best_summary(articles) is None


def test_resumen_largo_cortado_sin_marcador_conserva_solo_frases_completas():
    primera = "El acta municipal recoge un tenso choque político entre el Ayuntamiento y la empresa promotora."
    cortado = primera + " " + ("El episodio se recupera ahora en un contexto de presión " * 12)
    assert len(cortado) > 500
    assert summaries.clean_summary(cortado) is None
    assert summaries.display_summary(cortado) == primera
    assert summaries.best_summary([_article(cortado)]) == primera


def test_display_summary_quita_marcador_y_no_corta_a_medias():
    assert summaries.display_summary(
        "Una frase completa con suficiente longitud para mostrarse. Otra que se corta […]"
    ) == "Una frase completa con suficiente longitud para mostrarse."
    assert summaries.display_summary("Solo una frase que se corta […]") is None
    assert summaries.display_summary("Resumen corto completo") == "Resumen corto completo"


def test_sin_resumenes_devuelve_none():
    assert summaries.best_summary([]) is None
    assert summaries.best_summary([_article(None), _article("")]) is None
    assert summaries.clean_summary("Muy corto") is None
