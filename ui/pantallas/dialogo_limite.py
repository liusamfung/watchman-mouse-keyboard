"""Diálogo para agregar o editar el límite de vida útil de un modelo de periférico (RF17, RNF9, issue #34).

Por qué existe: cada modelo de teclado o mouse trae un límite de vida útil del fabricante (por ejemplo 20 000 pulsaciones por
tecla), y es lo que el sistema compara para avisar al 90 % y al 100 %. Soporte TI lo ajusta aquí sin tocar el código (RNF9).
El límite es POR ELEMENTO: por tecla, por botón o por paso de la rueda.

Cómo funciona: `DialogoLimite` es una ventana modal. Al agregar se elige el modelo del catálogo y el tipo de conteo (un teclado
solo cuenta pulsaciones; un mouse, clics y pasos de la rueda); al editar solo cambia el número. La lógica que no dibuja está en
funciones puras (`nombre_del_tipo_de_conteo`, `tipos_de_conteo_de`, `interpretar_limite`, `descripcion_del_modelo`) y en
`guardar_limite`, que llama a `Repositorio.guardar_limite` y convierte sus errores en un aviso claro para la persona, nunca en un
error técnico. Se prueban sin abrir una ventana en `pruebas/test_pantalla_p08.py`.

Se relaciona con: usa `comun/repositorio.py` (`FilaLimite`, `FilaModelo` y `guardar_limite`) y `tkinter` · lo abre
`ui/pantallas/pantalla_p08.py` (botones "Agregar" y "Editar").
"""
import tkinter as tk
from tkinter import messagebox, ttk

from comun.repositorio import FilaLimite, FilaModelo, Repositorio

LIMITE_MAXIMO = 1_000_000_000  # un número mayor suele ser un error al escribir; el tope evita pasarse de lo que cabe en la base

NOMBRES_DE_TIPOS: dict[str, str] = {
    "pulsacion_tecla": "Pulsaciones por tecla",
    "clic_boton": "Clics por botón",
    "scroll_paso": "Scroll (pasos)",
}
TIPOS_POR_MODELO: dict[str, tuple[str, ...]] = {  # qué se cuenta en cada clase de periférico
    "teclado": ("pulsacion_tecla",),
    "mouse": ("clic_boton", "scroll_paso"),
}


def nombre_del_tipo_de_conteo(tipo_conteo: str) -> str:
    """El nombre en español de un tipo de conteo (`clic_boton` → `Clics por botón`); si no lo conoce, devuelve el mismo texto."""
    return NOMBRES_DE_TIPOS.get(tipo_conteo, tipo_conteo)


def tipos_de_conteo_de(tipo_de_modelo: str) -> tuple[str, ...]:
    """Los tipos de conteo que tienen sentido para un modelo: un teclado cuenta pulsaciones; un mouse, clics y pasos de la rueda."""
    return TIPOS_POR_MODELO.get(tipo_de_modelo, ())


def descripcion_del_modelo(fabricante: str, modelo: str, vid: str, pid: str) -> str:
    """Cómo se nombra un modelo en la lista: `Logitech K120 (046D:C31C)`. Un modelo "desconocido" se nombra una sola vez."""
    nombre = modelo if fabricante in ("", modelo) else f"{fabricante} {modelo}"
    return f"{nombre} ({vid.upper()}:{pid.upper()})"


def interpretar_limite(texto: str) -> tuple[int | None, str | None]:
    """Lee el límite que escribió la persona. Devuelve (número, None) si está bien, o (None, aviso) si no.

    Acepta separadores de miles (`20 000`, `20,000` o `20.000`) y los ignora. Rechaza vacío, letras, cero y números absurdos.
    """
    digitos = texto.strip().replace(" ", "").replace(",", "").replace(".", "")
    if not digitos:
        return None, "Escribe el límite de vida útil que da el fabricante (por ejemplo, 20 000)."
    if not digitos.isdigit():
        return None, "El límite debe ser un número entero, sin letras ni signos (por ejemplo, 20 000)."
    numero = int(digitos)
    if numero < 1:
        return None, "El límite debe ser mayor que cero."
    if numero > LIMITE_MAXIMO:
        return None, f"El límite es demasiado grande: el máximo es {LIMITE_MAXIMO:,}.".replace(",", " ")
    return numero, None


def guardar_limite(repo: Repositorio, id_modelo: int | None, tipo_conteo: str | None, texto: str) -> str | None:
    """Valida y guarda el límite (lo crea o cambia el que ya existe). Devuelve None si se guardó, o el aviso para la persona.

    id_modelo y tipo_conteo llegan como None si la persona todavía no los eligió. Los errores del repositorio (modelo que ya no
    existe, datos inválidos) se convierten en un aviso: la pantalla nunca muestra un error técnico.
    """
    if id_modelo is None:
        return "Elige el modelo al que se le pone el límite."
    if tipo_conteo is None:
        return "Elige qué se cuenta: pulsaciones, clics o pasos de la rueda."
    limite, aviso = interpretar_limite(texto)
    if limite is None:
        return aviso
    try:
        repo.guardar_limite(id_modelo, tipo_conteo, limite)
    except LookupError:
        return "Ese modelo ya no está en el catálogo. Cierra el diálogo y actualiza la lista."
    except ValueError:  # `interpretar_limite` ya lo revisó; aquí no debería llegar, pero no se muestra el error técnico
        return "El límite no es válido. Revisa el número."
    return None


class DialogoLimite(tk.Toplevel):
    """Ventana modal para agregar un límite (`existente=None`) o editar el de una fila. `esperar()` dice si se guardó."""

    def __init__(self, padre: tk.Misc, repo: Repositorio, modelos: list[FilaModelo], existente: FilaLimite | None = None) -> None:
        """Crea el diálogo sobre la ventana de `padre`.

        modelos: el catálogo para elegir al agregar. existente: el límite que se edita; en ese caso el modelo y el tipo no cambian.
        """
        super().__init__(padre)
        self._repo: Repositorio = repo
        self._modelos: list[FilaModelo] = modelos
        self._existente: FilaLimite | None = existente
        self._guardado: bool = False
        self._tipos_del_modelo: list[str] = []  # los tipos que muestra el combo de tipo, en el mismo orden

        self.title("Editar límite de vida útil" if existente else "Agregar límite de vida útil")
        self.resizable(width=False, height=False)
        self.transient(padre.winfo_toplevel())  # va encima de la ventana principal y sin botón propio en la barra de tareas

        marco = ttk.Frame(self, padding=16)
        marco.pack(fill="both", expand=True)
        ttk.Label(marco, text="El límite es por elemento: por tecla, por botón o por paso de la rueda.",
                  style="Suave.TLabel", wraplength=380).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 12))

        ttk.Label(marco, text="Modelo:").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=4)
        self.modelo: tk.StringVar = tk.StringVar(self)
        self.combo_modelo: ttk.Combobox = ttk.Combobox(marco, textvariable=self.modelo, state="readonly", width=34,
                                                       values=[descripcion_del_modelo(m.fabricante, m.modelo, m.vid, m.pid) for m in modelos])
        self.combo_modelo.grid(row=1, column=1, sticky="ew", pady=4)

        ttk.Label(marco, text="Tipo de conteo:").grid(row=2, column=0, sticky="w", padx=(0, 8), pady=4)
        self.tipo: tk.StringVar = tk.StringVar(self)
        self.combo_tipo: ttk.Combobox = ttk.Combobox(marco, textvariable=self.tipo, state="readonly", width=34)
        self.combo_tipo.grid(row=2, column=1, sticky="ew", pady=4)

        ttk.Label(marco, text="Límite:").grid(row=3, column=0, sticky="w", padx=(0, 8), pady=4)
        self.texto: tk.StringVar = tk.StringVar(self)
        self.campo: ttk.Entry = ttk.Entry(marco, textvariable=self.texto, width=16)
        self.campo.grid(row=3, column=1, sticky="w", pady=4)

        botones = ttk.Frame(marco)
        botones.grid(row=4, column=0, columnspan=2, sticky="e", pady=(16, 0))
        ttk.Button(botones, text="Cancelar", command=self.destroy).pack(side="right")
        ttk.Button(botones, text="Guardar", command=self.guardar).pack(side="right", padx=(0, 8))

        _ = self.combo_modelo.bind("<<ComboboxSelected>>", lambda _evento: self._al_elegir_modelo())
        if existente is not None:
            self.modelo.set(descripcion_del_modelo(existente.fabricante, existente.modelo, existente.vid, existente.pid))
            self._mostrar_tipos((existente.tipo_conteo,))
            self.tipo.set(nombre_del_tipo_de_conteo(existente.tipo_conteo))
            self.texto.set(f"{existente.limite:,}".replace(",", " "))
            self.combo_modelo.configure(state="disabled")   # al editar solo cambia el número: otro modelo sería otro límite
            self.combo_tipo.configure(state="disabled")
        elif len(modelos) == 1:
            self.combo_modelo.current(0)
            self._al_elegir_modelo()

        _ = self.bind("<Return>", lambda _evento: self.guardar())
        _ = self.bind("<Escape>", lambda _evento: self.destroy())
        self.campo.focus_set()

    def _al_elegir_modelo(self) -> None:
        """Al elegir un modelo, el combo de tipo muestra solo lo que ese modelo cuenta (un teclado, solo pulsaciones)."""
        posicion = self.combo_modelo.current()
        self.tipo.set("")
        self._mostrar_tipos(tipos_de_conteo_de(self._modelos[posicion].tipo) if posicion >= 0 else ())
        if len(self._tipos_del_modelo) == 1:
            self.combo_tipo.current(0)

    def _mostrar_tipos(self, tipos: tuple[str, ...]) -> None:
        """Llena el combo de tipo con los nombres en español de `tipos`."""
        self._tipos_del_modelo = list(tipos)
        self.combo_tipo.configure(values=[nombre_del_tipo_de_conteo(t) for t in tipos])

    def _id_del_modelo(self) -> int | None:
        """El id del modelo elegido (o el del límite que se edita); None si todavía no se eligió ninguno."""
        if self._existente is not None:
            return self._existente.id_modelo
        posicion = self.combo_modelo.current()
        return self._modelos[posicion].id if posicion >= 0 else None

    def _tipo_elegido(self) -> str | None:
        """El tipo de conteo elegido (o el del límite que se edita); None si todavía no se eligió ninguno."""
        if self._existente is not None:
            return self._existente.tipo_conteo
        posicion = self.combo_tipo.current()
        return self._tipos_del_modelo[posicion] if 0 <= posicion < len(self._tipos_del_modelo) else None

    def guardar(self) -> None:
        """Guarda el límite. Si hay un problema, muestra el aviso y deja el diálogo abierto para corregirlo."""
        aviso = guardar_limite(self._repo, self._id_del_modelo(), self._tipo_elegido(), self.texto.get())
        if aviso is not None:
            messagebox.showwarning("No se pudo guardar el límite", aviso, parent=self)
            self.campo.focus_set()
            return
        self._guardado = True
        self.destroy()

    def esperar(self) -> bool:
        """Muestra el diálogo como modal (bloquea la ventana principal) hasta que se cierra. Devuelve True si se guardó."""
        self.wait_visibility()  # grab_set falla si la ventana todavía no se ve
        self.grab_set()
        self.wait_window()
        return self._guardado
