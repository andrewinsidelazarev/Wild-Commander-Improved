# Сборка плагина UNZIP4.WMF: две страницы на ассемблере Z80 и заголовок WMF.
# Модули ESP (esp/UNZIP4.ELF, esp_rar/UNRAR4.ELF) в плагин не входят: они лежат на карте в /WC/ESP/,
# их собирает tools/build_esp.ps1 (ESP-IDF) — только после правки их исходников.
#   powershell -ExecutionPolicy Bypass -File build.ps1 [-SjasmPlus путь\sjasmplus.exe]
[CmdletBinding()]
param(
    [string]$SjasmPlus = ''
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$ProjectRoot = [IO.Path]::GetFullPath($PSScriptRoot)
$BuildDir = Join-Path $ProjectRoot 'build'

# Ассемблер: параметр, переменная SJASMPLUS, копия на E: или sjasmplus из PATH.
if (-not $SjasmPlus) { $SjasmPlus = $env:SJASMPLUS }
if (-not $SjasmPlus) {
    foreach ($candidate in @('E:\zx\z80\zuma\sjasmplus.exe', 'U:\Desktop\sjasmplus\sjasmplus-1.21.0.win\sjasmplus.exe')) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { $SjasmPlus = $candidate; break }
    }
}
if (-not $SjasmPlus) {
    $found = Get-Command sjasmplus -ErrorAction SilentlyContinue
    if ($found) { $SjasmPlus = $found.Source }
}
if (-not $SjasmPlus -or -not (Test-Path -LiteralPath $SjasmPlus -PathType Leaf)) {
    throw 'sjasmplus not found: pass -SjasmPlus or set SJASMPLUS'
}
# sjasmplus не открывает пути с не-ASCII символами: тогда проект надо положить в путь латиницей.
if ($ProjectRoot -match '[^\x20-\x7E]') {
    throw "Project path must be ASCII for sjasmplus: $ProjectRoot"
}

New-Item -ItemType Directory -Path $BuildDir -Force | Out-Null

# sjasmplus пишет ход сборки в stderr; при ErrorActionPreference=Stop такие строки нельзя пропускать
# через конвейер PowerShell, поэтому вызов идёт через cmd с объединением потоков, а успех проверяется
# по коду возврата (как в build.ps1 плагина UNZIP.WMF).
function Invoke-Sjasm {
    param([string[]]$Arguments)
    $line = '"' + $SjasmPlus + '" ' + ($Arguments -join ' ') + ' 2>&1'
    $output = & cmd.exe /c $line
    $output | ForEach-Object { Write-Host $_ }
    if ($LASTEXITCODE -ne 0) { throw "sjasmplus failed: $($Arguments -join ' ')" }
}

Push-Location $ProjectRoot
try {
    # Страница 0 (#8000, build\code.bin) и страница 1 (#C000, build\page1.bin) — одним проходом.
    # Обмен с ESP — по шине SPI платы VDAC4 (ZIFI_SPI), блоки по 512 байт — через DMA (ZIFI_SPI_DMA);
    # PROTO_MAX — приёмный буфер кадра: 515 байт ответа PUMP с запасом.
    Invoke-Sjasm @('--nologo', '-DZIFI_SPI', '-DZIFI_SPI_DMA', '-DPROTO_MAX=528',
        '--sym=build/code.sym', '--lst=build/code.lst', 'src/unzip4.asm')
    Invoke-Sjasm @('--nologo', '--lst=build/UNZIP4.lst', '--sym=build/UNZIP4.sym', 'src/wmf.asm')
} finally {
    Pop-Location
}

$Code = Get-Item -LiteralPath (Join-Path $BuildDir 'code.bin')
$Page1 = Get-Item -LiteralPath (Join-Path $BuildDir 'page1.bin')
$Wmf = Get-Item -LiteralPath (Join-Path $BuildDir 'UNZIP4.WMF')
if ($Code.Length -gt 0x4000) { throw "Page 0 exceeds 16 KiB: $($Code.Length) bytes" }
if ($Page1.Length -gt 0x4000) { throw "Page 1 exceeds 16 KiB: $($Page1.Length) bytes" }

$Hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $Wmf.FullName).Hash
Write-Host "UNZIP4.WMF build complete: $($Wmf.FullName)"
Write-Host "Page 0 (code, buffers): $($Code.Length) bytes; page 1 (ESP link): $($Page1.Length) bytes"
Write-Host "WMF size: $($Wmf.Length) bytes"
Write-Host "SHA-256: $Hash"
