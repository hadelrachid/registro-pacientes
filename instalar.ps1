param(
    [switch]$Silent,
    [switch]$Producao
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Add-Type -AssemblyName System.IO.Compression.FileSystem

$BaseDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $BaseDir

Write-Host "==================================================================" -ForegroundColor Cyan
Write-Host "  INSTALADOR PORTATIL — REGISTRO DE RADIOLOGIA (MINI-RIS SQLITE)" -ForegroundColor Cyan
Write-Host "==================================================================" -ForegroundColor Cyan
Write-Host ""

$PythonDir = Join-Path $BaseDir 'python'
$PythonExe = Join-Path $PythonDir 'python.exe'
$SitePackages = Join-Path $PythonDir 'Lib\site-packages'

# ------------------------------------------------------------------
# 1. Baixar Python 3.12 Embeddable (64-bit) se ainda não existir
# ------------------------------------------------------------------
if (-not (Test-Path $PythonExe)) {
    Write-Host "[1/4] Baixando Python 3.12 Embeddable (64-bit) oficial do python.org..." -ForegroundColor Yellow
    $urls = @(
        'https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip',
        'https://www.python.org/ftp/python/3.12.9/python-3.12.9-embed-amd64.zip',
        'https://www.python.org/ftp/python/3.13.2/python-3.13.2-embed-amd64.zip'
    )
    $tmpZip = Join-Path $env:TEMP ('python_embed_' + [guid]::NewGuid().ToString('N') + '.zip')
    $baixou = $false
    foreach ($u in $urls) {
        try {
            Invoke-WebRequest -Uri $u -OutFile $tmpZip -UseBasicParsing -TimeoutSec 45
            Write-Host "      Download concluido: $u" -ForegroundColor Green
            $baixou = $true
            break
        } catch {
            Write-Host "      Tentativa falhou ($u), tentando proxima..." -ForegroundColor DarkGray
        }
    }
    if (-not $baixou) {
        throw "Nao foi possivel baixar o Python Embeddable. Verifique a conexao com a internet."
    }
    New-Item -ItemType Directory -Force -Path $PythonDir | Out-Null
    Expand-Archive -Path $tmpZip -DestinationPath $PythonDir -Force
    Remove-Item $tmpZip -Force -ErrorAction SilentlyContinue
} else {
    Write-Host "[1/4] Python embutido ja presente em .\python\python.exe (OK)" -ForegroundColor Green
}

# Habilita Lib\site-packages no arquivo python*._pth
New-Item -ItemType Directory -Force -Path $SitePackages | Out-Null
$pthFile = Get-ChildItem -Path $PythonDir -Filter 'python*._pth' | Select-Object -First 1
if ($pthFile) {
    $linhas = Get-Content -Path $pthFile.FullName
    if ($linhas -notcontains 'Lib\site-packages') {
        Add-Content -Path $pthFile.FullName -Value 'Lib\site-packages'
    }
}

# ------------------------------------------------------------------
# 2. Baixar pydicom e pynetdicom direto do PyPI (zero pip necessario)
# ------------------------------------------------------------------
function Install-PyPiPureWheel {
    param([string]$PkgName)
    $metaUrl = "https://pypi.org/pypi/$PkgName/json"
    $meta = Invoke-RestMethod -Uri $metaUrl -TimeoutSec 30
    $wheel = $meta.urls | Where-Object { $_.packagetype -eq 'bdist_wheel' -and $_.filename -like '*py3-none-any.whl' } | Select-Object -First 1
    if (-not $wheel) {
        throw "Wheel pure-Python nao encontrado no PyPI para $PkgName"
    }
    $tmpWhl = Join-Path $env:TEMP ($PkgName + '_' + [guid]::NewGuid().ToString('N') + '.zip')
    Write-Host "      Baixando $($wheel.filename)..." -ForegroundColor Gray
    Invoke-WebRequest -Uri $wheel.url -OutFile $tmpWhl -UseBasicParsing -TimeoutSec 60
    Expand-Archive -Path $tmpWhl -DestinationPath $SitePackages -Force
    Remove-Item $tmpWhl -Force -ErrorAction SilentlyContinue
}

Write-Host "[2/4] Verificando bibliotecas DICOM (pydicom e pynetdicom)..." -ForegroundColor Yellow
$dicomOk = $false
try {
    & $PythonExe -c "import pydicom, pynetdicom" 2>$null
    if ($LASTEXITCODE -eq 0) { $dicomOk = $true }
} catch {}

if (-not $dicomOk) {
    Install-PyPiPureWheel -PkgName 'pydicom'
    Install-PyPiPureWheel -PkgName 'pynetdicom'
    Write-Host "      Bibliotecas DICOM instaladas em .\python\Lib\site-packages (OK)" -ForegroundColor Green
} else {
    Write-Host "      Bibliotecas DICOM ja instaladas (OK)" -ForegroundColor Green
}

if ($Producao) {
    Write-Host "      Modo -Producao: removendo artefatos de teste/CLI dispensaveis das bibliotecas DICOM..." -ForegroundColor DarkCyan
    $remover = @(
        (Join-Path $SitePackages 'pynetdicom\tests'),
        (Join-Path $SitePackages 'pynetdicom\apps'),
        (Join-Path $SitePackages 'pynetdicom\benchmarks'),
        (Join-Path $SitePackages 'pydicom\data\test_files'),
        (Join-Path $SitePackages 'pydicom\sr'),
        (Join-Path $SitePackages 'bin')
    )
    foreach ($alvo in $remover) {
        if (Test-Path $alvo) {
            Remove-Item -Path $alvo -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}

# Validação final do ambiente Python embutido
Write-Host "[3/4] Validando ambiente portatil..." -ForegroundColor Yellow
$verOut = & $PythonExe -c "import sys, sqlite3, pydicom, pynetdicom; print(f'Python {sys.version.split()[0]} | SQLite {sqlite3.sqlite_version} | pydicom {pydicom.__version__} | pynetdicom {pynetdicom.__version__}')"
if ($LASTEXITCODE -ne 0) {
    throw "Falha ao validar o ambiente Python embutido."
}
Write-Host "      $verOut" -ForegroundColor Green

# ------------------------------------------------------------------
# 4. Configuração opcional da Unidade e Atalho na Área de Trabalho
# ------------------------------------------------------------------
$titulo = "UPA 24 H - Eugênio de Melo"
$subtitulo = "Prefeitura de São José dos Campos/SP"

if (-not $Silent) {
    Write-Host ""
    Write-Host "[4/4] Configuracao rapida da Unidade (pressione ENTER para manter o padrao):" -ForegroundColor Yellow
    $inTit = Read-Host "      Titulo da Unidade [$titulo]"
    if (-not [string]::IsNullOrWhiteSpace($inTit)) { $titulo = $inTit.Trim() }

    $inSub = Read-Host "      Subtitulo / Instituicao [$subtitulo]"
    if (-not [string]::IsNullOrWhiteSpace($inSub)) { $subtitulo = $inSub.Trim() }

    # Inicializa banco SQLite e grava identidade configurada
    $env:INST_TITULO = $titulo
    $env:INST_SUBTITULO = $subtitulo
    & $PythonExe -c "import os, sys; sys.path.insert(0, '.'); import servidor; servidor.inicializar_banco(); servidor.salvar_identidade({'titulo': os.environ['INST_TITULO'], 'subtitulo': os.environ['INST_SUBTITULO']}); print('      Identidade salva no banco SQLite!')"
    Remove-Item Env:INST_TITULO, Env:INST_SUBTITULO -ErrorAction SilentlyContinue

    $respAtalho = Read-Host "      Criar atalho com icone de olho na Area de Trabalho e nesta pasta? (S/n) [S]"
    if ([string]::IsNullOrWhiteSpace($respAtalho) -or $respAtalho.Trim().ToUpper().StartsWith('S')) {
        $ws = New-Object -ComObject WScript.Shell
        $desk = [Environment]::GetFolderPath('Desktop')
        $nomeLimpo = ($titulo -replace '[\\/:*?"<>|]', ' ').Trim()
        if ([string]::IsNullOrWhiteSpace($nomeLimpo)) { $nomeLimpo = 'Registro de Radiologia' }
        foreach ($destinoDir in @($desk, $BaseDir)) {
            $lnkPath = Join-Path $destinoDir ($nomeLimpo + '.lnk')
            $lnk = $ws.CreateShortcut($lnkPath)
            $lnk.TargetPath = Join-Path $BaseDir 'iniciar.bat'
            $lnk.WorkingDirectory = $BaseDir
            $lnk.IconLocation = (Join-Path $BaseDir 'img\olho.ico') + ',0'
            $lnk.WindowStyle = 7
            $lnk.Description = "$titulo - Registro de Radiologia (Mini-RIS)"
            $lnk.Save()
            Write-Host "      Atalho criado: $lnkPath" -ForegroundColor Green
        }
    }

    Write-Host ""
    Write-Host "==================================================================" -ForegroundColor Green
    Write-Host "  INSTALACAO CONCLUIDA COM SUCESSO!" -ForegroundColor Green
    Write-Host "  Senha inicial do Admin: 1234 (altere na aba Admin)" -ForegroundColor Green
    Write-Host "==================================================================" -ForegroundColor Green
    Write-Host ""

    $respAbrir = Read-Host "Deseja iniciar o sistema agora? (S/n) [S]"
    if ([string]::IsNullOrWhiteSpace($respAbrir) -or $respAbrir.Trim().ToUpper().StartsWith('S')) {
        Start-Process -FilePath (Join-Path $BaseDir 'iniciar.bat') -WorkingDirectory $BaseDir -WindowStyle Minimized
    }
} else {
    Write-Host "[4/4] Modo silencioso concluido com sucesso!" -ForegroundColor Green
}
