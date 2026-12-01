"""Credenciales del correo en el Administrador de credenciales de Windows (RNF10).

La contraseña del correo nunca va en el código, en la base de datos ni en GitHub: vive en el Administrador de
credenciales de Windows, y este módulo es la única puerta para guardarla, leerla y borrarla. La base solo
guarda servidor, puerto, remitente y destinatarios (tabla `configuracion`).

Cómo funciona: `AlmacenCredenciales` habla con un "backend" que tiene las tres funciones de la biblioteca
`keyring` (`get_password`, `set_password`, `delete_password`). Por defecto el backend es el propio módulo
`keyring`, que en Windows usa el Administrador de credenciales. Las pruebas le pasan un backend falso, así
nunca tocan las credenciales reales. Cada contraseña se identifica por el nombre del servicio
(`NOMBRE_DEL_SERVICIO`) y el usuario, que es la cuenta remitente del correo.

Privacidad y seguridad: el almacén no guarda la contraseña en ningún atributo, no la incluye en su `repr` y
ningún mensaje de error la contiene. Si el backend falla, el error original se descarta (`from None`) y se
lanza un `ErrorDeCredenciales` con un mensaje propio, para que una contraseña nunca llegue a un log por una
excepción encadenada.

Se relaciona con: usa la biblioteca `keyring` (ver `requirements.txt`) · lo usarán `servicio/notificador.py`
(lee la contraseña para enviar el correo, RF20) y `ui/pantallas/pantalla_p08.py` (la guarda o la cambia, RNF9);
lo prueba `pruebas/test_credenciales.py`.
"""
from typing import Protocol, override

import keyring
import keyring.errors

NOMBRE_DEL_SERVICIO = "CapturadorEventos"  # cómo aparece la credencial en el Administrador de credenciales de Windows


class ErrorDeCredenciales(Exception):
    """No se pudo guardar, leer o borrar la contraseña. El mensaje nunca contiene la contraseña."""


class BackendDeCredenciales(Protocol):
    """Lo que el almacén necesita de `keyring`. El módulo `keyring` lo cumple tal cual; las pruebas usan uno falso."""

    def get_password(self, servicio: str, usuario: str, /) -> str | None:
        """La contraseña guardada para ese servicio y usuario, o None si no hay."""
        ...

    def set_password(self, servicio: str, usuario: str, contrasena: str, /) -> None:
        """Guarda (o reemplaza) la contraseña."""
        ...

    def delete_password(self, servicio: str, usuario: str, /) -> None:
        """Borra la contraseña. Lanza `keyring.errors.PasswordDeleteError` si no existía."""
        ...


class AlmacenCredenciales:
    """Guarda, lee y borra la contraseña del correo en el Administrador de credenciales (RNF10)."""

    def __init__(self, backend: BackendDeCredenciales = keyring, servicio: str = NOMBRE_DEL_SERVICIO) -> None:
        """
        backend: dónde se guarda de verdad. Por defecto `keyring` (Administrador de credenciales en Windows);
            las pruebas pasan un backend falso para no tocar las credenciales reales.
        servicio: nombre bajo el cual se guarda la credencial.
        """
        self._backend: BackendDeCredenciales = backend
        self._servicio: str = servicio

    def guardar_contrasena(self, usuario: str, contrasena: str) -> None:
        """Guarda la contraseña de `usuario` (la cuenta remitente), reemplazando la anterior si había.

        Lanza ValueError si el usuario o la contraseña están vacíos, y ErrorDeCredenciales si el backend falla.
        """
        _exigir_usuario(usuario)
        if not contrasena:
            raise ValueError("la contraseña no puede estar vacía")
        try:
            self._backend.set_password(self._servicio, usuario, contrasena)
        except keyring.errors.KeyringError:
            # `from None`: el error original podría traer datos de la credencial; mejor no encadenarlo.
            raise ErrorDeCredenciales("no se pudo guardar la contraseña en el Administrador de credenciales") from None

    def leer_contrasena(self, usuario: str) -> str | None:
        """La contraseña de `usuario`, o None si todavía no se guardó ninguna.

        Lanza ValueError si el usuario está vacío, y ErrorDeCredenciales si el backend falla.
        """
        _exigir_usuario(usuario)
        try:
            return self._backend.get_password(self._servicio, usuario)
        except keyring.errors.KeyringError:
            raise ErrorDeCredenciales("no se pudo leer la contraseña del Administrador de credenciales") from None

    def borrar_contrasena(self, usuario: str) -> bool:
        """Borra la contraseña de `usuario`. Devuelve True si existía y se borró, False si no había ninguna.

        Lanza ValueError si el usuario está vacío, y ErrorDeCredenciales si el backend falla por otra causa.
        """
        _exigir_usuario(usuario)
        try:
            self._backend.delete_password(self._servicio, usuario)
        except keyring.errors.PasswordDeleteError:
            # `keyring` usa este error tanto cuando la credencial no existe como cuando no se pudo borrar.
            # Se distingue mirando si sigue ahí: si ya no estaba, no hay nada que borrar y no es un error.
            if self.leer_contrasena(usuario) is None:
                return False
            raise ErrorDeCredenciales("no se pudo borrar la contraseña del Administrador de credenciales") from None
        except keyring.errors.KeyringError:
            raise ErrorDeCredenciales("no se pudo borrar la contraseña del Administrador de credenciales") from None
        return True

    @override
    def __repr__(self) -> str:
        """Muestra solo el servicio: el almacén no guarda ninguna contraseña, pero así tampoco hay riesgo de imprimirla."""
        return f"AlmacenCredenciales(servicio={self._servicio!r})"


def _exigir_usuario(usuario: str) -> None:
    """Lanza ValueError si el usuario (la cuenta remitente) está vacío."""
    if not usuario.strip():
        raise ValueError("el usuario no puede estar vacío")
