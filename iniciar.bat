@echo off
chcp 65001 >nul
cd /d "%~dp0"
title UPA 24 H - Eugenio de Melo - Prefeitura de Sao Jose dos Campos/SP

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
    if %errorlevel%==0 (
        set "PYTHON_EXE=python"
    ) else (
        where py >nul 2>&1
        if %errorlevel%==0 (
            set "PYTHON_EXE=py"
        )
    )
)

if "%PYTHON_EXE%"=="" (
    echo.
    echo [ERRO] Python nao encontrado e nao foi possivel baixar o ambiente portatil.
    echo Execute "instalar.bat" em um computador com internet para preparar a pasta python\.
    echo.
    pause
    exit /b 1
)

"%PYTHON_EXE%" "%~dp0servidor.py" --host 127.0.0.1 --port 8080
if %errorlevel% neq 0 (
    echo.
    echo O servidor foi encerrado com erro.
    pause
)
