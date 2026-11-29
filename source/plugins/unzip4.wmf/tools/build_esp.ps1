# Сборка модулей ESP плагина UNZIP4.WMF — ESP-IDF и SDK приложений из проекта VDAC4:
#   esp\      → esp\UNZIP4.ELF      (ZIP: Deflate, miniz)
#   esp_rar\  → esp_rar\UNRAR4.ELF  (RAR: ядро UnRAR)
# Модули хранятся в репозитории готовыми; на карту Evo они идут в /WC/ESP/ (как модули плеера), плагин
# сам отвозит нужный на ESP. Пересобирать — только после правки их исходников.
#   powershell -ExecutionPolicy Bypass -File tools\build_esp.ps1 [-Only zip|rar]
param(
    [string]$Board = 'E:\zx\Tang Nano 20k VDAC',
    [string]$IdfEnv = 'E:\zx\esp\idf-env.ps1',
    [ValidateSet('', 'zip', 'rar')][string]$Only = ''
)
$ErrorActionPreference = 'Stop'
$Root = Split-Path $PSScriptRoot
$env:PYTHONUTF8 = '1'; $env:PYTHONIOENCODING = 'utf-8'
. $IdfEnv
$Python = Join-Path $env:IDF_PYTHON_ENV_PATH 'Scripts\python.exe'
$Modules = @(
    @{ Key = 'zip'; Dir = 'esp'; Project = 'unzip4'; Elf = 'UNZIP4.ELF' },
    @{ Key = 'rar'; Dir = 'esp_rar'; Project = 'unrar4'; Elf = 'UNRAR4.ELF' }
)
foreach ($m in $Modules) {
    if ($Only -and $Only -ne $m.Key) { continue }
    $Src = Join-Path $Root $m.Dir
    $IdfBuild = Join-Path $Root ('build\idf_' + $m.Project)
    & $Python (Join-Path $env:IDF_PATH 'tools\idf.py') -C $Src -B $IdfBuild "-DVDAC_ROOT=$($Board.Replace('\','/'))" build
    if ($LASTEXITCODE) { throw "ESP-IDF build failed: $($m.Elf)" }
    $Elf = Join-Path $Src $m.Elf
    Copy-Item -LiteralPath (Join-Path $IdfBuild ($m.Project + '.app.elf')) -Destination $Elf -Force
    # Все внешние символы даёт прошивка, все секции загрузчик кладёт (проверка проекта VDAC4)
    & $Python (Join-Path $Board 'VDAC4\ESP32 S3 Zero N8R8\Sound\tools\check_module_symbols.py') $Elf
    if ($LASTEXITCODE) { throw "ELF loader validation failed: $($m.Elf)" }
    # «Адрес минус смещение» в данных: загрузчик перевёл бы его на шину команд (проверка проекта VDAC4)
    & $Python (Join-Path $Board 'VDAC4\Tang Nano 20k\Cores\MD\tests\check_elf_pointers.py') $Elf
    if ($LASTEXITCODE) { throw "ELF pointer check failed: $($m.Elf)" }
    $Hash = (Get-FileHash -LiteralPath $Elf -Algorithm SHA256).Hash
    Write-Host "Ready: $Elf ($((Get-Item $Elf).Length) bytes) SHA-256 $Hash"
}
