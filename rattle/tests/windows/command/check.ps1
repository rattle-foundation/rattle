# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
#
# check.ps1: builds src\main.rs with the Windows package and runs it on Windows. The program starts itself as its child, so that
# what each child received is seen exactly (arguments with quotes, spaces, %, ^, trailing backslashes and Unicode; .cmd and .bat
# files; a program found in the current folder; pipes that fill; exit codes; a missing program; a child that outlives its
# parent). expected.txt is what Rust's own std printed for the same source on the same machine (rustc 1.99.0-nightly).
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File check.ps1 -Package DIR [-Work DIR]
#
# DIR is the unpacked package (rattle.exe, build.cmd and std\). Prints the lines that differ and ends with `command: N of M lines
# as Rust prints them`. The exit code is 0 if all are, 1 if a line differs, 2 if the program did not build or did not end.
param(
    [Parameter(Mandatory = $true)][string]$Package,
    [string]$Work = '.\work'
)
$ErrorActionPreference = 'Continue'
$pkg = (Resolve-Path $Package).Path
$work = (New-Item -ItemType Directory -Force -Path (Join-Path $Work ([IO.Path]::GetRandomFileName()))).FullName
$exe = "$work\command.exe"
$built = & cmd /c ('"{0}\build.cmd" "{1}\src\main.rs" "{2}" 2>&1' -f $pkg, $PSScriptRoot, $exe) | Out-String
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $exe)) { $built; 'command: did not build'; exit 2 }
$run = Start-Process -FilePath $exe -WorkingDirectory $work -RedirectStandardOutput "$work\out.txt" -RedirectStandardError "$work\err.txt" -NoNewWindow -PassThru
$null = $run.Handle   # (without it, ExitCode stays empty)
if (-not $run.WaitForExit(120000)) { $run.Kill(); 'command: the program did not end in 120 seconds'; exit 2 }
$want = [IO.File]::ReadAllText("$PSScriptRoot\expected.txt").Replace("`r`n", "`n").TrimEnd("`n").Split("`n")
$got = [IO.File]::ReadAllText("$work\out.txt").Replace("`r`n", "`n").TrimEnd("`n").Split("`n")
$same = 0; $total = [Math]::Max($want.Length, $got.Length)
for ($i = 0; $i -lt $total; $i++) {
    $a = if ($i -lt $want.Length) { $want[$i] } else { '<missing>' }
    $b = if ($i -lt $got.Length) { $got[$i] } else { '<missing>' }
    if ($a -ceq $b) { $same++ } else { "line $($i + 1)`n  rust: $a`n  ours: $b" }
}
if ($run.ExitCode -ne 0) { "exit code $($run.ExitCode); standard error:"; Get-Content "$work\err.txt" | Select-Object -First 5 }
"command: $same of $total lines as Rust prints them"
if ($same -eq $total -and $run.ExitCode -eq 0) { exit 0 } else { exit 1 }
