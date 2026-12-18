@echo off
rem Python Harness Engine launcher (Windows) - all logic lives in .harness\
rem The "python" on PATH may be the Microsoft Store stub, so probe it first.
rem Exit code: no %ERRORLEVEL% inside ( ) blocks - cmd expands it at parse time, so the
rem engine's exit code (0/1/2) was lost and every call returned 0 (measured 2026-08-30).
rem The interpreter is picked with plain if-lines and the engine runs at top level.
setlocal
set "PYEXE="
python -c "import sys" >NUL 2>&1
if not errorlevel 1 set "PYEXE=python"
if not defined PYEXE py -3 -c "import sys" >NUL 2>&1
if not defined PYEXE if not errorlevel 1 set "PYEXE=py -3"
if not defined PYEXE for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
  if exist "%%D\python.exe" set "PYEXE="%%D\python.exe""
)
if not defined PYEXE (
  echo Python 3.9+ not found - install it first. 1>&2
  exit /b 2
)
%PYEXE% "%~dp0.harness\main.py" %*
exit /b %ERRORLEVEL%
