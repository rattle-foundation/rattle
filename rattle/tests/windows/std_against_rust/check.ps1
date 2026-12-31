# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
#
# check.ps1: builds each program in src\ with the Windows package and with rustc, runs both and compares what they print,
# line by line. Nothing is stored: rustc on the same machine says what is right.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File check.ps1 -Package DIR [-Rustc rustc] [-Only NAME] [-Work DIR]
#
# DIR is the unpacked package (rattle.exe, build.cmd and std\). The exit code is 0 if no line differs, 1 if one does, 2 if a
# program did not build or did not end.
param(
    [Parameter(Mandatory = $true)][string]$Package,
    [string]$Rustc = 'rustc',
    [string]$Only = '*',
    [string]$Work = '.\work'
)
$ErrorActionPreference = 'Continue'
$pkg = (Resolve-Path $Package).Path
$work = (New-Item -ItemType Directory -Force -Path (Join-Path $Work ([IO.Path]::GetRandomFileName()))).FullName

# Runs $work\$Name-$Who.exe in an empty folder of its own. Returns its lines, or $null if it did not end.
function Get-Lines([string]$Name, [string]$Who) {
    # the same folder for both, one after the other: a program may print where it is, quoted any number of times
    if (Test-Path -LiteralPath "$work\run\$Name") { Remove-Item -LiteralPath "$work\run\$Name" -Recurse -Force }
    $folder = (New-Item -ItemType Directory -Force -Path "$work\run\$Name").FullName
    $run = Start-Process -FilePath "$work\$Name-$Who.exe" -WorkingDirectory $folder -RedirectStandardOutput "$work\$Name-$Who.txt" -RedirectStandardError "$work\$Name-$Who.err" -NoNewWindow -PassThru
    $null = $run.Handle   # (without it, ExitCode stays empty)
    if (-not $run.WaitForExit(300000)) { $run.Kill(); Write-Host "${Name}: built by $Who, did not end in 300 seconds"; return $null }
    $text = [IO.File]::ReadAllText("$work\$Name-$Who.txt").Replace("`r`n", "`n").Replace("$work\run\", '').TrimEnd("`n")
    , ($text.Split("`n") + "exit code $($run.ExitCode)")
}

$code = 0
foreach ($source in Get-ChildItem "$PSScriptRoot\src\$Only.rs") {
    $name = $source.BaseName
    $built = & cmd /c ('"{0}\build.cmd" "{1}" "{2}\{3}-rattle.exe" 2>&1' -f $pkg, $source.FullName, $work, $name) | Out-String
    if (-not (Test-Path "$work\$name-rattle.exe")) { Write-Host $built; Write-Host "${name}: Rattle did not build it"; $code = 2; continue }
    $built = & cmd /c ('"{0}" --edition 2024 "{1}" -o "{2}\{3}-rust.exe" 2>&1' -f $Rustc, $source.FullName, $work, $name) | Out-String
    if (-not (Test-Path "$work\$name-rust.exe")) { Write-Host $built; Write-Host "${name}: rustc did not build it"; $code = 2; continue }
    $want = Get-Lines $name 'rust'
    $got = Get-Lines $name 'rattle'
    if ($null -eq $want -or $null -eq $got) { $code = 2; continue }
    $same = 0; $shown = 0; $total = [Math]::Max($want.Length, $got.Length)
    for ($i = 0; $i -lt $total; $i++) {
        $a = if ($i -lt $want.Length) { $want[$i] } else { '<missing>' }
        $b = if ($i -lt $got.Length) { $got[$i] } else { '<missing>' }
        # (`-ceq` leaves out U+FFFD and zero characters, so `x` and U+FFFD would be `x`)
        if ([string]::Equals($a, $b, 'Ordinal')) { $same++ } elseif ($shown++ -lt 20) { Write-Host "$name line $($i + 1)`n  Rust:   $a`n  Rattle: $b" }
    }
    Write-Host "${name}: $same of $total lines as Rust's"
    if ($same -ne $total) { $code = [Math]::Max($code, 1) }
}
exit $code
