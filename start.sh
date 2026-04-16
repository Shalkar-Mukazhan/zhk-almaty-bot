#!/bin/bash
# AlmaHomeAI Bot — запуск на macOS / Linux

cd "$(dirname "$0")"

echo ""
echo " ================================"
echo "   AlmaHomeAI Bot - Запуск..."
echo " ================================"
echo ""

# Создаём venv если его ещё нет
if [ ! -d "venv" ]; then
    echo "Создаю виртуальное окружение..."
    python3 -m venv venv
    echo "Устанавливаю зависимости..."
    source venv/bin/activate
    pip install --upgrade pip
    pip install -r requirements.txt
    echo ""
fi

source venv/bin/activate
python3 bot/main.py
