@echo off
chcp 65001 >nul 2>nul
setlocal
title SubMate 自动查找并启动

rem ============================================================
rem  SubMate 自动查找并启动
rem  放在任何位置（下载文件夹、桌面）都能双击运行：
rem    1) 依次在 D:\、下载、桌面、文档 里递归找 run.py（同目录需有 requirements.txt）
rem    2) 找到后建 .venv、装依赖、检查模型并启动 run.py
rem    3) 找不到就找 SubMate*.zip，提示先解压
rem  不写死除搜索根目录以外的任何路径假设。
rem ============================================================

set "SUBMATE_DIR="
set "ZIP_COUNT=0"

echo ============================================================
echo   SubMate 自动查找并启动
echo ============================================================
echo.
echo 正在查找，可能需要几十秒（硬盘文件多时会更久），请不要关闭窗口...
echo.

call :search "D:\"
if defined SUBMATE_DIR goto :start_app

call :search "%USERPROFILE%\Downloads\"
if defined SUBMATE_DIR goto :start_app

call :search "%USERPROFILE%\Desktop\"
if defined SUBMATE_DIR goto :start_app

call :search "%USERPROFILE%\Documents\"
if defined SUBMATE_DIR goto :start_app

goto :not_found

rem ============================================================
rem  启动流程
rem ============================================================
:start_app
echo.
echo [找到] 入口文件：
echo        "%SUBMATE_DIR%run.py"
echo        所在目录：
echo        "%SUBMATE_DIR%"
echo.
cd /d "%SUBMATE_DIR%"
if errorlevel 1 goto :cd_fail
if not exist "%SUBMATE_DIR%run.py" goto :cd_fail

rem ---------- 找 Python 3：先 py -3，再 python ----------
set "PY="
py -3 -c "import sys" >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
    python -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PY=python"
)
if not defined PY goto :nopython

echo [环境] 使用 Python 解释器：%PY%
echo.

rem ---------- 准备虚拟环境 ----------
set "VENV_DIR=%SUBMATE_DIR%.venv"
set "VENV_PY=%SUBMATE_DIR%.venv\Scripts\python.exe"

if exist "%VENV_PY%" goto :deps

echo [1/3] 首次运行：正在创建虚拟环境 .venv ...
%PY% -m venv "%VENV_DIR%"
if errorlevel 1 goto :venv_fail
if not exist "%VENV_PY%" goto :venv_fail

rem ---------- 安装依赖 ----------
:deps
echo [2/3] 检查并安装依赖 requirements.txt（首次需要联网，请耐心等待）...
set "PIP_DISABLE_PIP_VERSION_CHECK=1"
"%VENV_PY%" -m pip install -r "%SUBMATE_DIR%requirements.txt" --disable-pip-version-check
if errorlevel 1 goto :pip_fail

rem ---------- 检查模型 ----------
echo [3/3] 检查转写模型 ...
set "MODEL_BIN=%SUBMATE_DIR%models\base.en\model.bin"
if exist "%MODEL_BIN%" goto :model_ok

set "SUBMATE_ENGINE=fake"
echo.
echo [提示] 未找到 models\base.en\model.bin
echo [提示] 当前为演示模式，未加载真实模型：转写结果来自内置假引擎，
echo        界面功能可以正常试用，但不是真实语音识别。
echo [提示] 把真实模型放到 "%SUBMATE_DIR%models\base.en\" 后重新双击即可恢复真实转写。
echo.
goto :launch

:model_ok
echo [环境] 已找到模型 models\base.en

rem ---------- 启动 ----------
:launch
echo [启动] 正在启动 SubMate 本地服务，稍后会自动打开浏览器...
echo        端口每次可能不同，以本窗口打印的地址为准；关闭本窗口即退出。
echo.
"%VENV_PY%" "%SUBMATE_DIR%run.py"
set "RC=%errorlevel%"
if not "%RC%"=="0" goto :run_fail

echo.
echo SubMate 已退出。
endlocal
exit /b 0

rem ============================================================
rem  失败处理
rem ============================================================
:cd_fail
echo.
echo [错误] 无法进入或找不到目录：
echo        "%SUBMATE_DIR%"
echo 可能被移动、删除，或没有访问权限。
echo.
pause
exit /b 1

:nopython
echo [错误] 没有检测到可用的 Python 3。
echo.
echo 请先安装 Python 3.9 或更高版本：
echo     https://www.python.org/downloads/
echo 安装第一步请务必勾选 “Add Python to PATH”，装好后重新双击本文件。
echo 本脚本不会自动下载或安装系统级 Python。
echo.
pause
exit /b 1

:venv_fail
echo.
echo [错误] 创建虚拟环境 .venv 失败。
echo 常见原因：Python 安装不完整，或该目录没有写入权限。
echo 可手动执行：%PY% -m venv "%VENV_DIR%"
echo.
pause
exit /b 1

:pip_fail
echo.
echo [错误] 依赖安装失败（requirements.txt）。
echo 请检查网络后重试；公司网络可能需要设置代理。
echo 手动重试命令：
echo   "%VENV_PY%" -m pip install -r "%SUBMATE_DIR%requirements.txt"
echo.
pause
exit /b 1

:run_fail
echo.
echo [错误] SubMate 运行出错（退出码 %RC%）。
echo 请把上面的报错信息完整复制给开发者。
echo.
pause
endlocal
exit /b %RC%

rem ============================================================
rem  没找到 run.py：再找压缩包
rem ============================================================
:not_found
echo.
echo [未找到] 下面的位置都没有找到「run.py + requirements.txt」同级存在的目录：
echo     D:\
echo     %USERPROFILE%\Downloads
echo     %USERPROFILE%\Desktop
echo     %USERPROFILE%\Documents
echo.
echo 继续查找有没有 SubMate*.zip 压缩包...
echo.
call :search_zip "D:\"
call :search_zip "%USERPROFILE%\Downloads\"
call :search_zip "%USERPROFILE%\Desktop\"
call :search_zip "%USERPROFILE%\Documents\"

echo.
if not "%ZIP_COUNT%"=="0" goto :zip_hint

echo [提示] 也没有找到 SubMate*.zip 压缩包。
echo 请把 SubMate 文件夹的完整路径发给我（例如 D:\soft\SubMate），
echo 我会按你的路径单独做一个启动文件。
echo.
pause
exit /b 1

:zip_hint
echo 上面找到的压缩包还不能直接运行。
echo 请右键解压（不要直接在压缩包里双击），解压后把本 bat 再双击一次。
echo.
pause
exit /b 1

rem ============================================================
rem  子过程：递归查找
rem ============================================================
:search
if not exist "%~1" exit /b
echo   正在搜索 "%~1"
for /f "delims=" %%F in ('dir /s /b "%~1run.py" 2^>nul') do (
    if exist "%%~dpFrequirements.txt" (
        set "SUBMATE_DIR=%%~dpF"
        exit /b
    )
)
exit /b

:search_zip
if not exist "%~1" exit /b
for /f "delims=" %%Z in ('dir /s /b "%~1SubMate*.zip" 2^>nul') do (
    echo   [压缩包] "%%Z"
    set /a ZIP_COUNT+=1
)
exit /b
