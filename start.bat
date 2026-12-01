@echo off
cd /d "%~dp0"
if not exist .venv (
    python -m venv .venv
)
call .venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
if not exist .env (
    copy .env.example .env
    echo.
    echo .env faylini ochib BOT_TOKEN va ADMIN_ID ni kiriting.
    pause
    exit /b 1
)
python bot.py
pause
