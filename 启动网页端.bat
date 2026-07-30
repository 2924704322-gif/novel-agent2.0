@echo off
chcp 936 >nul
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

rem 新版前端是 Nuxt 工程，需要 Node.js（npm）
where npm >nul 2>nul
if errorlevel 1 (
    echo [错误] 找不到 npm，请先安装 Node.js（https://nodejs.org）。
    pause
    exit /b 1
)

echo ==========================================
echo        小说审阅系统 一键启动
echo ==========================================
echo.

rem 询问要打开哪本书，直接回车则用默认书 demo-web
set /p NOVEL=请输入书的代号（直接回车默认 demo-web）: 
if "%NOVEL%"=="" set NOVEL=demo-web

echo.
echo 正在启动，书目：%NOVEL%
echo   后端 FastAPI : http://127.0.0.1:8000 （单独的最小化窗口）
echo   前端 Nuxt    : http://localhost:3000 （本窗口，浏览器稍后自动打开）
echo 想关闭服务时：关掉本窗口和「小说后端服务」窗口即可。
echo.

rem 若端口 8000/3000 被上次残留的旧服务占用，先自动清理，避免端口冲突报错
powershell -NoProfile -Command "$c = Get-NetTCPConnection -LocalPort 8000,3000 -State Listen -ErrorAction SilentlyContinue; if ($c) { $c | Select-Object -ExpandProperty OwningProcess -Unique | ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }; Start-Sleep -Seconds 1; Write-Host '检测到旧服务占用端口 8000/3000，已自动关闭。' }"

rem 首次运行时自动安装前端依赖（走国内镜像，几分钟，只需一次）
if not exist "frontend\node_modules" (
    echo 首次运行：正在安装前端依赖（约 1-3 分钟，仅需一次）...
    pushd frontend
    call npm install --registry=https://registry.npmmirror.com
    popd
    if errorlevel 1 (
        echo [错误] 前端依赖安装失败，请检查网络后重试。
        pause
        exit /b 1
    )
)

rem 后端放到单独的最小化窗口里跑
start "小说后端服务" /min cmd /c ""%PYTHON%" -m src.web.server --novel-id %NOVEL% --port 8000"

rem 延迟 8 秒后自动打开浏览器（等前端编译启动完成）
start "" /min cmd /c "timeout /t 8 >nul & start http://localhost:3000"

rem 前端在本窗口前台跑，关掉本窗口即停止前端
set NUXT_TELEMETRY_DISABLED=1
cd frontend
call npm run dev

echo.
echo 前端已停止。后端如仍在跑，请关闭「小说后端服务」窗口。
echo 如果上方出现红色报错，请把报错内容截图/复制求助。
pause
