@echo off
cd /d "%~dp0"

set "PASTA=%~dp0"
if "%PASTA:~-1%"=="\" set "PASTA=%PASTA:~0,-1%"

powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $desk = [Environment]::GetFolderPath('Desktop'); $arq = 'registro-pacientes-atalho.lnk'; foreach ($dir in @($desk, '%PASTA%')) { $lnk = $ws.CreateShortcut((Join-Path $dir $arq)); $lnk.TargetPath = '%PASTA%\iniciar.bat'; $lnk.WorkingDirectory = '%PASTA%'; $lnk.IconLocation = '%PASTA%\img\olho.ico,0'; $lnk.WindowStyle = 7; $lnk.Description = 'Registro de Radiologia (Mini-RIS)'; $lnk.Save(); Write-Host ('Atalho criado em: ' + (Join-Path $dir $arq)) }"

echo.
pause
