# SmartBuildLK local dev launcher: starts FastAPI (port 8000) and Vite React UI (port 5173).
# Run from the project root in Windows PowerShell: .\start_dev.ps1

$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$UvicornExe = Join-Path $RootDir ".venv\Scripts\uvicorn.exe"
$FrontendDir = Join-Path $RootDir "frontend"

# Ensure Node.js is on PATH even if installed after the current terminal opened
if (Test-Path "C:\Program Files\nodejs") {
    $env:Path = "C:\Program Files\nodejs;" + $env:Path
}

if (-not (Test-Path $UvicornExe)) {
    throw "FastAPI uvicorn executable not found at $UvicornExe. Activate/install .venv first."
}
if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
    Write-Host "Installing frontend dependencies..." -ForegroundColor Cyan
    Push-Location $FrontendDir
    try {
        & npm.cmd install
    } finally {
        Pop-Location
    }
}

Write-Host "Starting SmartBuildLK FastAPI backend on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
$ApiProc = Start-Process -FilePath $UvicornExe `
    -ArgumentList "api.main:app", "--reload", "--host", "127.0.0.1", "--port", "8000" `
    -WorkingDirectory $RootDir `
    -PassThru

try {
    Write-Host "Starting SmartBuildLK React (Vite) frontend on http://localhost:5173 ..." -ForegroundColor Cyan
    Write-Host "Press Ctrl+C to stop both servers." -ForegroundColor Yellow
    Push-Location $FrontendDir
    try {
        & npm.cmd run dev
    } finally {
        Pop-Location
    }
} finally {
    if ($ApiProc -and -not $ApiProc.HasExited) {
        Write-Host "Stopping FastAPI backend (PID $($ApiProc.Id))..." -ForegroundColor Yellow
        Stop-Process -Id $ApiProc.Id -Force -ErrorAction SilentlyContinue
    }
}
