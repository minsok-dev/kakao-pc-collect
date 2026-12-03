# [변경사유]: 로컬 retention — kakao-import cleanup 호출 (삭제 로직은 import SSOT)
# Windows 작업 스케줄러 예: 매일 03:30
# KAKAO_CLEANUP_APPLY=1 일 때만 --apply

$ErrorActionPreference = "Stop"
$CollectRoot = Split-Path -Parent $PSScriptRoot
$ImportRoot = Join-Path (Split-Path -Parent $CollectRoot) "kakao-import-local"

if (-not (Test-Path $ImportRoot)) {
    Write-Error "kakao-import-local not found: $ImportRoot"
}

# collect .env 에 KAKAO_CLEANUP_APPLY / DOWNLOAD_DIR 등이 있을 수 있음
$CollectEnv = Join-Path $CollectRoot ".env"
$ImportEnv = Join-Path $ImportRoot ".env"

function Get-EnvFlag([string]$Path, [string]$Key) {
    if (-not (Test-Path $Path)) { return $false }
    $line = Get-Content $Path -ErrorAction SilentlyContinue | Where-Object { $_ -match "^\s*$Key\s*=" } | Select-Object -First 1
    if (-not $line) { return $false }
    $val = ($line -split "=", 2)[1].Trim().Trim('"').Trim("'")
    return @("1", "true", "yes", "on") -contains $val.ToLowerInvariant()
}

$apply = (Get-EnvFlag $ImportEnv "KAKAO_CLEANUP_APPLY") -or (Get-EnvFlag $CollectEnv "KAKAO_CLEANUP_APPLY")

$venvPy = Join-Path $ImportRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    $venvPy = "python"
}

$cliArgs = @("-m", "kakao_import", "cleanup")
if ($apply) {
    $cliArgs += "--apply"
    Write-Host "cleanup APPLY on"
} else {
    Write-Host "cleanup dry-run (set KAKAO_CLEANUP_APPLY=1 to delete)"
}

Push-Location $ImportRoot
try {
    & $venvPy @cliArgs
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }
} finally {
    Pop-Location
}
