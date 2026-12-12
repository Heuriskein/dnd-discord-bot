# Installs (or reinstalls) the bot as the Windows service "gmbot". Needs admin; asks for it if needed.
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$winswUrl = 'https://github.com/winsw/winsw/releases/download/v2.12.0/WinSW-x64.exe'
$wrapper = Join-Path $root 'gmbot-service.exe'

function Wait-Exit($code) { Read-Host 'Press Enter to close'; exit $code }

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
    Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    exit
}

try {
    # 1. Settings
    $envFile = Join-Path $root '.env'
    if (-not (Test-Path $envFile)) { Copy-Item (Join-Path $root '.env.example') $envFile }
    if (-not (Select-String -Path $envFile -Pattern '^\s*DISCORD_TOKEN\s*=\s*\S' -Quiet)) {
        Write-Host 'Paste your bot token into .env (opening it now), save it, then run this again.' -ForegroundColor Yellow
        Start-Process notepad.exe $envFile
        Wait-Exit 1
    }

    # 2. A Python that a service can run. The Microsoft Store Python can't be used by services.
    function Find-Python {
        Get-ChildItem 'C:\Program Files\Python3*\python.exe' -ErrorAction SilentlyContinue |
            Sort-Object { [int]($_.Directory.Name -replace '\D', '') } -Descending |
            Select-Object -First 1 -ExpandProperty FullName
    }
    $python = Find-Python
    if (-not $python) {
        Write-Host 'Installing Python 3.12 for all users (needed by the service)...'
        winget install --id Python.Python.3.12 --scope machine --silent --accept-package-agreements --accept-source-agreements
        $python = Find-Python
        if (-not $python) { throw 'Python install failed. Install Python 3.12 from python.org with "Install for all users" ticked, then run this again.' }
    }
    Write-Host "Using $python"

    # 3. The bot's virtual environment, built on that Python
    $venv = Join-Path $root '.venv'
    $cfg = Join-Path $venv 'pyvenv.cfg'
    $pythonHome = Split-Path $python
    if ((Test-Path $cfg) -and -not (Select-String -Path $cfg -Pattern ([regex]::Escape("home = $pythonHome")) -Quiet)) {
        Write-Host 'Rebuilding .venv on the all-users Python...'
        if (Get-Service gmbot -ErrorAction SilentlyContinue) { Stop-Service gmbot -Force }
        Remove-Item -Recurse -Force $venv
    }
    if (-not (Test-Path $cfg)) { & $python -m venv $venv; if ($LASTEXITCODE) { throw 'Creating .venv failed.' } }
    & "$venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r (Join-Path $root 'requirements.txt')
    if ($LASTEXITCODE) { throw 'Installing the bot''s packages failed.' }

    # 4. The service wrapper
    if (-not (Test-Path $wrapper)) {
        Write-Host 'Downloading WinSW...'
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $winswUrl -OutFile $wrapper -UseBasicParsing
    }

    # 5. (Re)install and start
    if (Get-Service gmbot -ErrorAction SilentlyContinue) {
        & $wrapper stop | Out-Null
        & $wrapper uninstall | Out-Null
    }
    & $wrapper install; if ($LASTEXITCODE) { throw 'Installing the service failed.' }
    & $wrapper start;   if ($LASTEXITCODE) { throw 'Starting the service failed.' }

    Start-Sleep -Seconds 8
    $status = (Get-Service gmbot).Status
    Write-Host "`nService 'gmbot' is $status. It starts by itself when Windows boots." -ForegroundColor Green
    $err = Join-Path $root 'logs\gmbot-service.err.log'
    if (Test-Path $err) { Write-Host "`nLatest log lines:"; Get-Content $err -Tail 5 }
    Wait-Exit 0
}
catch {
    Write-Host "`n$_" -ForegroundColor Red
    Wait-Exit 1
}
