"""Pruebas del notificador de alertas por correo (RF20), sin red.

Con qué datos: una base SQLite nueva en una carpeta temporal por prueba, con el teclado K120 del esquema; un
servidor SMTP falso en memoria (`ServidorFalso`) que anota cada llamada y puede fallar a pedido; un almacén de
credenciales con un backend falso (nunca el Administrador de credenciales real); un `Reloj` falso y una cuenta,
un servidor y una contraseña inventados (`ejemplo.test`). Comprueba: el envío y su contenido, el orden del
saludo SMTP con TLS y login, una sola conexión por ronda, el calendario de reintentos (1 min, 5 min y 15 min),
cada tipo de falla (sin conexión, autenticación, mensaje rechazado, conexión perdida, configuración incompleta,
contraseña ilegible), que lo no enviado se reenvíe en la siguiente sesión, que el servidor, los correos y la
contraseña nunca se escriban en `ultimo_error` ni en `incidente`, y el hilo de fondo.

Se relaciona con: usa `servicio/notificador.py`, `servicio/reintentos.py`, `comun/credenciales.py`,
`comun/repositorio.py` y `pruebas/ayudas_base.py` · lo ejecuta pytest.
"""
import smtplib
import sqlite3
import ssl
import time
from collections.abc import Callable, Iterator
from datetime import timedelta
from email.message import EmailMessage, Message
from pathlib import Path
from typing import cast

import keyring.errors
import pytest

from comun.credenciales import AlmacenCredenciales
from comun.repositorio import Repositorio
from pruebas.ayudas_base import Reloj, consultar
from servicio.notificador import (
    ACCION_REINTENTAR,
    MOTIVO_AUTENTICACION,
    MOTIVO_RECHAZADO,
    MOTIVO_SIN_CONEXION,
    MOTIVO_SIN_CONFIGURAR,
    MOTIVO_SIN_CONTRASENA,
    ConexionSmtp,
    ConfiguracionDeCorreo,
    ErrorDeEnvio,
    Notificador,
    ResultadoDeRonda,
    destinatarios_de,
    enviar_correo_de_prueba,
)

SERVIDOR = "smtp.ejemplo.test"
REMITENTE = "alertas@ejemplo.test"
DESTINATARIOS = "soporte@ejemplo.test, jefe@ejemplo.test"
CONTRASENA = "clave-inventada-0001"
EQUIPO = "PC-PRUEBA-01"
TIEMPO_MAXIMO = 15.0


class ConexionFalsa:
    """Una conexión SMTP falsa: delega en el `ServidorFalso`, que anota todo y decide si algo falla."""

    def __init__(self, servidor: "ServidorFalso") -> None:
        """Se asocia al servidor falso que la creó."""
        self._servidor: ServidorFalso = servidor

    def ehlo(self) -> object:
        """Anota el saludo."""
        self._servidor.llamadas.append("ehlo")
        return (250, b"ok")

    def starttls(self, *, context: ssl.SSLContext | None = None) -> object:
        """Anota el inicio de TLS y guarda el contexto que se pidió."""
        self._servidor.llamadas.append("starttls")
        self._servidor.contextos_tls.append(context)
        return (220, b"ok")

    def login(self, user: str, password: str) -> object:
        """Anota las credenciales recibidas y falla si se pidió."""
        self._servidor.llamadas.append("login")
        self._servidor.credenciales_recibidas.append((user, password))
        if self._servidor.error_al_autenticar is not None:
            raise self._servidor.error_al_autenticar
        return (235, b"ok")

    def send_message(self, msg: Message, /) -> object:
        """Guarda el mensaje, salvo que le toque fallar según `errores_de_envio` (uno por llamada, en orden)."""
        self._servidor.llamadas.append("send_message")
        posicion = len(self._servidor.intentos_de_envio)
        self._servidor.intentos_de_envio.append(msg)
        if posicion < len(self._servidor.errores_de_envio):
            error = self._servidor.errores_de_envio[posicion]
            if error is not None:
                raise error
        self._servidor.mensajes.append(cast(EmailMessage, msg))
        return {}

    def quit(self) -> object:
        """Anota el cierre."""
        self._servidor.llamadas.append("quit")
        return (221, b"bye")


class ServidorFalso:
    """Un servidor SMTP en memoria. Su método `abrir` hace de fábrica de conexiones para el notificador."""

    def __init__(self) -> None:
        """Empieza sin llamadas ni fallas forzadas."""
        self.llamadas: list[str] = []
        self.mensajes: list[EmailMessage] = []          # los que se enviaron bien
        self.intentos_de_envio: list[Message] = []      # todos los que se intentaron enviar
        self.contextos_tls: list[ssl.SSLContext | None] = []
        self.credenciales_recibidas: list[tuple[str, str]] = []
        self.conexiones_abiertas: int = 0
        self.destinos_pedidos: list[tuple[str, int]] = []
        self.error_al_conectar: Exception | None = None
        self.error_al_autenticar: Exception | None = None
        self.errores_de_envio: list[Exception | None] = []   # el error (o None) de cada envío, en orden

    def abrir(self, servidor: str, puerto: int) -> ConexionSmtp:
        """La fábrica de conexiones: anota a qué servidor y puerto se pidió y falla si se pidió."""
        self.conexiones_abiertas += 1
        self.destinos_pedidos.append((servidor, puerto))
        if self.error_al_conectar is not None:
            raise self.error_al_conectar
        return ConexionFalsa(self)


class BackendFalso:
    """Imita a `keyring` con un diccionario en memoria."""

    def __init__(self) -> None:
        """Empieza con la contraseña de prueba ya guardada para el remitente."""
        self.guardadas: dict[tuple[str, str], str] = {}
        self.error_al_leer: Exception | None = None

    def get_password(self, servicio: str, usuario: str, /) -> str | None:
        """Lee del diccionario, o lanza el error forzado."""
        if self.error_al_leer is not None:
            raise self.error_al_leer
        return self.guardadas.get((servicio, usuario))

    def set_password(self, servicio: str, usuario: str, contrasena: str, /) -> None:
        """Guarda en el diccionario."""
        self.guardadas[(servicio, usuario)] = contrasena

    def delete_password(self, servicio: str, usuario: str, /) -> None:
        """Borra del diccionario."""
        _ = self.guardadas.pop((servicio, usuario), None)


@pytest.fixture
def ruta_db(tmp_path: Path) -> Path:
    """La ruta de una base que todavía no existe, dentro de la carpeta temporal de la prueba."""
    return tmp_path / "eventos.db"


@pytest.fixture
def repo(ruta_db: Path) -> Iterator[Repositorio]:
    """Un repositorio con el correo ya configurado (servidor, puerto, remitente y destinatarios de prueba)."""
    with Repositorio(ruta_db) as repositorio:
        repositorio.escribir_configuracion("smtp_servidor", SERVIDOR)
        repositorio.escribir_configuracion("smtp_puerto", "587")
        repositorio.escribir_configuracion("smtp_remitente", REMITENTE)
        repositorio.escribir_configuracion("destinatarios", DESTINATARIOS)
        yield repositorio


@pytest.fixture
def reloj() -> Reloj:
    """Un reloj falso que parte el 2026-11-02 a las 08:00:00."""
    return Reloj()


@pytest.fixture
def servidor() -> ServidorFalso:
    """Un servidor SMTP falso que acepta todo."""
    return ServidorFalso()


@pytest.fixture
def backend() -> BackendFalso:
    """El backend de credenciales con la contraseña del remitente ya guardada."""
    falso = BackendFalso()
    almacen = AlmacenCredenciales(falso)
    almacen.guardar_contrasena(REMITENTE, CONTRASENA)
    return falso


@pytest.fixture
def notificador(repo: Repositorio, reloj: Reloj, servidor: ServidorFalso, backend: BackendFalso) -> Notificador:
    """El notificador conectado a todo lo falso; el intervalo grande evita que el hilo de fondo intervenga."""
    return Notificador(repo, AlmacenCredenciales(backend), reloj, servidor.abrir, intervalo=1000.0)


def crear_alerta(repo: Repositorio, umbral: int = 90, detalle: str = "F20 91 %", vid: str = "046D", pid: str = "C31C") -> int:
    """Crea un periférico (por defecto el teclado K120 del esquema) y una alerta pendiente. Devuelve el id de la alerta."""
    equipo = repo.obtener_o_crear_equipo(EQUIPO)
    modelo = repo.obtener_o_crear_modelo(vid, pid, "teclado")
    periferico, _ = repo.obtener_o_crear_periferico(equipo, modelo, "2026-11-01T08:00:00")
    assert repo.crear_alerta(periferico, umbral, "2026-11-02T07:59:00", detalle)
    return repo.listar_alertas()[0].id


def fila_de_alerta(ruta_db: Path, id_alerta: int) -> tuple[object, ...]:
    """(estado, intentos, proximo_reintento, ultimo_error, fecha_envio) de la alerta, leído con otra conexión."""
    return consultar(
        ruta_db, "SELECT estado, intentos, proximo_reintento, ultimo_error, fecha_envio FROM alerta WHERE id = ?", (id_alerta,),
    )[0]


def cuerpo_de(mensaje: EmailMessage) -> str:
    """El texto del cuerpo de un correo ya armado (`get_content` no tiene tipo definido, por eso el `cast`)."""
    return cast(str, mensaje.get_content())


def incidentes(ruta_db: Path) -> list[tuple[object, ...]]:
    """(tipo, detalle, accion) de todos los incidentes."""
    return consultar(ruta_db, "SELECT tipo, detalle, accion FROM incidente ORDER BY id")


def esperar(condicion: Callable[[], bool], tiempo: float = TIEMPO_MAXIMO) -> bool:
    """Revisa `condicion` cada 20 ms hasta `tiempo` segundos. Devuelve True apenas se cumple."""
    limite = time.monotonic() + tiempo
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(0.02)
    return False


# ---------- Envío exitoso ----------

def test_envia_la_alerta_pendiente_y_la_marca_como_enviada(
    ruta_db: Path, repo: Repositorio, notificador: Notificador, servidor: ServidorFalso,
) -> None:
    alerta = crear_alerta(repo)

    resultado = notificador.enviar_pendientes()

    assert resultado == ResultadoDeRonda(enviadas=1, fallidas=0)
    assert len(servidor.mensajes) == 1
    assert fila_de_alerta(ruta_db, alerta) == ("enviada", 1, None, None, "2026-11-02T08:00:00")
    assert incidentes(ruta_db) == []


def test_el_correo_esta_en_espanol_y_dice_el_equipo_el_periferico_y_el_desgaste(
    repo: Repositorio, notificador: Notificador, servidor: ServidorFalso,
) -> None:
    _ = crear_alerta(repo, 90, "F20 91 %")

    _ = notificador.enviar_pendientes()

    mensaje = servidor.mensajes[0]
    cuerpo = cuerpo_de(mensaje)
    assert mensaje["From"] == REMITENTE
    assert mensaje["To"] == "soporte@ejemplo.test, jefe@ejemplo.test"
    asunto = cast(str, mensaje["Subject"])
    assert "90 %" in asunto
    assert "Teclado Logitech K120" in asunto
    for esperado in (EQUIPO, "Teclado Logitech K120", "F20 91 %", "Umbral: 90 %", "programar el reemplazo"):
        assert esperado in cuerpo
    assert "sin confirmar" in cuerpo   # el periférico recién visto todavía no tiene etiqueta de inventario


def test_al_100_el_correo_pide_reemplazar_el_periferico_y_muestra_la_etiqueta_confirmada(
    repo: Repositorio, notificador: Notificador, servidor: ServidorFalso,
) -> None:
    _ = crear_alerta(repo, 100, "F20 100 %")
    repo.asignar_etiqueta(repo.listar_alertas()[0].id_periferico, "TEC-0042")

    _ = notificador.enviar_pendientes()

    cuerpo = cuerpo_de(servidor.mensajes[0])
    assert "reemplazar el periférico" in cuerpo
    assert "TEC-0042" in cuerpo
    assert "sin confirmar" not in cuerpo


def test_el_saludo_smtp_usa_tls_verificado_y_se_autentica_con_el_remitente_y_su_contrasena(
    repo: Repositorio, notificador: Notificador, servidor: ServidorFalso,
) -> None:
    _ = crear_alerta(repo)

    _ = notificador.enviar_pendientes()

    assert servidor.llamadas == ["ehlo", "starttls", "ehlo", "login", "send_message", "quit"]
    assert servidor.destinos_pedidos == [(SERVIDOR, 587)]
    assert servidor.credenciales_recibidas == [(REMITENTE, CONTRASENA)]
    contexto = servidor.contextos_tls[0]
    assert contexto is not None and contexto.verify_mode == ssl.CERT_REQUIRED   # verifica el certificado del servidor


def test_varias_alertas_se_envian_con_una_sola_conexion(
    ruta_db: Path, repo: Repositorio, notificador: Notificador, servidor: ServidorFalso,
) -> None:
    _ = crear_alerta(repo, 90)
    _ = crear_alerta(repo, 100)

    resultado = notificador.enviar_pendientes()

    assert resultado == ResultadoDeRonda(enviadas=2, fallidas=0)
    assert servidor.conexiones_abiertas == 1
    assert servidor.llamadas.count("send_message") == 2
    assert consultar(ruta_db, "SELECT estado FROM alerta ORDER BY umbral") == [("enviada",), ("enviada",)]


def test_una_alerta_ya_enviada_no_se_vuelve_a_enviar(
    repo: Repositorio, notificador: Notificador, servidor: ServidorFalso,
) -> None:
    _ = crear_alerta(repo)
    _ = notificador.enviar_pendientes()

    assert notificador.enviar_pendientes() == ResultadoDeRonda(0, 0)
    assert servidor.conexiones_abiertas == 1   # la segunda ronda ni siquiera abrió conexión
    assert len(servidor.mensajes) == 1


def test_sin_alertas_pendientes_no_abre_ninguna_conexion(notificador: Notificador, servidor: ServidorFalso) -> None:
    assert notificador.enviar_pendientes() == ResultadoDeRonda(0, 0)
    assert servidor.conexiones_abiertas == 0


# ---------- Reintentos ----------

def test_si_no_hay_conexion_la_alerta_sigue_pendiente_y_se_reintenta_al_minuto(
    ruta_db: Path, repo: Repositorio, notificador: Notificador, servidor: ServidorFalso,
) -> None:
    alerta = crear_alerta(repo)
    servidor.error_al_conectar = ConnectionRefusedError("sin internet")

    resultado = notificador.enviar_pendientes()

    assert resultado == ResultadoDeRonda(enviadas=0, fallidas=1)
    assert fila_de_alerta(ruta_db, alerta) == (
        "pendiente", 1, "2026-11-02T08:01:00", MOTIVO_SIN_CONEXION, None,
    )
    assert incidentes(ruta_db) == [("error_envio", MOTIVO_SIN_CONEXION, ACCION_REINTENTAR)]


def test_no_reintenta_antes_de_que_llegue_la_hora_y_sigue_el_calendario_de_1_5_y_15_minutos(
    ruta_db: Path, repo: Repositorio, reloj: Reloj, notificador: Notificador, servidor: ServidorFalso,
) -> None:
    alerta = crear_alerta(repo)
    servidor.error_al_conectar = TimeoutError("lento")
    _ = notificador.enviar_pendientes()                                   # intento 1 (08:00:00): próximo a las 08:01:00

    reloj.avanzar(59)
    assert notificador.enviar_pendientes() == ResultadoDeRonda(0, 0)      # 08:00:59: todavía no le toca
    assert servidor.conexiones_abiertas == 1

    reloj.avanzar(1)
    _ = notificador.enviar_pendientes()                                   # intento 2 (08:01:00): próximo +5 min
    assert fila_de_alerta(ruta_db, alerta)[1:3] == (2, "2026-11-02T08:06:00")

    reloj.avanzar(300)
    _ = notificador.enviar_pendientes()                                   # intento 3 (08:06:00): próximo +15 min
    assert fila_de_alerta(ruta_db, alerta)[1:3] == (3, "2026-11-02T08:21:00")

    reloj.avanzar(900)
    _ = notificador.enviar_pendientes()                                   # intento 4 (08:21:00): sigue cada 15 min
    assert fila_de_alerta(ruta_db, alerta)[1:3] == (4, "2026-11-02T08:36:00")


def test_cuando_vuelve_la_red_la_alerta_se_envia_y_conserva_el_historial_del_error(
    ruta_db: Path, repo: Repositorio, reloj: Reloj, notificador: Notificador, servidor: ServidorFalso,
) -> None:
    alerta = crear_alerta(repo)
    servidor.error_al_conectar = OSError("sin red")
    _ = notificador.enviar_pendientes()

    servidor.error_al_conectar = None
    reloj.avanzar(60)
    resultado = notificador.enviar_pendientes()

    assert resultado == ResultadoDeRonda(1, 0)
    estado, intentos, proximo, ultimo_error, fecha_envio = fila_de_alerta(ruta_db, alerta)
    assert (estado, intentos, proximo) == ("enviada", 2, None)
    assert ultimo_error == MOTIVO_SIN_CONEXION    # queda como historial del primer intento
    assert fecha_envio == "2026-11-02T08:01:00"


def test_lo_que_no_se_envio_se_reenvia_en_la_siguiente_sesion(
    ruta_db: Path, repo: Repositorio, reloj: Reloj, servidor: ServidorFalso, backend: BackendFalso,
) -> None:
    alerta = crear_alerta(repo)
    servidor.error_al_conectar = OSError("sin red")
    _ = Notificador(repo, AlmacenCredenciales(backend), reloj, servidor.abrir).enviar_pendientes()   # sesión 1: falla

    servidor.error_al_conectar = None
    reloj.avanzar(2 * 3600)                         # el equipo se apagó y se volvió a encender horas después
    with Repositorio(ruta_db) as repo_nuevo:        # sesión 2: servicio nuevo, otro repositorio, otro notificador
        _ = Notificador(repo_nuevo, AlmacenCredenciales(backend), reloj, servidor.abrir).enviar_pendientes()

    assert fila_de_alerta(ruta_db, alerta)[0] == "enviada"
    assert len(servidor.mensajes) == 1


# ---------- Cada tipo de falla ----------

def test_si_el_servidor_rechaza_la_autenticacion_la_alerta_queda_pendiente(
    ruta_db: Path, repo: Repositorio, notificador: Notificador, servidor: ServidorFalso,
) -> None:
    alerta = crear_alerta(repo)
    servidor.error_al_autenticar = smtplib.SMTPAuthenticationError(535, b"usuario o clave incorrectos")

    _ = notificador.enviar_pendientes()

    assert fila_de_alerta(ruta_db, alerta)[0:4:3] == ("pendiente", MOTIVO_AUTENTICACION)
    assert servidor.mensajes == []
    assert "quit" in servidor.llamadas             # la conexión se cierra aunque falle el login


def test_si_el_servidor_rechaza_un_mensaje_solo_esa_alerta_falla_y_las_otras_se_envian(
    ruta_db: Path, repo: Repositorio, notificador: Notificador, servidor: ServidorFalso,
) -> None:
    primera = crear_alerta(repo, 90)
    segunda = crear_alerta(repo, 100)
    servidor.errores_de_envio = [smtplib.SMTPDataError(554, b"rechazado"), None]

    resultado = notificador.enviar_pendientes()

    assert resultado == ResultadoDeRonda(enviadas=1, fallidas=1)
    assert fila_de_alerta(ruta_db, primera)[0:4:3] == ("pendiente", f"{MOTIVO_RECHAZADO} (código 554)")
    assert fila_de_alerta(ruta_db, segunda)[0] == "enviada"
    assert servidor.conexiones_abiertas == 1


def test_si_se_pierde_la_conexion_a_mitad_de_la_ronda_las_que_faltaban_quedan_pendientes(
    ruta_db: Path, repo: Repositorio, notificador: Notificador, servidor: ServidorFalso,
) -> None:
    _ = crear_alerta(repo, 90)
    _ = crear_alerta(repo, 100)
    servidor.errores_de_envio = [smtplib.SMTPServerDisconnected("se cayó")]

    resultado = notificador.enviar_pendientes()

    assert resultado == ResultadoDeRonda(enviadas=0, fallidas=2)
    assert servidor.llamadas.count("send_message") == 1      # no insistió con la conexión caída
    assert consultar(ruta_db, "SELECT estado, intentos, ultimo_error FROM alerta ORDER BY umbral") == [
        ("pendiente", 1, MOTIVO_SIN_CONEXION), ("pendiente", 1, MOTIVO_SIN_CONEXION),
    ]
    assert incidentes(ruta_db) == [("error_envio", MOTIVO_SIN_CONEXION, ACCION_REINTENTAR)]   # un solo incidente por ronda


def test_una_ronda_con_varias_alertas_fallidas_deja_un_solo_incidente(
    ruta_db: Path, repo: Repositorio, notificador: Notificador, servidor: ServidorFalso,
) -> None:
    _ = crear_alerta(repo, 90)
    _ = crear_alerta(repo, 100)
    servidor.error_al_conectar = OSError("sin red")

    _ = notificador.enviar_pendientes()

    assert len(incidentes(ruta_db)) == 1


@pytest.mark.parametrize(
    ("clave", "valor"),
    [("smtp_servidor", ""), ("smtp_remitente", ""), ("smtp_remitente", "no-es-un-correo"), ("destinatarios", ""),
     ("destinatarios", "sin-arroba"), ("smtp_puerto", "abc"), ("smtp_puerto", "0"), ("smtp_puerto", "70000")],
)
def test_con_la_configuracion_incompleta_no_envia_pero_anota_el_intento(
    ruta_db: Path, repo: Repositorio, notificador: Notificador, servidor: ServidorFalso, clave: str, valor: str,
) -> None:
    alerta = crear_alerta(repo)
    repo.escribir_configuracion(clave, valor)

    resultado = notificador.enviar_pendientes()

    assert resultado == ResultadoDeRonda(0, 1)
    assert servidor.conexiones_abiertas == 0
    assert fila_de_alerta(ruta_db, alerta) == ("pendiente", 1, "2026-11-02T08:01:00", MOTIVO_SIN_CONFIGURAR, None)


def test_sin_contrasena_guardada_no_envia_y_lo_dice(
    ruta_db: Path, repo: Repositorio, reloj: Reloj, servidor: ServidorFalso,
) -> None:
    alerta = crear_alerta(repo)
    sin_contrasena = Notificador(repo, AlmacenCredenciales(BackendFalso()), reloj, servidor.abrir)

    _ = sin_contrasena.enviar_pendientes()

    assert fila_de_alerta(ruta_db, alerta)[0:4:3] == ("pendiente", MOTIVO_SIN_CONFIGURAR)
    assert servidor.conexiones_abiertas == 0


def test_si_falla_la_lectura_de_la_contrasena_no_envia_y_lo_dice(
    ruta_db: Path, repo: Repositorio, reloj: Reloj, servidor: ServidorFalso, backend: BackendFalso,
) -> None:
    alerta = crear_alerta(repo)
    backend.error_al_leer = keyring.errors.NoKeyringError("sin backend")

    _ = Notificador(repo, AlmacenCredenciales(backend), reloj, servidor.abrir).enviar_pendientes()

    assert fila_de_alerta(ruta_db, alerta)[0:4:3] == ("pendiente", MOTIVO_SIN_CONTRASENA)
    assert servidor.conexiones_abiertas == 0


def test_sin_puerto_configurado_usa_el_587(repo: Repositorio, notificador: Notificador, servidor: ServidorFalso) -> None:
    _ = crear_alerta(repo)
    repo.escribir_configuracion("smtp_puerto", "")

    _ = notificador.enviar_pendientes()

    assert servidor.destinos_pedidos == [(SERVIDOR, 587)]


# ---------- Nada sensible se escribe en la base (RNF10) ----------

@pytest.mark.parametrize("falla", ["conexion", "autenticacion", "mensaje"])
def test_el_servidor_los_correos_y_la_contrasena_nunca_llegan_a_la_base_ni_a_los_motivos(
    ruta_db: Path, repo: Repositorio, notificador: Notificador, servidor: ServidorFalso, falla: str,
) -> None:
    _ = crear_alerta(repo)
    # El texto de cada error trae a propósito el servidor, los correos y la contraseña: si el notificador lo copiara, se vería.
    peligroso = f"{SERVIDOR} {REMITENTE} soporte@ejemplo.test {CONTRASENA}".encode()
    if falla == "conexion":
        servidor.error_al_conectar = OSError(peligroso.decode())
    elif falla == "autenticacion":
        servidor.error_al_autenticar = smtplib.SMTPAuthenticationError(535, peligroso)
    else:
        servidor.errores_de_envio = [smtplib.SMTPDataError(554, peligroso)]

    _ = notificador.enviar_pendientes()

    texto_de_la_base = str(consultar(ruta_db, "SELECT ultimo_error FROM alerta")) + str(incidentes(ruta_db))
    for secreto in (SERVIDOR, REMITENTE, "soporte@ejemplo.test", CONTRASENA, "ejemplo.test"):
        assert secreto not in texto_de_la_base


# ---------- Correo de prueba (botón de la pantalla Configuración) ----------

CONFIGURACION = ConfiguracionDeCorreo(SERVIDOR, 587, REMITENTE, ("soporte@ejemplo.test", "jefe@ejemplo.test"))


def test_el_correo_de_prueba_se_envia_a_todos_los_destinatarios_y_cierra_la_conexion(servidor: ServidorFalso) -> None:
    enviar_correo_de_prueba(CONFIGURACION, CONTRASENA, servidor.abrir)

    assert servidor.llamadas == ["ehlo", "starttls", "ehlo", "login", "send_message", "quit"]
    assert servidor.credenciales_recibidas == [(REMITENTE, CONTRASENA)]
    mensaje = servidor.mensajes[0]
    assert mensaje["To"] == "soporte@ejemplo.test, jefe@ejemplo.test"
    assert "prueba" in cast(str, mensaje["Subject"]).lower()


@pytest.mark.parametrize(
    ("falla", "motivo"),
    [("conexion", MOTIVO_SIN_CONEXION), ("autenticacion", MOTIVO_AUTENTICACION), ("mensaje", MOTIVO_RECHAZADO)],
)
def test_si_falla_el_correo_de_prueba_lanza_error_de_envio_con_una_frase_fija_y_sin_datos(
    servidor: ServidorFalso, falla: str, motivo: str,
) -> None:
    peligroso = f"{SERVIDOR} {REMITENTE} {CONTRASENA}"
    if falla == "conexion":
        servidor.error_al_conectar = OSError(peligroso)
    elif falla == "autenticacion":
        servidor.error_al_autenticar = smtplib.SMTPAuthenticationError(535, peligroso.encode())
    else:
        servidor.errores_de_envio = [smtplib.SMTPRecipientsRefused({REMITENTE: (550, b"no")})]

    with pytest.raises(ErrorDeEnvio) as informacion:
        enviar_correo_de_prueba(CONFIGURACION, CONTRASENA, servidor.abrir)

    assert str(informacion.value) == motivo
    for secreto in (SERVIDOR, REMITENTE, CONTRASENA):
        assert secreto not in str(informacion.value)
    assert informacion.value.__suppress_context__ is True
    if falla != "conexion":
        assert "quit" in servidor.llamadas            # la conexión se cierra aunque falle la autenticación o el envío


# ---------- Destinatarios ----------

def test_los_destinatarios_se_separan_por_coma_o_punto_y_coma_y_se_descartan_los_invalidos() -> None:
    assert destinatarios_de("a@ejemplo.test, b@ejemplo.test;c@ejemplo.test") == (
        "a@ejemplo.test", "b@ejemplo.test", "c@ejemplo.test",
    )
    assert destinatarios_de("  , sin-arroba ,, ") == ()
    assert destinatarios_de("") == ()


# ---------- El hilo de fondo ----------

def test_el_hilo_envia_las_alertas_pendientes_y_se_detiene(
    ruta_db: Path, repo: Repositorio, reloj: Reloj, servidor: ServidorFalso, backend: BackendFalso,
) -> None:
    alerta = crear_alerta(repo)
    en_marcha = Notificador(repo, AlmacenCredenciales(backend), reloj, servidor.abrir, intervalo=0.05)

    en_marcha.iniciar()
    try:
        assert esperar(lambda: fila_de_alerta(ruta_db, alerta)[0] == "enviada")
    finally:
        en_marcha.detener()
        en_marcha.detener()                         # detener dos veces no falla

    assert len(servidor.mensajes) == 1


def test_no_se_puede_iniciar_dos_veces(notificador: Notificador) -> None:
    notificador.iniciar()
    try:
        with pytest.raises(RuntimeError, match="en marcha"):
            notificador.iniciar()
    finally:
        notificador.detener()


def test_si_la_base_falla_el_hilo_lo_cuenta_y_sigue(
    repo: Repositorio, reloj: Reloj, servidor: ServidorFalso, backend: BackendFalso, monkeypatch: pytest.MonkeyPatch,
) -> None:
    llamadas: list[int] = []

    def bloqueada() -> list[object]:
        """Reemplaza a `alertas_pendientes`: la primera vez falla como una base bloqueada; después devuelve vacío."""
        llamadas.append(1)
        if len(llamadas) == 1:
            raise sqlite3.OperationalError("database is locked")
        return []

    monkeypatch.setattr(repo, "alertas_pendientes", bloqueada)
    en_marcha = Notificador(repo, AlmacenCredenciales(backend), reloj, servidor.abrir, intervalo=0.05)

    en_marcha.iniciar()
    try:
        assert esperar(lambda: len(llamadas) >= 3)   # siguió revisando después de la falla
    finally:
        en_marcha.detener()

    assert en_marcha.errores_de_base == 1


def test_la_hora_de_reintento_se_guarda_como_texto_iso_y_es_posterior_a_ahora(
    ruta_db: Path, repo: Repositorio, reloj: Reloj, notificador: Notificador, servidor: ServidorFalso,
) -> None:
    alerta = crear_alerta(repo)
    servidor.error_al_conectar = OSError("sin red")

    _ = notificador.enviar_pendientes()

    proximo = str(fila_de_alerta(ruta_db, alerta)[2])
    assert proximo == (reloj() + timedelta(minutes=1)).isoformat(timespec="seconds")
