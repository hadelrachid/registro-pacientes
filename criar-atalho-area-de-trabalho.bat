@echo off
cd /d "%~dp0"

set "PASTA=%~dp0"
if "%PASTA:~-1%"=="\" set "PASTA=%PASTA:~0,-1%"

powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $desk = [Environment]::GetFolderPath('Desktop'); $nome = 'UPA 24 H - Eug' + [char]0x00EA + 'nio de Melo'; $lnk = $ws.CreateShortcut((Join-Path $desk ($nome + '.lnk'))); $lnk.TargetPath = '%PASTA%\iniciar.bat'; $lnk.WorkingDirectory = '%PASTA%'; $lnk.IconLocation = '%PASTA%\img\olho.ico,0'; $lnk.WindowStyle = 7; $lnk.Description = $nome + ' - Registro de Radiologia'; $lnk.Save(); Write-Host ('Atalho criado na Area de Trabalho: ' + $nome + '.lnk')"

echo.
pause
