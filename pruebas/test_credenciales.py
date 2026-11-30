"""Pruebas del almacén de credenciales del correo (RNF10).

Con qué datos: un backend falso en memoria que imita las tres funciones de `keyring`, con un usuario y una
contraseña inventados (nunca una cuenta ni una contraseña reales). Un fixture automático reemplaza las
funciones reales de `keyring` por unas que fallan, así que ninguna prueba puede tocar por error el
Administrador de credenciales de Windows. Comprueba: guardar, leer y borrar; reemplazo de la contraseña; que
una credencial inexistente dé None o False sin error; los errores del backend; y que la contraseña no aparezca
en el `repr` del almacén, en los mensajes de error ni en las excepciones encadenadas.

Se relaciona con: usa `comun/credenciales.py` y la biblioteca `keyring` (solo sus errores y la sustitución de
sus funciones) · lo ejecuta pytest.
"""
from collections.abc import Callable

import keyring
import keyring.errors
import pytest

from comun.credenciales import NOMBRE_DEL_SERVICIO, AlmacenCredenciales, ErrorDeCredenciales

USUARIO = "alertas@ejemplo.test"          # cuenta inventada
CONTRASENA = "clave-inventada-0001"       # contraseña inventada


class BackendFalso:
    """Imita a `keyring` guardando todo en un diccionario en memoria. Puede forzar fallas."""

    def __init__(self) -> None:
        """Empieza vacío y sin fallas forzadas."""
        self.guardadas: dict[tuple[str, str], str] = {}
        self.error_al_guardar: Exception | None = None
        self.error_al_leer: Exception | None = None
        self.error_al_borrar: Exception | None = None

    def get_password(self, servicio: str, usuario: str, /) -> str | None:
        """Lee del diccionario, o lanza el error forzado."""
        if self.error_al_leer is not None:
            raise self.error_al_leer
        return self.guardadas.get((servicio, usuario))

    def set_password(self, servicio: str, usuario: str, contrasena: str, /) -> None:
        """Guarda en el diccionario, o lanza el error forzado."""
        if self.error_al_guardar is not None:
            raise self.error_al_guardar
        self.guardadas[(servicio, usuario)] = contrasena

    def delete_password(self, servicio: str, usuario: str, /) -> None:
        """Borra del diccionario. Como `keyring`, lanza PasswordDeleteError si no existía."""
        if self.error_al_borrar is not None:
            raise self.error_al_borrar
        if (servicio, usuario) not in self.guardadas:
            raise keyring.errors.PasswordDeleteError("Password not found")
        del self.guardadas[(servicio, usuario)]


def _prohibido(*_argumentos: object) -> str | None:
    """Reemplaza a una función real de `keyring`: si una prueba la llama sin querer, falla en lugar de tocar el sistema."""
    raise AssertionError("la prueba intentó usar el Administrador de credenciales real")


@pytest.fixture(autouse=True)
def sin_credenciales_reales(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bloquea las funciones reales de `keyring` en todas las pruebas de este archivo."""
    for nombre in ("get_password", "set_password", "delete_password"):
        monkeypatch.setattr(keyring, nombre, _prohibido)


@pytest.fixture
def backend() -> BackendFalso:
    """Un backend falso vacío."""
    return BackendFalso()


@pytest.fixture
def almacen(backend: BackendFalso) -> AlmacenCredenciales:
    """El almacén conectado al backend falso."""
    return AlmacenCredenciales(backend)


# ---------- Guardar, leer y borrar ----------

def test_lo_que_se_guarda_se_puede_leer(almacen: AlmacenCredenciales) -> None:
    almacen.guardar_contrasena(USUARIO, CONTRASENA)
    assert almacen.leer_contrasena(USUARIO) == CONTRASENA


def test_se_guarda_bajo_el_nombre_del_servicio_y_el_usuario(almacen: AlmacenCredenciales, backend: BackendFalso) -> None:
    almacen.guardar_contrasena(USUARIO, CONTRASENA)
    assert backend.guardadas == {(NOMBRE_DEL_SERVICIO, USUARIO): CONTRASENA}


def test_guardar_otra_vez_reemplaza_la_contrasena(almacen: AlmacenCredenciales) -> None:
    almacen.guardar_contrasena(USUARIO, CONTRASENA)
    almacen.guardar_contrasena(USUARIO, "otra-clave-inventada-0002")
    assert almacen.leer_contrasena(USUARIO) == "otra-clave-inventada-0002"


def test_leer_sin_haber_guardado_devuelve_none(almacen: AlmacenCredenciales) -> None:
    assert almacen.leer_contrasena(USUARIO) is None


def test_borrar_quita_la_contrasena_y_devuelve_true(almacen: AlmacenCredenciales) -> None:
    almacen.guardar_contrasena(USUARIO, CONTRASENA)
    assert almacen.borrar_contrasena(USUARIO) is True
    assert almacen.leer_contrasena(USUARIO) is None


def test_borrar_una_contrasena_que_no_existe_devuelve_false_sin_error(almacen: AlmacenCredenciales) -> None:
    assert almacen.borrar_contrasena(USUARIO) is False


def test_cada_usuario_tiene_su_propia_contrasena(almacen: AlmacenCredenciales) -> None:
    almacen.guardar_contrasena(USUARIO, CONTRASENA)
    almacen.guardar_contrasena("otra.cuenta@ejemplo.test", "clave-de-otra-cuenta")
    assert almacen.borrar_contrasena(USUARIO) is True
    assert almacen.leer_contrasena("otra.cuenta@ejemplo.test") == "clave-de-otra-cuenta"


# ---------- Datos inválidos ----------

@pytest.mark.parametrize("usuario", ["", "   "])
def test_un_usuario_vacio_lanza_value_error(almacen: AlmacenCredenciales, usuario: str) -> None:
    with pytest.raises(ValueError, match="usuario"):
        almacen.guardar_contrasena(usuario, CONTRASENA)
    with pytest.raises(ValueError, match="usuario"):
        _ = almacen.leer_contrasena(usuario)
    with pytest.raises(ValueError, match="usuario"):
        _ = almacen.borrar_contrasena(usuario)


def test_una_contrasena_vacia_lanza_value_error_y_no_se_guarda(almacen: AlmacenCredenciales, backend: BackendFalso) -> None:
    with pytest.raises(ValueError, match="contraseña"):
        almacen.guardar_contrasena(USUARIO, "")
    assert backend.guardadas == {}


# ---------- Fallas del backend ----------

def test_si_el_backend_falla_al_guardar_lanza_error_de_credenciales(almacen: AlmacenCredenciales, backend: BackendFalso) -> None:
    backend.error_al_guardar = keyring.errors.PasswordSetError("no se pudo")
    with pytest.raises(ErrorDeCredenciales, match="guardar"):
        almacen.guardar_contrasena(USUARIO, CONTRASENA)


def test_si_el_backend_falla_al_leer_lanza_error_de_credenciales(almacen: AlmacenCredenciales, backend: BackendFalso) -> None:
    backend.error_al_leer = keyring.errors.NoKeyringError("no hay backend")
    with pytest.raises(ErrorDeCredenciales, match="leer"):
        _ = almacen.leer_contrasena(USUARIO)


def test_si_el_backend_falla_al_borrar_lanza_error_de_credenciales(almacen: AlmacenCredenciales, backend: BackendFalso) -> None:
    backend.error_al_borrar = keyring.errors.KeyringError("falla del sistema")
    with pytest.raises(ErrorDeCredenciales, match="borrar"):
        _ = almacen.borrar_contrasena(USUARIO)


def test_si_no_se_pudo_borrar_una_contrasena_que_sigue_ahi_es_un_error_y_no_un_false(
    almacen: AlmacenCredenciales, backend: BackendFalso,
) -> None:
    almacen.guardar_contrasena(USUARIO, CONTRASENA)
    backend.error_al_borrar = keyring.errors.PasswordDeleteError("acceso denegado")   # existe, pero no se puede borrar
    with pytest.raises(ErrorDeCredenciales, match="borrar"):
        _ = almacen.borrar_contrasena(USUARIO)
    assert almacen.leer_contrasena(USUARIO) == CONTRASENA


# ---------- La contraseña no se filtra ----------

def test_el_repr_del_almacen_no_muestra_la_contrasena(almacen: AlmacenCredenciales) -> None:
    almacen.guardar_contrasena(USUARIO, CONTRASENA)
    assert CONTRASENA not in repr(almacen)
    assert CONTRASENA not in str(almacen)


@pytest.mark.parametrize("operacion", ["guardar", "leer", "borrar"])
def test_ningun_error_contiene_la_contrasena_ni_encadena_el_original(
    almacen: AlmacenCredenciales, backend: BackendFalso, operacion: str,
) -> None:
    # El error original del backend trae la contraseña a propósito: si se encadenara, se filtraría a un log.
    peligroso = keyring.errors.KeyringError(f"falló con la contraseña {CONTRASENA}")
    acciones: dict[str, Callable[[], object]] = {
        "guardar": lambda: almacen.guardar_contrasena(USUARIO, CONTRASENA),
        "leer": lambda: almacen.leer_contrasena(USUARIO),
        "borrar": lambda: almacen.borrar_contrasena(USUARIO),
    }
    backend.error_al_guardar = backend.error_al_leer = backend.error_al_borrar = peligroso

    with pytest.raises(ErrorDeCredenciales) as informacion:
        _ = acciones[operacion]()

    assert CONTRASENA not in str(informacion.value)
    assert informacion.value.__cause__ is None
    assert informacion.value.__suppress_context__ is True   # `from None`: el error original no se muestra en el traceback


# ---------- El backend por defecto ----------

def test_sin_backend_el_almacen_usa_las_funciones_de_keyring(monkeypatch: pytest.MonkeyPatch) -> None:
    # Se reemplazan las funciones de `keyring` por unas que solo anotan la llamada: así se comprueba el cableado
    # por defecto sin tocar el Administrador de credenciales real.
    llamadas: list[tuple[str, ...]] = []

    def anotar_guardado(servicio: str, usuario: str, contrasena: str) -> None:
        """Anota la llamada a `set_password` en lugar de guardar nada."""
        llamadas.append(("set", servicio, usuario, contrasena))

    monkeypatch.setattr(keyring, "set_password", anotar_guardado)

    AlmacenCredenciales().guardar_contrasena(USUARIO, CONTRASENA)

    assert llamadas == [("set", NOMBRE_DEL_SERVICIO, USUARIO, CONTRASENA)]
