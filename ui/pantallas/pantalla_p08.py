"""Pantalla P08 · Configuración (RNF9, RNF10, RF17, RF23, issue #34).

Qué muestra: los límites de vida útil por modelo (con Agregar, Editar y Eliminar), los avisos que se envían (al 90 % y al 100 %),
los destinatarios, el servidor SMTP, el puerto, la cuenta remitente, el estado de la contraseña y un botón para enviar un correo de
prueba. Todo se cambia sin tocar el código (RNF9). Mockup: `docs/mockups/P08_Configuracion.png`.

Cómo funciona:
- Los límites se editan al instante, con los diálogos `DialogoLimite` y una confirmación para eliminar.
- Los avisos, destinatarios, servidor, puerto y remitente se editan en el formulario y se guardan juntos con "Guardar cambios"
  (en la tabla `configuracion`). "Cancelar" descarta lo escrito y vuelve a lo guardado. El servicio lee estos valores cada vez que
  envía, así que no hace falta reiniciarlo.
- Los casilleros de los avisos se guardan en `umbral_aviso` y `umbral_critico` ("0" = desactivado); los lee el evaluador (RF19).
- La contraseña NUNCA se guarda en la base ni se muestra: la pantalla solo dice si está guardada o no, y el botón "Cambiar
  contraseña…" abre un diálogo que la manda al Administrador de credenciales de Windows (RNF10). Se guarda para la cuenta remitente.
- "Enviar correo de prueba" usa lo que está escrito en el formulario (aunque no se haya guardado) y la contraseña guardada. Corre en
  otro hilo para que la ventana no se congele si el servidor tarda; el resultado se muestra al terminar.

Lo que no dibuja va en funciones puras: las del formulario en `ui/pantallas/formulario_correo.py` (`leer_valores`, `validar_valores`,
`guardar_valores`, …) y las de la tabla aquí (`fila_de_limite`, `con_miles`); se prueban sin abrir una ventana en
`pruebas/test_pantalla_p08.py`. Nada de lo que se muestre o avise incluye correos reales, servidores ni la
contraseña en un log (RNF10).

Se relaciona con: usa `comun/repositorio.py` (límites), `comun/credenciales.py` (contraseña), `servicio/notificador.py` (la fábrica
de conexiones), `ui/pantallas/formulario_correo.py` (lógica del formulario), `ui/pantallas/dialogo_limite.py`,
`ui/pantallas/dialogo_contrasena.py`, `ui/componentes.py` y `ui/pantalla_base.py` · la registra `ui/registro.py`.
"""
import threading
import tkinter as tk
from collections.abc import Callable
from tkinter import messagebox, ttk
from typing import ClassVar, override

from comun.credenciales import AlmacenCredenciales
from comun.repositorio import FilaLimite
from servicio.notificador import FabricaDeConexion, conexion_smtp_real
from ui.componentes import Columna, FilaDeTabla, Tabla
from ui.pantalla_base import Pantalla
from ui.pantallas.dialogo_contrasena import DialogoContrasena
from ui.pantallas.dialogo_limite import DialogoLimite, descripcion_del_modelo, nombre_del_tipo_de_conteo
from ui.pantallas.formulario_correo import (
    PUERTO_POR_DEFECTO,
    ValoresDeCorreo,
    estado_de_la_contrasena,
    guardar_valores,
    leer_valores,
    probar_correo,
    validar_valores,
)

# Las pruebas reemplazan estas dos fábricas por unas falsas (con `monkeypatch`): así nunca tocan el Administrador de credenciales
# real ni la red. Se leen en el momento de usarlas, no al importar el módulo.
fabrica_de_almacen: Callable[[], AlmacenCredenciales] = AlmacenCredenciales
fabrica_de_conexion: FabricaDeConexion = conexion_smtp_real

ESPERA_DE_LA_PRUEBA = 100  # milisegundos entre revisiones de si terminó el correo de prueba

COLUMNAS = (
    Columna("modelo", "Modelo", 160),
    Columna("vidpid", "VID:PID", 110),
    Columna("tipo", "Tipo de conteo", 200),
    Columna("limite", "Límite", 100, "e"),
)


# ---------- Funciones puras de la tabla de límites (se prueban sin abrir una ventana) ----------

def con_miles(numero: int) -> str:
    """Un número con espacio como separador de miles, como en el mockup: 20000 → `20 000`."""
    return f"{numero:,}".replace(",", " ")


def fila_de_limite(limite: FilaLimite) -> FilaDeTabla:
    """La fila de la tabla de límites. Su identificador es el id del límite, para saber cuál se eligió."""
    modelo = limite.modelo if limite.fabricante in ("", limite.modelo) else f"{limite.fabricante} {limite.modelo}"
    return FilaDeTabla(
        (modelo, f"{limite.vid.upper()}:{limite.pid.upper()}", nombre_del_tipo_de_conteo(limite.tipo_conteo), con_miles(limite.limite)),
        id=str(limite.id),
    )


# ---------- La pantalla ----------

class PantallaP08(Pantalla):
    """Configuración: límites por modelo, avisos, destinatarios, servidor de correo y contraseña."""

    TITULO: ClassVar[str] = "Configuración"
    SUBTITULO: ClassVar[str] = "Límites del fabricante, alertas por correo y destinatarios (RNF9 y RNF10)."

    @override
    def construir(self) -> None:
        """Dibuja los límites, el formulario del correo y los botones. Se llama una sola vez."""
        self.almacen: AlmacenCredenciales = fabrica_de_almacen()
        self._hilo_de_prueba: threading.Thread | None = None
        self._resultado_de_prueba: tuple[str, bool] | None = None

        self.aviso_90: tk.BooleanVar = tk.BooleanVar(self, value=True)
        self.aviso_100: tk.BooleanVar = tk.BooleanVar(self, value=True)
        self.destinatarios: tk.StringVar = tk.StringVar(self)
        self.servidor: tk.StringVar = tk.StringVar(self)
        self.puerto: tk.StringVar = tk.StringVar(self, value=PUERTO_POR_DEFECTO)
        self.remitente: tk.StringVar = tk.StringVar(self)
        self.estado_contrasena: tk.StringVar = tk.StringVar(self)
        self.mensaje: tk.StringVar = tk.StringVar(self)

        # --- Botones y avisos de abajo ---
        # Se empaquetan ANTES que el resto y pegados al borde inferior (`side="bottom"`): cuando la ventana es más baja de lo que pide
        # la pantalla, `pack` le quita espacio al último widget empaquetado. Así lo que se recorta es la parte de arriba (los
        # límites, el formulario) y nunca los botones ni el aviso de resultado: con el orden anterior, el aviso quedaba con 1 píxel de
        # alto y "Cambios guardados", "Correo de prueba enviado" y los errores no se veían (se encontró probando en Windows).
        pie = ttk.Frame(self)
        pie.pack(side="bottom", fill="x")
        self.boton_probar: ttk.Button = ttk.Button(pie, text="Enviar correo de prueba", command=self.enviar_prueba)
        self.boton_probar.pack(side="left")
        ttk.Button(pie, text="Guardar cambios", command=self.guardar).pack(side="right")
        ttk.Button(pie, text="Cancelar", command=self.cancelar).pack(side="right", padx=(0, 8))
        self.etiqueta_mensaje: ttk.Label = ttk.Label(self, textvariable=self.mensaje, style="Suave.TLabel", wraplength=740)
        self.etiqueta_mensaje.pack(side="bottom", fill="x", pady=(2, 6))  # encima de los botones, pegado a ellos

        # --- Límites de vida útil por modelo ---
        limites = ttk.LabelFrame(self, text="Límites de vida útil por modelo", padding=8)
        limites.pack(fill="x", pady=(0, 8))
        # Solo 3 filas visibles (hay barra de desplazamiento): así toda la pantalla cabe en la ventana inicial de 1000 × 640.
        self.tabla: Tabla = Tabla(limites, COLUMNAS, alto=3, al_elegir=self._al_elegir_limite)
        self.tabla.grid(row=0, column=0, sticky="nsew")
        botones = ttk.Frame(limites)
        botones.grid(row=0, column=1, sticky="n", padx=(12, 0))
        self.boton_agregar: ttk.Button = ttk.Button(botones, text="Agregar", command=self.agregar_limite)
        self.boton_agregar.pack(fill="x", pady=(0, 4))
        self.boton_editar: ttk.Button = ttk.Button(botones, text="Editar", command=self.editar_limite, state="disabled")
        self.boton_editar.pack(fill="x", pady=(0, 4))
        self.boton_eliminar: ttk.Button = ttk.Button(botones, text="Eliminar", command=self.eliminar_limite, state="disabled")
        self.boton_eliminar.pack(fill="x")
        limites.columnconfigure(0, weight=1)
        self.sin_limites: ttk.Label = ttk.Label(limites, text="", style="Suave.TLabel")
        self.sin_limites.grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))

        # --- Alertas por correo ---
        correo = ttk.LabelFrame(self, text="Alertas por correo", padding=8)
        correo.pack(fill="x", pady=(0, 8))
        correo.columnconfigure(1, weight=1)
        ttk.Label(correo, text="Avisar al llegar a:").grid(row=0, column=0, sticky="w", pady=2)
        avisos = ttk.Frame(correo)
        avisos.grid(row=0, column=1, columnspan=3, sticky="w", pady=2)
        ttk.Checkbutton(avisos, text="90 % del límite", variable=self.aviso_90).pack(side="left", padx=(0, 16))
        ttk.Checkbutton(avisos, text="100 % del límite", variable=self.aviso_100).pack(side="left")
        ttk.Label(correo, text="Destinatarios:").grid(row=1, column=0, sticky="w", pady=2)
        ttk.Entry(correo, textvariable=self.destinatarios).grid(row=1, column=1, columnspan=3, sticky="ew", pady=2)
        ttk.Label(correo, text="Servidor SMTP:").grid(row=2, column=0, sticky="w", pady=2)
        ttk.Entry(correo, textvariable=self.servidor).grid(row=2, column=1, sticky="ew", pady=2)
        ttk.Label(correo, text="Puerto:").grid(row=2, column=2, sticky="e", padx=(16, 6), pady=2)
        ttk.Entry(correo, textvariable=self.puerto, width=7).grid(row=2, column=3, sticky="w", pady=2)
        ttk.Label(correo, text="Cuenta remitente:").grid(row=3, column=0, sticky="w", pady=2)
        ttk.Entry(correo, textvariable=self.remitente).grid(row=3, column=1, sticky="ew", pady=2)
        ttk.Label(correo, text="Contraseña:").grid(row=4, column=0, sticky="w", pady=2)
        self.etiqueta_contrasena: ttk.Label = ttk.Label(correo, textvariable=self.estado_contrasena)
        self.etiqueta_contrasena.grid(row=4, column=1, sticky="w", pady=2)
        ttk.Button(correo, text="Cambiar contraseña…", command=self.cambiar_contrasena).grid(row=4, column=2, columnspan=2, sticky="e", pady=2)
        ttk.Label(
            correo, text="Separa los destinatarios con coma. La contraseña se guarda en el Administrador de credenciales de Windows.",
            style="Suave.TLabel", wraplength=740,
        ).grid(row=5, column=0, columnspan=4, sticky="w", pady=(4, 0))


    @override
    def al_mostrar(self, **parametros: object) -> None:
        """Vuelve a leer los límites, el formulario y el estado de la contraseña, para que no queden datos viejos."""
        _ = parametros
        self.mensaje.set("")
        self._recargar_limites()
        self._cargar_formulario()

    # ---------- Datos de la pantalla ----------

    def _recargar_limites(self) -> None:
        """Llena la tabla con los límites de la base y, si no hay ninguno, lo dice en lugar de dejarla en blanco."""
        limites = self.repo.listar_limites()
        self.tabla.llenar(fila_de_limite(limite) for limite in limites)
        if limites:
            self.sin_limites.grid_remove()  # sin texto no ocupa espacio: la pantalla debe caber en la ventana inicial
        else:
            self.sin_limites.configure(text="Todavía no hay límites. Sin límite, un modelo no genera alertas: usa «Agregar» para fijar uno.")
            self.sin_limites.grid()
        self._al_elegir_limite(None)

    def _cargar_formulario(self) -> None:
        """Pone en el formulario lo que dice la base y consulta el estado de la contraseña."""
        valores = leer_valores(self.repo)
        self.aviso_90.set(valores.aviso_90)
        self.aviso_100.set(valores.aviso_100)
        self.destinatarios.set(valores.destinatarios)
        self.servidor.set(valores.servidor)
        self.puerto.set(valores.puerto)
        self.remitente.set(valores.remitente)
        self._actualizar_estado_de_la_contrasena()

    def _actualizar_estado_de_la_contrasena(self) -> None:
        """Muestra si hay contraseña guardada para la cuenta remitente GUARDADA (nunca la contraseña misma)."""
        texto, guardada = estado_de_la_contrasena(self.almacen, self.repo.leer_configuracion("smtp_remitente") or "")
        self.estado_contrasena.set(texto)
        self.etiqueta_contrasena.configure(style="Exito.TLabel" if guardada else "Peligro.TLabel")

    def _valores_del_formulario(self) -> ValoresDeCorreo:
        """Lo que está escrito ahora en el formulario, guardado o no."""
        return ValoresDeCorreo(
            aviso_90=self.aviso_90.get(), aviso_100=self.aviso_100.get(), destinatarios=self.destinatarios.get(),
            servidor=self.servidor.get(), puerto=self.puerto.get(), remitente=self.remitente.get(),
        )

    def _avisar(self, texto: str, bien: bool) -> None:
        """Muestra un mensaje bajo los botones: en verde si salió bien y en rojo si no."""
        self.mensaje.set(texto)
        self.etiqueta_mensaje.configure(style="Exito.TLabel" if bien else "Peligro.TLabel")

    # ---------- Límites ----------

    def _al_elegir_limite(self, elegido: str | None) -> None:
        """Activa Editar y Eliminar solo cuando hay una fila elegida."""
        estado = "normal" if elegido is not None else "disabled"
        self.boton_editar.configure(state=estado)
        self.boton_eliminar.configure(state=estado)

    def _limite_elegido(self) -> FilaLimite | None:
        """El límite de la fila elegida, o None si no hay ninguna."""
        elegido = self.tabla.elegida()
        return next((limite for limite in self.repo.listar_limites() if str(limite.id) == elegido), None)

    def agregar_limite(self) -> None:
        """Abre el diálogo para fijar un límite nuevo. Si el catálogo está vacío, explica por qué no se puede."""
        modelos = self.repo.listar_modelos()
        if not modelos:
            messagebox.showinfo(
                "Sin modelos", "Todavía no hay modelos en el catálogo. Aparecen solos cuando el sistema detecta un teclado o un mouse.",
                parent=self,
            )
            return
        if DialogoLimite(self, self.repo, modelos).esperar():
            self._recargar_limites()
            self._avisar("Límite guardado. El servicio lo usa desde la próxima revisión.", True)

    def editar_limite(self) -> None:
        """Abre el diálogo para cambiar el número del límite elegido."""
        limite = self._limite_elegido()
        if limite is None:
            return
        if DialogoLimite(self, self.repo, self.repo.listar_modelos(), limite).esperar():
            self._recargar_limites()
            self._avisar("Límite actualizado. El servicio lo usa desde la próxima revisión.", True)

    def eliminar_limite(self) -> None:
        """Pide confirmación y borra el límite elegido. Sin límite, ese modelo deja de generar alertas de ese tipo."""
        limite = self._limite_elegido()
        if limite is None:
            return
        nombre = descripcion_del_modelo(limite.fabricante, limite.modelo, limite.vid, limite.pid)
        pregunta = "\n\n".join([
            f"¿Eliminar el límite «{nombre_del_tipo_de_conteo(limite.tipo_conteo)}» de {nombre}?",
            "Ese modelo dejará de generar alertas de ese tipo hasta que vuelvas a fijar un límite.",
        ])
        confirmado = messagebox.askyesno("Eliminar límite", pregunta, parent=self)
        if not confirmado:
            return
        try:
            self.repo.eliminar_limite(limite.id)
        except LookupError:
            pass  # ya no estaba (otra persona lo borró): la lista se actualiza igual y queda lo que dice la base
        self._recargar_limites()
        self._avisar("Límite eliminado.", True)

    # ---------- Formulario del correo ----------

    def guardar(self) -> None:
        """Valida y guarda el formulario. Si algo está mal, lo dice y no guarda nada."""
        valores = self._valores_del_formulario()
        avisos = validar_valores(valores)
        if avisos:
            self._avisar(" ".join(avisos), False)
            return
        guardar_valores(self.repo, valores)
        self._actualizar_estado_de_la_contrasena()   # el remitente pudo cambiar: la contraseña se guarda por cuenta
        self._avisar("Cambios guardados. El servicio los usa desde la próxima revisión de alertas.", True)

    def cancelar(self) -> None:
        """Descarta lo escrito y vuelve a mostrar lo que está guardado."""
        self._cargar_formulario()
        self._avisar("Se descartaron los cambios sin guardar.", True)

    def cambiar_contrasena(self) -> None:
        """Abre el diálogo para guardar la contraseña de la cuenta remitente en el Administrador de credenciales."""
        remitente = self.repo.leer_configuracion("smtp_remitente") or ""
        if not remitente.strip():
            self._avisar("Escribe la cuenta remitente y pulsa «Guardar cambios»: la contraseña se guarda para esa cuenta.", False)
            return
        if DialogoContrasena(self, self.almacen, remitente.strip()).esperar():
            self._actualizar_estado_de_la_contrasena()
            self._avisar("Contraseña guardada en el Administrador de credenciales de Windows.", True)

    def enviar_prueba(self) -> None:
        """Envía el correo de prueba en otro hilo, para que la ventana no se congele si el servidor tarda."""
        if self._hilo_de_prueba is not None:
            return  # ya hay una prueba en curso
        valores = self._valores_del_formulario()
        avisos = validar_valores(valores)
        if avisos:
            self._avisar(" ".join(avisos), False)
            return
        self.boton_probar.configure(state="disabled")
        self._avisar("Enviando correo de prueba…", True)
        self._resultado_de_prueba = None

        def trabajar() -> None:
            """Lo que corre en el otro hilo: manda el correo y deja el resultado para que la ventana lo muestre."""
            self._resultado_de_prueba = probar_correo(valores, self.almacen, fabrica_de_conexion)

        self._hilo_de_prueba = threading.Thread(target=trabajar, name="correo-de-prueba", daemon=True)
        self._hilo_de_prueba.start()
        _ = self.after(ESPERA_DE_LA_PRUEBA, self._revisar_prueba)

    def _revisar_prueba(self) -> None:
        """Pregunta si ya terminó el correo de prueba. Tk no es seguro entre hilos: solo este método, en el hilo de la ventana, toca los widgets."""
        if not self.winfo_exists():
            return
        resultado = self._resultado_de_prueba
        if self._hilo_de_prueba is not None and self._hilo_de_prueba.is_alive() and resultado is None:
            _ = self.after(ESPERA_DE_LA_PRUEBA, self._revisar_prueba)
            return
        self._hilo_de_prueba = None
        self.boton_probar.configure(state="normal")
        texto, bien = resultado if resultado is not None else ("La prueba terminó sin resultado.", False)
        self._avisar(texto, bien)
