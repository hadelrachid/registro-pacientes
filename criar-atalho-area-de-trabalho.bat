@echo off
cd /d "%~dp0"

set "PASTA=%~dp0"
if "%PASTA:~-1%"=="\" set "PASTA=%PASTA:~0,-1%"

powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $desk = [Environment]::GetFolderPath('Desktop'); $nome = 'UPA 24 H - Eug' + [char]0x00EA + 'nio de Melo'; foreach ($dir in @($desk, '%PASTA%')) { $lnk = $ws.CreateShortcut((Join-Path $dir ($nome + '.lnk'))); $lnk.TargetPath = '%PASTA%\iniciar.bat'; $lnk.WorkingDirectory = '%PASTA%'; $lnk.IconLocation = '%PASTA%\img\olho.ico,0'; $lnk.WindowStyle = 7; $lnk.Description = $nome + ' - Registro de Radiologia'; $lnk.Save(); Write-Host ('Atalho criado em: ' + (Join-Path $dir ($nome + '.lnk'))) }"

echo.
pause
