@echo off
chcp 65001 >nul
cd /d "%~dp0"
where pythonw >nul 2>nul
if not errorlevel 1 goto run_pythonw
where pyw >nul 2>nul
if not errorlevel 1 goto run_pyw
echo Python 3.10 이상이 필요합니다. https://www.python.org/downloads/ 에서 설치하세요.
echo (설치할 때 "Add python.exe to PATH"를 체크하면 편합니다)
pause
exit /b 1
:run_pythonw
start "" pythonw -m ontroller_mapper
exit /b 0
:run_pyw
start "" pyw -3 -m ontroller_mapper
exit /b 0
