@echo off
rem Acceso directo al instalador para poder ejecutarlo con doble clic desde la raiz.

rem Al abrirlo desde dentro del ZIP, Windows solo extrae este archivo.
if not exist "%~dp0host\install.bat" goto missingFiles
call "%~dp0host\install.bat" %*
exit /b %errorlevel%

:missingFiles
echo ERROR: faltan archivos. Extrae el ZIP completo antes de instalar.
pause
exit /b 1
