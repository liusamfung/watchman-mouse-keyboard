# Prueba del capturador y de la interfaz en Windows

Guía para comprobar en un PC con Windows lo que no se puede probar en macOS: que **Raw Input** recibe el teclado y el mouse, que se lee bien el VID/PID y que los eventos llegan a Python en menos de 1 segundo (RNF1). Las partes A a C duran unos 15 minutos. Las partes E a H (pruebas automáticas, interfaz, base de datos en `C:\ProgramData` y el servicio completo) agregan unos 35 minutos más, y las partes I a K (la pantalla Configuración con el correo real, el inicio automático y el apagado de golpe) otros 45; Windows es el sistema de destino, así que todo lo que se programa en macOS debe confirmarse aquí.

> **Importante:** durante las pruebas el programa escribe en pantalla las teclas que pulsas. **No escribas contraseñas ni datos personales.** Al terminar, pega en el reporte solo los resultados que pide la guía, nunca el texto de la pantalla de la parte A.

## Qué necesitas

| Para | Necesitas |
|---|---|
| Parte A (obligatoria) | Un PC con Windows 10 u 11 y el archivo `captura.exe`. No hay que instalar nada. |
| Partes B y C | Además, Python 3.12 o superior (con la opción "Add Python to PATH", que instala el comando `py`) y este repositorio descargado (`git clone` o el ZIP de GitHub). |
| Parte D (opcional) | Visual Studio 2022 Build Tools con "Desarrollo para el escritorio con C++" y CMake. |
| Partes E a K | Python 3.12 o superior **instalado desde python.org** con la opción "tcl/tk and IDLE" marcada (viene marcada por defecto; trae Tkinter, que usa la interfaz) y este repositorio actualizado (`git pull` en `main`). **El entorno virtual de la parte E (`.venv`) es obligatorio**: el programa usa `keyring` y solo está ahí. No hace falta `captura.exe`, salvo en las partes H, J y K. |
| Parte I | Además, una cuenta de Gmail **dedicada** a este sistema, con la verificación en dos pasos activada y una **contraseña de aplicación** (se crea en `myaccount.google.com/apppasswords`; los menús de Google pueden variar). |
| Partes J y K | Además, `captura.exe` compilado (parte D, o copiado de otro PC: está enlazado de forma estática) y el entorno virtual de la parte E. No hace falta ser administrador. |

> **Desde la parte F, ejecuta siempre los comandos con el Python del entorno virtual** (`.venv\Scripts\python`, o `.venv\Scripts\pythonw.exe` para abrir sin consola), no con `py`: el Python global no tiene `keyring` y falla con `No module named 'keyring'`. Las partes A a C solo usan la biblioteca estándar y sí pueden usar `py`.

El `captura.exe` se compiló desde macOS con MinGW-w64, a partir del código de `capturador/`. Se enlazó de forma estática: solo usa las bibliotecas propias de Windows.

## Parte A: el capturador solo (5 minutos)

Abre PowerShell en la carpeta donde está `captura.exe` y ejecútalo:

```powershell
.\captura.exe
```

El programa no abre ninguna ventana propia y no muestra nada hasta que haya actividad. Haz cada acción y marca el resultado:

| # | Acción | Resultado esperado | ¿Pasó? |
|---|---|---|---|
| A1 | Pulsa y suelta la tecla `E` una vez | Dos líneas: `tecla_presionada` (con `"tecla":"E"`) y `tecla_liberada` (sin `tecla`) | |
| A2 | Mantén pulsada la tecla `A` durante 3 segundos y suéltala | **Una** línea `tecla_presionada` y, al soltar, una `tecla_liberada`. Sin repeticiones | |
| A3 | Pulsa `Enter`, la barra espaciadora y `F5` | Los nombres salen como `ENTER`, `ESPACIO` y `F5`, aunque el teclado esté en otro idioma | |
| A4 | Mueve el mouse sin parar durante 3 segundos | Líneas `mouse_movimiento` con `x` e `y`, **a lo sumo unas 10 por segundo** | |
| A5 | Haz un clic izquierdo y uno derecho | Una línea `clic_izquierdo` y una `clic_derecho` | |
| A6 | Gira la rueda un paso hacia arriba y uno hacia abajo | `scroll` con `"pasos":1` y `"pasos":-1` | |
| A7 | Mira el `vid` y el `pid` de las líneas | Coinciden con los de tus dispositivos (ver más abajo) | |
| A8 | Cambia a otra ventana y sigue escribiendo | Las líneas siguen apareciendo (el programa recibe teclas aunque no tenga el foco) | |
| A9 | Pulsa `Ctrl+C` | El programa termina | |

Para comparar el VID/PID (A7), en otra ventana de PowerShell:

```powershell
Get-PnpDevice -Class Keyboard | Select FriendlyName, InstanceId
Get-PnpDevice -Class Mouse | Select FriendlyName, InstanceId
```

El `InstanceId` contiene algo como `VID_046D&PID_C31C`. Un teclado o mouse virtual, de escritorio remoto o PS/2 puede no tener VID/PID: en ese caso el capturador escribe `0000`, y es lo esperado.

## Parte B: el capturador y Python juntos (5 minutos)

Desde la carpeta raíz del repositorio, con `captura.exe` copiado dentro:

```powershell
py -m pruebas.manual_windows --capturador captura.exe --segundos 30
```

El script solo usa la biblioteca estándar de Python: no hace falta crear un entorno virtual ni instalar nada.

Durante los 30 segundos escribe, mueve el mouse, haz clic y gira la rueda. Al final aparece un resumen. Compruébalo:

| # | Qué mirar | Resultado esperado | ¿Pasó? |
|---|---|---|---|
| B1 | Mientras corre la prueba | **No aparece ninguna ventana negra nueva** ni parpadea una (RNF11) | |
| B2 | `Eventos válidos recibidos` | Mayor que 0 | |
| B3 | `Dispositivos vistos` | Aparecen tu teclado y tu mouse con su `VID:PID` | |
| B4 | `Líneas descartadas` | 0 | |
| B5 | `Caídas del capturador` | 0 | |
| B6 | `Retraso hasta Python` | El **máximo** es menor a 1000 ms (RNF1) | |
| B7 | `Veredicto` | `CUMPLE` | |

## Parte C: recuperación si el capturador se cae (3 minutos)

Ejecuta una prueba más larga:

```powershell
py -m pruebas.manual_windows --capturador captura.exe --segundos 60
```

A los 15 segundos, abre el Administrador de tareas, busca `captura.exe` (en "Detalles") y finalízalo. Sigue escribiendo hasta que termine la prueba.

| # | Qué mirar | Resultado esperado | ¿Pasó? |
|---|---|---|---|
| C1 | `Caídas del capturador` | Al menos 1 | |
| C2 | `Eventos válidos recibidos` | Siguen aumentando después de la caída (el capturador se relanzó solo, RF21) | |
| C3 | Después de relanzar | `captura.exe` vuelve a aparecer en el Administrador de tareas | |

El veredicto será `NO CUMPLE` en esta parte porque hubo una caída: es lo esperado.

## Parte D (opcional): compilar desde el código

En una consola "Developer PowerShell for VS 2022", desde la raíz del repositorio:

```powershell
cmake -S capturador -B capturador\build
cmake --build capturador\build --config Release
ctest --test-dir capturador\build -C Release
.\capturador\build\Release\captura.exe --simulado --cantidad 5
```

Resultado esperado: la compilación termina sin errores ni advertencias, `ctest` informa que pasa la prueba `unitarias` y el último comando escribe 5 líneas JSON. Esta parte comprueba también que `CMakeLists.txt` funciona, algo que aún no se ha podido verificar.

## Parte E: las pruebas automáticas completas en Windows (10 minutos)

Hasta ahora las pruebas automáticas solo se han ejecutado en macOS. Esta parte comprueba que también pasan en Windows, el sistema de destino. Desde la carpeta raíz del repositorio:

```powershell
py -m venv .venv
.venv\Scripts\pip install -r requirements-desarrollo.txt
.venv\Scripts\python -m pytest pruebas -q -rs
.venv\Scripts\basedpyright
```

| # | Qué mirar | Resultado esperado | ¿Pasó? |
|---|---|---|---|
| E1 | Última línea de `pytest` | `passed` y **ningún** `failed` ni `error`. Hoy son unas 660 pruebas: con un compilador de C++ pasan todas salvo 1 que se omite a propósito; sin él, se omiten además las de C++ (`test_capturador_cpp.py`). Anota el número exacto | |
| E2 | Con un compilador moderno (por ejemplo `winget install BrechtSanders.WinLibs.POSIX.UCRT`, gcc 16) | Se omite 1 sola (la de "sin modo simulado", que solo aplica fuera de Windows) y el resto pasa. Un MinGW viejo (mingw.org, gcc 6) no soporta C++17 y debe quitarse del PATH. Sin sanitizers: WinLibs no trae `asan` ni `ubsan` y las pruebas los omiten solas | |
| E2b | Las pruebas omitidas (`skipped`) | Solo las de C++ (`test_capturador_cpp.py`), si no hay `g++` o `clang++` en el PATH. Si aparece "este Python no trae Tk", reinstala Python marcando "tcl/tk and IDLE". Si en un Python instalado con el administrador de Python (`pythoncore-3.14-64`) aparece "Can't find a usable init.tcl", es una intermitencia de Tcl que ocurre al azar y no es del proyecto: repite el comando | |
| E3 | `basedpyright` | `0 errors, 0 warnings, 0 notes` | |

Si algo falla, copia el nombre de la prueba y las 10 líneas del error: es justo lo que esta parte busca (algo que funciona en macOS y no en Windows, como rutas con `\`, la codificación o los bloqueos de archivos de SQLite).

## Parte F: la base de ejemplo y la interfaz (10 minutos)

La interfaz (`ui/`) tiene sus ocho pantallas (P01 a P08) con datos. La pantalla Configuración se recorre a fondo en la parte I. Se prueba con la base de ejemplo, que crea datos inventados y no toca ninguna base real:

```powershell
.venv\Scripts\python -m pruebas.base_de_ejemplo $env:TEMP\ejemplo.db
.venv\Scripts\python -m ui --base $env:TEMP\ejemplo.db
```

El primer comando debe mostrar un resumen (`4 periféricos, … sesiones, … eventos, 3 alertas y … incidentes`). El segundo abre la ventana.

| # | Qué mirar | Resultado esperado | ¿Pasó? |
|---|---|---|---|
| F1 | La ventana al abrir | Se abre en "Panel principal" con una banda azul arriba, un menú a la izquierda y una barra de estado abajo, parecido a `docs/mockups/P01_PanelPrincipal.png`. Con la base de ejemplo (sin servicio) dice `● Servicio detenido` en rojo y un aviso; los tres recuadros se ven completos, sin cortarse abajo, también con la escala en 125 % o 150 % | |
| F2 | Banda azul | A la izquierda `Equipo: PC-EJEMPLO-01`; a la derecha `Sesión iniciada hoy a las 08:xx a. m.` (la base de ejemplo termina hoy y su última sesión está en curso) | |
| F3 | Nitidez del texto | El texto se ve **nítido**, no borroso. Pruébalo con la escala de pantalla en 125 % o 150 % (Configuración > Pantalla > Escala) | |
| F4 | Menú | Siete botones, en este orden: Panel principal, Periféricos, Sesiones, Análisis de uso, Reportes, Alertas e incidentes, Configuración | |
| F5 | Haz clic en cada botón | Cambian el título y el subtítulo y el botón de la pantalla actual queda resaltado. Las siete pantallas muestran los datos de ejemplo; ninguna dice "en construcción" | |
| F6 | Barra de abajo | Dice `Base de datos: ejemplo.db` | |
| F7 | Cambia el tamaño de la ventana | No se puede hacer más pequeña que unos 900 × 560 y nada se corta al agrandarla | |
| F8 | Cierra con la X | Se cierra sin errores y sin dejar procesos de Python en el Administrador de tareas | |
| F9 | Sin consola: `.venv\Scripts\pythonw.exe -m ui --base $env:TEMP\ejemplo.db` | La ventana abre **sin** ninguna ventana negra de consola | |
| F10 | Un archivo que no existe: `.venv\Scripts\pythonw.exe -m ui --base C:\no\existe.db` | Aparece un **cuadro de mensaje** que dice `No existe la base de datos: …` (sin consola no hay donde imprimir) | |

Con `.venv\Scripts\python -m ui` (sin la `w`) el mensaje de F10 sale en la consola y el programa termina con código 2.

## Parte G: la base de datos real en `C:\ProgramData` (3 minutos)

El servicio guardará `eventos.db` en `C:\ProgramData\CapturadorEventos\`. Esta parte comprueba que un usuario **normal** (sin ser administrador) puede crear esa carpeta y esa base:

```powershell
.venv\Scripts\python -c "from comun.repositorio import Repositorio, ruta_por_defecto; print(ruta_por_defecto()); r = Repositorio(); print('ok', len(r.listar_perifericos()), 'periféricos'); r.cerrar()"
```

| # | Qué mirar | Resultado esperado | ¿Pasó? |
|---|---|---|---|
| G1 | La salida del comando | Primero `C:\ProgramData\CapturadorEventos\eventos.db` y luego `ok 0 periféricos`, sin errores de permisos | |
| G2 | El archivo | `eventos.db` existe en esa carpeta. Puedes borrar la carpeta `CapturadorEventos` al terminar | |
| G3 | Ejecuta el comando otra vez | Sigue funcionando y dice `ok 0 periféricos` (abrir una base que ya existe no falla) | |

Si G1 falla con `PermissionError`, escribe en el reporte con qué usuario lo ejecutaste: habrá que decidir si la instalación crea la carpeta con permisos para todos los usuarios.

## Parte H: el servicio completo con el capturador real (15 minutos)

Esta parte comprueba la cadena entera con tu teclado y tu mouse: **captura real → servicio → base de datos → interfaz**, y que los botones del Panel principal lleguen al capturador por la base. Necesitas `captura.exe` copiado en la carpeta raíz del repositorio. Usa una base de prueba en la carpeta temporal; no toca la real.

> **Importante:** el servicio cuenta tus pulsaciones por tecla. **No escribas contraseñas ni datos personales** mientras dura la prueba, y no pegues en el reporte el texto de la pantalla de la parte A.

Abre **tres** ventanas de PowerShell en la carpeta raíz. En la primera arranca el servicio (no escribe nada en pantalla; sigue hasta que lo cierres):

```powershell
.venv\Scripts\python -m servicio.principal --base $env:TEMP\servicio.db --capturador captura.exe
```

En la segunda abre la interfaz sobre la misma base; su **Panel principal** tiene los botones para iniciar y detener la captura:

```powershell
.venv\Scripts\python -m ui --base $env:TEMP\servicio.db
```

En la tercera, cada vez que la guía diga "mira el resumen":

```powershell
.venv\Scripts\python -m servicio.resumen --base $env:TEMP\servicio.db
```

Si la interfaz no abre, las órdenes de detener y de iniciar también se pueden dar a mano (es lo mismo que hacen los botones del Panel principal):

```powershell
.venv\Scripts\python -c "from comun.repositorio import Repositorio; r = Repositorio(r'$env:TEMP\servicio.db'); r.escribir_configuracion('orden_captura', 'detener'); r.cerrar()"
```

```powershell
.venv\Scripts\python -c "from comun.repositorio import Repositorio; r = Repositorio(r'$env:TEMP\servicio.db'); r.escribir_configuracion('orden_captura', 'iniciar'); r.cerrar()"
```

| # | Qué hacer | Resultado esperado | ¿Pasó? |
|---|---|---|---|
| H1 | Arranca el servicio en la primera ventana | No muestra nada ni abre ninguna ventana. En el Administrador de tareas (pestaña Detalles) aparece `captura.exe` | |
| H2 | Escribe y mueve el mouse unos segundos, espera 15 s y mira el resumen | `Servicio: en marcha`, `Captura: capturando`, `Sesión #1: en curso`, dos periféricos (un teclado y un mouse) y contadores mayores que 0. Un modelo que no está en la tabla sale como `desconocido`: es normal | |
| H3 | Lee el resumen completo | Solo hay totales y porcentajes. **No aparece ninguna tecla** (RNF4) | |
| H3b | Mira el Panel principal de la interfaz | `● Captura ACTIVA` en verde, `Proceso de captura: en ejecución`, el tiempo de actividad y los eventos de hoy suben cada pocos segundos, y los periféricos del equipo aparecen en la tabla con su porcentaje. El botón "Iniciar captura" está desactivado | |
| H4 | Pulsa **Detener captura** en el Panel principal y espera 5 s | Primero dice `● Deteniendo captura…` y luego `● Captura DETENIDA` en rojo. `captura.exe` ya no está en el Administrador de tareas, el resumen dice `Captura: detenida` y, al escribir, los contadores **no** suben | |
| H5 | Pulsa **Iniciar captura** y escribe otra vez | Dice `● Iniciando captura…` y luego `● Captura ACTIVA`. `captura.exe` vuelve a aparecer y los contadores vuelven a subir | |
| H6 | Finaliza `captura.exe` desde el Administrador de tareas (recuperación) | A los pocos segundos vuelve a aparecer solo y el resumen muestra un incidente `caida_proceso` | |
| H7 | Pulsa Ctrl+C en la primera ventana | El servicio termina sin errores. El resumen dice `Servicio: cerrado de forma ordenada` y `Sesión #1: cerrada (normal)`. En unos 10 segundos el Panel principal pasa a `● Servicio detenido` y los botones siguen sirviendo (la orden se guarda para cuando arranque el servicio) | |
| H8 | Sin consola: `.venv\Scripts\pythonw.exe -m servicio.principal --base $env:TEMP\servicio.db --capturador captura.exe` | **No** aparece ninguna ventana, ni negra ni de otro tipo (RNF11), y `captura.exe` está corriendo | |
| H9 | Finaliza `pythonw.exe` y `captura.exe` desde el Administrador de tareas (apagado brusco), vuelve a arrancar el servicio y mira el resumen | La sesión anterior aparece `cerrada (inesperado)` y hay un incidente `apagado_inesperado` (RNF12) | |

Al terminar, cierra el servicio (Ctrl+C, o finaliza `pythonw.exe` y `captura.exe`) y borra `$env:TEMP\servicio.db*`.

Si algo falla, anota el número de fila y copia el resultado del resumen: no contiene teclas.

## Parte I: la pantalla Configuración y el correo real (15 minutos)

Esta parte comprueba la pantalla P08 (issue #34) y, sobre todo, lo que ninguna prueba automática puede hacer: **enviar un correo de verdad** y guardar la contraseña en el **Administrador de credenciales de Windows**. Necesitas una cuenta de Gmail **dedicada** a este sistema con su **contraseña de aplicación** (no la contraseña normal de la cuenta). Usa una base de prueba:

```powershell
.venv\Scripts\python -m pruebas.base_de_ejemplo $env:TEMP\configuracion.db
.venv\Scripts\python -m ui --base $env:TEMP\configuracion.db
```

> **Importante:** la contraseña de aplicación se escribe solo en el cuadro "Cambiar contraseña…", que la manda al Administrador de credenciales. **No la escribas en ningún otro lugar, no la pegues en el reporte ni en el chat.**

Abre "Configuración" en el menú y recorre la tabla:

| # | Qué hacer | Resultado esperado | ¿Pasó? |
|---|---|---|---|
| I1 | Abre la pantalla | Se parece a `docs/mockups/P08_Configuracion.png` y se ve **completa**, sin cortes, en la ventana inicial. La tabla trae 3 límites (K120 con 20 000; B100 con 10 000 y 15 000) | |
| I2 | Elige una fila de la tabla | Se activan "Editar" y "Eliminar". Antes de elegir, están desactivados | |
| I3 | "Agregar": elige el K120 y mira el tipo | Solo ofrece "Pulsaciones por tecla" (un teclado no cuenta clics). Con el B100 ofrece "Clics por botón" y "Scroll (pasos)" | |
| I4 | "Editar" el límite del K120 y ponle `25 000` | La tabla muestra `25 000`. Escribe `abc` o `0`: avisa y no guarda | |
| I5 | Escribe tu servidor (`smtp.gmail.com`), puerto `587`, la cuenta dedicada como remitente y **tu propio correo** como destinatario. Pulsa "Guardar cambios" | Mensaje verde "Cambios guardados". La línea de la contraseña dice `Sin contraseña guardada` en rojo | |
| I6 | "Cambiar contraseña…": escribe la contraseña de aplicación dos veces y guarda | Los campos muestran puntos, no letras. La línea cambia a `Contraseña guardada` en verde. **La contraseña no aparece en ninguna parte de la pantalla** | |
| I7 | Abre "Administrador de credenciales" de Windows (Credenciales de Windows > Credenciales genéricas) | Hay una entrada `CapturadorEventos` (la contraseña no se ve a menos que la reveles tú) | |
| I8 | "Enviar correo de prueba" | El botón se desactiva unos segundos y la ventana **no se congela**. Aparece "Correo de prueba enviado" y el correo llega a tu bandeja (revisa también Spam) | |
| I9 | Cambia la contraseña por una equivocada y repite I8 | Dice "…el servidor de correo rechazó la autenticación". El mensaje **no** muestra tu correo ni el servidor | |
| I10 | Desactiva el casillero "90 % del límite" y guarda. Cierra y vuelve a abrir la interfaz | El casillero sigue desmarcado. (El servicio ya no crea la alerta del 90 %.) | |
| I11 | Revisa que la contraseña no esté en la base: `.venv\Scripts\python -c "import sqlite3; print(sqlite3.connect(r'$env:TEMP\configuracion.db').execute('SELECT clave FROM configuracion ORDER BY clave').fetchall())"` | Solo hay claves de umbrales, destinatarios, servidor, puerto, remitente y las de siempre. **Ninguna es una contraseña** | |
| I12 | Al terminar, borra la credencial de prueba: en el Administrador de credenciales, quita la entrada `CapturadorEventos` | La entrada desaparece | |

Si algo falla, anota el número de la fila y **el mensaje que muestra la pantalla** (sin tu correo ni tu contraseña).

## Parte J: el inicio automático con el Programador de tareas (20 minutos)

Esta parte comprueba el instalador (issue #35, RF21): que el servicio arranque **solo, al iniciar sesión, sin ninguna ventana**, y que vuelva a arrancar si se cierra. Lo único que no se puede automatizar es **cerrar sesión y volver a entrar**, y es justo lo que pide el criterio de aceptación. Hazla con la cuenta del trabajador (el instalador crea la tarea para el usuario que lo ejecuta; no hace falta ser administrador). Necesitas `captura.exe` en la raíz del repositorio o en `capturador\build\`, y el entorno virtual (`.venv`) con `pip install -r requirements.txt`.

Se usa una base de prueba que **sobrevive** al cierre de sesión (no la carpeta temporal de la sesión) y una tarea con otro nombre, para no tocar una instalación real:

```powershell
powershell -ExecutionPolicy Bypass -File .\instalacion\instalar.ps1 -Base C:\Users\Public\instalador.db -Nombre CapturadorPrueba -RevisarCadaMinutos 1 -Iniciar
```

> **Importante:** esto arranca el servicio con tu teclado y tu mouse reales: cuenta las pulsaciones por tecla. **No escribas contraseñas ni datos personales** mientras dura la prueba, y no pegues en el reporte el texto de la pantalla.

Si PowerShell dice que la ejecución de scripts está deshabilitada, el comando de arriba ya lo evita (`-ExecutionPolicy Bypass` solo vale para esa ejecución). Para ver el estado en cualquier momento:

```powershell
.venv\Scripts\python -m servicio.resumen --base C:\Users\Public\instalador.db
```

| # | Qué hacer | Resultado esperado | ¿Pasó? |
|---|---|---|---|
| J1 | Ejecuta el comando de instalación | Termina con `Tarea 'CapturadorPrueba' instalada.` y `El servicio está en marcha`. **No aparece ninguna ventana** ni parpadea una consola | |
| J2 | Abre el Programador de tareas (`taskschd.msc`) y busca `CapturadorPrueba` | Tiene **dos** disparadores: "Al iniciar sesión de *tu usuario*" y uno "Una vez" que se repite cada 1 minuto sin fin. En Configuración: "No iniciar una instancia nueva" y sin límite de tiempo. En General: "Ejecutar solo cuando el usuario haya iniciado sesión" | |
| J3 | Escribe y mueve el mouse unos segundos y mira el resumen | `Servicio: en marcha`, `Captura: capturando` y contadores mayores que 0. **No aparece ninguna tecla** (RNF4) | |
| J4 | Mira el Administrador de tareas, pestaña Detalles | Hay dos `pythonw.exe` (uno lanza al otro) y un `captura.exe`. Ninguno tiene ventana | |
| J5 | Espera 2 minutos y vuelve a mirar Detalles | **Siguen siendo los mismos procesos**: la repetición cada minuto no lanza copias nuevas mientras el servicio vive | |
| J6 | Relanzado: en Detalles, finaliza **los dos** `pythonw.exe`. Espera hasta 1 minuto y mira el resumen | El servicio vuelve solo y muestra `Sesión #2: en curso`. En la interfaz (Alertas e incidentes) hay un incidente `apagado_inesperado` (la sesión #1 quedó abierta). Lo normal es que no se pierda nada | |
| J7 | **Cierra sesión de Windows y vuelve a entrar** (no basta con bloquear). Espera 1 minuto sin abrir nada | El servicio está corriendo **sin ninguna ventana**: en Detalles hay `pythonw.exe` y `captura.exe`, y el resumen muestra una sesión nueva | |
| J8 | Reinicia el equipo, entra a tu cuenta y espera 1 minuto | Igual que J7. Con el equipo en la pantalla de inicio de sesión (sin entrar) el servicio **no** corre: es lo esperado, porque necesita la sesión del usuario para ver su teclado y su mouse | |
| J9 | Vuelve a ejecutar el comando de instalación | Dice `Tarea 'CapturadorPrueba' actualizada.` y en el Programador sigue habiendo **una sola** tarea | |
| J10 | Desinstala: `powershell -ExecutionPolicy Bypass -File .\instalacion\desinstalar.ps1 -Nombre CapturadorPrueba` | Dice `Servicio detenido` y `Tarea 'CapturadorPrueba' eliminada`. En Detalles no queda ningún `pythonw.exe` ni `captura.exe`, y la tarea ya no está en el Programador | |
| J11 | Comprueba que el historial se conservó: `.venv\Scripts\python -m servicio.resumen --base C:\Users\Public\instalador.db` | La base sigue ahí con sus sesiones y contadores: desinstalar no borra datos | |
| J12 | Borra la base de prueba: `Remove-Item C:\Users\Public\instalador.db*` | Los archivos desaparecen | |

Errores que el instalador debe explicar sin mostrar un rastro técnico (puedes probarlos con `-Python C:\no\existe\pythonw.exe`, `-Capturador C:\no\existe\captura.exe` o `-Base C:\no\existe\x.db`): cada uno termina con una línea `ERROR:` que dice qué falta y qué hacer.

Para **instalar de verdad** en el PC de un trabajador (con la base del sistema en `C:\ProgramData\CapturadorEventos`), ejecútalo sin `-Base` ni `-Nombre`:

```powershell
powershell -ExecutionPolicy Bypass -File .\instalacion\instalar.ps1 -Iniciar
```

Qué se comprobó al programarlo y conviene saber: la opción "reiniciar si falla" del Programador de tareas **no** relanza un programa que termina con código de error (en una prueba con 4 reintentos configurados solo hubo 1 corrida), por eso el relanzado usa el disparador que se repite. Y detener la tarea cierra el servicio de golpe, no de forma ordenada: la sesión queda "inesperada" la próxima vez, sin pérdida de datos porque el servicio guarda con frecuencia.

## Parte K: la validación completa en Windows (issue #36)

Esta parte reúne las tres validaciones que no se pueden hacer en otro sistema: **RNF1** (el retraso hasta Python es menor a 1 s), **RNF11** (el trabajador no ve ninguna ventana) y **RNF12** (un apagado brusco no pierde ni duplica datos ni alertas). La mayor parte la hace un script que se puede repetir cuando haga falta, desde la raíz del repositorio y con `captura.exe` compilado en `capturador\build\`:

```powershell
.venv\Scripts\python -m pruebas.validacion_windows todo
```

Tarda unos 3 minutos. También se puede correr cada una por separado: `retraso`, `ventanas` y `apagado` (con `--ciclos N` para cortar más veces). Termina con `Veredicto: CUMPLE` y código 0, o `NO CUMPLE` y código 1.

> **Importante:** el script mueve el mouse 1 píxel y lo devuelve, gira la rueda y pulsa las teclas F13 y F14 (que no existen en un teclado normal y no escriben nada). **No hace ningún clic.** Aun así, no uses el equipo mientras corre. Nunca imprime una tecla: solo totales (RNF4).

Qué hace cada una:

| Validación | Cómo se mide | Pasa si |
|---|---|---|
| `retraso` (RNF1) | Corre el capturador real con el mismo gestor que usa el servicio, le inyecta entradas con `SendInput` y compara la hora de cada evento con la hora en que Python lo recibe. Lo repite con todos los núcleos del procesador ocupados | El retraso **máximo** es menor a 1000 ms y no hay caídas del capturador |
| `ventanas` (RNF11) | Arranca el servicio completo con `pythonw`, igual que la tarea de inicio, con el capturador real, y recorre **todos los procesos que cuelgan de él** buscando ventanas con `EnumWindows`. Antes hace un control positivo: abre una ventana de Tk y comprueba que la detección la ve | Ninguna ventana visible y ningún intérprete con consola. Un `conhost.exe` sin ventana es normal: el capturador se lanza con `CREATE_NO_WINDOW` |
| `apagado` (RNF12) | Prepara una base con contadores cerca del 90 % y del 100 %, arranca el servicio con el capturador simulado y lo mata de golpe (`taskkill /F /T`) varias veces sobre la misma base, revisando la base tras cada corte | Ver la lista de abajo |

Qué revisa tras cada corte (`verificar`), y por qué demuestra que no se pierde ni se duplica nada **a medias**:

- La base no está dañada (`integrity_check` y claves foráneas).
- **La suma de los contadores coincide exacto con los eventos guardados** (pulsaciones y clics). Los eventos y los contadores se guardan juntos en una sola transacción: si un corte cayera en medio, no entraría ninguna de las dos cosas; y si algo se hubiera guardado dos veces, sobraría en uno de los dos lados.
- Cada sesión que quedó abierta se cerró como "inesperada" al volver a arrancar y dejó su incidente `apagado_inesperado`.
- Cada alerta aparece **una sola vez** y están todas las que corresponden según los contadores y los límites (ni de más ni de menos).
- Cuánto se perdió en cada corte: lo que no había llegado a guardarse. Debe ser menos de 12 s (el servicio guarda cada 10 s).

### El apagado de verdad (lo que el script no puede hacer)

Matar el programa no es cortar la luz: el script no apaga el sistema operativo. SQLite usa `synchronous = FULL` con el modo WAL, así que cada transacción confirmada ya está en el disco y sobrevive a un corte de luz, pero eso se debe confirmar en el equipo. Hazlo con la base **de prueba** y con el servicio instalado (parte J):

1. Instala con una base fuera de la carpeta temporal: `powershell -ExecutionPolicy Bypass -File .\instalacion\instalar.ps1 -Base C:\Users\Public\apagado.db -Nombre CapturadorPrueba -Iniciar`.
2. Trabaja con normalidad 2 o 3 minutos (escribe, mueve el mouse). No escribas contraseñas ni datos personales.
3. **Corta el equipo de golpe**: mantén pulsado el botón de encendido hasta que se apague (o desenchufa un equipo de escritorio). **No uses "Apagar".**
4. Enciende, entra a tu cuenta y espera 1 minuto (el servicio arranca solo).
5. Revisa la base: `.venv\Scripts\python -m pruebas.validacion_windows verificar --base C:\Users\Public\apagado.db`.
6. Anota el resultado. Si todo está bien, desinstala: `powershell -ExecutionPolicy Bypass -File .\instalacion\desinstalar.ps1 -Nombre CapturadorPrueba` y borra `C:\Users\Public\apagado.db*`.

| # | Qué mirar | Resultado esperado | ¿Pasó? |
|---|---|---|---|
| K1 | `verificar` tras el corte | `Veredicto: CUMPLE`. La sesión del corte aparece cerrada como inesperada, con su incidente | |
| K2 | `Pulsaciones = contadores` y `Clics = contadores` | Las dos cifras son **iguales** | |
| K3 | La interfaz (Alertas e incidentes) | Hay un incidente "Apagado inesperado" con la hora aproximada del corte | |
| K4 | Las alertas, si alguna llegó al 90 % | Cada una sale una sola vez, no repetida | |

## Resultados de la validación en Windows (29/11/2026)

Equipo: Windows 11 Pro (compilación 10.0.26300), 12 procesadores lógicos, Python 3.14.0 con entorno virtual, capturador compilado con GCC 16.2 (WinLibs), mouse `2EA8:2203` y teclado `258A:002A`. Todas las cifras son totales: no contienen teclas (RNF4).

**RNF2 · Windows: CUMPLE.** El sistema se ejecutó y se probó por completo en Windows 11: la suite automática (`pytest`: 617 pasan y 2 o 3 se omiten, `basedpyright`: 0 errores y 0 advertencias), el capturador real con Raw Input, la interfaz, el servicio, el instalador y esta validación. Esto fue lo que solo falló en Windows y ya está corregido:

- Las pruebas de C++ usaban los detectores de memoria `asan` y `ubsan`, que MinGW-w64 no trae: ahora se omiten solos si el compilador no los tiene.
- **`pytest` se cerraba de golpe con la excepción `0x80000003` al correr la suite completa.** Causa: las variables de Tk de las pruebas de la interfaz las libera el recolector de basura desde el hilo que esté corriendo en ese momento, y Tk solo acepta que se le toque desde el hilo que lo creó (Tcl entra en pánico, y Windows cierra el programa). Reproducido y comprobado: sin el arreglo, la suite falla siempre; con `pruebas/conftest.py` (fuerza la recolección en el hilo principal tras cada prueba), pasa. Cuesta unos 8 s en toda la suite.
- A veces una prueba de ventana se omite sola porque Tcl no puede leer sus archivos en un Python instalado con el administrador de Python (`pythoncore-3.14-64`); en este equipo ocurre al azar y no es del proyecto.

**RNF1 · retraso hasta Python: CUMPLE** (límite 1000 ms), con entradas reales inyectadas por `SendInput` y el capturador real:

| Condición | Eventos | Promedio | Percentil 95 | Máximo | Caídas |
|---|---|---|---|---|---|
| En reposo | 379 | 0,6 ms | 1,1 ms | **4,1 ms** | 0 |
| Con los 12 núcleos ocupados | 359 | 0,6 ms | 1,0 ms | **1,8 ms** | 0 |
| Prueba manual con teclado y mouse físicos (30 s, parte B) | 266 | 0,6 ms | 1,1 ms | **3,9 ms** | 0 |

El máximo es unas 250 veces menor al límite. Las entradas inyectadas salen con VID:PID `0000:0000` (no vienen de un dispositivo físico) y los dispositivos reales se identificaron con su VID:PID correcto.

**RNF11 · sin ventanas: CUMPLE.** Con el servicio completo corriendo (`pythonw` y `captura.exe`) no hay **ninguna ventana**, ni visible ni oculta, en todo el árbol de procesos. El control positivo en el mismo script sí vio la ventana visible de una aplicación de prueba, así que la detección funciona. Hay una consola sin ventana alojada en un `conhost.exe` invisible: es el efecto esperado de lanzar el capturador con `CREATE_NO_WINDOW`. La ventana que necesita Raw Input no aparece porque es una ventana de solo mensajes.

**RNF12 · apagado brusco: CUMPLE.** 6 arranques y 5 cortes de golpe sobre la misma base, con contadores precargados cerca del 90 % y del 100 % (3 alertas esperadas):

| Comprobación | Resultado |
|---|---|
| Integridad de la base y claves foráneas | Correcta tras cada corte |
| Pulsaciones: eventos guardados contra contadores | **1069 = 1069** |
| Clics: eventos guardados contra contadores | **210 = 210** |
| Sesiones cerradas como inesperadas contra incidentes `apagado_inesperado` | **5 = 5** |
| Alertas: existentes contra las que corresponden | **3 = 3**, ninguna repetida, ninguna de más |
| Datos perdidos por corte (lo que aún no se había guardado) | **entre 2,4 y 6,4 s** (límite 12 s; se guarda cada 10 s) |

**Pendiente, y por qué:**
- **Cortar la corriente del equipo de verdad:** el script mata los procesos, no apaga el sistema operativo. Sigue la parte K (pasos 1 a 6) con una persona. Hasta que se haga, RNF12 está validado a nivel de programa y no de equipo.
- **Cerrar sesión y volver a entrar, y reiniciar** (parte J del instalador, pasos J7 y J8) y **el correo con una cuenta real** (parte I, pasos I5 a I9): necesitan a una persona.

## Reporte de la prueba

Escribe en la conversación del equipo, o en un comentario del pull request:

1. La versión de Windows (por ejemplo, Windows 11 23H2) y el modelo del teclado y del mouse.
2. La tabla de las partes A, B y C con "sí" o "no" en cada fila. Si hiciste las partes E, F, G y H, también sus tablas y el número de pruebas que pasaron en E1.
3. El bloque `Resultado de la prueba` de la parte B, copiado tal cual. Ese bloque **no** contiene teclas.
4. Cualquier cosa que haya sorprendido: una ventana que apareció, una tecla con nombre raro (por ejemplo `VK_E5`), un dispositivo con `0000`, etc.

## Qué no cubre esta guía

- El nombre del producto (`nombre`) todavía no se envía.
- El instalador crea la tarea solo para el usuario que lo ejecuta. Una tarea para todos los usuarios del equipo exige ser administrador y no se ha probado.
- Si dos teclados están conectados a la vez, el filtro de repetición es común a los dos. Es una simplificación conocida.
