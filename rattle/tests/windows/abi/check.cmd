@echo off
rem Copyright 2026 Open Rattle contributors
rem SPDX-License-Identifier: Apache-2.0
rem check.cmd PACKAGE [OUT]: builds abi_harness.dll with `rustc`, builds each program of src\ twice with the compiler of PACKAGE (a folder with
rem rattle.exe and std\, as the Windows download unpacks to), once with --baseline and once with -O3, runs all of them, and compares what they
rem print with expected.txt (carriage returns removed). Exits with 0 if it is the same. Needs `rustc` for x86_64-pc-windows-msvc, a nightly (the DLL
rem uses `raw-dylib`). OUT is where the files go (default: out beside this file).
setlocal enabledelayedexpansion
if "%~1"=="" (echo usage: check.cmd PACKAGE [OUT] & exit /b 2)
set "PACKAGE=%~f1"
set "OUT=%~2"
if "%OUT%"=="" set "OUT=%~dp0out"
set "HERE=%~dp0"
if not exist "%PACKAGE%\rattle.exe" (echo FAIL: "%PACKAGE%\rattle.exe" does not exist & exit /b 2)
if not exist "%OUT%" mkdir "%OUT%"
rustc --edition=2024 --crate-type=cdylib --crate-name=abi_harness -C panic=abort -C opt-level=1 -C debuginfo=0 -C link-arg=/NOENTRY -C link-arg=/NODEFAULTLIB -o "%OUT%\abi_harness.dll" "%HERE%dll\abi_harness.rs" 2>&1
if errorlevel 1 (echo FAIL: the DLL did not build & exit /b 1)
set "LIBS=core,os,access,heap,global,alloc,std"
set "BUILT="
for %%n in (core os access heap global alloc std) do set BUILT=!BUILT! "%%n=%PACKAGE%\std\%%n.rti"
for %%l in (baseline O3) do (
  if %%l==baseline (set "LEVEL=--baseline") else (set "LEVEL=-O3")
  for %%p in (callee callout planted) do (
    del "%OUT%\%%p-%%l.exe" 2>nul
    "%PACKAGE%\rattle.exe" build --unproved !LEVEL! --target x86_64-windows --library-crates %LIBS% --crate-name app --image "%OUT%\abi_harness.dll" --output "%OUT%\%%p-%%l.exe" !BUILT! "app=%HERE%src\%%p.rt,%LIBS%" 2>&1 | findstr /v "^note:"
    if not exist "%OUT%\%%p-%%l.exe" echo FAIL: %%p-%%l did not build
  )
)
(
  for %%l in (baseline O3) do (
    for %%p in (callee callout planted) do (
      echo == %%p %%l
      "%OUT%\%%p-%%l.exe" 2>&1
      echo exit=!errorlevel!
    )
  )
) > "%OUT%\actual.txt"
type "%OUT%\actual.txt"
rem Never SAME unless both files exist, are not empty and are equal: nothing equals nothing. -LiteralPath, because [ and ] in a folder's name are a pattern for -Path.
set "ACTUAL=%OUT%\actual.txt"
set "EXPECTED=%HERE%expected.txt"
powershell -NoProfile -ExecutionPolicy Bypass -Command "if (-not (Test-Path -LiteralPath $env:ACTUAL) -or -not (Test-Path -LiteralPath $env:EXPECTED)) { 'FAIL: actual.txt or expected.txt is missing'; exit 1 }; $a = (Get-Content -LiteralPath $env:ACTUAL) -join \"`n\"; $e = (Get-Content -LiteralPath $env:EXPECTED) -join \"`n\"; if (-not $a.Trim() -or -not $e.Trim()) { 'FAIL: actual.txt or expected.txt is empty'; exit 1 }; if ($a -ceq $e) { 'SAME as expected.txt'; exit 0 } else { 'DIFFERENT from expected.txt'; exit 1 }"
set "RESULT=%errorlevel%"
rem Which registers the functions' own code changed (it differs between the code generators, so it is not compared).
for %%l in (baseline O3) do (
  echo -- %%l:
  "%OUT%\callee-%%l.exe" used | findstr /b "changed"
)
exit /b %RESULT%
