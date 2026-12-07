@echo off
rem DRS Companion launcher: finds Python 3.10+ and starts the app without a
rem console window (pyw or pythonw); the app opens its screens in a window of
rem the browser named in browser.txt (chrome or edge). Nothing is installed. Works from any folder, including paths
rem with spaces. A problem after the start shows a Windows message box, and the
rem details go to DRS_Companion.log in this folder. --check runs here, in this
rem window. Add --demo to practice with no Resolve.
setlocal EnableExtensions
title DRS Companion
cd /d "%~dp0"

set "PY="
set "PYW="
where py >nul 2>nul
if errorlevel 1 goto try_python
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 goto try_python
set "PY=py -3"
where pyw >nul 2>nul
if not errorlevel 1 set "PYW=pyw -3"
goto have_python

:try_python
where python >nul 2>nul
if errorlevel 1 goto no_python
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 goto no_python
set "PY=python"
where pythonw >nul 2>nul
if not errorlevel 1 set "PYW=pythonw"
goto have_python

:no_python
echo.
echo DRS Companion needs Python 3.10 or later, and it was not found.
echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
echo Then double-click Launch_DRS_Companion.bat again.
echo.
pause
exit /b 1

:have_python
if /i "%~1"=="--check" goto console
if not defined PYW goto console
start "" %PYW% -m drs_companion %*
exit /b 0

:console
%PY% -m drs_companion %*
if errorlevel 1 goto app_failed
exit /b 0

:app_failed
echo.
echo DRS Companion stopped with a problem. The message above says what happened.
echo.
pause
exit /b 1
