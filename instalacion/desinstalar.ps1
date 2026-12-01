<#
.SYNOPSIS
    Quita la tarea de inicio del servicio de monitoreo y lo detiene si está corriendo (RF21).

.DESCRIPTION
    Hace lo contrario de `instalar.ps1`:

    1. Detiene la tarea "CapturadorEventos" si está en marcha.
    2. Cierra el proceso del servicio (`pythonw -m servicio.principal`) y el del capturador (`captura.exe`) que haya lanzado.
       El cierre es de golpe, no ordenado: la sesión abierta quedará como "inesperada" la próxima vez que corra el servicio
       (RNF12). Es normal y no pierde datos, porque el servicio guarda con frecuencia.
    3. Elimina la tarea del Programador de tareas.

    No borra la base de datos ni los reportes: el historial y el desgaste acumulado de los periféricos se conservan. Para
    borrarlos, elimina a mano la carpeta C:\ProgramData\CapturadorEventos (o la que se haya indicado con -Base al instalar).

    No hace falta ser administrador si la tarea se creó con el mismo usuario.

.PARAMETER Nombre
    Nombre de la tarea. Por defecto "CapturadorEventos"; debe ser el mismo que se usó al instalar.

.EXAMPLE
    .\instalacion\desinstalar.ps1

Se relaciona con: deshace lo que crea `instalacion/instalar.ps1` y se prueba a mano con la parte I de `docs/pruebas-en-windows.md`.
#>
[CmdletBinding()]
param(
    [string]$Nombre = 'CapturadorEventos'
)

$ErrorActionPreference = 'Stop'

$tarea = Get-ScheduledTask -TaskName $Nombre -ErrorAction SilentlyContinue
if (-not $tarea) {
    Write-Host "No hay ninguna tarea llamada '$Nombre'. No se instaló, o ya se desinstaló." -ForegroundColor Yellow
}

# 1. Detener la tarea. Si no está corriendo no pasa nada.
if ($tarea) {
    Stop-ScheduledTask -TaskName $Nombre -ErrorAction SilentlyContinue
}

# 2. Cerrar lo que haya quedado vivo. Detener la tarea cierra `pythonw`, pero el capturador es un proceso hijo y puede
#    seguir un momento: se cierran los dos. Primero se anotan los hijos y después se cierra al padre, porque una vez que el padre
#    muere ya no se puede saber de quién eran.
$servicios = @(Get-CimInstance Win32_Process | Where-Object {
    ($_.Name -in 'pythonw.exe', 'python.exe') -and $_.CommandLine -like '*servicio.principal*'
})
$capturadores = @()
foreach ($servicio in $servicios) {
    $capturadores += @(Get-CimInstance Win32_Process -Filter "ParentProcessId = $($servicio.ProcessId) AND Name = 'captura.exe'")
}
foreach ($proceso in ($capturadores + $servicios)) {
    Stop-Process -Id $proceso.ProcessId -Force -ErrorAction SilentlyContinue
}
if ($servicios.Count -gt 0) {
    Write-Host "Servicio detenido ($($servicios.Count) proceso(s) cerrado(s) y $($capturadores.Count) capturador(es))."
}

# 3. Eliminar la tarea.
if ($tarea) {
    try {
        Unregister-ScheduledTask -TaskName $Nombre -Confirm:$false
    } catch {
        Write-Host "ERROR: No se pudo eliminar la tarea: $($_.Exception.Message)" -ForegroundColor Red
        exit 1
    }
    Write-Host "Tarea '$Nombre' eliminada. La base de datos y los reportes no se tocaron." -ForegroundColor Green
}
