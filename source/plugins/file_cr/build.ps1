[CmdletBinding()]
param([string]$SjasmPlus = 'U:\Desktop\sjasmplus\sjasmplus-1.21.0.win\sjasmplus.exe')
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
# FILE_CR.WMF — создание файлов TRD и TXT (F10). Меню F2 с 2026-12-06 — в
# MENU.WMF. Не создаём глобальных SUBST и не пишем вне каталога плагина.
if (-not (Test-Path -LiteralPath $SjasmPlus)) {
    $SjasmPlus = Join-Path $env:USERPROFILE 'Desktop\sjasmplus\sjasmplus-1.21.0.win\sjasmplus.exe'
}
if (-not (Test-Path -LiteralPath $SjasmPlus)) { throw "Assembler missing: $SjasmPlus" }
if (-not ('FileCrShortPath' -as [type])) {
    Add-Type @'
using System;
using System.Text;
using System.Runtime.InteropServices;
public static class FileCrShortPath {
 [DllImport("kernel32.dll", CharSet=CharSet.Unicode)]
 public static extern uint GetShortPathName(string path, StringBuilder buffer, uint size);
}
'@
}
$buf = New-Object Text.StringBuilder 2048
if ([FileCrShortPath]::GetShortPathName($PSScriptRoot, $buf, 2048) -eq 0) { throw 'No ASCII short path' }
$asciiRoot = $buf.ToString()
if ($asciiRoot -match '[^\x00-\x7F]') { throw 'sjasmplus requires an ASCII path (enable 8.3 names or use an existing ASCII alias)' }
New-Item -ItemType Directory -Force -Path (Join-Path $PSScriptRoot 'build') | Out-Null

function Invoke-Sjasm([string]$Directory, [string]$Arguments, [string]$What) {
    Push-Location $Directory
    try {
        $cmd = '""' + $SjasmPlus + '" --nologo --msg=err ' + $Arguments + ' 2>&1"'
        $log = & cmd.exe /d /s /c $cmd
        if ($LASTEXITCODE -ne 0) { $log | ForEach-Object { Write-Host $_ }; throw "$What assembly failed" }
        if ($log) { $log | ForEach-Object { Write-Host $_ } }
    } finally { Pop-Location }
}

Invoke-Sjasm $asciiRoot '--sym=build/FILE_CR.sym --lst=build/FILE_CR.lst PLUG06.ASM' 'FILE_CR'
Write-Host ('FILE_CR.WMF: {0} bytes' -f (Get-Item (Join-Path $PSScriptRoot 'build\FILE_CR.WMF')).Length)
