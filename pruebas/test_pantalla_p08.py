"""Pruebas de la pantalla P08 · Configuración (RNF9, RNF10, RF17, RF23) y de sus dos diálogos.

Con qué datos: bases SQLite temporales con los modelos de ejemplo del esquema (teclado K120 y mouse B100), un servidor SMTP falso
en memoria y un almacén de credenciales con un backend falso (nunca el Administrador de credenciales real ni la red; el fixture
`sin_servicios_reales` lo garantiza). La cuenta, el servidor y la contraseña son inventados (`ejemplo.test`). La mayoría de las
pruebas son de funciones puras y no abren ninguna ventana; las de la ventana se omiten solas si Python no trae Tk.
Comprueba: la lectura y la validación del formulario, que los avisos se guarden como "90"/"100"/"0", que NINGUNA contraseña llegue a
la tabla `configuracion`, el estado de la contraseña (que solo dice si existe), el correo de prueba y sus fallas con frases fijas,
el alta, el cambio y el borrado de límites, y los widgets (tabla, botones Editar y Eliminar, mensajes y correo de prueba en otro hilo).

Se relaciona con: usa `ui/pantallas/pantalla_p08.py`, `ui/pantallas/formulario_correo.py`, `ui/pantallas/dialogo_limite.py`,
`ui/pantallas/dialogo_contrasena.py`,
`servicio/notificador.py`, `servicio/evaluador.py`, `comun/credenciales.py`, `comun/repositorio.py` y `pruebas/test_notificador.py`
(sus servidores y backends falsos) · lo ejecuta pytest.
"""
import gc
import smtplib
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

try:
    import tkinter as tk
except ImportError:
    pytest.skip("Tkinter no disponible", allow_module_level=True)

from comun.credenciales import AlmacenCredenciales
from comun.repositorio import Repositorio
from pruebas.ayudas_base import consultar
from pruebas.test_notificador import BackendFalso, ServidorFalso
from servicio.notificador import MOTIVO_AUTENTICACION
from ui.aplicacion import Aplicacion
from ui.pantallas import pantalla_p08
from ui.pantallas.dialogo_contrasena import guardar_contrasena, validar_contrasena
from ui.pantallas.dialogo_limite import (
    descripcion_del_modelo,
    guardar_limite,
    interpretar_limite,
    nombre_del_tipo_de_conteo,
    tipos_de_conteo_de,
)
from ui.pantallas.formulario_correo import (
    ValoresDeCorreo,
    configuracion_de_correo,
    estado_de_la_contrasena,
    guardar_valores,
    leer_valores,
    probar_correo,
    validar_valores,
)
from ui.pantallas.pantalla_p08 import PantallaP08, con_miles, fila_de_limite

REMITENTE = "alertas@ejemplo.test"
CONTRASENA = "clave-inventada-0001"
VALORES = ValoresDeCorreo(
    aviso_90=True, aviso_100=True, destinatarios="soporte@ejemplo.test, jefe@ejemplo.test",
    servidor="smtp.ejemplo.test", puerto="587", remitente=REMITENTE,
)


@pytest.fixture(autouse=True)
def sin_servicios_reales(monkeypatch: pytest.MonkeyPatch) -> None:
    """Todas las pantallas de estas pruebas usan un almacén y un servidor falsos: ninguna toca las credenciales reales ni la red."""
    falso = BackendFalso()
    monkeypatch.setattr(pantalla_p08, "fabrica_de_almacen", lambda: AlmacenCredenciales(falso))
    monkeypatch.setattr(pantalla_p08, "fabrica_de_conexion", ServidorFalso().abrir)


@pytest.fixture
def repo(tmp_path: Path) -> Iterator[Repositorio]:
    """Un repositorio nuevo con los modelos y límites de ejemplo del esquema."""
    with Repositorio(tmp_path / "eventos.db") as repositorio:
        yield repositorio


@pytest.fixture
def almacen() -> AlmacenCredenciales:
    """Un almacén de credenciales con un backend falso vacío."""
    return AlmacenCredenciales(BackendFalso())


# ---------- Funciones puras de los límites ----------

def test_con_miles_usa_un_espacio_como_en_el_mockup() -> None:
    assert [con_miles(n) for n in (5, 999, 1_000, 20_000, 1_500_000)] == ["5", "999", "1 000", "20 000", "1 500 000"]


def test_la_fila_de_un_limite_dice_modelo_vid_pid_tipo_y_limite_y_se_identifica_con_el_id(repo: Repositorio) -> None:
    fila = fila_de_limite(next(f for f in repo.listar_limites() if f.modelo == "K120"))

    assert fila.valores == ("Logitech K120", "046D:C31C", "Pulsaciones por tecla", "20 000")
    assert fila.id is not None and fila.id.isdigit()


def test_un_modelo_desconocido_se_nombra_una_sola_vez(repo: Repositorio) -> None:
    desconocido = repo.obtener_o_crear_modelo("1234", "5678", "teclado")
    repo.guardar_limite(desconocido, "pulsacion_tecla", 30_000)

    fila = next(fila_de_limite(f) for f in repo.listar_limites() if f.vid == "1234")

    assert fila.valores[0] == "desconocido"          # no "desconocido desconocido"
    assert descripcion_del_modelo("desconocido", "desconocido", "1234", "5678") == "desconocido (1234:5678)"


def test_los_nombres_y_los_tipos_de_conteo_por_modelo() -> None:
    assert nombre_del_tipo_de_conteo("clic_boton") == "Clics por botón"
    assert nombre_del_tipo_de_conteo("otro_tipo") == "otro_tipo"
    assert tipos_de_conteo_de("teclado") == ("pulsacion_tecla",)
    assert tipos_de_conteo_de("mouse") == ("clic_boton", "scroll_paso")
    assert tipos_de_conteo_de("joystick") == ()


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [("20000", 20_000), ("20 000", 20_000), ("20,000", 20_000), ("20.000", 20_000), ("  15000 ", 15_000), ("1", 1)],
)
def test_interpretar_limite_acepta_numeros_con_separadores_de_miles(texto: str, esperado: int) -> None:
    assert interpretar_limite(texto) == (esperado, None)


@pytest.mark.parametrize("texto", ["", "   ", "abc", "20k", "-5", "1.5e3", "0", "000", "99999999999"])
def test_interpretar_limite_rechaza_lo_que_no_es_un_entero_positivo_razonable(texto: str) -> None:
    numero, aviso = interpretar_limite(texto)
    assert numero is None and aviso


def test_guardar_limite_crea_o_cambia_el_limite_y_devuelve_none(repo: Repositorio) -> None:
    teclado = next(m for m in repo.listar_modelos() if m.tipo == "teclado")

    assert guardar_limite(repo, teclado.id, "pulsacion_tecla", "25 000") is None
    assert guardar_limite(repo, teclado.id, "pulsacion_tecla", "25 000") is None   # repetir no duplica
    assert [(f.modelo, f.limite) for f in repo.listar_limites() if f.modelo == "K120"] == [("K120", 25_000)]


def test_guardar_limite_avisa_en_lugar_de_fallar(repo: Repositorio) -> None:
    teclado = next(m for m in repo.listar_modelos() if m.tipo == "teclado")
    antes = repo.listar_limites()

    assert "modelo" in str(guardar_limite(repo, None, "pulsacion_tecla", "100")).lower()
    assert "qué se cuenta" in str(guardar_limite(repo, teclado.id, None, "100"))
    assert guardar_limite(repo, teclado.id, "pulsacion_tecla", "abc") is not None
    assert "catálogo" in str(guardar_limite(repo, 9_999, "pulsacion_tecla", "100"))   # el modelo ya no existe
    assert repo.listar_limites() == antes


# ---------- El formulario del correo ----------

def test_leer_valores_sin_configurar_trae_los_avisos_activos_y_el_puerto_587(repo: Repositorio) -> None:
    valores = leer_valores(repo)

    assert valores.aviso_90 and valores.aviso_100
    assert valores.puerto == "587"
    assert valores.remitente == "" and valores.destinatarios == ""


def test_guardar_y_leer_los_valores_da_lo_mismo(repo: Repositorio) -> None:
    guardar_valores(repo, VALORES)

    assert leer_valores(repo) == VALORES


def test_los_avisos_se_guardan_como_90_100_o_0_y_el_evaluador_los_entiende(repo: Repositorio) -> None:
    guardar_valores(repo, ValoresDeCorreo(False, True, "", "", "587", ""))

    assert repo.leer_configuracion("umbral_aviso") == "0"          # desactivado
    assert repo.leer_configuracion("umbral_critico") == "100"      # activo
    assert leer_valores(repo).aviso_90 is False and leer_valores(repo).aviso_100 is True


def test_guardar_limpia_los_espacios_y_ordena_los_destinatarios(repo: Repositorio) -> None:
    guardar_valores(repo, ValoresDeCorreo(True, True, " a@ejemplo.test ;  b@ejemplo.test ,, ", "  smtp.ejemplo.test ", " 587 ", " yo@ejemplo.test "))

    assert repo.leer_configuracion("destinatarios") == "a@ejemplo.test, b@ejemplo.test"
    assert repo.leer_configuracion("smtp_servidor") == "smtp.ejemplo.test"
    assert repo.leer_configuracion("smtp_remitente") == "yo@ejemplo.test"


def test_ninguna_clave_de_configuracion_guarda_la_contrasena(ruta_con_contrasena: tuple[Path, str]) -> None:
    ruta, secreto = ruta_con_contrasena
    todo = str(consultar(ruta, "SELECT clave, valor FROM configuracion"))

    assert secreto not in todo
    assert "contrasena" not in todo.lower() and "contraseña" not in todo.lower()


@pytest.fixture
def ruta_con_contrasena(tmp_path: Path, almacen: AlmacenCredenciales) -> Iterator[tuple[Path, str]]:
    """Una base donde se guardó el formulario y, aparte, la contraseña en el almacén. Devuelve la ruta y la contraseña."""
    ruta = tmp_path / "con_contrasena.db"
    with Repositorio(ruta) as repo:
        guardar_valores(repo, VALORES)
        almacen.guardar_contrasena(REMITENTE, CONTRASENA)
    yield ruta, CONTRASENA


def test_un_formulario_correcto_no_tiene_avisos() -> None:
    assert validar_valores(VALORES) == []


def test_el_formulario_puede_quedar_vacio_salvo_el_puerto() -> None:
    assert validar_valores(ValoresDeCorreo(True, True, "", "", "587", "")) == []


@pytest.mark.parametrize(
    ("campo", "valor"),
    [("destinatarios", "sin-arroba"), ("destinatarios", "a@ejemplo.test, malo"), ("remitente", "no-es-correo"),
     ("servidor", "smtp ejemplo test"), ("puerto", "abc"), ("puerto", "0"), ("puerto", "70000"), ("puerto", "")],
)
def test_un_campo_con_forma_invalida_da_un_aviso_que_no_repite_lo_escrito(campo: str, valor: str) -> None:
    avisos = validar_valores(replace(VALORES, **{campo: valor}))

    assert len(avisos) == 1
    assert valor not in avisos[0] or valor == ""          # el aviso no copia el contenido del campo (podría ser un correo)


def test_configuracion_de_correo_exige_servidor_remitente_destinatarios_y_puerto() -> None:
    completa = configuracion_de_correo(VALORES)
    assert completa is not None
    assert (completa.servidor, completa.puerto, completa.remitente) == ("smtp.ejemplo.test", 587, REMITENTE)
    assert completa.destinatarios == ("soporte@ejemplo.test", "jefe@ejemplo.test")
    for campo, vacio in (("servidor", ""), ("remitente", ""), ("destinatarios", ""), ("puerto", "x")):
        assert configuracion_de_correo(replace(VALORES, **{campo: vacio})) is None


# ---------- La contraseña ----------

def test_el_estado_de_la_contrasena_solo_dice_si_existe_nunca_cual_es(almacen: AlmacenCredenciales) -> None:
    assert estado_de_la_contrasena(almacen, "") == ("Primero escribe la cuenta remitente", False)
    assert estado_de_la_contrasena(almacen, REMITENTE) == ("Sin contraseña guardada", False)

    almacen.guardar_contrasena(REMITENTE, CONTRASENA)
    texto, guardada = estado_de_la_contrasena(almacen, REMITENTE)

    assert (texto, guardada) == ("Contraseña guardada", True)
    assert CONTRASENA not in texto


def test_validar_contrasena_pide_que_no_este_vacia_y_que_coincida() -> None:
    assert validar_contrasena("", "") is not None
    assert validar_contrasena("una", "otra") is not None
    assert validar_contrasena("misma", "misma") is None
    assert "una" not in str(validar_contrasena("una", "otra")).split()      # el aviso no repite lo escrito


def test_guardar_contrasena_la_manda_al_almacen_para_la_cuenta_remitente(almacen: AlmacenCredenciales) -> None:
    assert guardar_contrasena(almacen, REMITENTE, CONTRASENA, CONTRASENA) is None
    assert almacen.leer_contrasena(REMITENTE) == CONTRASENA


def test_guardar_contrasena_avisa_si_no_hay_cuenta_o_no_coincide_y_no_guarda_nada(almacen: AlmacenCredenciales) -> None:
    assert guardar_contrasena(almacen, "  ", CONTRASENA, CONTRASENA) is not None
    assert guardar_contrasena(almacen, REMITENTE, CONTRASENA, "otra") is not None
    assert almacen.leer_contrasena(REMITENTE) is None


# ---------- El correo de prueba ----------

def test_probar_correo_envia_a_los_destinatarios_con_la_contrasena_guardada(almacen: AlmacenCredenciales) -> None:
    almacen.guardar_contrasena(REMITENTE, CONTRASENA)
    servidor = ServidorFalso()

    texto, bien = probar_correo(VALORES, almacen, servidor.abrir)

    assert bien and "enviado" in texto
    assert servidor.credenciales_recibidas == [(REMITENTE, CONTRASENA)]
    assert servidor.mensajes[0]["To"] == "soporte@ejemplo.test, jefe@ejemplo.test"


def test_probar_correo_pide_completar_el_formulario_y_guardar_la_contrasena(almacen: AlmacenCredenciales) -> None:
    servidor = ServidorFalso()

    texto, bien = probar_correo(replace(VALORES, destinatarios=""), almacen, servidor.abrir)
    assert not bien and "Completa" in texto

    texto, bien = probar_correo(VALORES, almacen, servidor.abrir)           # formulario completo pero sin contraseña guardada
    assert not bien and "Cambiar contraseña" in texto
    assert servidor.conexiones_abiertas == 0                                # no se intentó conectar


def test_probar_correo_si_el_servidor_falla_dice_el_motivo_con_una_frase_fija(almacen: AlmacenCredenciales) -> None:
    almacen.guardar_contrasena(REMITENTE, CONTRASENA)
    servidor = ServidorFalso()
    servidor.error_al_autenticar = smtplib.SMTPAuthenticationError(535, f"{REMITENTE} {CONTRASENA}".encode())

    texto, bien = probar_correo(VALORES, almacen, servidor.abrir)

    assert not bien and MOTIVO_AUTENTICACION in texto
    for secreto in (REMITENTE, CONTRASENA, "ejemplo.test"):
        assert secreto not in texto


# ---------- La pantalla en una ventana ----------

def propiedad(widget: tk.Misc, nombre: str) -> str:
    """El valor de una opción de un widget de Tk como texto. `cget` no tiene tipo definido y a veces devuelve un objeto de Tcl, no un `str`."""
    return str(cast(object, widget.cget(nombre)))


def abrir_ventana(repo: Repositorio, ruta: Path) -> Aplicacion:
    """Abre la ventana (oculta) o salta la prueba si no hay Tk disponible."""
    try:
        ventana = Aplicacion(repo, ruta)
    except tk.TclError as error:
        pytest.skip(f"No se pudo abrir Tkinter: {error}")
    _ = ventana.withdraw()
    return ventana


@pytest.fixture
def pantalla(repo: Repositorio, tmp_path: Path) -> Iterator[PantallaP08]:
    """La pantalla P08 ya mostrada, dentro de una ventana oculta que se destruye al terminar la prueba."""
    ventana: Aplicacion | None = abrir_ventana(repo, tmp_path / "eventos.db")
    elegida: PantallaP08 | None = None
    try:
        ventana.mostrar("p08")
        elegida = cast(PantallaP08, ventana.pantalla("p08"))
        assert isinstance(elegida, PantallaP08)
        yield elegida
    finally:
        ventana.destroy()
        # Las variables de Tk (`StringVar`, `BooleanVar`) de la pantalla se liberan al recolectar la basura. Si eso pasa en otro hilo
        # (por ejemplo, el del servicio de `test_principal.py`), Tk espera un segundo por cada una y la suite se arrastra. Se
        # recolectan aquí, en el hilo de la ventana, nada más cerrarla.
        ventana = None
        elegida = None
        _ = gc.collect()


def esperar(condicion: Callable[[], bool], pantalla: PantallaP08, tiempo: float = 10.0) -> bool:
    """Procesa los eventos de la ventana hasta que se cumpla `condicion` o pase `tiempo`. Devuelve si se cumplió."""
    limite = time.monotonic() + tiempo
    while time.monotonic() < limite:
        pantalla.update()
        if condicion():
            return True
        time.sleep(0.02)
    return False


def test_la_pantalla_muestra_los_tres_limites_de_ejemplo_y_el_formulario_con_sus_valores_por_defecto(pantalla: PantallaP08) -> None:
    assert pantalla.tabla.cantidad() == 3
    assert pantalla.aviso_90.get() and pantalla.aviso_100.get()
    assert pantalla.puerto.get() == "587"
    assert pantalla.estado_contrasena.get() == "Primero escribe la cuenta remitente"


def test_editar_y_eliminar_estan_desactivados_hasta_elegir_una_fila(pantalla: PantallaP08) -> None:
    assert propiedad(pantalla.boton_editar, "state") == "disabled"
    assert propiedad(pantalla.boton_eliminar, "state") == "disabled"

    primera = pantalla.tabla.arbol.get_children()[0]
    pantalla.tabla.arbol.selection_set(primera)
    pantalla.update()

    assert propiedad(pantalla.boton_editar, "state") == "normal"
    assert propiedad(pantalla.boton_eliminar, "state") == "normal"
    assert pantalla.boton_agregar.winfo_exists()


def test_sin_limites_la_pantalla_lo_explica_en_lugar_de_quedar_en_blanco(repo: Repositorio, pantalla: PantallaP08) -> None:
    for limite in repo.listar_limites():
        repo.eliminar_limite(limite.id)

    pantalla.al_mostrar()

    assert pantalla.tabla.cantidad() == 0
    assert "Todavía no hay límites" in propiedad(pantalla.sin_limites, "text")


def test_guardar_cambios_escribe_el_formulario_en_la_base_y_lo_confirma(repo: Repositorio, pantalla: PantallaP08) -> None:
    pantalla.aviso_90.set(False)
    pantalla.destinatarios.set("soporte@ejemplo.test")
    pantalla.servidor.set("smtp.ejemplo.test")
    pantalla.remitente.set(REMITENTE)

    pantalla.guardar()

    assert repo.leer_configuracion("umbral_aviso") == "0"
    assert repo.leer_configuracion("destinatarios") == "soporte@ejemplo.test"
    assert repo.leer_configuracion("smtp_remitente") == REMITENTE
    assert "Cambios guardados" in pantalla.mensaje.get()


def test_guardar_con_un_dato_invalido_no_guarda_nada_y_lo_dice(repo: Repositorio, pantalla: PantallaP08) -> None:
    pantalla.puerto.set("abc")
    pantalla.servidor.set("smtp.ejemplo.test")

    pantalla.guardar()

    assert repo.leer_configuracion("smtp_servidor") == "smtp.gmail.com"   # sigue el valor de fábrica: no se guardó ni el campo que estaba bien
    assert "puerto" in pantalla.mensaje.get().lower()


def test_cancelar_descarta_lo_escrito_y_vuelve_a_lo_guardado(pantalla: PantallaP08) -> None:
    pantalla.servidor.set("lo-que-escribi.ejemplo.test")
    pantalla.aviso_100.set(False)

    pantalla.cancelar()

    assert pantalla.servidor.get() == "smtp.gmail.com"          # el valor de fábrica que ya estaba guardado
    assert pantalla.aviso_100.get() is True


def test_el_estado_de_la_contrasena_sigue_a_la_cuenta_guardada_y_nunca_muestra_la_contrasena(pantalla: PantallaP08) -> None:
    pantalla.remitente.set(REMITENTE)
    pantalla.guardar()
    assert pantalla.estado_contrasena.get() == "Sin contraseña guardada"

    pantalla.almacen.guardar_contrasena(REMITENTE, CONTRASENA)
    pantalla.al_mostrar()

    assert pantalla.estado_contrasena.get() == "Contraseña guardada"
    assert CONTRASENA not in pantalla.estado_contrasena.get() + pantalla.mensaje.get()
    assert CONTRASENA not in str(consultar(pantalla.contexto.ruta_db, "SELECT valor FROM configuracion"))


def test_cambiar_contrasena_sin_cuenta_guardada_pide_escribirla_primero(pantalla: PantallaP08) -> None:
    pantalla.cambiar_contrasena()

    assert "cuenta remitente" in pantalla.mensaje.get()


@pytest.mark.parametrize("tamano", ["1000x640", "900x560"])
def test_el_aviso_de_resultado_y_los_botones_se_ven_con_la_ventana_inicial_y_con_la_mas_baja_permitida(
    pantalla: PantallaP08, tamano: str,
) -> None:
    # Regresión: con el orden de empaquetado anterior, el aviso quedaba con 1 píxel de alto y "Cambios guardados", "Correo de prueba
    # enviado" y los errores no se veían; con el tamaño mínimo desaparecían hasta los botones (se encontró probando en Windows).
    # Tk no reparte el espacio en una ventana oculta (todo mide 1 píxel), así que se muestra, pero fuera de la pantalla (a 20 000 px) y
    # solo durante esta prueba: nadie la ve.
    ventana = pantalla.winfo_toplevel()
    ventana.geometry(f"{tamano}+20000+20000")
    ventana.deiconify()
    pantalla.update()
    pantalla.puerto.set("abc")
    pantalla.guardar()                                         # deja un aviso de error en la etiqueta
    pantalla.update()

    assert pantalla.mensaje.get() != ""
    for nombre, componente in (("el aviso", pantalla.etiqueta_mensaje), ("Enviar correo de prueba", pantalla.boton_probar)):
        assert componente.winfo_height() > 10, f"{nombre} quedó aplastado ({componente.winfo_height()} px) con la ventana de {tamano}"
        base = componente.winfo_y() + componente.winfo_height() if componente.master is pantalla else (
            componente.master.winfo_y() + componente.master.winfo_height()
        )
        assert base <= pantalla.winfo_height(), f"{nombre} se sale por abajo con la ventana de {tamano}"


def test_el_correo_de_prueba_se_envia_en_otro_hilo_y_el_resultado_aparece_al_terminar(
    pantalla: PantallaP08, monkeypatch: pytest.MonkeyPatch,
) -> None:
    servidor = ServidorFalso()
    monkeypatch.setattr(pantalla_p08, "fabrica_de_conexion", servidor.abrir)
    pantalla.almacen.guardar_contrasena(REMITENTE, CONTRASENA)
    pantalla.destinatarios.set("soporte@ejemplo.test")
    pantalla.servidor.set("smtp.ejemplo.test")
    pantalla.remitente.set(REMITENTE)

    pantalla.enviar_prueba()
    assert propiedad(pantalla.boton_probar, "state") == "disabled"       # no se puede lanzar otra mientras corre

    assert esperar(lambda: "enviado" in pantalla.mensaje.get(), pantalla)
    assert propiedad(pantalla.boton_probar, "state") == "normal"
    assert len(servidor.mensajes) == 1


def test_el_correo_de_prueba_con_el_formulario_incompleto_no_abre_ninguna_conexion(
    pantalla: PantallaP08, monkeypatch: pytest.MonkeyPatch,
) -> None:
    servidor = ServidorFalso()
    monkeypatch.setattr(pantalla_p08, "fabrica_de_conexion", servidor.abrir)
    pantalla.servidor.set("smtp.ejemplo.test")                          # faltan el remitente y los destinatarios

    pantalla.enviar_prueba()

    assert esperar(lambda: "Completa" in pantalla.mensaje.get(), pantalla)
    assert servidor.conexiones_abiertas == 0
