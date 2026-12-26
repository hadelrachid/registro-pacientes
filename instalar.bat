@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Instalador Portatil - Registro de Radiologia (Mini-RIS)

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar.ps1"
if %errorlevel% neq 0 (
    echo.
    echo [ERRO] A instalacao encontrou um problema. Veja a mensagem acima.
    pause
    exit /b 1
)
