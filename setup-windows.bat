@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHONUTF8=1"

where py >nul 2>nul
if errorlevel 1 (
  echo 未找到 Python 启动器。请先安装 Python 3.10 或更高版本。
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  py -3 -m venv .venv
  if errorlevel 1 exit /b 1
)

".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 exit /b 1

where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo.
  echo 未找到 FFmpeg。请执行：winget install --id Gyan.FFmpeg -e
) else (
  echo.
  echo 依赖安装完成。首次使用请运行 run-browser-login.bat。
)
endlocal
