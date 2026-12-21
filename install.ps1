<#
.SYNOPSIS
    J.A.R.V.I.S. installer (Windows 10/11).
.DESCRIPTION
    The app core needs no packages. This script optionally installs the extras
    that unlock voice, automation, market data and richer search.
.EXAMPLE
    .\install.ps1                 # core only (recommended extras)
    .\install.ps1 -All            # everything, with prompts for external tools
    .\install.ps1 -Voice -Models # voice extras + pull Ollama models
#>
param(
    [switch]$All,
    [switch]$Voice,
    [switch]$Automation,
    [switch]$Market,
    [switch]$Search,
    [switch]$Models,
    [switch]$NoVenv
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Info($m) { Write-Host "[JARVIS] $m" -ForegroundColor Cyan }
function Warn($m) { Write-Host "[JARVIS] $m" -ForegroundColor Yellow }

# ---- locate python -------------------------------------------------------
$py = $null
foreach ($cand in @("py", "python")) {
    if (Get-Command $cand -ErrorAction SilentlyContinue) { $py = $cand; break }
}
if (-not $py) {
    Warn "Python was not found. Install it from https://www.python.org/downloads (check 'Add to PATH')."
    exit 1
}
Info ("Python: " + (& $py --version 2>&1))

# ---- config --------------------------------------------------------------
if (-not (Test-Path "config.json") -and (Test-Path "config.example.json")) {
    Copy-Item "config.example.json" "config.json"
    Info "Created config.json from config.example.json"
}

# ---- optional venv -------------------------------------------------------
$python = $py
if (-not $NoVenv -and -not (Test-Path ".venv")) {
    Info "Creating .venv (isolated environment)…"
    & $py -m venv .venv
}
if (-not $NoVenv -and (Test-Path ".venv\Scripts\python.exe")) {
    $python = ".venv\Scripts\python.exe"
}

& $python -m pip install --upgrade pip --quiet

function Install-Requirements([string]$file) {
    if (-not (Test-Path $file)) { return }
    Info "Installing $file (optional packages may fail on unsupported Python versions)…"
    & $python -m pip install -r $file
    if ($LASTEXITCODE -ne 0) {
        Warn "$file had errors. JARVIS core still runs without them."
    }
}

Install-Requirements "requirements.txt"
if ($All -or $Voice)      { Install-Requirements "requirements-voice.txt" }
if ($All -or $Automation) { Install-Requirements "requirements-automation.txt" }
if ($All -or $Market)     { Install-Requirements "requirements-market.txt" }
if ($All -or $Search)     { Install-Requirements "requirements-search.txt" }

# ---- ollama --------------------------------------------------------------
if (Get-Command ollama -ErrorAction SilentlyContinue) {
    Info "Ollama detected."
    if ($Models) {
        Info "Pulling qwen2.5:3b (primary) and qwen2.5:0.5b (low-memory fallback)…"
        ollama pull qwen2.5:3b
        ollama pull qwen2.5:0.5b
    } else {
        Info "To install models, run: ollama pull qwen2.5:3b   (and qwen2.5:0.5b for 8 GB RAM)"
    }
} else {
    Warn "Ollama is not installed. JARVIS still works in offline rules mode."
    Warn "Get it free at https://ollama.com, then run: ollama pull qwen2.5:3b"
}

# ---- external tools ------------------------------------------------------
if ($All) {
    if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
        $answer = Read-Host "FFmpeg is missing (media editing). Install it now with winget? [y/N]"
        if ($answer -match "^(y|yes)$") { winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements }
    }
    if (-not (Get-Command tesseract -ErrorAction SilentlyContinue)) {
        $answer = Read-Host "Tesseract OCR is missing (screen text reading). Install it now with winget? [y/N]"
        if ($answer -match "^(y|yes)$") { winget install --id UB-Mannheim.TesseractOCR -e --accept-source-agreements --accept-package-agreements }
    }
}

Info "Installation complete."
Info "Start the desktop app:  .\start_jarvis.bat"
Info "Start the CLI:          .\start_cli.bat"
Info "Run diagnostics:        $python main.py --check"
