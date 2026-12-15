@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem Uso: install.bat [vivaldi, chrome, edge, brave, opera]. Sin parametro muestra un menu.

set "hostName=com.franciscofdez05.ytdlp"
for %%I in ("%~dp0..") do set "sourcePath=%%~fI"
set "browserName=%~1"
set "isInteractive="
set "exitCode=0"
set "maxYtDlpAgeDays=60"
if not defined LOCALAPPDATA goto missingProfile
if not exist "%sourcePath%\extension\manifest.json" goto missingFiles
if not exist "%sourcePath%\host\%hostName%.json" goto missingFiles
if not defined browserName call :askBrowser

call :setBrowserPaths
if errorlevel 1 goto invalidBrowser

call :installMissingPrograms
if not defined missingPython if not defined missingYtDlp call :updateYtDlp

call :copyFiles
if errorlevel 1 goto copyFailed
call :addKey "%registryKey%"
if defined extraRegistryKey call :addKey "%extraRegistryKey%"
if not "%exitCode%"=="0" goto finish
call :testHost
echo.
echo YT-Download instalado para %browserName% en:
echo   "%installPath%"
call :showNextSteps
goto finish

:askBrowser
set "isInteractive=1"
echo Elige el navegador:
echo   1. Vivaldi
echo   2. Chrome
echo   3. Edge
echo   4. Brave
echo   5. Opera
set "browserOption="
set /p "browserOption=Opcion: "
if "%browserOption%"=="1" set "browserName=vivaldi"
if "%browserOption%"=="2" set "browserName=chrome"
if "%browserOption%"=="3" set "browserName=edge"
if "%browserOption%"=="4" set "browserName=brave"
if "%browserOption%"=="5" set "browserName=opera"
exit /b 0

rem Vivaldi, Brave y Opera usan la clave de Chrome. En Vivaldi y Brave se escribe tambien
rem la de Chromium, porque sus binarios contienen ambas rutas y ninguna propia.
:setBrowserPaths
set "registryKey="
set "extraRegistryKey="
set "installPath=%LOCALAPPDATA%\YT-Download"
rem Fuera de Application y User Data, que Vivaldi modifica al actualizarse o al limpiar.
if /i "%browserName%"=="vivaldi" set "installPath=%LOCALAPPDATA%\Vivaldi\YT-Download"
if /i "%browserName%"=="vivaldi" set "registryKey=HKCU\Software\Google\Chrome\NativeMessagingHosts\%hostName%"
if /i "%browserName%"=="vivaldi" set "extraRegistryKey=HKCU\Software\Chromium\NativeMessagingHosts\%hostName%"
if /i "%browserName%"=="chrome" set "registryKey=HKCU\Software\Google\Chrome\NativeMessagingHosts\%hostName%"
if /i "%browserName%"=="edge" set "registryKey=HKCU\Software\Microsoft\Edge\NativeMessagingHosts\%hostName%"
if /i "%browserName%"=="brave" set "registryKey=HKCU\Software\Google\Chrome\NativeMessagingHosts\%hostName%"
if /i "%browserName%"=="brave" set "extraRegistryKey=HKCU\Software\Chromium\NativeMessagingHosts\%hostName%"
if /i "%browserName%"=="opera" set "registryKey=HKCU\Software\Google\Chrome\NativeMessagingHosts\%hostName%"
if not defined registryKey exit /b 1
exit /b 0

rem Se copia todo a una carpeta fija para poder borrar la descarga despues de instalar.
rem robocopy devuelve menos de 8 cuando termina bien.
:copyFiles
robocopy "%sourcePath%\extension" "%installPath%\extension" /MIR /R:2 /W:1 >nul
if errorlevel 8 exit /b 1
robocopy "%sourcePath%\host" "%installPath%\host" host.py host.bat uninstall.bat "%hostName%.json" /R:2 /W:1 >nul
if errorlevel 8 exit /b 1
exit /b 0

:addKey
reg add "%~1" /ve /t REG_SZ /d "%installPath%\host\%hostName%.json" /f >nul
if errorlevel 1 (
  echo ERROR: no se pudo escribir la clave de registro.
  set "exitCode=1"
)
exit /b 0

rem Se ejecuta Python porque Windows trae un "python" falso que solo abre la tienda.
:checkPython
call python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if errorlevel 1 py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if errorlevel 1 (
  echo   AVISO: falta Python 3.10 o superior, o no esta en el PATH.
  exit /b 1
)
echo   OK: python
exit /b 0

rem Sin mensaje de entrada, el host arranca y termina sin hacer nada.
:testHost
if defined missingPython goto incompleteInstall
call "%installPath%\host\host.bat" <nul >nul 2>&1
if errorlevel 1 (
  echo ERROR: el host no arranca. Ejecuta a mano "%installPath%\host\host.bat" para ver el motivo.
  set "exitCode=1"
)
if defined missingYtDlp goto incompleteInstall
if defined missingFfmpeg goto incompleteInstall
exit /b 0

:incompleteInstall
echo.
echo AVISO: faltan programas. Las descargas fallaran hasta que los instales.
exit /b 0

rem El "call" permite continuar si el programa es a su vez un .bat o .cmd.
:checkProgram
call %1 %2 >nul 2>&1
if errorlevel 1 (
  echo   AVISO: falta %1 o no esta en el PATH.
  exit /b 1
)
echo   OK: %1
exit /b 0

:checkPrograms
set "missingPython="
set "missingYtDlp="
set "missingFfmpeg="
echo.
echo Comprobando programas necesarios:
call :checkPython
if errorlevel 1 set "missingPython=1"
call :checkProgram yt-dlp --version
if errorlevel 1 set "missingYtDlp=1"
call :checkProgram ffmpeg -version
if errorlevel 1 set "missingFfmpeg=1"
exit /b 0

rem Con el navegador por parametro solo avisa, para poder usarlo desde otros scripts.
:installMissingPrograms
call :checkPrograms
if not defined isInteractive exit /b 0
set "hasInstalled="
if defined missingPython call :offerPackage "Python" Python.Python.3.13
rem El paquete de yt-dlp en winget instala tambien ffmpeg y Deno.
if defined missingYtDlp call :offerPackage "yt-dlp, ffmpeg y Deno" yt-dlp.yt-dlp
if not defined missingYtDlp if defined missingFfmpeg call :offerPackage "ffmpeg" yt-dlp.FFmpeg
if not defined hasInstalled exit /b 0
call :refreshPath
call :checkPrograms
exit /b 0

rem YouTube cambia a menudo y rechaza las descargas de versiones antiguas de yt-dlp.
:updateYtDlp
call :checkYtDlpAge
if not errorlevel 1 exit /b 0
echo.
echo AVISO: yt-dlp %ytDlpVersion% tiene mas de %maxYtDlpAgeDays% dias. YouTube puede rechazar las descargas.
if not defined isInteractive exit /b 0
set "updateAnswer="
set /p "updateAnswer=Actualizar yt-dlp? [s/N]: "
if /i not "%updateAnswer%"=="s" exit /b 0
rem "yt-dlp -U" falla si se instalo con pip: en ese caso se actualiza con pip.
call yt-dlp -U
if errorlevel 1 call python -m pip install --upgrade "yt-dlp[default]"
call :checkYtDlpAge
if errorlevel 1 (
  echo AVISO: yt-dlp sigue anticuado. Actualizalo con el programa con el que lo instalaste.
) else (
  echo   OK: yt-dlp actualizado
)
exit /b 0

rem La version de yt-dlp es su fecha de publicacion: 2026.03.13.
:checkYtDlpAge
set "ytDlpVersion="
for /f "delims=" %%V in ('yt-dlp --version 2^>nul') do set "ytDlpVersion=%%V"
call python -c "import sys, datetime; age = datetime.date.today() - datetime.date(*map(int, sys.argv[1].split('.')[:3])); sys.exit(age.days > int(sys.argv[2]))" "%ytDlpVersion%" %maxYtDlpAgeDays% >nul 2>&1
exit /b %errorlevel%

:offerPackage
where winget >nul 2>&1
if errorlevel 1 (
  echo   winget no esta disponible: instala a mano %~1.
  exit /b 0
)
echo.
set "installAnswer="
set /p "installAnswer=Instalar %~1 con winget? [s/N]: "
if /i not "%installAnswer%"=="s" exit /b 0
winget install --id %2 --exact --source winget
if errorlevel 1 echo   AVISO: winget no pudo instalar %~1.
set "hasInstalled=1"
exit /b 0

rem Esta ventana conserva el PATH anterior a la instalacion: se relee del registro.
:refreshPath
for /f "usebackq delims=" %%P in (`powershell -NoProfile -Command "[Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')"`) do set "PATH=%%P"
exit /b 0

:showNextSteps
echo.
echo Ultimos pasos:
echo   1. Cierra el navegador por completo y vuelve a abrirlo.
echo   2. Abre la pagina de extensiones y activa el modo de desarrollador.
echo   3. Pulsa "Cargar descomprimida" y elige esta carpeta:
echo      "%installPath%\extension"
rem AppData esta oculta en el selector de carpetas: pegar la ruta evita tener que buscarla.
if defined isInteractive (
  <nul set /p "=%installPath%\extension" | clip
  echo      La ruta ya esta copiada: pegala en la barra de direcciones del selector.
)
echo.
echo Ya puedes borrar la carpeta que descargaste.
exit /b 0

:invalidBrowser
echo ERROR: navegador no valido. Usa vivaldi, chrome, edge, brave u opera.
set "exitCode=1"
goto finish

:copyFailed
echo ERROR: no se pudieron copiar los archivos a "%installPath%".
set "exitCode=1"
goto finish

:missingProfile
echo ERROR: Windows no indica la carpeta de datos del usuario ^(LOCALAPPDATA^).
set "exitCode=1"
goto finish

:missingFiles
echo ERROR: faltan archivos. Extrae el ZIP completo antes de instalar.
set "exitCode=1"

:finish
if defined isInteractive pause
exit /b %exitCode%
