param([switch]$Console)
$ErrorActionPreference = 'Stop'
if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) { throw 'Run this script on Windows.' }
$Repo = Split-Path $PSScriptRoot -Parent
Push-Location $Repo
try {
    $Python = Join-Path $Repo '.venv\Scripts\python.exe'
    if (!(Test-Path $Python)) { throw 'Run setup_windows.ps1 first.' }
    $OldConsole = $env:CURVE_WIN_CONSOLE
    try {
        $env:CURVE_WIN_CONSOLE = if ($Console) { '1' } else { '0' }
        & $Python -m PyInstaller --noconfirm --distpath dist --workpath build\windows packaging\PhysicsPlot-win.spec
        if ($LASTEXITCODE -ne 0) { throw 'Windows build failed.' }
    } finally {
        if ($null -eq $OldConsole) { Remove-Item Env:CURVE_WIN_CONSOLE -ErrorAction SilentlyContinue } else { $env:CURVE_WIN_CONSOLE = $OldConsole }
    }
    Write-Host 'Output: dist\Curve\Curve.exe. Keep the whole Curve directory.'
} finally { Pop-Location }
