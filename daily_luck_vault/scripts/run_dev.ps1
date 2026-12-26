# Daily Luck Vault — Windows PowerShell Dev Launcher
$ErrorActionPreference = "Stop"

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example — update MONGODB_URI and BOT_TOKEN before running in production." -ForegroundColor Yellow
}

Write-Host "Starting Daily Luck Vault FastAPI server on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
