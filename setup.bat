@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Создаю виртуальное окружение .venv ...
py -3.13 -m venv .venv || python -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
echo.
echo Готово. Теперь можно запускать demo.bat и experiment.bat
pause
