<#
.SYNOPSIS
    Instala el servicio de monitoreo como una tarea de Windows que arranca al iniciar sesión (RF21).

.DESCRIPTION
    Crea (o reemplaza) una tarea del Programador de tareas llamada "CapturadorEventos" con estas características:

    - Disparador "al iniciar sesión" del usuario que ejecuta este script, no "al encender el equipo". Un servicio que
      arranca con el equipo corre en la sesión 0, aislada, y no vería el teclado ni el mouse del trabajador (decisión de
      arquitectura 2 de CLAUDE.md).
    - Ejecuta `pythonw -m servicio.principal`: sin consola ni ventana (RNF11). El trabajador no ve nada.
    - Si el servicio se cierra por cualquier motivo, vuelve a arrancar solo (relanzado de RF21): hay un segundo disparador
      de reloj que se repite cada pocos minutos (-RevisarCadaMinutos) y, si ya hay una copia corriendo, no hace nada. Se usa
      este patrón y no la opción "reiniciar si falla" del Programador de tareas porque esa no relanza un programa que termina
      con un código de error (se comprobó). El relanzado del capturador de C++ lo hace el propio servicio (RF2).
    - Sin límite de tiempo, aunque el equipo funcione con batería, y una sola copia a la vez.

    No hace falta ser administrador: la tarea se crea para el usuario que ejecuta el script. Por eso hay que ejecutarlo
    con la cuenta del trabajador (en persona o por escritorio remoto). La base de datos se crea sola la primera vez que
    corre el servicio, en C:\ProgramData\CapturadorEventos\eventos.db (o donde diga -Base).

    Este script no instala Python ni compila el capturador: los verifica y avisa si falta algo. Se ejecuta desde
    cualquier carpeta; ubica el repositorio a partir de su propia ubicación.

.PARAMETER Python
    Ruta de pythonw.exe. Por defecto, el del entorno virtual del repositorio (.venv\Scripts\pythonw.exe) y, si no existe,
    el primero que haya en el PATH.

.PARAMETER Capturador
    Ruta de captura.exe (el capturador de C++). Por defecto se busca en la raíz del repositorio y en capturador\build.

.PARAMETER Base
    Archivo de la base de datos. Si no se indica, el servicio usa la del sistema (CAPTURADOR_RUTA_DB o ProgramData).

.PARAMETER Simulado
    Hace que captura.exe escriba eventos inventados en lugar de leer el teclado y el mouse. Solo sirve para probar el instalador.

.PARAMETER Nombre
    Nombre de la tarea. Por defecto "CapturadorEventos". Si lo cambias, usa el mismo nombre al desinstalar.

.PARAMETER RevisarCadaMinutos
    Cada cuántos minutos se comprueba que el servicio siga vivo y, si no, se vuelve a lanzar. Por defecto 5; el mínimo es 1.

.PARAMETER Iniciar
    Además de instalarla, arranca la tarea ahora mismo en lugar de esperar al próximo inicio de sesión.

.EXAMPLE
    .\instalacion\instalar.ps1 -Iniciar

.EXAMPLE
    .\instalacion\instalar.ps1 -Python C:\Python312\pythonw.exe -Capturador C:\Capturador\captura.exe

Se relaciona con: usa `servicio/principal.py` (lo que ejecuta la tarea) y el capturador de `capturador/` · lo deshace
`instalacion/desinstalar.ps1` y se prueba a mano con la parte I de `docs/pruebas-en-windows.md`.
#>
[CmdletBinding()]
param(
    [string]$Python,
    [string]$Capturador,
    [string]$Base,
    [switch]$Simulado,
    [string]$Nombre = 'CapturadorEventos',
    [ValidateRange(1, 1440)][int]$RevisarCadaMinutos = 5,
    [switch]$Iniciar
)

# Cualquier error detiene el script: es mejor no instalar nada que dejar una tarea a medias.
$ErrorActionPreference = 'Stop'

# La raíz del repositorio es la carpeta de arriba de `instalacion\`. Con ella no importa desde dónde se ejecute el script.
$raiz = Split-Path -Parent $PSScriptRoot

function Fallar([string]$mensaje) {
    # Un mensaje claro y un código de salida distinto de cero; no se muestra el rastro técnico de PowerShell.
    Write-Host "ERROR: $mensaje" -ForegroundColor Red
    exit 1
}

# ---------- 1. pythonw.exe: el Python sin consola ----------

if (-not $Python) {
    $delEntorno = Join-Path $raiz '.venv\Scripts\pythonw.exe'
    if (Test-Path $delEntorno) {
        $Python = $delEntorno
    } else {
        $enElPath = Get-Command pythonw.exe -ErrorAction SilentlyContinue
        if ($enElPath) { $Python = $enElPath.Source }
    }
}
if (-not $Python -or -not (Test-Path $Python)) {
    Fallar "No se encontró pythonw.exe. Crea el entorno virtual (py -m venv .venv) o indica la ruta con -Python."
}
$Python = (Resolve-Path $Python).Path

# Se comprueba con python.exe (que sí escribe en pantalla) que el servicio se pueda importar con ese Python. Así un error de
# instalación (falta una dependencia) se ve ahora, y no como una tarea que falla en silencio en cada inicio de sesión.
$pythonConsola = Join-Path (Split-Path -Parent $Python) 'python.exe'
if (Test-Path $pythonConsola) {
    Push-Location $raiz
    try {
        $salida = & $pythonConsola -c "import servicio.principal" 2>&1
        if ($LASTEXITCODE -ne 0) {
            Write-Host ($salida | Out-String)
            Fallar "Ese Python no puede cargar el servicio. Instala las dependencias: $pythonConsola -m pip install -r requirements.txt"
        }
    } finally {
        Pop-Location
    }
}

# ---------- 2. El capturador de C++ ----------

$argumentosDelServicio = @('-m', 'servicio.principal')
if (-not $Capturador) {
    foreach ($candidato in @((Join-Path $raiz 'captura.exe'), (Join-Path $raiz 'capturador\build\captura.exe'), (Join-Path $raiz 'capturador\build\Release\captura.exe'))) {
        if (Test-Path $candidato) { $Capturador = $candidato; break }
    }
}
if (-not $Capturador -or -not (Test-Path $Capturador)) {
    Fallar "No se encontró captura.exe. Compílalo (ver capturador\README.md) o indica la ruta con -Capturador."
}
# Ruta absoluta: la tarea arranca en otra carpeta y una ruta relativa no se encontraría.
$argumentosDelServicio += @('--capturador', "`"$((Resolve-Path $Capturador).Path)`"")
# Con -Simulado el mismo captura.exe escribe eventos inventados en lugar de leer el teclado y el mouse.
if ($Simulado) { $argumentosDelServicio += '--simulado' }
if ($Base) {
    $carpetaDeLaBase = Split-Path -Parent ([System.IO.Path]::GetFullPath($Base))
    if (-not (Test-Path $carpetaDeLaBase)) { Fallar "La carpeta de la base de datos no existe: $carpetaDeLaBase" }
    $argumentosDelServicio += @('--base', "`"$([System.IO.Path]::GetFullPath($Base))`"")
}

# ---------- 3. La tarea ----------

$usuario = "$env:USERDOMAIN\$env:USERNAME"

# `-WorkingDirectory` es necesario: `-m servicio.principal` busca el paquete `servicio` en la carpeta actual.
$accion = New-ScheduledTaskAction -Execute $Python -Argument ($argumentosDelServicio -join ' ') -WorkingDirectory $raiz

# "Al iniciar sesión" y solo de este usuario: así el servicio corre en la sesión del trabajador y ve su teclado y su mouse.
$disparador = New-ScheduledTaskTrigger -AtLogOn -User $usuario

# Relanzado: un segundo disparador, de reloj, que se repite sin fin cada $RevisarCadaMinutos minutos. Con `MultipleInstances IgnoreNew`
# (abajo), una repetición mientras el servicio corre no hace nada; si el servicio murió, la repetición lo arranca. Va aparte del de
# inicio de sesión porque la repetición de ese solo empieza a contar cuando se inicia sesión de verdad, y un servicio que muere a media
# jornada debe volver sin esperar a otro inicio de sesión. Si nadie ha iniciado sesión, la tarea (interactiva) simplemente no corre.
$relanzador = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes $RevisarCadaMinutos)

# Interactivo y sin elevar: el servicio no necesita permisos de administrador y no debe tenerlos.
$principal = New-ScheduledTaskPrincipal -UserId $usuario -LogonType Interactive -RunLevel Limited

$ajustes = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -MultipleInstances IgnoreNew

$descripcion = 'Servicio de monitoreo de teclado y mouse (Capturador y Auditor de Eventos de Entrada). Arranca al iniciar sesión.'

$yaExistia = [bool](Get-ScheduledTask -TaskName $Nombre -ErrorAction SilentlyContinue)
if ($yaExistia) {
    # Reinstalar reemplaza la tarea: así se puede repetir el script sin acumular copias ni dejar la configuración vieja.
    Stop-ScheduledTask -TaskName $Nombre -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $Nombre -Confirm:$false
}

try {
    $null = Register-ScheduledTask -TaskName $Nombre -Action $accion -Trigger @($disparador, $relanzador) -Principal $principal -Settings $ajustes -Description $descripcion
} catch {
    Fallar "No se pudo crear la tarea: $($_.Exception.Message)"
}

Write-Host ($(if ($yaExistia) { "Tarea '$Nombre' actualizada." } else { "Tarea '$Nombre' instalada." })) -ForegroundColor Green
Write-Host "  Usuario:      $usuario (arranca cuando este usuario inicia sesión)"
Write-Host "  Programa:     $Python"
Write-Host "  Argumentos:   $($argumentosDelServicio -join ' ')"
Write-Host "  Carpeta:      $raiz"
Write-Host "  Relanzado:    cada $RevisarCadaMinutos minuto(s) se comprueba que el servicio siga vivo"

# ---------- 4. Arranque inmediato (opcional) ----------

if ($Iniciar) {
    Start-ScheduledTask -TaskName $Nombre
    # El servicio no escribe nada en pantalla: la única forma de saber que arrancó es mirar la tarea y el proceso.
    Start-Sleep -Seconds 4
    $estado = (Get-ScheduledTask -TaskName $Nombre).State
    $proceso = Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe'" | Where-Object { $_.CommandLine -like '*servicio.principal*' }
    if ($estado -eq 'Running' -and $proceso) {
        Write-Host "El servicio está en marcha (proceso $($proceso[0].ProcessId))." -ForegroundColor Green
    } else {
        Write-Host "La tarea quedó en estado '$estado' y no se ve el proceso del servicio. Revisa la tabla de incidentes de la interfaz." -ForegroundColor Yellow
    }
} else {
    Write-Host "Arrancará la próxima vez que '$usuario' inicie sesión. Para arrancarlo ya: Start-ScheduledTask -TaskName $Nombre"
}
