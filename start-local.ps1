# Zero-Docker local launcher for Windows PowerShell
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$PythonExe = "C:\Users\HIMANSHU MEENA\AppData\Local\Programs\Python\Python313\python.exe"
if (-not (Test-Path $PythonExe)) {
    $PythonExe = "python"
}

Write-Host "Starting SupplyChainX Backend on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
Start-Process -FilePath $PythonExe `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000", "--reload" `
    -WorkingDirectory (Join-Path $Root "backend")

Write-Host "Starting SupplyChainX Dashboard on http://localhost:5173 ..." -ForegroundColor Green
Start-Process -FilePath "npm.cmd" `
    -ArgumentList "run", "dev" `
    -WorkingDirectory (Join-Path $Root "frontend")

Write-Host ""
Write-Host "Ready!" -ForegroundColor Yellow
Write-Host "  Dashboard : http://localhost:5173"
Write-Host "  API Docs  : http://127.0.0.1:8000/docs"
Write-Host "  Metrics   : http://127.0.0.1:8000/metrics"
