@echo off
chcp 65001 >nul
cd /d "%~dp0backend"
echo ==========================================
echo  LocalAI Recruit - Starting service
echo ==========================================
echo.
echo Checking Ollama...
curl -s http://127.0.0.1:11434/api/tags >nul 2>&1
if errorlevel 1 (
  echo [WARN] Ollama not responding. Resume import/LLM features unavailable.
  echo         Please start Ollama first if you need AI features.
) else (
  echo [OK] Ollama is running.
)
echo.
echo Starting backend at http://127.0.0.1:8000
echo Press Ctrl+C to stop.
echo.
python run.py
pause
