$ErrorActionPreference = 'Stop'
if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) { throw 'Run this script on Windows.' }
$Repo = Split-Path $PSScriptRoot -Parent
Push-Location $Repo
try {
    $Python = Join-Path $Repo '.venv\Scripts\python.exe'
    if (!(Test-Path $Python)) { throw 'Run setup_windows.ps1 first.' }
    $Out = Join-Path $Repo 'artifacts\windows-core'
    New-Item -ItemType Directory -Force $Out | Out-Null
    $OldPlatform = $env:QT_QPA_PLATFORM
    $OldAudit = $env:CURVE_AUDIT_ROOT
    try {
        $env:QT_QPA_PLATFORM = 'windows'
        $env:CURVE_AUDIT_ROOT = $Out
        & $Python -m pytest tests/test_s77_analysis_matrix.py tests/test_s99_core_release.py::test_release_core_check_uses_independent_projects tests/test_s112_panel_flicker.py tests/test_s114_analysis_closure.py tests/test_s118_axis_visibility.py tests/test_s119_default_formats.py -k 'not all_multipeak_counts_auto_seed_and_manual_seed' -q --maxfail=1 "--junitxml=$Out\results.xml"
        if ($LASTEXITCODE -ne 0) { throw 'Windows core test failed; preserve the log and diagnose.' }
    } finally {
        if ($null -eq $OldPlatform) { Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue } else { $env:QT_QPA_PLATFORM=$OldPlatform }
        if ($null -eq $OldAudit) { Remove-Item Env:CURVE_AUDIT_ROOT -ErrorAction SilentlyContinue } else { $env:CURVE_AUDIT_ROOT=$OldAudit }
    }
} finally { Pop-Location }
