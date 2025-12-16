@echo off
echo ==========================================
echo    Actualizar GitHub - Twisted Brody Bot
echo ==========================================
echo.

rem Asegurar que estamos en el directorio correcto
cd /d "%~dp0"

rem Configurar la URL remota especifica
rem Intentamos agregarla por si no existe
git remote add origin https://github.com/CodeByDante/twisted-brody-bot-railway 2>nul
rem Forzamos que la URL sea la correcta por si estaba apuntando a otro lado
git remote set-url origin https://github.com/CodeByDante/twisted-brody-bot-railway

echo Verificando rama principal...
git branch -M main

echo.
echo Agregando archivos...
git add .

echo.
set /p commit_msg="Introduce el mensaje del commit (Enter para usar 'Update'): "
if "%commit_msg%"=="" set commit_msg="Update"

echo.
echo Creando commit: "%commit_msg%"
git commit -m "%commit_msg%"

echo.
echo Subiendo cambios a GitHub...
git push -u origin main

echo.
if %errorlevel% neq 0 (
    echo [ERROR] Hubo un problema al subir los cambios.
) else (
    echo [EXITO] Repositorio actualizado correctamente.
)

echo.
pause
