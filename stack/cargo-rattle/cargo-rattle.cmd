@echo off
rem Copyright 2026 Open Rattle contributors
rem SPDX-License-Identifier: Apache-2.0
rem cargo-rattle.cmd: runs the Python program beside it from a Command Prompt, as `cargo-rattle new hello`.
rem (`cargo rattle ...` needs cargo-rattle.exe instead: see windows\launcher.rs.)
rem
rem Python is looked for in `python\` beside this file, then py.exe, then python.exe, in the absolute folders of
rem PATH only. A py.exe that cannot start a Python 3.11 or later is passed over for python.exe: that is decided by
rem a probe (`py -3 -c` and a version test) before the real run, and only when there is a python.exe to fall back
rem to. The exit code of the real run is the user's program's own and must not decide anything. A bare name and
rem `where` also look in the current folder first, which would let a project that you have cloned supply the
rem program, so a relative or empty entry of PATH is skipped, and no program is called by a bare name (not
rem `where`, `find` or `ping`). Nothing that comes from outside is put where cmd reads it as a command: a name is
rem always inside quotes, and `call` (which reads its line twice, so that `%` and `^` in a name would count) is
rem given no name.
rem The Microsoft Store puts a stand-in python.exe in \WindowsApps\ that only opens the Store, and a Python
rem that was installed from the Store lives there too: a program in that folder is taken if it runs code.
rem (CHECK is 1 to run it, 2 to skip that folder: the search for a program outside it, by name.)
setlocal
set "HERE=%~dp0"
if exist "%HERE%python\python.exe" goto own
set "DIRS=%PATH:"=%"
set "WANT=py.exe"
set "CHECK=1"
call :search
set "PYL=%PY%"
if not defined PYL goto trypython
rem Is there a python.exe to fall back to? One outside WindowsApps is known by its name: nothing is started. If
rem there is none, the one in WindowsApps is started to see whether it is a Python, as before the probe existed.
set "WANT=python.exe"
set "CHECK=2"
call :search
if defined PY goto probe
set "CHECK=1"
call :search
if not defined PY goto runpy
:probe
"%PYL%" -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
if "%ERRORLEVEL%"=="0" goto runpy
:trypython
set "WANT=python.exe"
set "CHECK=1"
call :search
set "PYP=%PY%"
if defined PYP goto runpython
if defined PYL goto runpy
goto none
:runpy
set "DIRS="
"%PYL%" -3 "%HERE%cargo-rattle" %*
exit /b %ERRORLEVEL%
:runpython
set "DIRS="
"%PYP%" "%HERE%cargo-rattle" %*
exit /b %ERRORLEVEL%
:none
echo cargo-rattle: this needs Python 3.11 or later: install it from https://www.python.org/downloads/ 1>&2
exit /b 1
:own
"%HERE%python\python.exe" "%HERE%cargo-rattle" %*
exit /b %ERRORLEVEL%
:search
set "PY="
for %%D in ("%DIRS:;=" "%") do if not defined PY set "E=%%~D" & call :entry
exit /b 0
:entry
rem E is one entry of PATH (the quotes that some installers write are taken out before, and a slash is a backslash).
rem Only an absolute one counts: a drive and a backslash, or two backslashes.
if "%E%"=="" exit /b 0
set "E=%E:/=\%"
if "%E:~1,2%"==":\" goto absolute
if "%E:~0,2%"=="\\" goto absolute
exit /b 0
:absolute
set "ARG="
if "%WANT%"=="py.exe" set "ARG=-3"
if not exist "%E%\%WANT%" exit /b 0
set "CAND=%E%\%WANT%"
if /i "%CAND:\WindowsApps\=%"=="%CAND%" goto taken
if "%CHECK%"=="2" exit /b 0
"%CAND%" %ARG% -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
if not "%ERRORLEVEL%"=="0" exit /b 0
:taken
set "PY=%CAND%"
exit /b 0
