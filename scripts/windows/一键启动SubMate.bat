@echo off
chcp 65001 >nul 2>nul
setlocal
title SubMate 一键启动

rem ============================================================
rem  SubMate 一键启动（Windows 双击运行）
rem  用法：把本文件和「启动说明.txt」放到与 run.py 同一目录后双击。
rem  不会安装系统级 Python，只在当前目录的 .venv 里装依赖。
rem ============================================================

rem 始终以脚本所在目录为工作目录（不写死任何盘符）
cd /d "%~dp0"

if not exist "%~dp0run.py" (
    echo [错误] 当前目录下没有 run.py：
    echo         %~dp0
    echo 请把「一键启动SubMate.bat」和「启动说明.txt」一起放到 SubMate 源码目录，
    echo 也就是能看到 run.py 的那一层目录。
    echo.
    pause
    exit /b 1
)

rem ---------- 1. 找 Python 3 解释器：先用 py -3，再用 python ----------
set "PY="
py -3 -c "import sys" >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
    python -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PY=python"
)

if not defined PY (
    echo [错误] 没有检测到可用的 Python 3。
    echo.
    echo 请先安装 Python 3.9 或更高版本：
    echo     https://www.python.org/downloads/
    echo 安装第一步请务必勾选 “Add Python to PATH”，装好后重新双击本文件。
    echo 本脚本不会自动下载或安装系统级 Python。
    echo.
    pause
    exit /b 1
)

echo [环境] 使用 Python 解释器：%PY%
echo.

rem ---------- 2. 准备虚拟环境 .venv ----------
set "VENV_DIR=%~dp0.venv"
set "VENV_PY=%~dp0.venv\Scripts\python.exe"

if not exist "%VENV_PY%" (
    echo [1/3] 首次运行：正在创建虚拟环境 .venv ...
    %PY% -m venv "%VENV_DIR%"
    if errorlevel 1 goto :venv_fail
)

if not exist "%VENV_PY%" goto :venv_fail

rem ---------- 3. 安装依赖 ----------
echo [2/3] 检查并安装依赖 requirements.txt（首次需要联网，请耐心等待）...
set "PIP_DISABLE_PIP_VERSION_CHECK=1"
"%VENV_PY%" -m pip install -r "%~dp0requirements.txt" --disable-pip-version-check
if errorlevel 1 goto :pip_fail

rem ---------- 4. 检查模型，缺模型则进入演示模式 ----------
echo [3/3] 检查转写模型 ...
if not exist "%~dp0models\base.en\model.bin" (
    set "SUBMATE_ENGINE=fake"
    echo.
    echo [提示] 未找到 models\base.en\model.bin
    echo [提示] 当前为演示模式，未加载真实模型：转写结果来自内置假引擎，
    echo        界面功能可以正常试用，但不是真实语音识别。
    echo [提示] 把真实模型放到 models\base.en\ 之后重新双击即可恢复真实转写。
    echo.
) else (
    echo [环境] 已找到模型 models\base.en
)

rem ---------- 5. 启动 ----------
echo [启动] 正在启动 SubMate 本地服务，稍后会自动打开浏览器...
echo        端口每次可能不同，以本窗口打印的地址为准；关闭本窗口即退出。
echo.
"%VENV_PY%" "%~dp0run.py"
set "RC=%errorlevel%"
if not "%RC%"=="0" goto :run_fail

echo.
echo SubMate 已退出。
endlocal
exit /b 0

:run_fail
echo.
echo [错误] SubMate 运行出错（退出码 %RC%）。
echo 请把上面的报错信息完整复制给开发者。
echo.
pause
endlocal
exit /b %RC%

:venv_fail
echo.
echo [错误] 创建虚拟环境 .venv 失败。
echo 常见原因：Python 安装不完整，或当前目录没有写入权限。
echo 可手动执行：%PY% -m venv "%~dp0.venv"
echo.
pause
exit /b 1

:pip_fail
echo.
echo [错误] 依赖安装失败（requirements.txt）。
echo 请检查网络后重试；公司网络可能需要设置代理。
echo 手动重试命令：
echo   "%~dp0.venv\Scripts\python.exe" -m pip install -r "%~dp0requirements.txt"
echo.
pause
exit /b 1
