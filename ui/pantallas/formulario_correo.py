"""Lógica del formulario de alertas por correo de la pantalla P08 (RNF9, RNF10, issue #34), sin dibujar nada.

Por qué es un archivo aparte: el archivo de la pantalla (`pantalla_p08.py`) solo puede tener la clase de la pantalla (regla de
`docs/interfaz.md`), y esta parte no dibuja: lee y guarda los ajustes del correo, los valida, dice si hay contraseña guardada y
envía el correo de prueba. Así se prueba sin abrir una ventana (`pruebas/test_pantalla_p08.py`).

Cómo funciona: `ValoresDeCorreo` es lo que dice el formulario (los avisos del 90 % y del 100 %, los destinatarios, el servidor, el
puerto y el remitente). `leer_valores` y `guardar_valores` lo pasan desde y hacia la tabla `configuracion`; los avisos se guardan
como "90"/"100" cuando están activos y "0" cuando no, que es lo que lee el evaluador (RF19). `validar_valores` devuelve avisos para
la persona que nunca repiten lo escrito (podría ser un correo o un servidor). La contraseña NUNCA está aquí ni en la base: solo se
consulta si existe (`estado_de_la_contrasena`) y se usa para el correo de prueba (`probar_correo`), con mensajes de frase fija
(RNF10).

Se relaciona con: usa `comun/repositorio.py` (`configuracion`), `comun/credenciales.py` (`AlmacenCredenciales`),
`servicio/evaluador.py` (claves de los umbrales) y `servicio/notificador.py` (`enviar_correo_de_prueba` y los destinatarios) · lo usa
`ui/pantallas/pantalla_p08.py` y lo prueba `pruebas/test_pantalla_p08.py`.
"""
from dataclasses import dataclass

from comun.credenciales import AlmacenCredenciales, ErrorDeCredenciales
from comun.repositorio import Repositorio
from servicio.evaluador import CLAVES_DE_UMBRALES, VALOR_DESACTIVADO
from servicio.notificador import (
    ConfiguracionDeCorreo,
    ErrorDeEnvio,
    FabricaDeConexion,
    conexion_smtp_real,
    destinatarios_de,
    enviar_correo_de_prueba,
)

PUERTO_POR_DEFECTO = "587"  # SMTP con TLS (STARTTLS)


@dataclass(frozen=True, slots=True)
class ValoresDeCorreo:
    """Lo que dice el formulario de alertas por correo. Todos los textos tal como se escribieron; la contraseña no está aquí."""

    aviso_90: bool
    aviso_100: bool
    destinatarios: str
    servidor: str
    puerto: str
    remitente: str


def leer_valores(repo: Repositorio) -> ValoresDeCorreo:
    """Lee de `configuracion` lo que muestra el formulario. Un aviso está activo salvo que valga "0" (ver el evaluador)."""
    def activo(clave: str) -> bool:
        """True si el aviso de esa clave no fue desactivado; una clave que no existe cuenta como activa."""
        return repo.leer_configuracion(clave) != VALOR_DESACTIVADO

    return ValoresDeCorreo(
        aviso_90=activo(CLAVES_DE_UMBRALES[90]),
        aviso_100=activo(CLAVES_DE_UMBRALES[100]),
        destinatarios=repo.leer_configuracion("destinatarios") or "",
        servidor=repo.leer_configuracion("smtp_servidor") or "",
        puerto=repo.leer_configuracion("smtp_puerto") or PUERTO_POR_DEFECTO,
        remitente=repo.leer_configuracion("smtp_remitente") or "",
    )


def _puerto_valido(texto: str) -> bool:
    """True si el texto es un número de puerto entre 1 y 65535."""
    return texto.isdigit() and 0 < int(texto) < 65536


def validar_valores(valores: ValoresDeCorreo) -> list[str]:
    """Revisa el formulario y devuelve los avisos para la persona (lista vacía si todo está bien).

    Los campos de correo pueden quedar vacíos (se completan después), pero lo que se escriba debe tener forma válida. Los avisos
    nunca repiten el contenido de un campo: así un correo o un servidor no aparece en un mensaje.
    """
    avisos: list[str] = []
    partes = [parte.strip() for parte in valores.destinatarios.replace(";", ",").split(",") if parte.strip()]
    if any("@" not in parte or " " in parte for parte in partes):
        avisos.append("Algún destinatario no parece un correo válido. Sepáralos con coma (por ejemplo, a@empresa.com, b@empresa.com).")
    remitente = valores.remitente.strip()
    if remitente and ("@" not in remitente or " " in remitente):
        avisos.append("La cuenta remitente no parece un correo válido.")
    if valores.servidor.strip() and " " in valores.servidor.strip():
        avisos.append("El servidor SMTP no puede tener espacios (por ejemplo, smtp.gmail.com).")
    if not _puerto_valido(valores.puerto.strip()):
        avisos.append("El puerto debe ser un número entre 1 y 65535 (el de SMTP con TLS es 587).")
    return avisos


def guardar_valores(repo: Repositorio, valores: ValoresDeCorreo) -> None:
    """Guarda el formulario en `configuracion`. No guarda ninguna contraseña (RNF10). Los textos se guardan sin espacios al borde.

    Los casilleros se guardan como el valor del umbral ("90" o "100") cuando están activos y "0" cuando no.
    """
    repo.escribir_configuracion(CLAVES_DE_UMBRALES[90], "90" if valores.aviso_90 else VALOR_DESACTIVADO)
    repo.escribir_configuracion(CLAVES_DE_UMBRALES[100], "100" if valores.aviso_100 else VALOR_DESACTIVADO)
    repo.escribir_configuracion("destinatarios", ", ".join(destinatarios_de(valores.destinatarios)) if valores.destinatarios.strip() else "")
    repo.escribir_configuracion("smtp_servidor", valores.servidor.strip())
    repo.escribir_configuracion("smtp_puerto", valores.puerto.strip())
    repo.escribir_configuracion("smtp_remitente", valores.remitente.strip())


def configuracion_de_correo(valores: ValoresDeCorreo) -> ConfiguracionDeCorreo | None:
    """La configuración lista para enviar, o None si falta el servidor, el remitente, algún destinatario o el puerto no es válido."""
    destinatarios = destinatarios_de(valores.destinatarios)
    puerto = valores.puerto.strip()
    if not valores.servidor.strip() or "@" not in valores.remitente or not destinatarios or not _puerto_valido(puerto):
        return None
    return ConfiguracionDeCorreo(valores.servidor.strip(), int(puerto), valores.remitente.strip(), destinatarios)


def estado_de_la_contrasena(almacen: AlmacenCredenciales, remitente: str) -> tuple[str, bool]:
    """(texto, está_guardada) para mostrar junto al botón. Nunca devuelve la contraseña: solo si existe."""
    if not remitente.strip():
        return "Primero escribe la cuenta remitente", False
    try:
        guardada = almacen.leer_contrasena(remitente.strip()) is not None
    except ErrorDeCredenciales:
        return "No se pudo consultar el Administrador de credenciales", False
    return ("Contraseña guardada", True) if guardada else ("Sin contraseña guardada", False)


def probar_correo(
    valores: ValoresDeCorreo, almacen: AlmacenCredenciales, fabrica: FabricaDeConexion = conexion_smtp_real,
) -> tuple[str, bool]:
    """Envía el correo de prueba con lo que dice el formulario. Devuelve (mensaje para la persona, si salió bien).

    Los mensajes son frases fijas: nunca incluyen el servidor, los correos ni la contraseña (RNF10).
    """
    configuracion = configuracion_de_correo(valores)
    if configuracion is None:
        return "Completa el servidor, el puerto, la cuenta remitente y al menos un destinatario antes de enviar la prueba.", False
    try:
        contrasena = almacen.leer_contrasena(configuracion.remitente)
    except ErrorDeCredenciales:
        return "No se pudo leer la contraseña del Administrador de credenciales.", False
    if not contrasena:
        return "Guarda primero la contraseña de la cuenta remitente con «Cambiar contraseña…».", False
    try:
        enviar_correo_de_prueba(configuracion, contrasena, fabrica)
    except ErrorDeEnvio as error:
        return f"No se pudo enviar el correo de prueba: {error}.", False
    return "Correo de prueba enviado. Revisa la bandeja de los destinatarios.", True
