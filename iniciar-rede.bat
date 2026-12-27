@echo off
chcp 65001 >nul
cd /d "%~dp0"
title UPA 24 H - Eugenio de Melo (MODO REDE LOCAL)

set "PYTHON_EXE="

if not exist "%~dp0python\python.exe" (
    if exist "%~dp0instalar.ps1" (
        echo.
        echo [Primeira execucao] Configurando Python portatil + bibliotecas DICOM...
        echo Aguarde alguns segundos...
        echo.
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
    echo [ERRO] Python nao encontrado. Execute "instalar.bat" com internet para preparar a pasta python\.
    pause
    exit /b 1
)

echo Iniciando servidor em MODO REDE LOCAL (0.0.0.0:8080)...
echo Outros computadores da UPA podem acessar pelo IP desta maquina na porta 8080.
echo.
"%PYTHON_EXE%" "%~dp0servidor.py" --host 0.0.0.0 --port 8080
if %errorlevel% neq 0 pause
