@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem Elimina las claves de registro y los archivos instalados en todos los navegadores admitidos.

set "hostName=com.franciscofdez05.ytdlp"
set "exitCode=0"
if not defined LOCALAPPDATA exit /b 1
call :deleteKey "HKCU\Software\Google\Chrome\NativeMessagingHosts\%hostName%"
call :deleteKey "HKCU\Software\Microsoft\Edge\NativeMessagingHosts\%hostName%"
call :deleteKey "HKCU\Software\Chromium\NativeMessagingHosts\%hostName%"

rem Este script puede estar dentro de lo que se borra. El bloque entre parentesis se lee
rem entero antes de ejecutarse y "(goto)" cierra el script, asi que cmd no vuelve a buscarlo.
rem El "cd" va dentro porque "(goto)" restaura la carpeta inicial, y Windows no borra la actual.
(goto) 2>nul & (
  cd /d "%LOCALAPPDATA%"
  if exist "%LOCALAPPDATA%\Vivaldi\YT-Download\" rd /s /q "%LOCALAPPDATA%\Vivaldi\YT-Download"
  if exist "%LOCALAPPDATA%\YT-Download\" rd /s /q "%LOCALAPPDATA%\YT-Download"
  if exist "%LOCALAPPDATA%\Vivaldi\YT-Download\" echo AVISO: no se pudo borrar toda la carpeta de Vivaldi.
  if exist "%LOCALAPPDATA%\YT-Download\" echo AVISO: no se pudo borrar toda la carpeta instalada.
  echo Desinstalacion terminada. Los videos descargados no se han tocado.
  echo Quita tambien la extension desde la pagina de extensiones del navegador.
  pause
  cmd /c exit %exitCode%
)

:deleteKey
reg query "%~1" >nul 2>&1
if errorlevel 1 exit /b 0
reg delete "%~1" /f >nul
if errorlevel 1 (
  echo ERROR: no se pudo eliminar %~1
  set "exitCode=1"
) else (
  echo Eliminada: %~1
)
exit /b 0
