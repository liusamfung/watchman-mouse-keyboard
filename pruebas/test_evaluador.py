"""Pruebas del evaluador de umbrales (RF19): cuándo se crea la alerta del 90 % y la del 100 %.

Con qué datos: una base SQLite nueva en una carpeta temporal por prueba, con los dos modelos de ejemplo de
docs/base-de-datos/schema.sql (teclado K120 con límite de 20 000 pulsaciones por tecla; mouse B100 con 10 000
clics por botón y 15 000 pasos de rueda) y un modelo "desconocido" sin límites. Los contadores se cargan
directo con `sumar_a_contadores`, con teclas inventadas, y se usa un `Reloj` falso. Comprueba: que no haya
alerta por debajo del 90 %, que se cree la del 90 % y la del 100 % (también las dos de golpe), que repetir
la evaluación o reiniciar no duplique, que el límite sea por elemento y no por la suma del teclado, que un
modelo sin límite y un periférico retirado no generen alertas, y la conexión con el guardador (alerta tras
guardar, recuperación al iniciar y falla de la base sin detener al servicio).

Se relaciona con: usa `servicio/evaluador.py`, `servicio/guardador.py`, `comun/repositorio.py` y
`pruebas/ayudas_base.py` · lo ejecuta pytest.
"""
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from comun.repositorio import Conteo, Repositorio
from pruebas.ayudas_base import Reloj, consultar, pulsacion
from servicio.evaluador import AlertaCreada, EvaluadorDeUmbrales
from servicio.guardador import Guardador

NOMBRE_EQUIPO = "PC-PRUEBA-01"


@pytest.fixture
def ruta_db(tmp_path: Path) -> Path:
    """La ruta de una base que todavía no existe, dentro de la carpeta temporal de la prueba."""
    return tmp_path / "eventos.db"


@pytest.fixture
def repo(ruta_db: Path) -> Iterator[Repositorio]:
    """Un repositorio sobre `ruta_db` que se cierra al terminar la prueba."""
    with Repositorio(ruta_db) as repositorio:
        yield repositorio


@pytest.fixture
def reloj() -> Reloj:
    """Un reloj falso que parte el 2026-11-02 a las 08:00:00."""
    return Reloj()


@pytest.fixture
def evaluador(repo: Repositorio, reloj: Reloj) -> EvaluadorDeUmbrales:
    """El evaluador sobre la base de la prueba y con el reloj falso."""
    return EvaluadorDeUmbrales(repo, reloj)


def crear_periferico(repo: Repositorio, vid: str = "046D", pid: str = "C31C", tipo: str = "teclado") -> int:
    """Crea (o encuentra) el periférico de ese modelo en el equipo de prueba. Por defecto, el teclado K120 del esquema."""
    equipo = repo.obtener_o_crear_equipo(NOMBRE_EQUIPO)
    modelo = repo.obtener_o_crear_modelo(vid, pid, tipo)
    periferico, _ = repo.obtener_o_crear_periferico(equipo, modelo, "2026-11-01T08:00:00")
    return periferico


def crear_mouse(repo: Repositorio) -> int:
    """El mouse Logitech B100 del esquema (clics y rueda con límite)."""
    return crear_periferico(repo, "046D", "C077", "mouse")


def sumar(repo: Repositorio, periferico: int, tipo: str, elemento: str, cantidad: int, fecha: str = "2026-11-02") -> None:
    """Suma `cantidad` al contador de ese día, como lo haría el guardador."""
    repo.sumar_a_contadores([Conteo(periferico, fecha, tipo, elemento, cantidad)])


def umbrales_guardados(ruta_db: Path) -> list[int]:
    """Los umbrales de todas las alertas de la base, de menor a mayor."""
    return [int(str(fila[0])) for fila in consultar(ruta_db, "SELECT umbral FROM alerta ORDER BY umbral")]


# ---------- Cuándo se crea cada alerta ----------

def test_por_debajo_del_90_no_se_crea_ninguna_alerta(
    ruta_db: Path, repo: Repositorio, evaluador: EvaluadorDeUmbrales,
) -> None:
    teclado = crear_periferico(repo)
    sumar(repo, teclado, "pulsacion_tecla", "F20", 17_999)   # 89,99 % de 20 000

    assert evaluador.evaluar_todos() == []
    assert umbrales_guardados(ruta_db) == []


def test_justo_en_el_90_se_crea_solo_la_alerta_de_90(
    ruta_db: Path, repo: Repositorio, evaluador: EvaluadorDeUmbrales,
) -> None:
    teclado = crear_periferico(repo)
    sumar(repo, teclado, "pulsacion_tecla", "F20", 18_000)   # exactamente el 90 %

    assert evaluador.evaluar_todos() == [AlertaCreada(teclado, 90, "F20 90 %")]
    assert umbrales_guardados(ruta_db) == [90]


def test_cruzar_el_90_y_el_100_de_golpe_crea_las_dos_alertas(
    ruta_db: Path, repo: Repositorio, evaluador: EvaluadorDeUmbrales,
) -> None:
    teclado = crear_periferico(repo)
    sumar(repo, teclado, "pulsacion_tecla", "F20", 20_500)   # pasa del 100 % sin haber evaluado el 90 %

    creadas = evaluador.evaluar_todos()

    assert [alerta.umbral for alerta in creadas] == [90, 100]
    assert umbrales_guardados(ruta_db) == [90, 100]
    assert consultar(ruta_db, "SELECT DISTINCT detalle FROM alerta") == [("F20 102 %",)]


def test_la_alerta_queda_pendiente_con_la_hora_del_reloj(
    ruta_db: Path, repo: Repositorio, evaluador: EvaluadorDeUmbrales,
) -> None:
    teclado = crear_periferico(repo)
    sumar(repo, teclado, "pulsacion_tecla", "F20", 19_000)

    _ = evaluador.evaluar_todos()

    assert consultar(ruta_db, "SELECT estado, intentos, fecha_creacion, fecha_envio FROM alerta") == [
        ("pendiente", 0, "2026-11-02T08:00:00", None)
    ]


def test_primero_el_90_y_despues_el_100_sin_repetir_ninguna(
    ruta_db: Path, repo: Repositorio, evaluador: EvaluadorDeUmbrales,
) -> None:
    teclado = crear_periferico(repo)
    sumar(repo, teclado, "pulsacion_tecla", "F20", 18_500)
    assert [alerta.umbral for alerta in evaluador.evaluar_todos()] == [90]
    assert evaluador.evaluar_todos() == []                   # repetir no crea otra

    sumar(repo, teclado, "pulsacion_tecla", "F20", 1_500, fecha="2026-11-03")   # el total sube a 20 000
    assert [alerta.umbral for alerta in evaluador.evaluar_todos()] == [100]   # solo falta la de 100
    assert evaluador.evaluar_todos() == []
    assert umbrales_guardados(ruta_db) == [90, 100]


def test_despues_de_reiniciar_el_servicio_no_se_duplican_las_alertas(
    ruta_db: Path, repo: Repositorio, reloj: Reloj,
) -> None:
    teclado = crear_periferico(repo)
    sumar(repo, teclado, "pulsacion_tecla", "F20", 20_000)
    assert len(EvaluadorDeUmbrales(repo, reloj).evaluar_todos()) == 2

    with Repositorio(ruta_db) as repo_reiniciado:                # otra conexión, como un servicio nuevo
        assert EvaluadorDeUmbrales(repo_reiniciado, reloj).evaluar_todos() == []
    assert umbrales_guardados(ruta_db) == [90, 100]


# ---------- Umbrales que Soporte TI apagó en la pantalla Configuración (RNF9) ----------

def test_sin_configuracion_los_dos_avisos_estan_activos(evaluador: EvaluadorDeUmbrales) -> None:
    assert evaluador.umbrales_activos() == (90, 100)


def test_un_aviso_desactivado_no_crea_su_alerta_y_el_otro_si(
    ruta_db: Path, repo: Repositorio, evaluador: EvaluadorDeUmbrales,
) -> None:
    teclado = crear_periferico(repo)
    sumar(repo, teclado, "pulsacion_tecla", "F20", 20_000)       # llegó a los dos umbrales
    repo.escribir_configuracion("umbral_aviso", "0")              # Soporte TI apagó el aviso del 90 %

    assert evaluador.umbrales_activos() == (100,)
    assert [alerta.umbral for alerta in evaluador.evaluar_todos()] == [100]
    assert umbrales_guardados(ruta_db) == [100]


def test_con_los_dos_avisos_desactivados_no_se_crea_ninguna_alerta(
    ruta_db: Path, repo: Repositorio, evaluador: EvaluadorDeUmbrales,
) -> None:
    teclado = crear_periferico(repo)
    sumar(repo, teclado, "pulsacion_tecla", "F20", 20_000)
    repo.escribir_configuracion("umbral_aviso", "0")
    repo.escribir_configuracion("umbral_critico", "0")

    assert evaluador.evaluar_todos() == []
    assert umbrales_guardados(ruta_db) == []


def test_al_volver_a_activar_un_aviso_se_crea_la_alerta_que_faltaba(repo: Repositorio, evaluador: EvaluadorDeUmbrales) -> None:
    teclado = crear_periferico(repo)
    sumar(repo, teclado, "pulsacion_tecla", "F20", 19_000)
    repo.escribir_configuracion("umbral_aviso", "0")
    assert evaluador.evaluar_todos() == []

    repo.escribir_configuracion("umbral_aviso", "90")             # el valor normal de un aviso activo
    assert [alerta.umbral for alerta in evaluador.evaluar_todos()] == [90]


# ---------- Qué se compara con el límite ----------

def test_el_limite_es_por_elemento_y_no_por_la_suma_del_teclado(
    ruta_db: Path, repo: Repositorio, evaluador: EvaluadorDeUmbrales,
) -> None:
    teclado = crear_periferico(repo)
    for numero in range(40):                                  # 30 000 pulsaciones repartidas en 40 teclas inventadas
        sumar(repo, teclado, "pulsacion_tecla", f"T{numero:02d}", 750)

    assert evaluador.evaluar_todos() == []
    assert umbrales_guardados(ruta_db) == []


def test_el_total_de_una_tecla_suma_todos_sus_dias(
    ruta_db: Path, repo: Repositorio, evaluador: EvaluadorDeUmbrales,
) -> None:
    teclado = crear_periferico(repo)
    sumar(repo, teclado, "pulsacion_tecla", "F20", 9_000, fecha="2026-11-01")
    sumar(repo, teclado, "pulsacion_tecla", "F20", 9_000, fecha="2026-11-02")

    assert [alerta.umbral for alerta in evaluador.evaluar_todos()] == [90]
    assert umbrales_guardados(ruta_db) == [90]


def test_el_detalle_nombra_la_tecla_mas_gastada_y_en_empate_la_primera_por_orden_alfabetico(
    ruta_db: Path, repo: Repositorio, evaluador: EvaluadorDeUmbrales,
) -> None:
    teclado = crear_periferico(repo)
    sumar(repo, teclado, "pulsacion_tecla", "T99", 18_200)
    sumar(repo, teclado, "pulsacion_tecla", "F20", 18_200)    # empata con T99
    sumar(repo, teclado, "pulsacion_tecla", "A01", 100)

    _ = evaluador.evaluar_todos()

    assert consultar(ruta_db, "SELECT detalle FROM alerta") == [("F20 91 %",)]


def test_en_un_mouse_manda_el_tipo_de_conteo_mas_gastado(repo: Repositorio, evaluador: EvaluadorDeUmbrales) -> None:
    mouse = crear_mouse(repo)
    sumar(repo, mouse, "clic_boton", "izquierdo", 5_000)     # 50 % de 10 000
    sumar(repo, mouse, "scroll_paso", "rueda", 13_500)       # 90 % de 15 000

    assert evaluador.evaluar_todos() == [AlertaCreada(mouse, 90, "rueda 90 %")]


def test_el_clic_de_un_boton_puede_llegar_al_100(
    ruta_db: Path, repo: Repositorio, evaluador: EvaluadorDeUmbrales,
) -> None:
    mouse = crear_mouse(repo)
    sumar(repo, mouse, "clic_boton", "derecho", 10_000)

    assert [alerta.umbral for alerta in evaluador.evaluar_todos()] == [90, 100]
    assert consultar(ruta_db, "SELECT DISTINCT detalle FROM alerta") == [("derecho 100 %",)]


# ---------- Casos que no generan alertas ni errores ----------

def test_un_modelo_sin_limite_no_genera_alertas_ni_errores(
    ruta_db: Path, repo: Repositorio, evaluador: EvaluadorDeUmbrales,
) -> None:
    desconocido = crear_periferico(repo, "1234", "5678", "teclado")   # modelo nuevo: se crea sin límites
    sumar(repo, desconocido, "pulsacion_tecla", "F20", 1_000_000)

    assert evaluador.evaluar_todos() == []
    assert evaluador.evaluar_perifericos([desconocido]) == []
    assert umbrales_guardados(ruta_db) == []


def test_un_periferico_sin_desgaste_no_genera_alertas(
    ruta_db: Path, repo: Repositorio, evaluador: EvaluadorDeUmbrales,
) -> None:
    _ = crear_periferico(repo)

    assert evaluador.evaluar_todos() == []
    assert umbrales_guardados(ruta_db) == []


def test_un_periferico_retirado_no_genera_alertas(
    ruta_db: Path, repo: Repositorio, evaluador: EvaluadorDeUmbrales,
) -> None:
    teclado = crear_periferico(repo)
    sumar(repo, teclado, "pulsacion_tecla", "F20", 20_000)
    repo.retirar_periferico(teclado, "2026-11-02T09:00:00")

    assert evaluador.evaluar_todos() == []
    assert evaluador.evaluar_perifericos([teclado]) == []
    assert umbrales_guardados(ruta_db) == []


def test_evaluar_perifericos_revisa_solo_los_indicados_e_ignora_los_que_no_existen(
    ruta_db: Path, repo: Repositorio, evaluador: EvaluadorDeUmbrales,
) -> None:
    teclado = crear_periferico(repo)
    mouse = crear_mouse(repo)
    sumar(repo, teclado, "pulsacion_tecla", "F20", 19_000)
    sumar(repo, mouse, "clic_boton", "izquierdo", 9_500)

    creadas = evaluador.evaluar_perifericos([mouse, 9_999, mouse])   # repetido e inexistente: se ignoran

    assert creadas == [AlertaCreada(mouse, 90, "izquierdo 95 %")]
    assert consultar(ruta_db, "SELECT id_periferico FROM alerta") == [(mouse,)]


def test_evaluar_todos_revisa_a_cada_periferico_por_separado(
    ruta_db: Path, repo: Repositorio, evaluador: EvaluadorDeUmbrales,
) -> None:
    teclado = crear_periferico(repo)
    mouse = crear_mouse(repo)
    sumar(repo, teclado, "pulsacion_tecla", "F20", 20_000)
    sumar(repo, mouse, "clic_boton", "izquierdo", 9_000)

    _ = evaluador.evaluar_todos()

    assert consultar(ruta_db, "SELECT id_periferico, umbral FROM alerta ORDER BY id_periferico, umbral") == [
        (teclado, 90), (teclado, 100), (mouse, 90),
    ]


# ---------- Conexión con el guardador ----------

def crear_guardador(repo: Repositorio, reloj: Reloj) -> Guardador:
    """Un guardador del equipo de prueba, con el guardado periódico tan espaciado que solo se guarda cuando la prueba lo pide."""
    return Guardador(repo, NOMBRE_EQUIPO, reloj, 1000.0)


def test_el_guardador_crea_la_alerta_justo_despues_de_guardar_el_desgaste(
    ruta_db: Path, repo: Repositorio, reloj: Reloj,
) -> None:
    teclado = crear_periferico(repo)
    sumar(repo, teclado, "pulsacion_tecla", "F20", 17_999)
    guardador = crear_guardador(repo, reloj)
    guardador.iniciar()
    try:
        assert umbrales_guardados(ruta_db) == []              # 89,99 %: todavía nada
        guardador.al_evento(pulsacion("F20"))                 # la pulsación 18 000
        assert guardador.guardar_pendiente()

        assert guardador.alertas_creadas == 1
        assert umbrales_guardados(ruta_db) == [90]
        assert guardador.guardar_pendiente() and guardador.alertas_creadas == 1   # guardar otra vez no duplica
    finally:
        guardador.detener()


def test_al_iniciar_el_guardador_recupera_la_alerta_que_quedo_sin_crear(
    ruta_db: Path, repo: Repositorio, reloj: Reloj,
) -> None:
    # Imita un cierre brusco justo después de guardar los contadores y antes de evaluarlos (RNF12).
    teclado = crear_periferico(repo)
    sumar(repo, teclado, "pulsacion_tecla", "F20", 20_000)
    guardador = crear_guardador(repo, reloj)

    guardador.iniciar()
    try:
        assert guardador.alertas_creadas == 2
        assert umbrales_guardados(ruta_db) == [90, 100]
    finally:
        guardador.detener()


def test_una_falla_del_evaluador_no_detiene_al_guardador(
    ruta_db: Path, repo: Repositorio, reloj: Reloj, monkeypatch: pytest.MonkeyPatch,
) -> None:
    teclado = crear_periferico(repo)
    sumar(repo, teclado, "pulsacion_tecla", "F20", 17_999)
    guardador = crear_guardador(repo, reloj)
    guardador.iniciar()

    def bloqueada(*_argumentos: object) -> bool:
        """Reemplaza a `crear_alerta` y siempre falla, como una base bloqueada."""
        raise sqlite3.OperationalError("database is locked")

    try:
        monkeypatch.setattr(repo, "crear_alerta", bloqueada)
        guardador.al_evento(pulsacion("F20"))
        assert guardador.guardar_pendiente()                  # el desgaste sí se guardó: la falla fue solo de la alerta
        assert guardador.errores_de_base == 1
        assert guardador.alertas_creadas == 0
        assert consultar(ruta_db, "SELECT SUM(cantidad) FROM contador_diario") == [(18_000,)]

        monkeypatch.undo()                                    # la base vuelve: el siguiente guardado con desgaste crea la alerta
        guardador.al_evento(pulsacion("F20"))
        assert guardador.guardar_pendiente()
        assert umbrales_guardados(ruta_db) == [90]
    finally:
        guardador.detener()
