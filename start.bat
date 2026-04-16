@echo off
chcp 65001 >nul
title AlmaHomeAI Bot

echo.
echo  ================================
echo    AlmaHomeAI Bot - Запуск...
echo  ================================
echo.

cd /d "%~dp0"

if not exist "venv\" (
    echo Создаю виртуальное окружение...
    python -m venv venv
    echo Устанавливаю зависимости...
    call venv\Scripts\activate.bat
    pip install --upgrade pip
    pip install -r requirements.txt
    echo.
)

call venv\Scripts\activate.bat
python bot\main.py
pause
