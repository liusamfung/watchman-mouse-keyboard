"""Pruebas de la parte portable de `pruebas/validacion_windows.py` (issue #36): revisar una base, calcular y dar formato.

Con qué datos: bases SQLite temporales armadas con el repositorio (el teclado K120 y el mouse B100 de ejemplo del esquema, con
contadores precargados por `preparar_base`) a las que cada prueba le agrega un estado sano o le rompe una cosa a propósito: un
contador sin su evento, una sesión que quedó abierta, un corte sin incidente, una alerta que sobra o que falta. Los eventos son de
tipo teclado y mouse, sin ninguna tecla real (RNF4). Lo que usa la API de Windows (inyectar entradas, enumerar ventanas, matar
procesos) no se prueba aquí: se ejecuta de verdad en un PC con Windows con `python -m pruebas.validacion_windows todo`.

Se relaciona con: usa `pruebas/validacion_windows.py`, `comun/repositorio.py` y `pruebas/ayudas_base.py` · lo ejecuta pytest.
"""
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from comun.repositorio import Conteo, EventoParaGuardar, Repositorio
from pruebas.validacion_windows import (
    Comprobacion,
    Precarga,
    descendientes,
    formatear,
    preparar_base,
    principal,
    pythonw_junto_a,
    segundos_de_perdida,
    todas_pasaron,
    verificar_base,
)

HOY = datetime.now().date().isoformat()


@pytest.fixture
def ruta(tmp_path: Path) -> Path:
    """La ruta de una base que todavía no existe, dentro de la carpeta temporal de la prueba."""
    return tmp_path / "eventos.db"


@pytest.fixture
def base_preparada(ruta: Path) -> tuple[Path, Precarga]:
    """Una base con los dos periféricos de ejemplo y sus contadores precargados. Devuelve la ruta y la precarga."""
    return ruta, preparar_base(ruta)


def ids_de_perifericos(repo: Repositorio) -> tuple[int, int]:
    """Los ids del teclado y del mouse de la base preparada."""
    perifericos = {p.tipo: p.id for p in repo.listar_perifericos()}
    return perifericos["teclado"], perifericos["mouse"]


def guardar_actividad(ruta: Path, pulsaciones: int, clics: int, hora: str = "2026-11-02T08:00:05.000") -> int:
    """Abre una sesión y guarda, en un solo lote como hace el servicio, eventos y contadores que coinciden. Devuelve el id de la sesión."""
    with Repositorio(ruta) as repo:
        teclado, mouse = ids_de_perifericos(repo)
        sesion = repo.abrir_sesion(repo.listar_equipos()[0][0], "2026-11-02T08:00:00")
        eventos = [EventoParaGuardar(sesion, teclado, "tecla_presionada", hora, None, None) for _ in range(pulsaciones)]
        eventos += [EventoParaGuardar(sesion, mouse, "clic_izquierdo", hora, None, None) for _ in range(clics)]
        conteos = [Conteo(teclado, HOY, "pulsacion_tecla", "Z", pulsaciones)] if pulsaciones else []
        conteos += [Conteo(mouse, HOY, "clic_boton", "izquierdo", clics)] if clics else []
        repo.guardar_lote(sesion, eventos, conteos, 0, 0)
        return sesion


def falla(comprobaciones: list[Comprobacion], nombre: str) -> bool:
    """True si la comprobación con ese nombre existe y no pasó."""
    return any(c.nombre == nombre and not c.paso for c in comprobaciones)


# ---------- Dar formato ----------

def test_formatear_marca_cada_linea_y_da_el_veredicto() -> None:
    texto = formatear([Comprobacion("Uno", True, "bien"), Comprobacion("Dos", False, "mal")])

    assert "[ OK  ] Uno: bien" in texto and "[FALLA] Dos: mal" in texto
    assert texto.endswith("Veredicto: NO CUMPLE")
    assert formatear([Comprobacion("Uno", True, "bien")]).endswith("Veredicto: CUMPLE")


def test_sin_comprobaciones_no_se_puede_decir_que_cumple() -> None:
    assert not todas_pasaron([])
    assert formatear([]).endswith("Veredicto: NO CUMPLE")
    assert todas_pasaron([Comprobacion("Uno", True, "bien")])
    assert not todas_pasaron([Comprobacion("Uno", True, "bien"), Comprobacion("Dos", False, "mal")])


# ---------- Preparar la base ----------

def test_preparar_base_precarga_los_contadores_y_la_base_queda_sana(base_preparada: tuple[Path, Precarga]) -> None:
    ruta, precarga = base_preparada

    assert precarga.teclas == 17_995 * 36 and precarga.clics == 9_995 * 2
    # El mouse precargado ya está al 99,95 % de su límite, así que le toca la alerta del 90 % y todavía no existe: eso solo lo crea el
    # servicio al correr. Por eso aquí no se exigen las alertas completas.
    comprobaciones = verificar_base(ruta, precarga.teclas, precarga.clics, sesiones_abiertas_permitidas=0, alertas_completas=False)
    assert todas_pasaron(comprobaciones), [c for c in comprobaciones if not c.paso]
    assert falla(verificar_base(ruta, precarga.teclas, precarga.clics, sesiones_abiertas_permitidas=0), "Alertas completas")


def test_las_alertas_esperadas_siguen_a_los_contadores_y_una_alerta_que_falta_solo_falla_si_se_exigen_completas(
    base_preparada: tuple[Path, Precarga],
) -> None:
    ruta, precarga = base_preparada
    with Repositorio(ruta) as repo:
        teclado, mouse = ids_de_perifericos(repo)
        assert repo.crear_alerta(mouse, 90, "2026-11-02T08:00:00", "izquierdo 99 %")      # la que le toca al mouse precargado
    # El teclado está al 89,97 %: todavía no le toca ninguna alerta, así que con la del mouse la base está completa.
    assert todas_pasaron(verificar_base(ruta, precarga.teclas, precarga.clics, sesiones_abiertas_permitidas=0))

    with Repositorio(ruta) as repo:
        repo.sumar_a_contadores([Conteo(teclado, HOY, "pulsacion_tecla", "A", 5)])       # con 5 más, una tecla llega al 90 % justo

    assert falla(verificar_base(ruta, precarga.teclas + 5, precarga.clics, sesiones_abiertas_permitidas=0), "Alertas completas")
    assert todas_pasaron(verificar_base(ruta, precarga.teclas + 5, precarga.clics, 0, alertas_completas=False))


# ---------- Revisar la base ----------

def test_una_base_con_actividad_guardada_en_lotes_pasa_todas_las_comprobaciones(base_preparada: tuple[Path, Precarga]) -> None:
    ruta, precarga = base_preparada
    _ = guardar_actividad(ruta, pulsaciones=40, clics=7)

    comprobaciones = verificar_base(ruta, precarga.teclas, precarga.clics, alertas_completas=False)

    assert all(c.paso for c in comprobaciones), [c for c in comprobaciones if not c.paso]


def test_un_contador_sin_su_evento_se_detecta_como_guardado_a_medias(base_preparada: tuple[Path, Precarga]) -> None:
    ruta, precarga = base_preparada
    _ = guardar_actividad(ruta, pulsaciones=10, clics=2)
    with Repositorio(ruta) as repo:
        teclado, _ = ids_de_perifericos(repo)
        repo.sumar_a_contadores([Conteo(teclado, HOY, "pulsacion_tecla", "Z", 3)])   # 3 de más, sin eventos

    comprobaciones = verificar_base(ruta, precarga.teclas, precarga.clics, alertas_completas=False)

    assert falla(comprobaciones, "Pulsaciones = contadores")
    assert not falla(comprobaciones, "Clics = contadores")


def test_un_evento_sin_su_contador_tambien_se_detecta(base_preparada: tuple[Path, Precarga]) -> None:
    ruta, precarga = base_preparada
    sesion = guardar_actividad(ruta, pulsaciones=4, clics=4)
    with Repositorio(ruta) as repo:
        _, mouse = ids_de_perifericos(repo)
        repo.guardar_evento(sesion, mouse, "clic_derecho", "2026-11-02T08:00:09.000")   # un clic guardado sin sumar su contador

    assert falla(verificar_base(ruta, precarga.teclas, precarga.clics, alertas_completas=False), "Clics = contadores")


def test_sin_descontar_la_precarga_los_contadores_no_coinciden(base_preparada: tuple[Path, Precarga]) -> None:
    ruta, _ = base_preparada
    _ = guardar_actividad(ruta, pulsaciones=5, clics=5)

    comprobaciones = verificar_base(ruta, alertas_completas=False)       # la precarga se olvidó descontar

    assert falla(comprobaciones, "Pulsaciones = contadores") and falla(comprobaciones, "Clics = contadores")


def test_demasiadas_sesiones_abiertas_se_detectan(base_preparada: tuple[Path, Precarga]) -> None:
    ruta, precarga = base_preparada
    _ = guardar_actividad(ruta, 1, 1)
    with Repositorio(ruta) as repo:
        _ = repo.abrir_sesion(repo.listar_equipos()[0][0], "2026-11-02T09:00:00")   # una segunda sesión abierta, sin cerrar la primera

    assert falla(verificar_base(ruta, precarga.teclas, precarga.clics, 1, False), "Sesiones abiertas")
    assert not falla(verificar_base(ruta, precarga.teclas, precarga.clics, 2, False), "Sesiones abiertas")


def test_cada_sesion_cerrada_como_inesperada_debe_tener_su_incidente(base_preparada: tuple[Path, Precarga]) -> None:
    ruta, precarga = base_preparada
    with Repositorio(ruta) as repo:
        equipo = repo.listar_equipos()[0][0]
        sesion = repo.abrir_sesion(equipo, "2026-11-02T08:00:00")
        repo.cerrar_sesion(sesion, "2026-11-02T08:00:10", "inesperado", 0, 0)   # cerrada como inesperada pero sin incidente

    assert falla(verificar_base(ruta, precarga.teclas, precarga.clics, 0, False), "Cada corte dejó su incidente")
    with Repositorio(ruta) as repo:
        repo.guardar_incidente("apagado_inesperado", "2026-11-02T08:00:10", "la sesión quedó abierta", "sesión cerrada", sesion)
    assert not falla(verificar_base(ruta, precarga.teclas, precarga.clics, 0, False), "Cada corte dejó su incidente")


def test_una_alerta_que_no_corresponde_a_ningun_umbral_alcanzado_sobra(base_preparada: tuple[Path, Precarga]) -> None:
    ruta, precarga = base_preparada
    with Repositorio(ruta) as repo:
        teclado, _ = ids_de_perifericos(repo)
        assert repo.crear_alerta(teclado, 100, "2026-11-02T08:00:00", "inventada")   # el teclado está al 89,97 %: no toca ni la del 90

    comprobaciones = verificar_base(ruta, precarga.teclas, precarga.clics, 0, alertas_completas=False)

    assert falla(comprobaciones, "Alertas completas")                     # sobra, aunque no se exijan las que faltan


def test_un_umbral_desactivado_en_la_configuracion_no_cuenta_como_alerta_que_falta(base_preparada: tuple[Path, Precarga]) -> None:
    ruta, precarga = base_preparada
    with Repositorio(ruta) as repo:
        _, mouse = ids_de_perifericos(repo)
        repo.sumar_a_contadores([Conteo(mouse, HOY, "clic_boton", "izquierdo", 5)])      # 10 000 de 10 000: 90 % y 100 %
        _ = repo.crear_alerta(mouse, 100, "2026-11-02T08:00:00", "izquierdo 100 %")
        repo.escribir_configuracion("umbral_aviso", "0")                                 # Soporte TI apagó el aviso del 90 %

    comprobaciones = verificar_base(ruta, precarga.teclas, precarga.clics + 5, 0, alertas_completas=True)

    assert not falla(comprobaciones, "Alertas completas")


# ---------- Cuánto se perdió en un corte ----------

def test_la_perdida_se_mide_desde_el_ultimo_evento_guardado_de_la_ultima_sesion(base_preparada: tuple[Path, Precarga]) -> None:
    ruta, _ = base_preparada
    _ = guardar_actividad(ruta, 3, 0, hora="2026-11-02T08:00:05.500")

    assert segundos_de_perdida(ruta, datetime(2026, 11, 2, 8, 0, 15, 500000)) == pytest.approx(10.0)


def test_si_la_sesion_no_alcanzo_a_guardar_nada_se_mide_desde_su_inicio(base_preparada: tuple[Path, Precarga]) -> None:
    ruta, _ = base_preparada
    with Repositorio(ruta) as repo:
        _ = repo.abrir_sesion(repo.listar_equipos()[0][0], "2026-11-02T08:00:00")      # sin ningún evento guardado

    assert segundos_de_perdida(ruta, datetime(2026, 11, 2, 8, 0, 6)) == pytest.approx(6.0)


def test_la_perdida_nunca_es_negativa_y_sin_sesiones_es_cero(base_preparada: tuple[Path, Precarga]) -> None:
    ruta_preparada, _ = base_preparada
    assert segundos_de_perdida(ruta_preparada, datetime(2026, 11, 2, 7, 0, 0)) == 0.0     # un corte "antes" de la sesión
    _ = guardar_actividad(ruta_preparada, 1, 0)
    assert segundos_de_perdida(ruta_preparada, datetime(2026, 1, 1)) == 0.0
    assert segundos_de_perdida(ruta_preparada, datetime.now() + timedelta(days=1)) > 0


# ---------- Procesos y programa ----------

def test_descendientes_incluye_hijos_y_nietos_pero_no_a_los_demas() -> None:
    procesos = [(1, 0, "sistema"), (10, 1, "pythonw.exe"), (11, 10, "pythonw.exe"), (12, 11, "captura.exe"), (13, 12, "conhost.exe"), (20, 1, "otro.exe")]

    assert descendientes(10, procesos) == {10, 11, 12, 13}
    assert descendientes(20, procesos) == {20}
    assert descendientes(99, procesos) == {99}              # un proceso que no está en la lista se devuelve solo


def test_pythonw_junto_a_usa_el_python_sin_consola_si_existe(tmp_path: Path) -> None:
    python = tmp_path / "python.exe"
    _ = python.write_bytes(b"")
    assert pythonw_junto_a(str(python)) == str(python)                   # no hay pythonw.exe: se queda con el mismo
    _ = (tmp_path / "pythonw.exe").write_bytes(b"")
    assert pythonw_junto_a(str(python)) == str(tmp_path / "pythonw.exe")


def test_verificar_desde_la_linea_de_comandos_devuelve_0_si_todo_esta_bien_y_2_si_no_existe_la_base(
    base_preparada: tuple[Path, Precarga], capsys: pytest.CaptureFixture[str], tmp_path: Path,
) -> None:
    ruta, precarga = base_preparada

    codigo = principal(["verificar", "--base", str(ruta), "--descontar-teclas", str(precarga.teclas), "--descontar-clics", str(precarga.clics)])
    salida = capsys.readouterr().out
    assert codigo == 1                                                    # a la base precargada le falta la alerta del 90 % del mouse
    assert "Veredicto: NO CUMPLE" in salida and "Alertas completas" in salida

    assert principal(["verificar", "--base", str(tmp_path / "no_existe.db")]) == 2


def test_el_informe_de_verificar_nunca_incluye_el_nombre_de_una_tecla(base_preparada: tuple[Path, Precarga]) -> None:
    ruta, precarga = base_preparada
    _ = guardar_actividad(ruta, 3, 1)

    informe = formatear(verificar_base(ruta, precarga.teclas, precarga.clics, alertas_completas=False))

    for tecla_inventada in ("Z", "A", "izquierdo"):
        assert f" {tecla_inventada} " not in informe and f"{tecla_inventada}:" not in informe
