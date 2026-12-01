"""Diálogo para guardar o cambiar la contraseña del correo (RNF10, issue #34).

Por qué existe: la contraseña de la cuenta que envía los avisos no puede estar en el código, en la base de datos ni en GitHub.
Este diálogo la guarda en el Administrador de credenciales de Windows (por `comun/credenciales.py`) y nada más: la contraseña no se
guarda en ninguna variable de la pantalla después de guardarla, no se muestra (los campos son de tipo contraseña) y no aparece en
ningún aviso.

Cómo funciona: `DialogoContrasena` es una ventana modal con dos campos (la contraseña y su repetición, para evitar errores de
tipeo) y los botones Guardar y Cancelar. La lógica que no dibuja está en `validar_contrasena` y `guardar_contrasena`, que
convierten los errores del almacén en un aviso claro para la persona. Se prueban sin abrir una ventana en
`pruebas/test_pantalla_p08.py`.

Se relaciona con: usa `comun/credenciales.py` (`AlmacenCredenciales`) y `tkinter` · lo abre `ui/pantallas/pantalla_p08.py` (botón
"Cambiar contraseña…").
"""
import tkinter as tk
from tkinter import messagebox, ttk

from comun.credenciales import AlmacenCredenciales, ErrorDeCredenciales

CARACTER_OCULTO = "•"  # lo que se ve en lugar de cada letra de la contraseña


def validar_contrasena(contrasena: str, repeticion: str) -> str | None:
    """Revisa lo escrito. Devuelve el aviso para la persona, o None si está bien. Los avisos nunca incluyen la contraseña."""
    if not contrasena:
        return "Escribe la contraseña de la cuenta del correo."
    if contrasena != repeticion:
        return "Las dos contraseñas no coinciden. Escríbelas de nuevo."
    return None


def guardar_contrasena(almacen: AlmacenCredenciales, usuario: str, contrasena: str, repeticion: str) -> str | None:
    """Valida y guarda la contraseña de `usuario` (la cuenta remitente). Devuelve None si se guardó, o el aviso para la persona."""
    if not usuario.strip():
        return "Escribe primero la cuenta remitente y guarda los cambios: la contraseña se guarda para esa cuenta."
    aviso = validar_contrasena(contrasena, repeticion)
    if aviso is not None:
        return aviso
    try:
        almacen.guardar_contrasena(usuario, contrasena)
    except ErrorDeCredenciales:
        return "No se pudo guardar la contraseña en el Administrador de credenciales de Windows."
    return None


class DialogoContrasena(tk.Toplevel):
    """Ventana modal para escribir la contraseña del correo. `esperar()` dice si se guardó."""

    def __init__(self, padre: tk.Misc, almacen: AlmacenCredenciales, usuario: str) -> None:
        """Crea el diálogo sobre la ventana de `padre`. `usuario` es la cuenta remitente a la que se le guarda la contraseña."""
        super().__init__(padre)
        self._almacen: AlmacenCredenciales = almacen
        self._usuario: str = usuario
        self._guardado: bool = False

        self.title("Cambiar contraseña del correo")
        self.resizable(width=False, height=False)
        self.transient(padre.winfo_toplevel())  # va encima de la ventana principal y sin botón propio en la barra de tareas

        marco = ttk.Frame(self, padding=16)
        marco.pack(fill="both", expand=True)
        ttk.Label(marco, text="Se guarda en el Administrador de credenciales de Windows, no en el código ni en el repositorio.",
                  style="Suave.TLabel", wraplength=380).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 12))
        ttk.Label(marco, text="Contraseña:").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=4)
        self.contrasena: tk.StringVar = tk.StringVar(self)
        self.campo: ttk.Entry = ttk.Entry(marco, textvariable=self.contrasena, show=CARACTER_OCULTO, width=30)
        self.campo.grid(row=1, column=1, sticky="ew", pady=4)
        ttk.Label(marco, text="Repetir contraseña:").grid(row=2, column=0, sticky="w", padx=(0, 8), pady=4)
        self.repeticion: tk.StringVar = tk.StringVar(self)
        ttk.Entry(marco, textvariable=self.repeticion, show=CARACTER_OCULTO, width=30).grid(row=2, column=1, sticky="ew", pady=4)

        botones = ttk.Frame(marco)
        botones.grid(row=3, column=0, columnspan=2, sticky="e", pady=(16, 0))
        ttk.Button(botones, text="Cancelar", command=self.destroy).pack(side="right")
        ttk.Button(botones, text="Guardar", command=self.guardar).pack(side="right", padx=(0, 8))

        _ = self.bind("<Return>", lambda _evento: self.guardar())
        _ = self.bind("<Escape>", lambda _evento: self.destroy())
        self.campo.focus_set()

    def guardar(self) -> None:
        """Guarda la contraseña. Si hay un problema, muestra el aviso y deja el diálogo abierto para corregirla."""
        aviso = guardar_contrasena(self._almacen, self._usuario, self.contrasena.get(), self.repeticion.get())
        if aviso is not None:
            messagebox.showwarning("No se pudo guardar la contraseña", aviso, parent=self)
            self.campo.focus_set()
            return
        self._guardado = True
        self.contrasena.set("")  # la contraseña no se queda en la variable de la ventana
        self.repeticion.set("")
        self.destroy()

    def esperar(self) -> bool:
        """Muestra el diálogo como modal (bloquea la ventana principal) hasta que se cierra. Devuelve True si se guardó."""
        self.wait_visibility()  # grab_set falla si la ventana todavía no se ve
        self.grab_set()
        self.wait_window()
        return self._guardado
