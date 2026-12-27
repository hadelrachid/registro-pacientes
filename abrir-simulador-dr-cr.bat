@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Simulador Visual DR (VXvue) e CR (Agfa CR 15-X)

set "PYTHON_EXE="
if not exist "%~dp0python\python.exe" (
    if exist "%~dp0instalar.ps1" (
        echo [Primeira execucao] Configurando Python portatil + bibliotecas DICOM...
        powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar.ps1" -Silent
    )
)
if exist "%~dp0python\python.exe" (
    set "PYTHON_EXE=%~dp0python\python.exe"
) else (
    where python >nul 2>&1
    if %errorlevel%==0 set "PYTHON_EXE=python"
)

if "%PYTHON_EXE%"=="" (
    echo [ERRO] Python nao encontrado. Execute instalar.bat primeiro.
    pause
    exit /b 1
)

"%PYTHON_EXE%" "%~dp0simulador_console.py" --http-port 8085 --dicom-port 11112
if %errorlevel% neq 0 pause
