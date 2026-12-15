@echo off
rem Chrome en Windows no ejecuta archivos .py directamente.
rem Se prueba antes porque "python" puede faltar, ser antiguo o ser el acceso a la tienda.
rem "<nul" evita que la prueba consuma el mensaje que envia el navegador.
call python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 <nul
if errorlevel 1 goto useLauncher
python "%~dp0host.py"
exit /b

rem El lanzador "py" encuentra Python aunque no este en el PATH.
:useLauncher
py -3 "%~dp0host.py"
