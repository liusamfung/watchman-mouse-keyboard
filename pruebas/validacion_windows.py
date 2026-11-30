#!/usr/bin/env python3
"""Validación del sistema en un PC con Windows (issue #36): retraso, ventanas y apagado brusco.

Qué comprueba, cada cosa con su subcomando (`python -m pruebas.validacion_windows <subcomando>`, desde la raíz del repositorio):

- `retraso` (RNF1): corre el capturador real, le inyecta teclas inofensivas (F13 y F14), movimientos del mouse y pasos de la rueda
  con `SendInput`, y mide cuánto tarda cada evento en llegar a Python (debe ser menos de 1 s). Lo hace una vez en reposo y otra
  con todos los núcleos ocupados.
- `ventanas` (RNF11): arranca el servicio completo con `pythonw` y el capturador real, y revisa todos los procesos que cuelgan de
  él: no debe haber **ninguna ventana visible** ni ningún intérprete con consola (`python.exe`, `cmd.exe`…). Un `conhost.exe` sin
  ventana es normal (el capturador se lanza con CREATE_NO_WINDOW) y solo se cuenta.
- `apagado` (RNF12): arranca el servicio con el capturador simulado sobre una base con los contadores ya cerca del 90 % y del
  100 %, lo mata de golpe (como un apagón del programa) varias veces y, tras cada corte, revisa la base con `verificar`.
- `verificar --base RUTA`: revisa una base que ya existe. Sirve después de apagar el equipo de verdad (ver la parte K de
  `docs/pruebas-en-windows.md`).
- `todo`: los tres primeros, uno tras otro.

Qué revisa `verificar` (todo sin leer ninguna tecla: solo totales): que la base no esté dañada; que la suma de los contadores
coincida con los eventos guardados (como los eventos y los contadores se guardan juntos en una sola transacción, si coinciden no
se perdió ni se duplicó nada a medias); que cada sesión interrumpida haya quedado cerrada como "inesperada" con su incidente; y que
las alertas del 90 % y del 100 % estén todas y una sola vez cada una.

Lo que NO puede garantizar ningún programa: al cortar de golpe se pierde lo que aún no se había guardado (el servicio guarda cada
10 s). `apagado` mide cuánto fue en cada corte y exige que no pase de 12 s.

Privacidad (RNF4): las teclas inyectadas son F13 y F14 (no existen en un teclado normal), los contadores precargados usan teclas
inventadas y el informe solo contiene totales y porcentajes: nunca una tecla pulsada.

Cómo funciona por dentro: las partes que usan la API de Windows (`SendInput`, `EnumWindows`, la lista de procesos) están juntas y
protegidas con `sys.platform == "win32"`; el resto (revisar la base, calcular, dar formato) es Python normal y se prueba en
`pruebas/test_validacion_windows.py` en cualquier sistema.

Se relaciona con: usa `pruebas/manual_windows.py` (el recolector y el informe del retraso), `servicio/principal.py` (el servicio que
se lanza), `comun/repositorio.py` (para preparar la base de prueba) y `docs/base-de-datos/schema.sql` (las tablas que se revisan) ·
lo prueba `pruebas/test_validacion_windows.py` y lo explica `docs/pruebas-en-windows.md`.
"""
import argparse
import ctypes
import json
import os
import random
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import cast, final

from comun.repositorio import Conteo, Repositorio
from pruebas.manual_windows import Resumen, cumple, dar_formato, ejecutar_prueba

RAIZ = Path(__file__).resolve().parent.parent
NOMBRE_DE_EQUIPO = "PC-VALIDACION"
CAPTURADOR_POR_DEFECTO = RAIZ / "capturador" / "build" / "captura.exe"
LIMITE_DE_PERDIDA_S = 12.0  # el servicio guarda cada 10 s (RNF12): un corte puede perder como mucho eso, más un margen
UMBRALES = (90, 100)
CERCA_DEL_90 = 17_995  # contador precargado de cada tecla inventada, para cruzar el 90 % de 20 000 en pocas pulsaciones
CERCA_DEL_100 = 9_995  # contador precargado de cada botón, para cruzar el 100 % de 10 000 clics
TECLAS_PRECARGADAS = tuple("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")  # teclas inventadas para el ejemplo (RNF4)
VK_F13, VK_F14 = 0x7C, 0x7D  # teclas virtuales que no existen en un teclado normal: no escriben nada en ninguna ventana


# ---------- Resultados ----------

@dataclass(frozen=True, slots=True)
class Comprobacion:
    """El resultado de una comprobación: su nombre, si pasó y una línea de detalle (sin teclas)."""

    nombre: str
    paso: bool
    detalle: str


def formatear(comprobaciones: Sequence[Comprobacion]) -> str:
    """El informe en texto: una línea por comprobación, con `[ OK ]` o `[FALLA]`, y el veredicto final."""
    lineas = [f"  [{'OK' if c.paso else 'FALLA':^5}] {c.nombre}: {c.detalle}" for c in comprobaciones]
    veredicto = "CUMPLE" if comprobaciones and all(c.paso for c in comprobaciones) else "NO CUMPLE"
    return "\n".join([*lineas, f"  Veredicto: {veredicto}"])


def todas_pasaron(comprobaciones: Sequence[Comprobacion]) -> bool:
    """True si hay comprobaciones y ninguna falló."""
    return bool(comprobaciones) and all(c.paso for c in comprobaciones)


# ---------- Revisar una base de datos (sin API de Windows) ----------

def _un_numero(conexion: sqlite3.Connection, sql: str, parametros: tuple[object, ...] = ()) -> int:
    """El primer valor de la primera fila de una consulta, como entero (0 si no hay fila o es NULL)."""
    fila = cast(tuple[object, ...] | None, conexion.execute(sql, parametros).fetchone())
    valor = fila[0] if fila else 0
    return int(valor) if isinstance(valor, int | float) else 0


def _umbrales_activos(conexion: sqlite3.Connection) -> tuple[int, ...]:
    """Los umbrales que Soporte TI no desactivó en la pantalla Configuración ("0" en `umbral_aviso` o `umbral_critico`)."""
    claves = {90: "umbral_aviso", 100: "umbral_critico"}
    activos: list[int] = []
    for umbral in UMBRALES:
        fila = cast(tuple[object, ...] | None, conexion.execute("SELECT valor FROM configuracion WHERE clave = ?", (claves[umbral],)).fetchone())
        if fila is None or fila[0] != "0":
            activos.append(umbral)
    return tuple(activos)


def _alertas_esperadas(conexion: sqlite3.Connection) -> set[tuple[int, int]]:
    """Los pares (periférico, umbral) que DEBERÍAN tener alerta según los contadores y los límites. Solo cuenta totales, no teclas.

    El límite es por elemento: el porcentaje de cada tipo sale del elemento más gastado (ver `UsoDeConteo` en el repositorio).
    """
    activos = _umbrales_activos(conexion)
    filas = cast(list[tuple[int, int, int]], conexion.execute("""
        SELECT p.id, MAX(t.total), l.limite
        FROM periferico p
        JOIN limite_modelo l ON l.id_modelo = p.id_modelo
        JOIN (SELECT id_periferico, tipo_conteo, elemento, SUM(cantidad) AS total
              FROM contador_diario GROUP BY id_periferico, tipo_conteo, elemento) t
          ON t.id_periferico = p.id AND t.tipo_conteo = l.tipo_conteo
        WHERE p.activo = 1
        GROUP BY p.id, l.tipo_conteo, l.limite
    """).fetchall())
    esperadas: set[tuple[int, int]] = set()
    for id_periferico, mayor_uso, limite in filas:
        for umbral in activos:
            if mayor_uso * 100 >= umbral * limite:  # sin decimales: 18 000 de 20 000 es justo el 90 %
                esperadas.add((id_periferico, umbral))
    return esperadas


def verificar_base(
    ruta: Path, precarga_teclas: int = 0, precarga_clics: int = 0, sesiones_abiertas_permitidas: int = 1, alertas_completas: bool = True,
) -> list[Comprobacion]:
    """Revisa que una base de datos esté sana y coherente después de cortes bruscos (RNF12). Solo lee; no cambia nada.

    precarga_teclas, precarga_clics: lo que había en los contadores antes de empezar, para descontarlo de la suma (la prueba de
        `apagado` precarga contadores; en una base real son 0).
    sesiones_abiertas_permitidas: cuántas sesiones pueden seguir abiertas (la que está corriendo, o la que acaba de cortarse).
    alertas_completas: si es False, una alerta que falta no cuenta como falla. Un corte justo entre guardar los contadores y
        evaluarlos la deja sin crear hasta que el servicio vuelva a iniciar y reevalúe (ver `Guardador.iniciar`).
    """
    conexion = sqlite3.connect(f"file:{ruta.as_posix()}?mode=ro", uri=True)  # solo lectura: esta herramienta nunca modifica la base
    try:
        resultado: list[Comprobacion] = []

        integridad = cast(list[tuple[str]], conexion.execute("PRAGMA integrity_check").fetchall())
        foraneas = cast(list[tuple[object, ...]], conexion.execute("PRAGMA foreign_key_check").fetchall())
        sana = integridad == [("ok",)] and not foraneas
        resultado.append(Comprobacion("Base sin daños", sana, "integridad correcta y sin referencias rotas" if sana else f"integridad: {integridad[:1]}, referencias rotas: {len(foraneas)}"))

        # Los eventos y los contadores se guardan JUNTOS en una sola transacción (`guardar_lote`): si un corte cayera en medio,
        # no entraría ninguna de las dos cosas. Por eso la suma de los contadores debe coincidir exacto con los eventos guardados:
        # si sobrara algo en uno, se habría guardado a medias o repetido.
        pulsaciones = _un_numero(conexion, "SELECT SUM(cantidad) FROM contador_diario WHERE tipo_conteo = 'pulsacion_tecla'") - precarga_teclas
        eventos_de_teclas = _un_numero(conexion, "SELECT COUNT(*) FROM evento WHERE tipo_evento = 'tecla_presionada'")
        resultado.append(Comprobacion("Pulsaciones = contadores", pulsaciones == eventos_de_teclas, f"{eventos_de_teclas} eventos y {pulsaciones} en los contadores"))
        clics = _un_numero(conexion, "SELECT SUM(cantidad) FROM contador_diario WHERE tipo_conteo = 'clic_boton'") - precarga_clics
        eventos_de_clics = _un_numero(conexion, "SELECT COUNT(*) FROM evento WHERE tipo_evento IN ('clic_izquierdo', 'clic_derecho')")
        resultado.append(Comprobacion("Clics = contadores", clics == eventos_de_clics, f"{eventos_de_clics} eventos y {clics} en los contadores"))

        abiertas = _un_numero(conexion, "SELECT COUNT(*) FROM sesion WHERE fin IS NULL")
        inesperadas = _un_numero(conexion, "SELECT COUNT(*) FROM sesion WHERE tipo_cierre = 'inesperado'")
        incidentes = _un_numero(conexion, "SELECT COUNT(*) FROM incidente WHERE tipo = 'apagado_inesperado'")
        resultado.append(Comprobacion("Sesiones abiertas", abiertas <= sesiones_abiertas_permitidas, f"{abiertas} abierta(s), se permiten {sesiones_abiertas_permitidas}"))
        resultado.append(Comprobacion("Cada corte dejó su incidente", inesperadas == incidentes, f"{inesperadas} sesión(es) cerradas como inesperadas y {incidentes} incidente(s)"))

        repetidas = _un_numero(conexion, "SELECT COUNT(*) FROM (SELECT 1 FROM alerta GROUP BY id_periferico, umbral HAVING COUNT(*) > 1)")
        resultado.append(Comprobacion("Alertas sin duplicar", repetidas == 0, "ninguna alerta repetida" if repetidas == 0 else f"{repetidas} alerta(s) repetida(s)"))
        existentes = {(int(fila[0]), int(fila[1])) for fila in cast(list[tuple[int, int]], conexion.execute("SELECT id_periferico, umbral FROM alerta").fetchall())}
        esperadas = _alertas_esperadas(conexion)
        faltan = esperadas - existentes
        sobran = existentes - esperadas
        detalle_alertas = f"{len(existentes)} alerta(s); deberían ser {len(esperadas)}; faltan {len(faltan)}, sobran {len(sobran)}"
        resultado.append(Comprobacion("Alertas completas", not sobran and (not faltan or not alertas_completas), detalle_alertas))
        return resultado
    finally:
        conexion.close()


def segundos_de_perdida(ruta: Path, momento_del_corte: datetime) -> float:
    """Cuántos segundos de la ÚLTIMA sesión no llegaron a guardarse antes del corte (RNF12).

    Se mide desde el último evento guardado de esa sesión o, si no se guardó ninguno, desde que la sesión empezó: así un arranque
    corto (que se cortó antes del primer guardado) no se confunde con el hueco que hay entre una ejecución y la siguiente.
    Devuelve 0 si no hay sesiones.
    """
    conexion = sqlite3.connect(f"file:{ruta.as_posix()}?mode=ro", uri=True)
    try:
        sesion = cast(tuple[object, ...] | None, conexion.execute("SELECT id, inicio FROM sesion ORDER BY id DESC LIMIT 1").fetchone())
        if sesion is None or not isinstance(sesion[1], str):
            return 0.0
        ultimo = cast(tuple[object, ...] | None, conexion.execute("SELECT MAX(fecha_hora) FROM evento WHERE id_sesion = ?", (sesion[0],)).fetchone())
    finally:
        conexion.close()
    desde = datetime.fromisoformat(sesion[1])
    if ultimo is not None and isinstance(ultimo[0], str):
        desde = max(desde, datetime.fromisoformat(ultimo[0]))
    return max(0.0, (momento_del_corte - desde).total_seconds())


@dataclass(frozen=True, slots=True)
class Precarga:
    """Lo que se puso a propósito en los contadores antes de la prueba, para descontarlo al comparar con los eventos."""

    teclas: int
    clics: int


def preparar_base(ruta: Path) -> Precarga:
    """Crea una base con un teclado K120 y un mouse B100 de ejemplo y sus contadores cerca del 90 % y del 100 % del límite.

    Así, las pocas pulsaciones y clics que genera el simulador bastan para cruzar los umbrales y crear alertas durante la prueba.
    Las teclas son inventadas (RNF4). Los modelos y sus límites (20 000 pulsaciones por tecla; 10 000 clics por botón) salen de los
    datos de ejemplo del esquema.
    """
    hoy = date.today().isoformat()
    with Repositorio(ruta) as repo:
        equipo = repo.obtener_o_crear_equipo(NOMBRE_DE_EQUIPO)
        teclado, _ = repo.obtener_o_crear_periferico(equipo, repo.obtener_o_crear_modelo("046D", "C31C", "teclado"), hoy)
        mouse, _ = repo.obtener_o_crear_periferico(equipo, repo.obtener_o_crear_modelo("046D", "C077", "mouse"), hoy)
        conteos = [Conteo(teclado, hoy, "pulsacion_tecla", tecla, CERCA_DEL_90) for tecla in TECLAS_PRECARGADAS]
        conteos += [Conteo(mouse, hoy, "clic_boton", boton, CERCA_DEL_100) for boton in ("izquierdo", "derecho")]
        repo.sumar_a_contadores(conteos)
    return Precarga(teclas=CERCA_DEL_90 * len(TECLAS_PRECARGADAS), clics=CERCA_DEL_100 * 2)


# ---------- La API de Windows ----------

def _exigir_windows() -> None:
    """Sale con un mensaje claro si se ejecuta en otro sistema: estas pruebas solo tienen sentido en Windows (RNF2)."""
    if sys.platform != "win32":
        raise SystemExit("Esta validación solo funciona en Windows: usa Raw Input y el Programador de procesos de Windows.")


def pythonw_junto_a(python: str) -> str:
    """El `pythonw.exe` (el Python sin consola) que está junto a `python`. Si no existe, devuelve el mismo `python`."""
    candidato = Path(python).with_name("pythonw.exe")
    return str(candidato) if candidato.exists() else python


def inyectar_entradas(segundos: float, parar: threading.Event) -> None:
    """Inyecta entradas inofensivas con `SendInput` durante `segundos` o hasta que se active `parar`.

    Usa las teclas F13 y F14 (no escriben nada en ninguna ventana), movimientos de 1 píxel del mouse que vuelven a su lugar y pasos
    de la rueda. NO hace clics: un clic caería sobre lo que haya bajo el cursor.
    """
    if sys.platform != "win32":
        return
    from ctypes import wintypes

    @final
    class _EntradaDeMouse(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("datos", wintypes.DWORD),
                    ("banderas", wintypes.DWORD), ("tiempo", wintypes.DWORD), ("extra", ctypes.c_size_t)]

    @final
    class _EntradaDeTeclado(ctypes.Structure):
        _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("banderas", wintypes.DWORD),
                    ("tiempo", wintypes.DWORD), ("extra", ctypes.c_size_t)]

    @final
    class _Union(ctypes.Union):
        _fields_ = [("mouse", _EntradaDeMouse), ("teclado", _EntradaDeTeclado)]

    @final
    class _Entrada(ctypes.Structure):
        _fields_ = [("tipo", wintypes.DWORD), ("u", _Union)]

    def enviar(entrada: _Entrada) -> None:
        """Manda una entrada a Windows."""
        _ = cast(object, ctypes.windll.user32.SendInput(1, ctypes.byref(entrada), ctypes.sizeof(_Entrada)))

    def tecla(vk: int, soltar: bool) -> None:
        """Pulsa o suelta una tecla virtual."""
        enviar(_Entrada(1, _Union(teclado=_EntradaDeTeclado(vk, 0, 2 if soltar else 0, 0, 0))))

    def mover(dx: int) -> None:
        """Mueve el mouse `dx` píxeles en horizontal (movimiento relativo)."""
        enviar(_Entrada(0, _Union(mouse=_EntradaDeMouse(dx, 0, 0, 0x0001, 0, 0))))

    def rueda(pasos: int) -> None:
        """Gira la rueda `pasos` pasos (positivo, hacia arriba)."""
        enviar(_Entrada(0, _Union(mouse=_EntradaDeMouse(0, 0, ctypes.c_ulong(pasos * 120 & 0xFFFFFFFF).value, 0x0800, 0, 0))))

    fin = time.monotonic() + segundos
    vuelta = 0
    while time.monotonic() < fin and not parar.is_set():
        vk = VK_F13 if vuelta % 2 == 0 else VK_F14
        tecla(vk, soltar=False)
        time.sleep(0.02)
        tecla(vk, soltar=True)
        mover(1)
        time.sleep(0.04)
        mover(-1)
        if vuelta % 10 == 0:
            rueda(1 if vuelta % 20 == 0 else -1)
        vuelta += 1
        time.sleep(0.04)


def listar_procesos() -> list[tuple[int, int, str]]:
    """Todos los procesos de Windows como (pid, pid del padre, nombre), con una consulta de PowerShell."""
    _exigir_windows()
    salida = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, Name | ConvertTo-Json -Compress"],
        capture_output=True, text=True, timeout=60, check=True,
    ).stdout
    datos = cast(list[dict[str, object]], json.loads(salida))
    return [(int(cast(int, d["ProcessId"])), int(cast(int, d["ParentProcessId"])), str(d["Name"])) for d in datos]


def descendientes(raiz: int, procesos: Sequence[tuple[int, int, str]]) -> set[int]:
    """Los pids de `raiz` y de todos los procesos que cuelgan de él (hijos, nietos…)."""
    hijos: dict[int, list[int]] = {}
    for pid, padre, _nombre in procesos:
        hijos.setdefault(padre, []).append(pid)
    encontrados = {raiz}
    pendientes = [raiz]
    while pendientes:
        for hijo in hijos.get(pendientes.pop(), []):
            if hijo not in encontrados:
                encontrados.add(hijo)
                pendientes.append(hijo)
    return encontrados


@dataclass(frozen=True, slots=True)
class VentanaVista:
    """Una ventana de nivel superior que pertenece a uno de los procesos revisados."""

    pid: int
    clase: str
    visible: bool


def ventanas_de(pids: set[int]) -> list[VentanaVista]:
    """Todas las ventanas de nivel superior (visibles u ocultas) de esos procesos, con `EnumWindows`."""
    _exigir_windows()
    from ctypes import wintypes

    encontradas: list[VentanaVista] = []
    user32 = ctypes.windll.user32
    tipo_callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def al_enumerar(ventana: int, _parametro: int) -> bool:
        """Anota la ventana si es de uno de los procesos."""
        pid = wintypes.DWORD()
        _ = cast(object, user32.GetWindowThreadProcessId(ventana, ctypes.byref(pid)))
        identificador = pid.value
        if identificador in pids:
            nombre = ctypes.create_unicode_buffer(256)
            _ = cast(object, user32.GetClassNameW(ventana, nombre, 256))
            encontradas.append(VentanaVista(identificador, str(cast(object, nombre.value)), bool(cast(object, user32.IsWindowVisible(ventana)))))
        return True

    _ = cast(object, user32.EnumWindows(tipo_callback(al_enumerar), 0))
    return encontradas


def matar_arbol(pid: int) -> None:
    """Termina un proceso y todos sus hijos de golpe, sin avisarles (como un corte de luz del programa). Usa `taskkill /F /T`."""
    _ = subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, check=False, timeout=60)


# ---------- Las tres validaciones ----------

def validar_retraso(capturador: Path, segundos: float, con_carga: bool) -> list[Comprobacion]:
    """RNF1: mide cuánto tarda cada evento real en llegar a Python, en reposo y con todos los núcleos ocupados."""
    _exigir_windows()
    resultado: list[Comprobacion] = []
    for nombre, carga in (("en reposo", False), ("con todos los núcleos ocupados", True)):
        if carga and not con_carga:
            continue
        ocupados = [subprocess.Popen([sys.executable, "-c", "while True: pass"]) for _ in range(os.cpu_count() or 2)] if carga else []
        parar = threading.Event()
        hilo = threading.Thread(target=inyectar_entradas, args=(segundos, parar), daemon=True)
        hilo.start()
        try:
            resumen: Resumen = ejecutar_prueba([str(capturador)], segundos)
        finally:
            parar.set()
            hilo.join(timeout=5)
            for proceso in ocupados:
                proceso.kill()
        print(dar_formato(resumen, segundos), flush=True)
        maximo = max(resumen.retrasos_ms, default=0.0)
        resultado.append(Comprobacion(f"Retraso {nombre}", cumple(resumen), f"{resumen.total} eventos, máximo {maximo:.1f} ms (límite 1000 ms), {resumen.caidas} caída(s)"))
    return resultado


def control_de_deteccion() -> Comprobacion:
    """Control positivo: abre una ventana de Tk que SÍ es visible y comprueba que la detección la ve.

    Sin esto, "0 ventanas visibles" no distinguiría entre "no hay ventanas" y "la detección no funciona".
    """
    codigo = "import tkinter as tk; r = tk.Tk(); r.after(5000, r.destroy); r.mainloop()"
    proceso = subprocess.Popen([sys.executable, "-c", codigo], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(2.5)
        vistas = ventanas_de(descendientes(proceso.pid, listar_procesos()))
    finally:
        proceso.kill()
    visibles = sum(1 for v in vistas if v.visible)
    return Comprobacion("Control: la detección ve una ventana visible", visibles >= 1, f"vio {visibles} visible(s) y {len(vistas) - visibles} oculta(s) en una ventana de prueba")


def validar_ventanas(capturador: Path, segundos: float) -> list[Comprobacion]:
    """RNF11: arranca el servicio completo, como lo haría el Programador de tareas, y busca ventanas en todo su árbol de procesos."""
    _exigir_windows()
    carpeta = Path(tempfile.mkdtemp(prefix="validacion_ventanas_"))
    parar = threading.Event()
    hilo = threading.Thread(target=inyectar_entradas, args=(segundos, parar), daemon=True)
    servicio = subprocess.Popen(
        [pythonw_junto_a(sys.executable), "-m", "servicio.principal", "--base", str(carpeta / "eventos.db"),
         "--capturador", str(capturador), "--equipo", NOMBRE_DE_EQUIPO],
        cwd=RAIZ, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        hilo.start()
        time.sleep(min(segundos, 6.0))  # deja que arranque el capturador y cree su ventana oculta
        procesos = listar_procesos()
        arbol = descendientes(servicio.pid, procesos)
        nombres = sorted({nombre for pid, _padre, nombre in procesos if pid in arbol})
        ventanas = ventanas_de(arbol)
        visibles = [v for v in ventanas if v.visible]
        # Intérpretes con consola: el servicio debe correr con `pythonw`. Un `conhost.exe` NO cuenta: el gestor lanza el capturador
        # con CREATE_NO_WINDOW, que le da una consola sin ventana alojada en un `conhost.exe` invisible (ver `servicio/gestor_subproceso.py`).
        consolas = [nombre for pid, _padre, nombre in procesos if pid in arbol and nombre.lower() in ("cmd.exe", "powershell.exe", "python.exe")]
        hosts_de_consola = sum(1 for pid, _padre, nombre in procesos if pid in arbol and nombre.lower() == "conhost.exe")
        vivo = servicio.poll() is None
    finally:
        parar.set()
        hilo.join(timeout=5)
        matar_arbol(servicio.pid)
        shutil.rmtree(carpeta, ignore_errors=True)
    return [
        control_de_deteccion(),
        Comprobacion("El servicio quedó corriendo", vivo and "captura.exe" in nombres, f"procesos del servicio: {', '.join(nombres)}"),
        Comprobacion("Ninguna ventana visible", not visibles, f"{len(visibles)} visible(s) y {len(ventanas) - len(visibles)} oculta(s)"
                     + (f" (clases visibles: {sorted({v.clase for v in visibles})})" if visibles else "")),
        Comprobacion("Ningún intérprete con consola", not consolas,
                     f"el servicio corre con pythonw; {hosts_de_consola} consola(s) sin ventana" if not consolas else f"procesos con consola: {consolas}"),
    ]


def validar_apagado(capturador: Path, ciclos: int, semilla: int) -> list[Comprobacion]:
    """RNF12: mata el servicio de golpe `ciclos` veces y revisa la base después de cada corte y al final."""
    _exigir_windows()
    azar = random.Random(semilla)
    carpeta = Path(tempfile.mkdtemp(prefix="validacion_apagado_"))
    ruta = carpeta / "eventos.db"
    precarga = preparar_base(ruta)
    comando = [pythonw_junto_a(sys.executable), "-m", "servicio.principal", "--base", str(ruta), "--capturador", str(capturador),
               "--equipo", NOMBRE_DE_EQUIPO, "--simulado", "--intervalo-ms", "5"]
    resultado: list[Comprobacion] = []
    perdidas: list[float] = []
    try:
        for ciclo in range(1, ciclos + 2):  # un arranque más que cortes: el último comprueba la recuperación
            servicio = subprocess.Popen(comando, cwd=RAIZ, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            # Más de 10 s para que el servicio llegue a guardar al menos una vez; el resto es azar, para cortar en momentos distintos.
            time.sleep(11.0 + azar.random() * 5.0 if ciclo <= ciclos else 6.0)
            corte = datetime.now()
            matar_arbol(servicio.pid)
            time.sleep(1.0)
            perdida = segundos_de_perdida(ruta, corte)
            perdidas.append(perdida)
            es_el_ultimo = ciclo == ciclos + 1
            fallas = [c for c in verificar_base(ruta, precarga.teclas, precarga.clics, alertas_completas=es_el_ultimo) if not c.paso]
            estado = "sin problemas en la base" if not fallas else "PROBLEMAS: " + "; ".join(f.nombre for f in fallas)
            print(f"  Corte {ciclo}/{ciclos + 1}: se perdieron {perdida:.1f} s de datos; {estado}", flush=True)
        final = verificar_base(ruta, precarga.teclas, precarga.clics, alertas_completas=True)
        resultado.extend(final)
        peor = max(perdidas)
        resultado.append(Comprobacion("Pérdida máxima por corte", peor <= LIMITE_DE_PERDIDA_S, f"{peor:.1f} s (límite {LIMITE_DE_PERDIDA_S:g} s: se guarda cada 10 s)"))
        resultado.append(Comprobacion("Cortes realizados", True, f"{ciclos + 1} arranques y cortes de golpe sobre la misma base"))
    finally:
        shutil.rmtree(carpeta, ignore_errors=True)
    return resultado


# ---------- La línea de comandos ----------

class Opciones(argparse.Namespace):
    """Opciones de la línea de comandos, con sus valores por defecto y tipos."""

    subcomando: str = ""
    capturador: str = str(CAPTURADOR_POR_DEFECTO)
    segundos: float = 15.0
    sin_carga: bool = False
    ciclos: int = 5
    semilla: int = 36
    base: str = ""
    descontar_teclas: int = 0
    descontar_clics: int = 0


def leer_argumentos(argumentos: Sequence[str] | None = None) -> Opciones:
    """Lee la línea de comandos. Cada subcomando acepta solo las opciones que le sirven."""
    analizador = argparse.ArgumentParser(prog="python -m pruebas.validacion_windows", description=__doc__.split("\n\n")[0] if __doc__ else None)
    subcomandos = analizador.add_subparsers(dest="subcomando", required=True)
    for nombre in ("retraso", "ventanas", "apagado", "todo"):
        sub = subcomandos.add_parser(nombre)
        _ = sub.add_argument("--capturador", default=str(CAPTURADOR_POR_DEFECTO), help="ruta de captura.exe")
        if nombre in ("retraso", "ventanas", "todo"):
            _ = sub.add_argument("--segundos", type=float, default=15.0, help="duración de cada medición")
        if nombre in ("retraso", "todo"):
            _ = sub.add_argument("--sin-carga", action="store_true", help="no repetir la medición con los núcleos ocupados")
        if nombre in ("apagado", "todo"):
            _ = sub.add_argument("--ciclos", type=int, default=5, help="cuántas veces cortar el servicio de golpe")
            _ = sub.add_argument("--semilla", type=int, default=36, help="semilla del azar de los momentos de corte")
    verificar = subcomandos.add_parser("verificar", help="revisa una base de datos que ya existe")
    _ = verificar.add_argument("--base", required=True, help="archivo de la base de datos a revisar")
    _ = verificar.add_argument("--descontar-teclas", type=int, default=0, help="pulsaciones que ya había en los contadores")
    _ = verificar.add_argument("--descontar-clics", type=int, default=0, help="clics que ya había en los contadores")
    return analizador.parse_args(argumentos, namespace=Opciones())


def principal(argumentos: Sequence[str] | None = None) -> int:
    """Ejecuta el subcomando pedido, imprime el informe y devuelve 0 si todo cumplió o 1 si algo falló."""
    opciones = leer_argumentos(argumentos)
    capturador = Path(opciones.capturador)
    if opciones.subcomando != "verificar" and not capturador.exists():
        print(f"No se encuentra {capturador}. Compílalo (ver capturador/README.md) o indica la ruta con --capturador.", file=sys.stderr)
        return 2
    comprobaciones: list[Comprobacion] = []
    if opciones.subcomando in ("retraso", "todo"):
        print("== RNF1: retraso hasta Python ==", flush=True)
        comprobaciones += validar_retraso(capturador, opciones.segundos, con_carga=not opciones.sin_carga)
    if opciones.subcomando in ("ventanas", "todo"):
        print("== RNF11: ninguna ventana ==", flush=True)
        comprobaciones += validar_ventanas(capturador, opciones.segundos)
    if opciones.subcomando in ("apagado", "todo"):
        print("== RNF12: apagado brusco ==", flush=True)
        comprobaciones += validar_apagado(capturador, opciones.ciclos, opciones.semilla)
    if opciones.subcomando == "verificar":
        ruta = Path(opciones.base)
        if not ruta.exists():
            print(f"No existe la base de datos: {ruta}", file=sys.stderr)
            return 2
        print(f"== Revisión de {ruta.name} ==")
        comprobaciones += verificar_base(ruta, opciones.descontar_teclas, opciones.descontar_clics)
    print("\nResultado")
    print(formatear(comprobaciones))
    return 0 if todas_pasaron(comprobaciones) else 1


if __name__ == "__main__":
    sys.exit(principal())
