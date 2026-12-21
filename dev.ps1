<#
.SYNOPSIS
  Chạy cả hệ thống net-chat để phát triển bằng một lệnh.

.DESCRIPTION
  1. PostgreSQL           docker compose up -d db
  2. Build C trong WSL    make server + lõi mạng (build lại chỉ file đã đổi)
  3. Server C (WSL)       cổng 9000
  4. Vite                 http://localhost:5173
  5. Cửa sổ Electron      mỗi profile một cửa sổ, mỗi cửa sổ một tài khoản
  Đóng hết cửa sổ Electron hoặc nhấn Ctrl+C thì server và Vite do script này mở sẽ được dừng
  (PostgreSQL để nguyên). Log ghi vào .devlogs/.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\dev.ps1                    # một cửa sổ, profile "1"
  powershell -ExecutionPolicy Bypass -File .\dev.ps1 -Profiles 1,2,3    # ba cửa sổ để thử chat với nhau
  powershell -ExecutionPolicy Bypass -File .\dev.ps1 -NoElectron        # chỉ DB + server + Vite
  powershell -ExecutionPolicy Bypass -File .\dev.ps1 -Stop              # dừng server và Vite còn sót
#>
param(
    [string[]]$Profiles = @('1'),
    [switch]$NoElectron,
    [switch]$Stop
)

$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8

$Root   = $PSScriptRoot
$Client = Join-Path $Root 'client'
$Logs   = Join-Path $Root '.devlogs'
$ViteUrl    = 'http://localhost:5173'
$ServerPort = 9000

function Say($msg) { Write-Host "[dev] $msg" -ForegroundColor Cyan }
function Fail($msg) { throw "[dev] $msg" }

# Cổng trong WSL (server và lõi mạng chạy ở đó, nên kiểm tra từ bên trong WSL cho chắc).
function Test-ServerPort {
    wsl.exe -e bash -c "(echo > /dev/tcp/127.0.0.1/$ServerPort) 2>/dev/null" 2>$null
    return ($LASTEXITCODE -eq 0)
}

function Test-Vite {
    try { Invoke-WebRequest -Uri $ViteUrl -UseBasicParsing -TimeoutSec 2 | Out-Null; return $true }
    catch { return $false }
}

function Wait-Until([string]$what, [int]$seconds, [scriptblock]$ready) {
    $end = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $end) {
        if (& $ready) { return }
        Start-Sleep -Milliseconds 500
    }
    Fail "Quá $seconds giây vẫn chưa thấy $what. Xem log trong $Logs"
}

function Stop-Tree([int]$procId) { & taskkill.exe /T /F /PID $procId *> $null }
function Stop-Server { wsl.exe -e pkill -x netchat-server 2>$null }
function Stop-Vite {
    $c = Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($c) { Stop-Tree $c.OwningProcess }
}

if ($Stop) {
    Stop-Server
    Stop-Vite
    Say 'Đã dừng server và Vite.'
    return
}

# `powershell -File dev.ps1 -Profiles 1,2,3` đưa vào một chuỗi "1,2,3" chứ không phải mảng: tự tách theo dấu phẩy.
$Profiles = @($Profiles | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ } | Select-Object -Unique)
if ($Profiles.Count -eq 0) { Fail 'Thiếu tên profile.' }

foreach ($p in $Profiles) {
    if ($p -notmatch '^[a-z0-9_-]{1,32}$') { Fail "Profile '$p' không hợp lệ (chỉ a-z, 0-9, _ và -)." }
}
New-Item -ItemType Directory -Force $Logs | Out-Null

$startedServer = $null
$startedVite   = $null
$electrons     = @()

try {
    # 1. PostgreSQL ------------------------------------------------------------------
    Say 'PostgreSQL (docker compose)'
    docker info *> $null
    if ($LASTEXITCODE -ne 0) { Fail 'Docker chưa chạy. Mở Docker Desktop rồi chạy lại.' }
    docker compose -f (Join-Path $Root 'docker-compose.yml') up -d db
    if ($LASTEXITCODE -ne 0) { Fail 'Không bật được container db.' }
    Wait-Until 'PostgreSQL sẵn sàng' 60 { docker exec netchat-db pg_isready -U chat -d chat *> $null; $LASTEXITCODE -eq 0 }

    # 2. Build C trong WSL -----------------------------------------------------------
    Say 'Build server và lõi mạng trong WSL (make)'
    wsl.exe --cd $Root -e sh -c 'make -C server && make -C client/native'
    if ($LASTEXITCODE -ne 0) { Fail 'Build C thất bại (xem lỗi ở trên). WSL cần gcc, make, libpq-dev, libssl-dev.' }

    # 3. Server ----------------------------------------------------------------------
    if (Test-ServerPort) {
        Say "Cổng $ServerPort đã có server chạy, dùng lại (script sẽ không tắt nó)."
    } else {
        Say "Khởi động server (WSL, cổng $ServerPort)"
        $wslArgs = "--cd `"$Root\server`" -e sh -c `"exec ./build/netchat-server`""
        $startedServer = Start-Process wsl.exe -ArgumentList $wslArgs -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput "$Logs\server.out.log" -RedirectStandardError "$Logs\server.log"
        Wait-Until "server ở cổng $ServerPort" 20 { Test-ServerPort }
    }

    # 4. Vite ------------------------------------------------------------------------
    if (-not (Test-Path (Join-Path $Client 'node_modules'))) {
        Say 'npm install (lần đầu)'
        Push-Location $Client; npm install; Pop-Location
    }
    if (Test-Vite) {
        Say "$ViteUrl đã có Vite chạy, dùng lại (script sẽ không tắt nó)."
    } else {
        Say "Khởi động Vite ($ViteUrl)"
        $startedVite = Start-Process cmd.exe -ArgumentList '/c', 'npm run dev -- --strictPort' `
            -WorkingDirectory $Client -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput "$Logs\vite.log" -RedirectStandardError "$Logs\vite.err.log"
        Wait-Until 'Vite' 60 { Test-Vite }
    }

    # 5. Electron --------------------------------------------------------------------
    Say "Sẵn sàng. Log: $Logs"
    if ($NoElectron) {
        Say 'Chạy với -NoElectron: nhấn Ctrl+C để dừng.'
        while ($true) { Start-Sleep -Seconds 1 }
    }
    foreach ($p in $Profiles) {
        Say "Mở cửa sổ Electron, profile '$p'"
        $electrons += Start-Process cmd.exe -ArgumentList '/c', "npm run electron:dev -- --profile=$p" `
            -WorkingDirectory $Client -WindowStyle Hidden -PassThru
    }
    Say 'Đóng hết cửa sổ Electron (hoặc Ctrl+C) để dừng.'
    $electrons | Wait-Process
}
finally {
    Say 'Dừng những gì script đã mở...'
    foreach ($e in $electrons)  { if ($e -and -not $e.HasExited) { Stop-Tree $e.Id } }
    if ($startedVite)   { Stop-Tree $startedVite.Id; Stop-Vite }
    if ($startedServer) { Stop-Server }
}
