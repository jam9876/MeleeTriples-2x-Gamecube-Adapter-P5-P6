@echo off
setlocal
title GameCube Adapter to Xbox - Setup
rem ===================================================================
rem  Single-file setup. Everything is packed at the bottom of this file
rem  and unpacked to %LOCALAPPDATA%\GameCubeXbox.
rem ===================================================================
set "DEST=%LOCALAPPDATA%\GameCubeXbox"
if /i "%~1"=="/extract" if not "%~2"=="" set "DEST=%~2"

echo ============================================
echo   GameCube Adapter to Xbox - Setup
echo ============================================
echo.
echo Installs to: %DEST%
if /i "%~1"=="/extract" goto unpack
echo.
pause

:unpack
echo [1/3] Unpacking files...
if not exist "%DEST%" mkdir "%DEST%"
set "SETUP_SELF=%~f0"
set "SETUP_DEST=%DEST%"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference='Stop';" ^
  "$text = [IO.File]::ReadAllText($env:SETUP_SELF);" ^
  "$mark = '::PAY' + 'LOAD::';" ^
  "$i = $text.LastIndexOf($mark);" ^
  "if ($i -lt 0) { throw 'Payload missing - the setup file is damaged.' }" ^
  "$bytes = [Convert]::FromBase64String($text.Substring($i + $mark.Length));" ^
  "$zip = Join-Path $env:TEMP ('gcxbox-' + [guid]::NewGuid() + '.zip');" ^
  "[IO.File]::WriteAllBytes($zip, $bytes);" ^
  "Expand-Archive -LiteralPath $zip -DestinationPath $env:SETUP_DEST -Force;" ^
  "Remove-Item -LiteralPath $zip"
if errorlevel 1 (
  echo.
  echo Unpacking failed. Your antivirus may have blocked it - see the message above.
  pause
  exit /b 1
)
if /i "%~1"=="/extract" (
  echo Unpacked only.
  exit /b 0
)
cd /d "%DEST%"

echo [2/3] Looking for Python...
where py >nul 2>nul
if not errorlevel 1 goto shortcut
set "PY=%LOCALAPPDATA%\Programs\Python\Launcher\py.exe"
if exist "%PY%" goto shortcut
set "PYSETUP="
for %%F in ("offline\python-*-amd64.exe") do set "PYSETUP=%%F"
if not defined PYSETUP goto nopython
echo Python is not installed. Installing the copy packed in this file...
"%PYSETUP%" /passive InstallAllUsers=0 PrependPath=1 Include_launcher=1
if exist "%PY%" goto shortcut
:nopython
echo.
echo Could not install Python automatically.
echo Download it from https://www.python.org/downloads/ , install it,
echo then double-click this setup file again.
pause
exit /b 1

:shortcut
echo [3/3] Creating the Desktop shortcut...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference='Stop';" ^
  "$name = 'GameCube Adapter as Xbox Controllers';" ^
  "$s = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) ($name + '.lnk')));" ^
  "$s.TargetPath = Join-Path $env:SETUP_DEST ($name + '.exe');" ^
  "$s.WorkingDirectory = $env:SETUP_DEST;" ^
  "$s.Save()"
if errorlevel 1 echo Could not create the shortcut. Open the program from %DEST% instead.

echo.
echo ============================================
echo   Installed!
echo ============================================
echo Open "GameCube Adapter as Xbox Controllers" on your Desktop.
echo   1. First time on this PC: press "Install Xbox controller driver".
echo   2. Adapter not listed? Use "Open Zadig" to give it the WinUSB driver.
echo   3. Press "Use as Xbox controllers" on the adapter you want.
echo.
pause
exit /b 0
