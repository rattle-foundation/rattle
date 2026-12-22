@echo off
rem Copyright 2026 Open Rattle contributors
rem SPDX-License-Identifier: Apache-2.0
rem build.cmd SOURCE.rt OUT.exe [-O3]: compiles one Rattle file for Windows and shows the command that it runs.
rem Without a third argument the build is quick and the program slow (--baseline). With -O3 it is the other way round.
setlocal
if "%~2"=="" goto usage
set "LEVEL=--baseline"
if not "%~3"=="" (
  if /i "%~3"=="-O3" (set "LEVEL=-O3") else if /i "%~3"=="--baseline" (set "LEVEL=--baseline") else goto usage
)
set "HERE=%~dp0"
if "%LEVEL%"=="-O3" if not exist "%HERE%std\core.rtb" (
  echo build.cmd: this package has no std\*.rtb, which -O3 needs
  exit /b 2
)
set "SRC=%~1"
if not "%SRC:,=%"=="%SRC%" (
  echo build.cmd: the path of the source has a comma in it, which the compiler reads as a list: rename the file or its folder
  exit /b 2
)
rem A scanner or an indexer may hold a program that was just built for a moment, and the compiler cannot replace it then.
rem Wait up to three seconds for that. A program that is still running is held for longer, and the compiler says so.
rem (ping is called by its full name: a bare name is looked for in the current folder first, and a project that you
rem have cloned must not be able to supply it. Every name from the command line is inside quotes where it is used:
rem outside them an `&` in a name would start another command.)
set "TRIES=0"
:held
if not exist "%~2" goto free
2>nul type nul >> "%~2" && goto free
set /a TRIES+=1
if %TRIES% geq 4 goto free
if %TRIES%==1 echo build.cmd: waiting for "%~2" to be released
"%SystemRoot%\System32\ping.exe" -n 2 127.0.0.1 >nul
goto held
:free
set "LIBS=core,os,access,heap,global,alloc,std"
set BUILT="core=%HERE%std\core.rti" "os=%HERE%std\os.rti" "access=%HERE%std\access.rti" "heap=%HERE%std\heap.rti" "global=%HERE%std\global.rti" "alloc=%HERE%std\alloc.rti" "std=%HERE%std\std.rti"
echo "%HERE%rattle.exe" build --unproved %LEVEL% --target x86_64-windows --library-crates %LIBS% --crate-name app --output "%~2" %BUILT% "app=%~1,%LIBS%"
"%HERE%rattle.exe" build --unproved %LEVEL% --target x86_64-windows --library-crates %LIBS% --crate-name app --output "%~2" %BUILT% "app=%~1,%LIBS%"
exit /b %ERRORLEVEL%
:usage
echo usage: build.cmd SOURCE.rt OUT.exe [-O3]
exit /b 2
