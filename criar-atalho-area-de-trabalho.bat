@echo off
chcp 65001 >nul
cd /d "%~dp0"

set "PASTA=%~dp0"
if "%PASTA:~-1%"=="\" set "PASTA=%PASTA:~0,-1%"

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ws = New-Object -ComObject WScript.Shell; " ^
  "$desk = [Environment]::GetFolderPath('Desktop'); " ^
  "$lnk = $ws.CreateShortcut((Join-Path $desk 'UPA 24 H - Eugênio de Melo.lnk')); " ^
  "$lnk.TargetPath = '%PASTA%\iniciar.bat'; " ^
  "$lnk.WorkingDirectory = '%PASTA%'; " ^
  "$lnk.IconLocation = '%PASTA%\img\olho.ico,0'; " ^
  "$lnk.WindowStyle = 7; " ^
  "$lnk.Description = 'UPA 24 H - Eugênio de Melo - Registro de Radiologia'; " ^
  "$lnk.Save(); " ^
  "Write-Host 'Atalho criado na Area de Trabalho com sucesso!'"

echo.
pause
