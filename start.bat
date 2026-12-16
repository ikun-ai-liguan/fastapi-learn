@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
title FastAPI Learn - Start Server

echo ========================================
echo   FastAPI Learn 一键启动脚本
echo ========================================
echo.

rem 切到脚本所在目录
set "SCRIPT_DIR=%~dp0"
cd /d "%SCRIPT_DIR%"

rem ---- 1. 找系统 Python（只用于创建虚拟环境） ----
set "SYS_PY=python"
%SYS_PY% --version >nul 2>&1
if errorlevel 1 goto :err_python

rem ---- 2. 确定虚拟环境：优先 venv，其次 .venv / mycollenv ----
set "VENV_DIR="
for %%D in (venv .venv mycollenv) do (
    if exist "%%D\Scripts\python.exe" set "VENV_DIR=%%D"
)
if "%VENV_DIR%"=="" (
    echo [提示] 未找到已有虚拟环境，正在创建 venv ...
    call :create_venv venv
    if errorlevel 1 goto :err_venv
    set "VENV_DIR=venv"
)

set "PY=%SCRIPT_DIR%%VENV_DIR%\Scripts\python.exe"
if not exist "%PY%" goto :err_venv
echo [信息] 使用虚拟环境: %VENV_DIR%
for /f "delims=" %%v in ('"%PY%" --version 2^>^&1') do echo [信息] Python: %%v

rem ---- 3. 自动修复缺失依赖 ----
call :ensure_deps
if errorlevel 1 goto :err_deps

rem ---- 4. .env 准备 ----
if exist ".env" goto :env_ready
if exist ".env.example" (
    copy /y ".env.example" ".env" >nul
    echo [提示] 已根据 .env.example 创建 .env
) else (
    > ".env" echo ARK_API_KEY=
)
:env_ready

rem ---- 5. 读取 ARK_API_KEY ----
set "ARK_KEY="
for /f "usebackq tokens=1,* delims==" %%A in (".env") do (
    if /i "%%A"=="ARK_API_KEY" set "ARK_KEY=%%B"
)
if defined ARK_KEY set "ARK_KEY=!ARK_KEY:"=!"

if defined ARK_KEY goto :key_ready

:ask_key
echo.
echo [提示] 未检测到 ARK_API_KEY。
echo        请输入 ARK_API_KEY 后按回车；输入 skip 可跳过（使用本地规则解析）。
set "ARK_KEY="
set /p "ARK_KEY=请输入 ARK_API_KEY: "
if not "!ARK_KEY!"=="" goto :check_key
if errorlevel 1 goto :key_unavailable
echo [提示] 输入不能为空，请重新输入。
goto :ask_key

:key_unavailable
echo [提示] 当前环境无法读取键盘输入，请手动编辑 .env 填写 ARK_API_KEY。
goto :key_skipped

:check_key
set "ARK_KEY=!ARK_KEY: =!"
if /i "!ARK_KEY!"=="skip" goto :key_skipped

set "KEY_FILE=%TEMP%\fastapi_ark_key_%RANDOM%.txt"
> "%KEY_FILE%" echo %ARK_KEY%
"%PY%" -c "import pathlib; p=pathlib.Path('.env'); k=pathlib.Path(r'%KEY_FILE%').read_text(encoding='utf-8').strip(); lines=[l for l in p.read_text(encoding='utf-8-sig').splitlines() if not l.strip().startswith('ARK_API_KEY=')]; lines.append('ARK_API_KEY=' + k); p.write_text('\n'.join(lines).rstrip('\n') + '\n', encoding='utf-8')"
if errorlevel 1 (
    echo [警告] 写入 .env 失败，本次仍会使用输入的 Key
) else (
    echo [成功] 已写入 .env，下次启动无需重复输入
)
del "%KEY_FILE%" >nul 2>&1
set "ARK_API_KEY=%ARK_KEY%"
goto :start_server

:key_skipped
echo [提示] 未填写 ARK_API_KEY，将使用本地规则解析
goto :start_server

:key_ready
set "ARK_API_KEY=%ARK_KEY%"

:start_server
echo.
echo [信息] 正在启动服务...
echo [信息] 服务地址: http://localhost:8000
echo [信息] API 文档: http://localhost:8000/docs
echo.
echo 按 Ctrl+C 可停止服务
echo ========================================
echo.

"%PY%" -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
pause
exit /b 0

rem ===================== 子例程 =====================

:create_venv
set "VD=%~1"
"%SYS_PY%" -m venv "%VD%"
if exist "%VD%\Scripts\python.exe" exit /b 0
echo [提示] 常规创建失败，尝试降级创建 --without-pip
if exist "%VD%" rmdir /s /q "%VD%"
"%SYS_PY%" -m venv "%VD%" --without-pip
if errorlevel 1 exit /b 1
"%VD%\Scripts\python.exe" -m ensurepip --upgrade
if errorlevel 1 exit /b 1
if exist "%VD%\Scripts\python.exe" exit /b 0
exit /b 1

:ensure_deps
echo [信息] 检查依赖完整性...
"%PY%" -c "import fastapi, uvicorn, sqlalchemy, jinja2, jwt, passlib, bcrypt, openai, cryptography, multipart, pypdf" >nul 2>&1
if not errorlevel 1 (
    echo [成功] 依赖完整
    exit /b 0
)
echo [提示] 检测到缺失依赖，正在安装 requirements.txt ...
"%PY%" -m pip install --upgrade pip >nul 2>&1
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 exit /b 1
"%PY%" -c "import fastapi, uvicorn, sqlalchemy, jinja2, jwt, passlib, bcrypt, openai, cryptography, multipart, pypdf" >nul 2>&1
if errorlevel 1 exit /b 1
echo [成功] 依赖修复完成
exit /b 0

rem ===================== 错误分支 =====================

:err_python
echo [错误] 未检测到 Python，请先安装 Python 3.8+ 并加入 PATH
pause
exit /b 1

:err_venv
echo [错误] 虚拟环境不可用，可手动执行: %SYS_PY% -m venv venv
pause
exit /b 1

:err_deps
echo [错误] 依赖安装失败，请检查网络后重试，或手动执行: "%PY%" -m pip install -r requirements.txt
pause
exit /b 1
