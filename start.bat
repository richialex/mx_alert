@echo off
setlocal
cd /d "%~dp0"
python "%~dp0start.py" %*
if errorlevel 1 (
    echo.
    echo [ERROR] Запуск завершился с кодом %errorlevel%.
    pause
    exit /b %errorlevel%
)
