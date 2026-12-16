@echo off
chcp 65001 >nul
cd /d "%~dp0"
where git >nul 2>nul
if errorlevel 1 (
  echo Git не найден. Установите его: https://git-scm.com/download/win и запустите этот файл снова.
  pause
  exit /b
)
if not exist .gitignore (
  echo .venv/>.gitignore
  echo __pycache__/>>.gitignore
  echo results_run/>>.gitignore
  echo *.pyc>>.gitignore
)
git init -b main
git config core.quotepath false
git config user.name "esemking01"
git config user.email "esemking01@users.noreply.github.com"
git remote add origin https://github.com/esemking01/nir7-dedup.git 2>nul
echo Загружаю историю с GitHub ...
git fetch origin
git reset origin/main
rem файлы, которые есть на GitHub, но не были скопированы в эту папку, восстанавливаем
for /f "delims=" %%f in ('git ls-files --deleted') do git checkout -- "%%f"
echo.
echo Готово. Изменения по сравнению с GitHub:
git status --short
pause
