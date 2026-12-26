@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Simulador DR (VXvue) e CR (Agfa 15-X) - Teste Worklist DICOM

set "PYTHON_EXE="
if exist "%~dp0python\python.exe" (
    set "PYTHON_EXE=%~dp0python\python.exe"
) else (
    where python >nul 2>&1
    if %errorlevel%==0 set "PYTHON_EXE=python"
)

if "%PYTHON_EXE%"=="" (
    echo [ERRO] Python nao encontrado.
    pause
    exit /b 1
)

echo Certifique-se de que o sistema (iniciar.bat) esteja aberto antes de testar!
echo.
"%PYTHON_EXE%" "%~dp0simulador_dr_cr.py" --host 127.0.0.1 --port 4006 --ae-title UPAMWL --estresse 20
echo.
pause
