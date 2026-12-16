@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "CODE=%LOCALAPPDATA%\Programs\Microsoft VS Code\bin\code.cmd"
if not exist "%CODE%" set "CODE=code"
echo Устанавливаю расширение Python для VS Code ...
call "%CODE%" --install-extension ms-python.python
call "%CODE%" --install-extension ms-python.debugpy
echo Открываю проект в VS Code ...
call "%CODE%" "%~dp0."
