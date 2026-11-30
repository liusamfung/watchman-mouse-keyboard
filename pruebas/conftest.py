"""Configuración compartida de pytest para todas las pruebas de `pruebas/`.

Por qué existe: las pruebas de la interfaz crean ventanas y variables de Tk (`StringVar`, `BooleanVar`…). Al destruir una ventana, esas
variables no se liberan al instante: quedan en ciclos de referencias que el recolector de basura limpia más tarde, **desde el hilo
que esté corriendo en ese momento**. Tk solo acepta que se le toque desde el hilo que lo creó, así que si la limpieza cae dentro de
un hilo de otra prueba (el del servicio, el del guardador o los de `test_varios_hilos_pueden_guardar_a_la_vez`), pasa una de dos cosas:
Tk espera un segundo por cada variable y la suite se arrastra, o Tcl se declara en pánico y Windows cierra pytest de golpe con la
excepción 0x80000003 (se vio en Windows con Python 3.14 y la suite completa).

Qué hace: después de cada prueba fuerza la recolección de basura en el hilo principal, que es el que creó las ventanas. Así las
variables de Tk se liberan donde corresponde y nunca dentro de un hilo ajeno. Cuesta unos milisegundos por prueba.

Se relaciona con: lo carga pytest solo, para todos los archivos de `pruebas/` · lo necesitan sobre todo `pruebas/test_pantalla_p0*.py`,
`pruebas/test_ui_aplicacion.py`, `pruebas/test_principal.py`, `pruebas/test_guardador.py` y `pruebas/test_repositorio.py` (las que usan
hilos o ventanas).
"""
import gc
from collections.abc import Iterator

import pytest


@pytest.fixture(autouse=True)
def recolectar_basura_en_el_hilo_principal() -> Iterator[None]:
    """Fuerza la recolección de basura al terminar cada prueba, en el hilo de la prueba (el principal), ver el docstring del módulo."""
    yield
    _ = gc.collect()
