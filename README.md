# watchman-mouse-keyboard

Capturador y auditor de eventos de entrada (teclado y mouse) para equipos Windows, con control de desgaste de periféricos y alertas a Soporte TI.

Proyecto grupal del curso **Programación de Interfaces** (UTP), Caso 4.

**Equipo:** Liu Sam Fung (Scrum Master), Aldair Lozano, Marcos Matos y José Espinoza.

## ¿Qué hace?

El sistema se instala en cada PC de trabajo y, de forma transparente para el trabajador:

- Detecta qué teclado o mouse generó cada evento, usando su VID/PID.
- Cuenta el desgaste de cada periférico: pulsaciones por tecla, clics por botón y pasos de scroll.
- Envía un correo a Soporte TI cuando un periférico llega al **90 %** y al **100 %** de la vida útil que garantiza el fabricante.
- Guarda eventos y sesiones, genera reportes en CSV y muestra un mapa de calor del uso por hora y día.

El objetivo es prevenir fallos: que el trabajador no se quede sin teclado o mouse, y que Soporte TI no tenga que revisar cada PC a mano.

**Privacidad:** el sistema nunca guarda el orden ni la secuencia de las teclas. Solo almacena contadores agregados por día.

## Cómo ejecutarlo

**Windows es el sistema de destino.** Se puede programar en macOS o Linux, pero lo que depende de Windows (Raw Input, el Administrador de credenciales, el Programador de tareas) y el aspecto real de la interfaz se confirman en un PC con Windows con [`docs/pruebas-en-windows.md`](docs/pruebas-en-windows.md).

Todos los comandos se ejecutan desde la carpeta raíz del repositorio.

### 1. Preparar el entorno (una sola vez)

Hace falta Git y **Python 3.12 o superior**. La interfaz usa Tkinter: en Windows, instala Python desde [python.org](https://www.python.org/downloads/) y deja marcada la opción "tcl/tk and IDLE" (viene marcada por defecto). En macOS con Homebrew, instala también el paquete de Tk de tu versión de Python (por ejemplo `brew install python-tk@3.14`).

Windows (PowerShell):

```powershell
py -m venv .venv
.venv\Scripts\pip install -r requirements-desarrollo.txt
```

macOS o Linux:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-desarrollo.txt
```

`requirements-desarrollo.txt` incluye `requirements.txt` (las dependencias del programa: hoy solo `keyring`, que guarda la contraseña del correo en el Administrador de credenciales de Windows) y suma `pytest` y `basedpyright`. En un PC de trabajo, donde solo se instala el programa, basta `pip install -r requirements.txt`.

### 2. Comprobar que todo funciona

Pruebas automáticas y revisión de tipos (en Windows, cambia `.venv/bin/` por `.venv\Scripts\`):

```bash
.venv/bin/python -m pytest pruebas
```

```bash
.venv/bin/basedpyright
```

Debe terminar sin fallos, sin errores y sin advertencias. Algunas pruebas se omiten solas si falta algo: las del capturador de C++ si no hay compilador, y las de la ventana si Python no trae Tk.

### 3. Ver la interfaz con datos de ejemplo

El primer comando crea una base de datos con datos inventados (un teclado retirado, uno al 92 % con una alerta pendiente, un mouse, sesiones, incidentes y eventos); el segundo abre la ventana con esa base. El archivo `ejemplo.db` no se sube a Git.

```bash
.venv/bin/python -m pruebas.base_de_ejemplo ejemplo.db
```

```bash
.venv/bin/python -m ui --base ejemplo.db
```

Sin `--base`, la interfaz abre la base real del sistema (`C:\ProgramData\CapturadorEventos\eventos.db` en Windows, o la que indique la variable de entorno `CAPTURADOR_RUTA_DB`). Para programar una pantalla, lee [`docs/interfaz.md`](docs/interfaz.md).

### 4. Probar la captura sin un teclado real

Eventos inventados con el simulador de Python (cinco líneas JSON):

```bash
.venv/bin/python pruebas/capturador_simulado.py --cantidad 5 --intervalo 0
```

El capturador de C++ en modo simulado, junto con el script de prueba manual que lo lee desde Python y mide el retraso (RNF1). En macOS o Linux se compila con `clang++` o `g++`; en Windows se compila con CMake (ver [`capturador/README.md`](capturador/README.md)) y el programa se llama `captura.exe`:

```bash
mkdir -p capturador/build && clang++ -std=c++17 -Icapturador/src capturador/src/principal.cpp capturador/src/escritor.cpp capturador/src/evento.cpp capturador/src/reglas_de_captura.cpp capturador/src/simulador.cpp -o capturador/build/captura
```

```bash
.venv/bin/python -m pruebas.manual_windows --capturador capturador/build/captura --simulado --segundos 5
```

El resultado debe terminar con `Veredicto (RNF1 < 1000 ms, sin caídas): CUMPLE`. En un PC con Windows, sin `--simulado`, el mismo script prueba el capturador real con tu teclado y tu mouse.

### 5. Probar el servicio completo sin Windows

El servicio junta el capturador, el validador, el guardador y el controlador. En macOS o Linux se usa el capturador de C++ en modo simulado (el que se compiló en el paso 4). Abre dos terminales:

```bash
.venv/bin/python -m servicio.principal --base servicio.db --capturador capturador/build/captura --simulado --intervalo-ms 20
```

En la otra terminal, cada vez que quieras ver cómo va (los contadores se guardan cada 10 segundos):

```bash
.venv/bin/python -m servicio.resumen --base servicio.db
```

Con la interfaz abierta sobre la misma base (`python -m ui --base servicio.db`), el **Panel principal** muestra el estado de la captura, el tiempo de actividad y el desgaste, y sus botones **Detener captura** e **Iniciar captura** hacen lo mismo que estos dos comandos (la orden llega al servicio en unos 2 segundos):

```bash
.venv/bin/python -c "from comun.repositorio import Repositorio; r = Repositorio('servicio.db'); r.escribir_configuracion('orden_captura', 'detener'); r.cerrar()"
```

```bash
.venv/bin/python -c "from comun.repositorio import Repositorio; r = Repositorio('servicio.db'); r.escribir_configuracion('orden_captura', 'iniciar'); r.cerrar()"
```

Con Ctrl+C el servicio se cierra de forma normal y la sesión queda cerrada. En Windows, con el capturador real, se usa `--capturador captura.exe` sin `--simulado` (ver la parte H de [`docs/pruebas-en-windows.md`](docs/pruebas-en-windows.md)). El archivo `servicio.db` no se sube a Git.

### 6. Instalarlo en un PC de trabajo (Windows)

El programa corre como una tarea del Programador de tareas que arranca **cuando el trabajador inicia sesión**, sin ninguna ventana. **No hace falta ser administrador** para instalarlo, desinstalarlo ni usar la interfaz. Todos los comandos se ejecutan desde la carpeta raíz del repositorio, con la cuenta de Windows del trabajador (en persona o por escritorio remoto).

**Una sola vez por PC:**

1. Python 3.12 o superior instalado desde [python.org](https://www.python.org/downloads/) (con "tcl/tk and IDLE") y una copia del repositorio.
2. El entorno virtual y la única dependencia del programa (`keyring`):

```powershell
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

3. El capturador `captura.exe`: se compila siguiendo [`capturador/README.md`](capturador/README.md) o se copia desde otro PC (está enlazado de forma estática) a `capturador\build\`. No está en Git.

**Instalar** (crea la tarea y arranca el servicio ya, sin esperar al próximo inicio de sesión):

```powershell
powershell -ExecutionPolicy Bypass -File .\instalacion\instalar.ps1 -Iniciar
```

Si el servicio se cierra por cualquier motivo, vuelve a arrancar solo en unos 5 minutos. Se puede repetir el comando sin problema (reemplaza la tarea).

**Configurar y usar.** Abre la interfaz y entra a **Configuración**: ahí van el servidor de correo, el puerto, la cuenta remitente, los destinatarios y los límites de vida útil, y el botón **Cambiar contraseña…** guarda la contraseña de la cuenta en el Administrador de credenciales de Windows (nunca en la base ni en el código). Usa una cuenta de Gmail dedicada con una *contraseña de aplicación*, y comprueba todo con **Enviar correo de prueba**.

```powershell
.venv\Scripts\python -m ui
```

Con `.venv\Scripts\pythonw.exe -m ui` se abre sin ventana de consola. Para ver el estado del servicio desde la terminal:

```powershell
.venv\Scripts\python -m servicio.resumen
```

Siempre se usa el Python del entorno virtual (`.venv\Scripts\python`), no `py`: el Python global no tiene `keyring`.

**Desinstalar** (detiene el servicio y su capturador y quita la tarea):

```powershell
powershell -ExecutionPolicy Bypass -File .\instalacion\desinstalar.ps1
```

Desinstalar **no borra datos**: la base de datos queda en `C:\ProgramData\CapturadorEventos` y la contraseña en el Administrador de credenciales (entrada `CapturadorEventos`). Para dejar el PC limpio, borra esa carpeta y esa entrada a mano.

**Lo que conviene saber:**

- La tarea apunta al `.venv` y al código de la carpeta del repositorio: no la muevas ni la borres mientras esté instalado, y ten en cuenta que cambiar de rama de Git cambia el código que corre el servicio.
- Los datos viven en `C:\ProgramData\CapturadorEventos\eventos.db` (o donde indiquen `-Base` al instalar y la variable `CAPTURADOR_RUTA_DB`; en ese caso abre la interfaz con `--base`). Los reportes CSV se guardan en la carpeta que elijas en la pantalla Reportes.
- **Usa siempre la misma cuenta de Windows.** La carpeta de datos queda con permiso de escritura solo para quien la creó (y los administradores): otra cuenta estándar del mismo PC podría leer pero no escribir, y la interfaz necesita escribir (por ejemplo, para iniciar o detener la captura). Esto no se ha probado con varias cuentas.
- El servicio solo corre mientras la sesión del trabajador está abierta: es lo que permite ver su teclado y su mouse.

### 7. Lo que falta comprobar con una persona

Todo está validado de forma automática y en Windows, salvo tres cosas que necesitan a alguien frente al PC; los pasos están en [`docs/pruebas-en-windows.md`](docs/pruebas-en-windows.md):

- **El correo con una cuenta real** y la contraseña en el Administrador de credenciales (parte I).
- **Cerrar sesión de Windows y volver a entrar**: el servicio debe arrancar solo y sin ventanas (parte J, pasos J7 y J8).
- **Cortar la corriente del equipo** de golpe y revisar que no se perdió ni se duplicó nada (parte K).

## Más documentación

| Para | Lee |
|---|---|
| Entender la arquitectura y las decisiones | [`docs/arquitectura/README.md`](docs/arquitectura/README.md) |
| Los requerimientos RF1–RF23 y RNF1–RNF12 | [`docs/requerimientos.md`](docs/requerimientos.md) |
| La base de datos y lo que ofrece el repositorio | [`docs/base-de-datos/README.md`](docs/base-de-datos/README.md) |
| Programar una pantalla de la interfaz | [`docs/interfaz.md`](docs/interfaz.md) |
| Probar en un PC con Windows | [`docs/pruebas-en-windows.md`](docs/pruebas-en-windows.md) |
| Ver qué archivos, pruebas y pull requests cubren cada requisito | [`docs/trazabilidad.md`](docs/trazabilidad.md) |
| Las reglas del proyecto (idioma, privacidad, comentarios, commits) | [`CLAUDE.md`](CLAUDE.md) |
