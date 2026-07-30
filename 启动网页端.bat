@echo off
chcp 65001 >nul
title 小说审阅系统 - 网页端
cd /d "%~dp0"

rem 项目依赖安装在 conda 环境 langchain1.2 中，直接用该环境的 Python
set PYTHON=C:\Users\user\.conda\envs\langchain1.2\python.exe
if not exist "%PYTHON%" (
    echo [错误] 找不到 Python 环境：%PYTHON%
    echo 请确认 conda 环境 langchain1.2 是否还在。
    pause
    exit /b 1
)

echo ==========================================
echo        📖 小说审阅系统 一键启动
echo ==========================================
echo.

rem 询问要打开哪本书，直接回车则用默认书 demo-web
set /p NOVEL=请输入书的代号（直接回车默认 demo-web）: 
if "%NOVEL%"=="" set NOVEL=demo-web

echo.
echo 正在启动网页服务，书目：%NOVEL%
echo 启动成功后浏览器会自动打开 http://127.0.0.1:8000
echo 想关闭服务时，直接关掉本窗口，或按 Ctrl+C
echo.

rem 若端口 8000 被上次残留的旧服务占用，先自动清理，避免 10048 端口冲突报错
powershell -NoProfile -Command "$c = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue; if ($c) { $c | Select-Object -ExpandProperty OwningProcess -Unique | ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }; Start-Sleep -Seconds 1; Write-Host '检测到旧服务占用端口 8000，已自动关闭。' }"

rem 延迟 3 秒后自动打开浏览器（等服务先启动起来）
start "" /min cmd /c "timeout /t 3 >nul & start http://127.0.0.1:8000"

"%PYTHON%" -m src.web.server --novel-id %NOVEL% --port 8000

echo.
echo 服务已停止。如果上方出现红色报错，请把报错内容截图/复制求助。
pause
