$ErrorActionPreference = 'Stop'
if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) { throw 'Run this script on Windows.' }
$Repo = Split-Path $PSScriptRoot -Parent
Push-Location $Repo
try {
    if (!(Test-Path '.venv\Scripts\python.exe')) {
        py -3.12 -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Install CPython 3.12 x64 and retry.' }
    }
    $Python = Join-Path $Repo '.venv\Scripts\python.exe'
    & $Python -c "import sys,struct; assert sys.platform=='win32'; assert sys.version_info[:2]==(3,12); assert struct.calcsize('P')==8"
    if ($LASTEXITCODE -ne 0) { throw 'Expected a fresh Windows Python3.12 x64 venv.' }
    & $Python -m pip install --upgrade pip
    if ($LASTEXITCODE -ne 0) { throw 'pip update failed.' }
    & $Python -m pip install -r requirements-windows-dev.txt
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed; inspect the error before changing versions.' }
    & $Python -m pip install --no-deps -e .
    if ($LASTEXITCODE -ne 0) { throw 'Editable source installation failed.' }
    Write-Host 'Start Curve with .\.venv\Scripts\python.exe tools\windows_entry.py'
} finally { Pop-Location }
