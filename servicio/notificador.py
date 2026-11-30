"""Notificador de alertas por correo (RF20): envía a Soporte TI las alertas `pendiente` y reintenta las que fallan.

Qué hace: cada cierto tiempo revisa las alertas pendientes que ya les toca (las nuevas y las que esperan un
reintento), arma un correo en español por cada una, lo envía por SMTP con TLS (puerto 587) y la marca como
`enviada`. Si no se puede enviar, anota el intento con su motivo y calcula cuándo reintentar: al minuto, a los 5
minutos y luego cada 15 (`servicio/reintentos.py`). Lo que no se envió queda `pendiente` en la base, así que se
reenvía en la siguiente sesión sin perderse (RNF12). La alerta ya estaba guardada como `pendiente` antes de
llegar aquí: lo hizo el evaluador (RF19).

Cómo funciona una ronda (`enviar_pendientes`):
1. Se queda con las alertas pendientes cuyo `proximo_reintento` ya pasó o no existe.
2. Lee de `configuracion` el servidor, el puerto, el remitente y los destinatarios, y la contraseña del
   Administrador de credenciales (`comun/credenciales.py`). Si falta algo, todas esas alertas fallan con el
   motivo "falta configurar el correo": el intento queda anotado y se reintenta según el calendario.
3. Abre UNA conexión SMTP para todas las alertas de la ronda (no una por alerta), inicia TLS y se autentica.
4. Envía cada alerta y la marca enviada; si un envío falla, anota el intento de esa alerta con su motivo.
5. Si hubo fallas, deja un solo incidente `error_envio` por ronda (RF10), no uno por alerta.

Seguridad y privacidad (RNF10, RNF4, RNF11): el servidor, los correos y la contraseña nunca se escriben en
logs, en `ultimo_error` ni en `incidente`: los motivos son frases fijas por categoría de error y, como mucho,
el código numérico del servidor. El módulo no usa `print` ni `logging`. El trabajador no ve nada: un fallo
solo queda en la base (RNF11). El texto del correo incluye el elemento más gastado del `detalle` de la alerta
(por ejemplo "F20 91 %", con una tecla inventada) porque a Soporte TI le sirve saber qué reemplazar.

Por qué el SMTP y el reloj se reciben por parámetro: así las pruebas usan un servidor falso (sin red) y una
hora fija, y el servicio real usa `smtplib.SMTP` y `datetime.now`.

Se relaciona con: usa `comun/repositorio.py` (tablas `alerta`, `configuracion`, `incidente`, `equipo` y
`periferico`), `comun/credenciales.py` (la contraseña), `servicio/reintentos.py` (cuándo reintentar) y
`servicio/sesion.py` (`texto_iso`) · lo arranca `servicio/principal.py` junto con el guardador, la pantalla
`ui/pantallas/pantalla_p08.py` usa `enviar_correo_de_prueba` (botón "Enviar correo de prueba") y lo prueba
`pruebas/test_notificador.py`.
"""
import smtplib
import sqlite3
import ssl
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage, Message
from typing import Protocol

from comun.credenciales import AlmacenCredenciales, ErrorDeCredenciales
from comun.repositorio import FilaAlerta, Repositorio, ResumenPeriferico
from servicio.reintentos import proximo_reintento
from servicio.sesion import texto_iso

INTERVALO_DE_REVISION = 30.0  # segundos entre rondas; el calendario de reintentos (1 min como mínimo) manda sobre el envío
TIEMPO_MAXIMO_SMTP = 30.0  # segundos que se espera a una operación del servidor antes de darla por fallida
ESPERA_AL_CERRAR = 5.0  # segundos que se espera al hilo al detener el servicio
PUERTO_SMTP_POR_DEFECTO = 587  # SMTP con TLS (STARTTLS)

# Motivos que se guardan en `alerta.ultimo_error` y en `incidente.detalle`. Son frases fijas: nunca el texto del
# error del servidor, que podría traer el correo, el servidor o parte de una credencial (RNF10).
MOTIVO_SIN_CONFIGURAR = "falta configurar el correo (servidor, remitente, destinatarios o contraseña)"
MOTIVO_SIN_CONTRASENA = "no se pudo leer la contraseña del Administrador de credenciales"
MOTIVO_SIN_CONEXION = "no se pudo conectar con el servidor de correo"
MOTIVO_AUTENTICACION = "el servidor de correo rechazó la autenticación"
MOTIVO_RECHAZADO = "el servidor de correo rechazó el mensaje"
MOTIVO_SMTP = "error del protocolo SMTP"

ACCION_REINTENTAR = "se reintentará más tarde"


class ConexionSmtp(Protocol):
    """Lo que el notificador usa de `smtplib.SMTP`. Las pruebas usan una conexión falsa con estos mismos métodos."""

    def ehlo(self) -> object:
        """Saluda al servidor."""
        ...

    def starttls(self, *, context: ssl.SSLContext | None = None) -> object:
        """Pasa la conexión a TLS."""
        ...

    def login(self, user: str, password: str) -> object:
        """Se autentica con el servidor."""
        ...

    def send_message(self, msg: Message, /) -> object:
        """Envía un mensaje."""
        ...

    def quit(self) -> object:
        """Cierra la conexión."""
        ...


type FabricaDeConexion = Callable[[str, int], ConexionSmtp]


def conexion_smtp_real(servidor: str, puerto: int) -> ConexionSmtp:
    """Abre una conexión `smtplib.SMTP` con un tiempo máximo, para que un servidor caído no cuelgue el hilo."""
    return smtplib.SMTP(servidor, puerto, timeout=TIEMPO_MAXIMO_SMTP)


@dataclass(frozen=True, slots=True)
class ResultadoDeRonda:
    """Qué pasó en una ronda de envío: cuántas alertas se enviaron y a cuántas les falló el intento."""

    enviadas: int
    fallidas: int


@dataclass(frozen=True, slots=True)
class ConfiguracionDeCorreo:
    """Los ajustes del correo ya leídos y validados. La contraseña no se guarda aquí: se pide al almacén al enviar."""

    servidor: str
    puerto: int
    remitente: str
    destinatarios: tuple[str, ...]


class ErrorDeEnvio(Exception):
    """No se pudo enviar el correo de prueba. El mensaje es una frase fija, sin servidor, correos ni contraseña (RNF10)."""


def abrir_sesion_smtp(fabrica: FabricaDeConexion, configuracion: ConfiguracionDeCorreo, contrasena: str) -> ConexionSmtp:
    """Conecta con el servidor, inicia TLS y se autentica. Si algo falla, cierra la conexión y deja subir el error."""
    conexion = fabrica(configuracion.servidor, configuracion.puerto)
    try:
        _ = conexion.ehlo()
        # Contexto por defecto: verifica el certificado del servidor, para que nadie pueda interceptar la contraseña.
        _ = conexion.starttls(context=ssl.create_default_context())
        _ = conexion.ehlo()  # después de STARTTLS hay que saludar otra vez: el servidor olvida lo anterior
        _ = conexion.login(configuracion.remitente, contrasena)
    except BaseException:
        cerrar_conexion_smtp(conexion)
        raise
    return conexion


def cerrar_conexion_smtp(conexion: ConexionSmtp) -> None:
    """Cierra la conexión sin dejar subir errores: si ya estaba caída, no hay nada que hacer."""
    try:
        _ = conexion.quit()
    except (smtplib.SMTPException, OSError):
        pass


def enviar_correo_de_prueba(
    configuracion: ConfiguracionDeCorreo, contrasena: str, fabrica: FabricaDeConexion = conexion_smtp_real,
) -> None:
    """Envía un correo corto a los destinatarios para comprobar el servidor, la cuenta y la contraseña (pantalla Configuración).

    No toca la base ni ninguna alerta. Lanza ErrorDeEnvio con una frase fija si falla: nunca el texto del error del
    servidor, porque podría traer el correo, el servidor o parte de una credencial (RNF10).
    """
    mensaje = EmailMessage()
    mensaje["From"] = configuracion.remitente
    mensaje["To"] = ", ".join(configuracion.destinatarios)
    mensaje["Subject"] = "Correo de prueba del Capturador de Eventos de Entrada"
    mensaje.set_content("\n".join([
        "Soporte TI:",
        "",
        "Este es un correo de prueba. Si lo está leyendo, el servidor, la cuenta remitente y la contraseña están bien "
        + "configurados y los avisos de desgaste de periféricos llegarán a esta dirección.",
        "",
        "Este mensaje lo envía automáticamente el sistema Capturador de Eventos de Entrada.",
    ]))
    try:
        conexion = abrir_sesion_smtp(fabrica, configuracion, contrasena)
    except (smtplib.SMTPException, OSError) as error:
        raise ErrorDeEnvio(_motivo_de(error)) from None  # `from None`: el error original podría traer datos
    try:
        _ = conexion.send_message(mensaje)
    except (smtplib.SMTPException, OSError) as error:
        raise ErrorDeEnvio(_motivo_de(error)) from None
    finally:
        cerrar_conexion_smtp(conexion)


def destinatarios_de(texto: str) -> tuple[str, ...]:
    """Separa los destinatarios de `configuracion` (separados por coma o punto y coma). Descarta vacíos y lo que no tiene '@'."""
    partes = texto.replace(";", ",").split(",")
    return tuple(parte.strip() for parte in partes if "@" in parte.strip())


class Notificador:
    """Envía las alertas pendientes por correo y reintenta las que fallan, cada `intervalo` segundos."""

    def __init__(
        self,
        repositorio: Repositorio,
        almacen: AlmacenCredenciales,
        reloj: Callable[[], datetime] = datetime.now,
        fabrica_de_conexion: FabricaDeConexion = conexion_smtp_real,
        intervalo: float = INTERVALO_DE_REVISION,
    ) -> None:
        """
        repositorio: la base de donde salen las alertas y la configuración, y donde se anotan los intentos.
        almacen: de donde se lee la contraseña del correo (RNF10).
        reloj: hora actual; las pruebas lo reemplazan por uno falso.
        fabrica_de_conexion: abre la conexión SMTP; las pruebas pasan una que devuelve un servidor falso.
        intervalo: segundos entre rondas del hilo de fondo.
        """
        self._repositorio: Repositorio = repositorio
        self._almacen: AlmacenCredenciales = almacen
        self._reloj: Callable[[], datetime] = reloj
        self._fabrica: FabricaDeConexion = fabrica_de_conexion
        self._intervalo: float = intervalo
        self._candado_de_ronda: threading.Lock = threading.Lock()  # una ronda a la vez: evita enviar dos veces la misma alerta
        self._parar: threading.Event = threading.Event()
        self._hilo: threading.Thread | None = None
        self.errores_de_base: int = 0  # rondas que fallaron por la base de datos; solo para diagnóstico

    # ---------- Ciclo de vida ----------

    def iniciar(self) -> None:
        """Empieza las rondas en un hilo de fondo. Lanza RuntimeError si ya está en marcha."""
        if self._hilo is not None:
            raise RuntimeError("el notificador ya está en marcha")
        self._parar.clear()
        self._hilo = threading.Thread(target=self._revisar_cada_intervalo, name="notificador", daemon=True)
        self._hilo.start()

    def detener(self) -> None:
        """Para el hilo de fondo. Es seguro llamarlo más de una vez. Lo que quedó sin enviar sigue pendiente en la base."""
        self._parar.set()
        hilo = self._hilo
        if hilo is not None and hilo is not threading.current_thread():
            hilo.join(ESPERA_AL_CERRAR)
        self._hilo = None

    def _revisar_cada_intervalo(self) -> None:
        """Bucle del hilo: una ronda cada `intervalo` segundos hasta que se pide parar."""
        # `wait` hace de pausa y de señal de parada a la vez. Se espera ANTES de la primera ronda: al iniciar sesión
        # en Windows la red todavía puede no estar lista, y así el primer intento no falla sin necesidad.
        while not self._parar.wait(self._intervalo):
            try:
                _ = self.enviar_pendientes()
            except sqlite3.Error:
                self.errores_de_base += 1  # la base falló: se reintenta en la siguiente ronda; no se muestra nada (RNF11)

    # ---------- Una ronda de envío ----------

    def enviar_pendientes(self) -> ResultadoDeRonda:
        """Envía las alertas pendientes que ya les toca y devuelve cuántas se enviaron y cuántas fallaron.

        Es la ronda completa descrita en la cabecera del módulo. Lanza sqlite3.Error si la base falla; el hilo
        de fondo lo cuenta y sigue. Los fallos de correo no lanzan nada: quedan anotados en la alerta.
        """
        with self._candado_de_ronda:
            ahora = self._reloj()
            vencidas = [alerta for alerta in self._repositorio.alertas_pendientes() if _le_toca(alerta, ahora)]
            if not vencidas:
                return ResultadoDeRonda(0, 0)

            configuracion = self._leer_configuracion()
            contrasena: str | None = None
            if configuracion is not None:
                try:
                    contrasena = self._almacen.leer_contrasena(configuracion.remitente)
                except ErrorDeCredenciales:
                    return self._fallar_todas(vencidas, ahora, MOTIVO_SIN_CONTRASENA)
            if configuracion is None or not contrasena:
                return self._fallar_todas(vencidas, ahora, MOTIVO_SIN_CONFIGURAR)
            return self._enviar(vencidas, configuracion, contrasena, ahora)

    def _enviar(
        self, alertas: list[FilaAlerta], configuracion: ConfiguracionDeCorreo, contrasena: str, ahora: datetime,
    ) -> ResultadoDeRonda:
        """Abre una conexión para todas las alertas de la ronda y las envía una por una."""
        try:
            conexion = self._abrir_sesion_smtp(configuracion, contrasena)
        except smtplib.SMTPAuthenticationError:
            return self._fallar_todas(alertas, ahora, MOTIVO_AUTENTICACION)
        except (smtplib.SMTPException, OSError):
            return self._fallar_todas(alertas, ahora, MOTIVO_SIN_CONEXION)

        enviadas = 0
        motivos: list[str] = []
        try:
            for posicion, alerta in enumerate(alertas):
                try:
                    mensaje = self._armar_mensaje(alerta, configuracion)
                    _ = conexion.send_message(mensaje)
                except (smtplib.SMTPException, OSError) as error:
                    motivo = _motivo_de(error)
                    self._anotar_intento_fallido(alerta, ahora, motivo)
                    motivos.append(motivo)
                    if _se_perdio_la_conexion(error):
                        # La conexión se perdió: no tiene sentido seguir con esta; el resto falla igual y se reintenta.
                        for restante in alertas[posicion + 1:]:
                            self._anotar_intento_fallido(restante, ahora, motivo)
                            motivos.append(motivo)
                        break
                    continue
                # Si la base falla justo aquí, el correo ya salió pero la alerta sigue pendiente y se enviará otra vez:
                # es preferible un aviso repetido a uno perdido (RNF12).
                self._repositorio.marcar_alerta_enviada(alerta.id, texto_iso(self._reloj()))
                enviadas += 1
        finally:
            self._cerrar(conexion)
        if motivos:
            self._registrar_incidente(motivos, ahora)
        return ResultadoDeRonda(enviadas, len(motivos))

    def _abrir_sesion_smtp(self, configuracion: ConfiguracionDeCorreo, contrasena: str) -> ConexionSmtp:
        """Conecta, inicia TLS y se autentica con la fábrica de este notificador. Ver `abrir_sesion_smtp`."""
        return abrir_sesion_smtp(self._fabrica, configuracion, contrasena)

    @staticmethod
    def _cerrar(conexion: ConexionSmtp) -> None:
        """Cierra la conexión sin dejar subir errores. Ver `cerrar_conexion_smtp`."""
        cerrar_conexion_smtp(conexion)

    # ---------- Fallas ----------

    def _fallar_todas(self, alertas: list[FilaAlerta], ahora: datetime, motivo: str) -> ResultadoDeRonda:
        """Anota un intento fallido en cada alerta y un solo incidente para la ronda."""
        for alerta in alertas:
            self._anotar_intento_fallido(alerta, ahora, motivo)
        self._registrar_incidente([motivo], ahora)
        return ResultadoDeRonda(0, len(alertas))

    def _anotar_intento_fallido(self, alerta: FilaAlerta, ahora: datetime, motivo: str) -> None:
        """Suma un intento a la alerta y calcula el próximo reintento: 1 min, 5 min y luego cada 15 (RF20)."""
        siguiente = proximo_reintento(alerta.intentos + 1, ahora)
        self._repositorio.registrar_intento_de_alerta(alerta.id, texto_iso(ahora), texto_iso(siguiente), motivo)

    def _registrar_incidente(self, motivos: list[str], ahora: datetime) -> None:
        """Deja un incidente `error_envio` con los motivos distintos de la ronda (RF10). Solo frases fijas, sin datos."""
        distintos = sorted(set(motivos))
        self._repositorio.guardar_incidente("error_envio", texto_iso(ahora), "; ".join(distintos), ACCION_REINTENTAR)

    # ---------- Configuración y mensaje ----------

    def _leer_configuracion(self) -> ConfiguracionDeCorreo | None:
        """Lee y valida los ajustes del correo. Devuelve None si falta el servidor, el remitente o los destinatarios, o el puerto no es válido."""
        servidor = (self._repositorio.leer_configuracion("smtp_servidor") or "").strip()
        remitente = (self._repositorio.leer_configuracion("smtp_remitente") or "").strip()
        destinatarios = destinatarios_de(self._repositorio.leer_configuracion("destinatarios") or "")
        texto_puerto = (self._repositorio.leer_configuracion("smtp_puerto") or "").strip()
        try:
            puerto = int(texto_puerto) if texto_puerto else PUERTO_SMTP_POR_DEFECTO
        except ValueError:
            return None
        if not servidor or "@" not in remitente or not destinatarios or not 0 < puerto < 65536:
            return None
        return ConfiguracionDeCorreo(servidor, puerto, remitente, destinatarios)

    def _armar_mensaje(self, alerta: FilaAlerta, configuracion: ConfiguracionDeCorreo) -> EmailMessage:
        """El correo de una alerta, en español: asunto corto y cuerpo con el equipo, el periférico y qué hacer."""
        periferico = self._repositorio.obtener_periferico(alerta.id_periferico)
        nombre_equipo = self._nombre_del_equipo(periferico)
        nombre_periferico = _nombre_del_periferico(alerta, periferico)

        mensaje = EmailMessage()
        mensaje["From"] = configuracion.remitente
        mensaje["To"] = ", ".join(configuracion.destinatarios)
        mensaje["Subject"] = f"Alerta de desgaste: {nombre_periferico} llegó al {alerta.umbral} % de su vida útil"
        lineas = [
            "Soporte TI:",
            "",
            f"El periférico {nombre_periferico} del equipo {nombre_equipo} llegó al {alerta.umbral} % de la vida útil "
            + "que garantiza el fabricante.",
            "",
            f"Equipo: {nombre_equipo}",
            f"Periférico: {nombre_periferico}",
        ]
        if periferico is not None and periferico.estado_asignacion == "por_confirmar":
            lineas.append("Etiqueta de inventario: sin confirmar (confírmela en la pantalla Periféricos).")
        if alerta.detalle:
            lineas.append(f"Mayor desgaste: {alerta.detalle}")
        lineas += [
            f"Umbral: {alerta.umbral} %",
            f"Alerta generada: {alerta.fecha_creacion}",
            "",
            _accion_recomendada(alerta.umbral),
            "",
            "Este aviso lo envía automáticamente el sistema Capturador de Eventos de Entrada.",
        ]
        mensaje.set_content("\n".join(lineas))
        return mensaje

    def _nombre_del_equipo(self, periferico: ResumenPeriferico | None) -> str:
        """Nombre del equipo del periférico, o "desconocido" si no se encuentra."""
        if periferico is not None:
            for id_equipo, nombre in self._repositorio.listar_equipos():
                if id_equipo == periferico.id_equipo:
                    return nombre
        return "desconocido"


def _le_toca(alerta: FilaAlerta, ahora: datetime) -> bool:
    """True si la alerta puede enviarse ya: es nueva (sin próximo reintento) o su hora de reintento ya pasó."""
    if alerta.proximo_reintento is None:
        return True
    try:
        return datetime.fromisoformat(alerta.proximo_reintento) <= ahora
    except ValueError:
        return True  # una hora ilegible no debe dejar la alerta sin enviar para siempre


def _se_perdio_la_conexion(error: smtplib.SMTPException | OSError) -> bool:
    """True si el error es de red o de conexión caída, y no una respuesta del servidor.

    Ojo: en Python 3 `SMTPException` hereda de `OSError`, así que no basta con preguntar por `OSError`: hay que
    excluir los errores SMTP, salvo `SMTPServerDisconnected`, que sí es una conexión caída.
    """
    if isinstance(error, smtplib.SMTPServerDisconnected):
        return True
    return not isinstance(error, smtplib.SMTPException)  # lo que queda es un OSError "puro": red, DNS, TLS o tiempo agotado


def _motivo_de(error: smtplib.SMTPException | OSError) -> str:
    """El motivo guardado para un error de envío: una frase fija por categoría, más el código numérico del servidor si hay.

    Nunca se usa el texto del error: podría incluir el correo, el servidor o parte de una credencial (RNF10).
    """
    if isinstance(error, smtplib.SMTPAuthenticationError):
        return MOTIVO_AUTENTICACION
    if _se_perdio_la_conexion(error):
        return MOTIVO_SIN_CONEXION
    if isinstance(error, smtplib.SMTPResponseException):  # el servidor respondió con un código (remitente o datos rechazados)
        return f"{MOTIVO_RECHAZADO} (código {error.smtp_code})"
    if isinstance(error, smtplib.SMTPRecipientsRefused):  # ningún destinatario fue aceptado; esta clase no trae código
        return MOTIVO_RECHAZADO
    return MOTIVO_SMTP


def _nombre_del_periferico(alerta: FilaAlerta, periferico: ResumenPeriferico | None) -> str:
    """Cómo se nombra el periférico en el correo: tipo, fabricante, modelo y etiqueta (o `ID n` si todavía no tiene)."""
    identificador = alerta.etiqueta or f"ID {alerta.id_periferico}"
    if periferico is None:
        return f"{alerta.modelo} ({identificador})"
    tipo = "Teclado" if periferico.tipo == "teclado" else "Mouse"
    return f"{tipo} {periferico.fabricante} {periferico.modelo} ({identificador})"


def _accion_recomendada(umbral: int) -> str:
    """Qué debe hacer Soporte TI según el umbral: al 90 % programar el reemplazo; al 100 % reemplazarlo ya."""
    if umbral >= 100:
        return "Acción recomendada: reemplazar el periférico, porque ya alcanzó el límite de vida útil garantizado."
    return "Acción recomendada: programar el reemplazo del periférico antes de que llegue al límite."
