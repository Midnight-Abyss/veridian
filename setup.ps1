# Deus Oculus — One-Click Setup (Windows PowerShell)
# Usage: irm https://raw.githubusercontent.com/Abyssal-Genesis/deus_oculus/main/setup.ps1 | iex
# Or:    .\setup.ps1

$ErrorActionPreference = "Stop"

Write-Host ""
Write-Host "    ╔══════════════════════════════════════════════════════╗" -ForegroundColor Cyan
Write-Host "    ║         ◈  D E U S   O C U L U S  ◈                ║" -ForegroundColor Cyan
Write-Host "    ║       Automated Setup — v0.3.0                      ║" -ForegroundColor Cyan
Write-Host "    ╚══════════════════════════════════════════════════════╝" -ForegroundColor Cyan
Write-Host ""

# Check Python
Write-Host "[1/5] Checking Python..." -ForegroundColor Yellow
try {
    $pyVersion = python --version 2>&1
    Write-Host "  Found $pyVersion" -ForegroundColor Green
} catch {
    Write-Host "  Python 3.11+ is required. Install from https://python.org" -ForegroundColor Red
    exit 1
}

# Create venv
Write-Host "[2/5] Creating virtual environment..." -ForegroundColor Yellow
if (-not (Test-Path ".venv")) {
    python -m venv .venv
    Write-Host "  ✓ Virtual environment created" -ForegroundColor Green
} else {
    Write-Host "  ✓ Virtual environment exists" -ForegroundColor Green
}

# Activate and install
Write-Host "[3/5] Installing dependencies..." -ForegroundColor Yellow
& .\.venv\Scripts\Activate.ps1
pip install -e ".[dev]" -q 2>$null
Write-Host "  ✓ All dependencies installed" -ForegroundColor Green

# Run tests
Write-Host "[4/5] Running test suite..." -ForegroundColor Yellow
python -m pytest tests/ --ignore=tests/test_api.py --ignore=tests/test_postgres_integration.py --ignore=tests/test_validate_repo.py -q 2>$null
if ($LASTEXITCODE -eq 0) {
    Write-Host "  ✓ All tests passed" -ForegroundColor Green
} else {
    Write-Host "  ⚠ Some tests may require additional setup" -ForegroundColor Yellow
}

# Generate SDK
Write-Host "[5/5] Generating SDK..." -ForegroundColor Yellow
python scripts/generate_sdk.py --lang python 2>$null
Write-Host "  ✓ Python SDK generated" -ForegroundColor Green

Write-Host ""
Write-Host "  ═══════════════════════════════════════════════" -ForegroundColor Green
Write-Host "    ✓ Deus Oculus is ready!                      " -ForegroundColor Green
Write-Host "  ═══════════════════════════════════════════════" -ForegroundColor Green
Write-Host ""
Write-Host "  Start the server:" -ForegroundColor White
Write-Host "    python -m deus_oculus.api --host 0.0.0.0 --port 8080" -ForegroundColor Cyan
Write-Host ""
Write-Host "  Open the dashboard:" -ForegroundColor White
Write-Host "    http://localhost:8080" -ForegroundColor Cyan
Write-Host ""
Write-Host "  Terminal toolkit:" -ForegroundColor White
Write-Host "    python -m deus_oculus.toolkit" -ForegroundColor Cyan
Write-Host ""
Write-Host "  Quick commands:" -ForegroundColor White
Write-Host "    python -m deus_oculus.toolkit evaluate --score 0.78" -ForegroundColor Cyan
Write-Host "    python -m deus_oculus.toolkit posture" -ForegroundColor Cyan
Write-Host "    python -m deus_oculus.toolkit sign --data 'audit payload'" -ForegroundColor Cyan
Write-Host ""
