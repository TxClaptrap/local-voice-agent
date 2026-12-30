param(
    [string]$BatDir = "C:\Claptrap\proyectos\local-voice-agent"
)

$ErrorActionPreference = "Stop"
$desktop = [Environment]::GetFolderPath("Desktop")
$ws = New-Object -ComObject WScript.Shell

$accesos = @(
    @{
        Nombre = "Iniciar Claptrap Voz"
        Bat = "Iniciar Claptrap Voz.bat"
        Descripcion = "Arranca los servicios de voz de Claptrap en WSL (TTS, Seed-VC y webapp)"
    },
    @{
        Nombre = "Parar Claptrap Voz"
        Bat = "Parar Claptrap Voz.bat"
        Descripcion = "Para los servicios de voz de Claptrap en WSL"
    }
)

foreach ($a in $accesos) {
    $lnk = Join-Path $desktop ($a.Nombre + ".lnk")
    $bat = Join-Path $BatDir $a.Bat
    if (-not (Test-Path $bat)) {
        throw "No existe el lanzador: $bat"
    }
    $s = $ws.CreateShortcut($lnk)
    $s.TargetPath = $bat
    $s.WorkingDirectory = $BatDir
    $s.Description = $a.Descripcion
    $s.IconLocation = "%SystemRoot%\System32\shell32.dll,137"
    $s.Save()
    Write-Output "Creado: $lnk"
}
