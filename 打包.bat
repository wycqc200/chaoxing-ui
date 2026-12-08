@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo [1/3] 检查 PyInstaller ...
python -c "import PyInstaller" 2>nul
if errorlevel 1 (
    echo 未安装，正在安装 ...
    python -m pip install pyinstaller
    if errorlevel 1 goto :fail
)

echo [2/3] 打包（单文件 windowed）...
python -m PyInstaller --noconfirm --clean build_app.spec
if errorlevel 1 goto :fail

echo [3/3] 复制到桌面 ...
copy /Y "dist\学习通管理器.exe" "%USERPROFILE%\Desktop\学习通管理器.exe" >nul
if errorlevel 1 goto :fail

echo.
echo 完成：%USERPROFILE%\Desktop\学习通管理器.exe
echo 首次运行会在 exe 同目录创建「学习通管理器数据」文件夹。
pause
exit /b 0

:fail
echo.
echo 打包失败，请查看上面的输出。
pause
exit /b 1
