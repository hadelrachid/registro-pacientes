@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Atualizar Sistema - UPA 24 H Eugenio de Melo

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

"%PYTHON_EXE%" "%~dp0atualizar.py"
echo.
pause
