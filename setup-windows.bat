@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHONUTF8=1"

where py >nul 2>nul
if errorlevel 1 (
  echo 未找到 Python 启动器。请先安装 64 位 Python 3.11 或更高版本。
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  py -3 -m venv .venv
  if errorlevel 1 exit /b 1
)

".venv\Scripts\python.exe" -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) and sys.maxsize > 2**32 else 1)"
if errorlevel 1 (
  echo 当前环境版本过低。请使用 64 位 Python 3.11 或更高版本重新创建虚拟环境。
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 exit /b 1

".venv\Scripts\python.exe" -m script.requirements_check --install
if errorlevel 1 (
  echo.
  echo 请按上面的提示检查依赖。修复后运行 check-setup.bat。
  exit /b 1
)
echo 依赖安装完成。双击 run-web.bat，保持窗口开启。
endlocal
