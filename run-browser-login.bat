@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHONUTF8=1"

if not exist ".venv\Scripts\python.exe" (
  echo 未找到 .venv。请先创建虚拟环境并安装 requirements.txt。
  exit /b 1
)

".venv\Scripts\python.exe" -m script.douyin_browser_login
pause
endlocal
