"""Pruebas del calendario de reintentos del correo (RF20).

Con qué datos: una hora fija inventada (2026-11-02 08:00:00) que se pasa por parámetro, sin base de datos, sin
correo y sin el reloj real. Comprueba las esperas tras 1, 2, 3, 4 y 10 intentos fallidos y el error con 0 o con
un número negativo.

Se relaciona con: usa `servicio/reintentos.py` · lo ejecuta pytest.
"""
from datetime import datetime, timedelta

import pytest

from servicio.reintentos import ESPERAS_EN_SEGUNDOS, proximo_reintento

AHORA = datetime(2026, 11, 2, 8, 0, 0)


def test_tras_el_primer_intento_fallido_se_espera_un_minuto() -> None:
    assert proximo_reintento(1, AHORA) == AHORA + timedelta(minutes=1)


def test_tras_el_segundo_intento_fallido_se_esperan_cinco_minutos() -> None:
    assert proximo_reintento(2, AHORA) == AHORA + timedelta(minutes=5)


@pytest.mark.parametrize("intentos", [3, 4, 10, 1000])
def test_del_tercer_intento_en_adelante_se_esperan_quince_minutos(intentos: int) -> None:
    assert proximo_reintento(intentos, AHORA) == AHORA + timedelta(minutes=15)


@pytest.mark.parametrize("intentos", [0, -1, -50])
def test_con_cero_o_menos_intentos_lanza_value_error(intentos: int) -> None:
    with pytest.raises(ValueError, match="1 o más"):
        _ = proximo_reintento(intentos, AHORA)


def test_la_hora_llega_por_parametro_y_no_se_usa_el_reloj_real() -> None:
    otra_hora = datetime(2030, 1, 1, 23, 59, 30)
    assert proximo_reintento(1, otra_hora) == datetime(2030, 1, 2, 0, 0, 30)   # cruza la medianoche


def test_las_esperas_acordadas_son_un_minuto_cinco_minutos_y_quince() -> None:
    assert ESPERAS_EN_SEGUNDOS == (60, 300, 900)
