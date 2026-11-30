"""Pruebas de los límites de vida útil en el repositorio: listar, guardar y eliminar (RF17, RNF9).

Con qué datos: una base SQLite nueva en una carpeta temporal por prueba, con los dos modelos de ejemplo del
esquema (teclado K120 con 20 000 pulsaciones por tecla; mouse B100 con 10 000 clics por botón y 15 000 pasos de
rueda) y un modelo "desconocido" sin límites. Comprueba el orden de la lista, que guardar cree un límite nuevo o
cambie el que ya existe sin duplicar, los errores por datos inválidos y que borrar deje al modelo sin límite.

Se relaciona con: usa `comun/repositorio.py` (`listar_limites`, `listar_modelos`, `guardar_limite` y
`eliminar_limite`; tablas `limite_modelo` y `modelo_periferico`) · lo ejecuta pytest.
"""
from collections.abc import Iterator
from pathlib import Path

import pytest

from comun.repositorio import FilaLimite, Repositorio
from pruebas.ayudas_base import consultar


@pytest.fixture
def ruta_db(tmp_path: Path) -> Path:
    """La ruta de una base que todavía no existe, dentro de la carpeta temporal de la prueba."""
    return tmp_path / "eventos.db"


@pytest.fixture
def repo(ruta_db: Path) -> Iterator[Repositorio]:
    """Un repositorio sobre `ruta_db` que se cierra al terminar la prueba."""
    with Repositorio(ruta_db) as repositorio:
        yield repositorio


def limites_de(repo: Repositorio) -> list[tuple[str, str, int]]:
    """Los límites como (modelo, tipo de conteo, límite), para comparar sin mirar los ids."""
    return [(f.modelo, f.tipo_conteo, f.limite) for f in repo.listar_limites()]


def test_listar_limites_trae_los_de_ejemplo_ordenados_por_modelo_y_tipo(repo: Repositorio) -> None:
    assert limites_de(repo) == [
        ("B100", "clic_boton", 10_000),
        ("B100", "scroll_paso", 15_000),
        ("K120", "pulsacion_tecla", 20_000),
    ]


def test_cada_limite_trae_los_datos_de_su_modelo(repo: Repositorio) -> None:
    teclado = next(f for f in repo.listar_limites() if f.modelo == "K120")
    assert (teclado.fabricante, teclado.vid, teclado.pid) == ("Logitech", "046D", "C31C")
    assert isinstance(teclado, FilaLimite) and teclado.id > 0 and teclado.id_modelo > 0


def test_listar_modelos_trae_el_catalogo_con_su_tipo(repo: Repositorio) -> None:
    assert [(m.modelo, m.tipo, m.vid, m.pid) for m in repo.listar_modelos()] == [
        ("B100", "mouse", "046D", "C077"),
        ("K120", "teclado", "046D", "C31C"),
    ]


def test_guardar_un_limite_nuevo_lo_crea(repo: Repositorio) -> None:
    modelo = repo.obtener_o_crear_modelo("046D", "C31C", "teclado")   # el K120, que solo tenía límite de pulsaciones
    repo.guardar_limite(modelo, "scroll_paso", 5_000)

    assert ("K120", "scroll_paso", 5_000) in limites_de(repo)


def test_guardar_un_limite_que_ya_existe_lo_cambia_sin_duplicarlo(ruta_db: Path, repo: Repositorio) -> None:
    modelo = repo.obtener_o_crear_modelo("046D", "C31C", "teclado")
    repo.guardar_limite(modelo, "pulsacion_tecla", 25_000)

    assert [f for f in limites_de(repo) if f[0] == "K120"] == [("K120", "pulsacion_tecla", 25_000)]
    assert consultar(ruta_db, "SELECT COUNT(*) FROM limite_modelo") == [(3,)]


def test_se_le_puede_poner_limite_a_un_modelo_desconocido(repo: Repositorio) -> None:
    desconocido = repo.obtener_o_crear_modelo("1234", "5678", "teclado")   # se crea sin límites
    repo.guardar_limite(desconocido, "pulsacion_tecla", 30_000)

    assert ("desconocido", "pulsacion_tecla", 30_000) in limites_de(repo)


@pytest.mark.parametrize("limite", [0, -5])
def test_un_limite_que_no_es_positivo_lanza_value_error_y_no_cambia_nada(repo: Repositorio, limite: int) -> None:
    modelo = repo.obtener_o_crear_modelo("046D", "C31C", "teclado")
    antes = limites_de(repo)

    with pytest.raises(ValueError, match="mayor que cero"):
        repo.guardar_limite(modelo, "pulsacion_tecla", limite)
    assert limites_de(repo) == antes


def test_un_tipo_de_conteo_invalido_lanza_value_error(repo: Repositorio) -> None:
    modelo = repo.obtener_o_crear_modelo("046D", "C31C", "teclado")
    with pytest.raises(ValueError, match="tipo de conteo"):
        repo.guardar_limite(modelo, "doble_clic", 100)


def test_un_modelo_que_no_existe_lanza_lookup_error(repo: Repositorio) -> None:
    with pytest.raises(LookupError, match="modelo"):
        repo.guardar_limite(9_999, "pulsacion_tecla", 100)


def test_eliminar_un_limite_deja_al_modelo_sin_ese_limite(repo: Repositorio) -> None:
    rueda = next(f for f in repo.listar_limites() if f.tipo_conteo == "scroll_paso")

    repo.eliminar_limite(rueda.id)

    assert ("B100", "scroll_paso", 15_000) not in limites_de(repo)
    assert ("B100", "clic_boton", 10_000) in limites_de(repo)         # el otro límite del mismo modelo sigue


def test_eliminar_un_limite_que_no_existe_lanza_lookup_error(repo: Repositorio) -> None:
    with pytest.raises(LookupError, match="límite"):
        repo.eliminar_limite(9_999)
