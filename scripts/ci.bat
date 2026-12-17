@echo off
rem Windows entry point: same gates as the shell and Jenkins steps.
rem   scripts\ci.bat path\to\modules.json [out_dir]
rem Exit code is build-board's: 0 clean, 1 a gate failed, 2 bad input.
setlocal
if "%~1"=="" (echo usage: scripts\ci.bat MANIFEST [OUT_DIR] & exit /b 2)
set OUT=%~2
if "%OUT%"=="" set OUT=board
build-board plan "%~1" || exit /b %errorlevel%
build-board report "%~1" --out "%OUT%" || exit /b %errorlevel%
build-board check "%~1"
exit /b %errorlevel%
