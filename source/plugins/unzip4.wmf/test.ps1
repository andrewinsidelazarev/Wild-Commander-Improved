# Все проверки UNZIP4.WMF на ПК: сборка (build.ps1), стенд приложения ESP (tests/test_esp_app.py),
# сквозной тест Z80 + шина SPI + app.c (tests/test_plugin_z80.py), формат WMF (tests/test_wmf_contract.py).
#   powershell -ExecutionPolicy Bypass -File test.ps1 [-Python путь\python.exe] [-SkipPluginBuild]
# Python — с пакетом z80 (pip install z80); clang — E:\zx\llvm\bin\clang.exe или переменная CLANG;
# проект VDAC4 (SDK приложений ESP и модель шины) — переменная VDAC4_ESP, см. tests/test_plugin_z80.py.
[CmdletBinding()]
param(
    [string]$Python = '',
    [switch]$SkipPluginBuild
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$ProjectRoot = [IO.Path]::GetFullPath($PSScriptRoot)
if (-not $Python) { $Python = $env:UNZIP4_PYTHON }
if (-not $Python) {
    $Python = if (Test-Path -LiteralPath 'E:\zx\esp\pio-venv\Scripts\python.exe') { 'E:\zx\esp\pio-venv\Scripts\python.exe' } else { 'python' }
}

if (-not $SkipPluginBuild) {
    & (Join-Path $ProjectRoot 'build.ps1')
    if ($LASTEXITCODE) { throw 'Plugin build failed.' }
}

Push-Location (Join-Path $ProjectRoot 'tests')
try {
    # unittest пишет ход в stderr — вызов через cmd с объединением потоков (см. build.ps1)
    $output = & cmd.exe /c ('"' + $Python + '" -m unittest discover -s . -p "test_*.py" -v 2>&1')
    $output | ForEach-Object { Write-Host $_ }
    if ($LASTEXITCODE -ne 0) { throw 'Unit tests failed.' }
} finally {
    Pop-Location
}
