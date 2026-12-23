@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" (
  echo 请先运行 setup-windows.bat 安装依赖。
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m script.requirements_check
set "STATUS=%errorlevel%"
pause
exit /b %STATUS%
