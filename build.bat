@echo off
chcp 65001 >nul
cd /d %~dp0

echo ==========================================
echo   打包豆瓣热映桌面版
echo ==========================================
echo.

echo [1/3] 安装依赖...
python -m pip install -r requirements.txt
if errorlevel 1 goto fail

echo.
echo [2/3] 安装打包工具...
python -m pip install pyinstaller
if errorlevel 1 goto fail

echo.
echo [3/3] 开始打包（第一次会慢一点，耐心等）...
python -m PyInstaller --noconfirm --clean --onefile --windowed --name DoubanHot src\main.py
if errorlevel 1 goto fail

echo.
echo 打包完成，exe 在 dist\DoubanHot.exe
echo.
pause
exit /b 0

:fail
echo.
echo 出错了，看看上面的提示。多半是没装 Python，或者 pip 下载不到包。
pause
exit /b 1
