@echo off
title J.A.R.V.I.S. CLI
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" main.py --cli %*
) else (
    py main.py --cli %*
)
pause
