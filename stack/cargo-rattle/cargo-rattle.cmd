@echo off
rem Copyright 2026 Open Rattle contributors
rem SPDX-License-Identifier: Apache-2.0
rem cargo-rattle.cmd: runs the Python program beside it from a Command Prompt, as `cargo-rattle new hello`.
rem (`cargo rattle ...` needs cargo-rattle.exe instead: see windows\launcher.rs.)
rem
rem Python is looked for in `python\` beside this file, then py.exe, then python.exe, in the absolute folders of PATH
rem only. A bare name and `where` also look in the current folder first, which would let a project that you have
rem cloned supply the program, so a relative or empty entry of PATH is skipped, and no program is called by a bare
rem name (not `where`, `find` or `ping`). Nothing that comes from outside is put where cmd reads it as a command:
rem a name is always inside quotes, and `call` (which reads its line twice, so that `%` and `^` in a name would
rem count) is given no name.
rem The Microsoft Store puts a stand-in python.exe in \WindowsApps\ that only opens the Store, and a Python
rem that was installed from the Store lives there too: a program in that folder is taken if it runs code.
setlocal
set "HERE=%~dp0"
if exist "%HERE%python\python.exe" goto own
set "WANT=py.exe"
set "ARG=-3"
:search
set "PY="
for %%D in ("%PATH:;=" "%") do if not defined PY set "E=%%~D" & call :entry
if defined PY goto run
if "%WANT%"=="py.exe" goto trypython
echo cargo-rattle: this needs Python 3.11 or later: install it from https://www.python.org/downloads/ 1>&2
exit /b 1
:trypython
set "WANT=python.exe"
set "ARG="
goto search
:own
"%HERE%python\python.exe" "%HERE%cargo-rattle" %*
exit /b %ERRORLEVEL%
:run
if "%WANT%"=="py.exe" "%PY%" -3 "%HERE%cargo-rattle" %*
if not "%WANT%"=="py.exe" "%PY%" "%HERE%cargo-rattle" %*
exit /b %ERRORLEVEL%
:entry
rem E is one entry of PATH. Only an absolute one counts: a drive and a backslash, or two backslashes.
if "%E%"=="" exit /b 0
if "%E:~1,2%"==":\" goto absolute
if "%E:~0,2%"=="\\" goto absolute
exit /b 0
:absolute
if not exist "%E%\%WANT%" exit /b 0
set "CAND=%E%\%WANT%"
if /i "%CAND:\WindowsApps\=%"=="%CAND%" goto taken
"%CAND%" %ARG% -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
if errorlevel 1 exit /b 0
:taken
set "PY=%CAND%"
exit /b 0
