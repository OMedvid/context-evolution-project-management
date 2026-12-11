﻿param([switch]$NoBrowser)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()
$root = $PSScriptRoot
$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'
$logDir = Join-Path $root '.run'
$apiProcess = $null
$webProcess = $null

function Assert-PortFree([int]$port) {
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $port)
    try { $listener.Start() }
    catch { throw "Порт $port зайнятий. Закрийте програму, яка його використовує, та повторіть запуск." }
    finally { $listener.Stop() }
}

function Wait-ForService([string]$url, $process, [string]$name, [string]$logPath) {
    for ($attempt = 0; $attempt -lt 60; $attempt++) {
        $process.Refresh()
        if ($process.HasExited) { throw "$name завершив роботу. Перевірте журнал: $logPath" }
        try {
            $response = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 1
            if ($response.StatusCode -eq 200) { return }
        } catch { }
        Start-Sleep -Milliseconds 500
    }
    throw "$name не відповів вчасно. Перевірте журнал: $logPath"
}

try {
    Set-Location $root
    Write-Host "Контекст — запуск програми" -ForegroundColor Cyan
    Assert-PortFree 8000
    Assert-PortFree 5173

    $node = Get-Command node.exe -ErrorAction SilentlyContinue
    $npm = Get-Command npm.cmd -ErrorAction SilentlyContinue
    if (-not $node -or -not $npm) { throw 'Не знайдено Node.js або npm. Встановіть Node.js 20 чи новішої версії та запустіть програму знову.' }

    $portablePython = Join-Path $root '.python\python.exe'
    $venvPython = Join-Path $backend '.venv\Scripts\python.exe'
    if (Test-Path $portablePython) { $python = $portablePython }
    elseif (Test-Path $venvPython) { $python = $venvPython }
    else {
        $systemPython = Get-Command python.exe -ErrorAction SilentlyContinue
        if (-not $systemPython) { throw 'Не знайдено Python. Встановіть Python 3.10 або новішої версії та запустіть програму знову.' }
        Write-Host 'Створення середовища Python...'
        & $systemPython.Source -m venv (Join-Path $backend '.venv')
        if ($LASTEXITCODE -ne 0) { throw 'Не вдалося створити середовище Python. Перевірте встановлення Python.' }
        $python = $venvPython
    }

    & $python -c 'import importlib.util,sys;sys.exit(0 if all(importlib.util.find_spec(n) for n in sys.argv[1:]) else 1)' fastapi uvicorn sqlalchemy alembic tzdata
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'Встановлення залежностей сервера (потрібне підключення до інтернету)...'
        & $python -m pip install -r (Join-Path $backend 'requirements.txt')
        if ($LASTEXITCODE -ne 0) { throw 'Не вдалося встановити залежності сервера. Перевірте підключення до інтернету та повідомлення вище.' }
    }
    $vite = Join-Path $frontend 'node_modules\vite\bin\vite.js'
    if (-not (Test-Path $vite)) {
        Write-Host 'Встановлення залежностей інтерфейсу (потрібне підключення до інтернету)...'
        Push-Location $frontend
        try { & $npm.Source install; if ($LASTEXITCODE -ne 0) { throw 'Не вдалося встановити залежності інтерфейсу.' } }
        finally { Pop-Location }
    }

    $database = Join-Path $backend 'data.db'
    if (Test-Path -LiteralPath $database) {
        $backupDir = Join-Path $backend 'backups'
        New-Item -ItemType Directory -Force -Path $backupDir | Out-Null
        $backupPath = Join-Path $backupDir ("data-{0}-{1}.db" -f (Get-Date -Format 'yyyyMMdd-HHmmss-fff'), [guid]::NewGuid().ToString('N'))
        & $python -c 'import sqlite3,sys; src=sqlite3.connect(sys.argv[1]); dst=sqlite3.connect(sys.argv[2]); src.backup(dst); dst.close(); src.close()' $database $backupPath
        if ($LASTEXITCODE -ne 0) { throw 'Не вдалося створити резервну копію бази. Міграцію не виконано.' }
        Write-Host "Резервна копія бази: $backupPath"
    }

    Write-Host 'Перевірка структури бази даних...'
    Push-Location $backend
    try { & $python -m alembic upgrade head; if ($LASTEXITCODE -ne 0) { throw 'Не вдалося застосувати міграції бази даних.' } }
    finally { Pop-Location }

    New-Item -ItemType Directory -Force -Path $logDir | Out-Null
    $apiLog = Join-Path $logDir 'api.log'
    $webLog = Join-Path $logDir 'web.log'
    Write-Host 'Запуск сервера та інтерфейсу...'
    $apiProcess = Start-Process -FilePath $python -ArgumentList '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000' -WorkingDirectory $backend -WindowStyle Hidden -PassThru -RedirectStandardOutput $apiLog -RedirectStandardError (Join-Path $logDir 'api-error.log')
    Wait-ForService 'http://127.0.0.1:8000/api/projects' $apiProcess 'Сервер' (Join-Path $logDir 'api-error.log')
    $webProcess = Start-Process -FilePath $node.Source -ArgumentList "`"$vite`"", '--host', '127.0.0.1', '--port', '5173', '--strictPort' -WorkingDirectory $frontend -WindowStyle Hidden -PassThru -RedirectStandardOutput $webLog -RedirectStandardError (Join-Path $logDir 'web-error.log')
    Wait-ForService 'http://127.0.0.1:5173/' $webProcess 'Інтерфейс' (Join-Path $logDir 'web-error.log')

    Write-Host ''
    Write-Host 'Програма працює: http://127.0.0.1:5173' -ForegroundColor Green
    Write-Host 'Щоб завершити роботу, поверніться до цього вікна та натисніть Enter.'
    if (-not $NoBrowser) { try { Start-Process 'http://127.0.0.1:5173' } catch { Write-Host 'Не вдалося відкрити браузер автоматично. Відкрийте адресу вручну.' } }
    Read-Host | Out-Null
}
catch {
    Write-Host "Помилка: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
finally {
    foreach ($process in @($webProcess, $apiProcess)) {
        if ($null -ne $process) {
            $process.Refresh()
            if (-not $process.HasExited) { Stop-Process -Id $process.Id -ErrorAction SilentlyContinue }
        }
    }
}
