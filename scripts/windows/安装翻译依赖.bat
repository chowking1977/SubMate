@echo off
chcp 65001 >nul 2>nul
setlocal
title SubMate 安装离线翻译依赖

rem ============================================================
rem  安装 requirements-extra.txt（ctranslate2 / sentencepiece /
rem  huggingface_hub / transformers / torch）
rem  放在与 run.py 同级目录双击；会先说明体积，确认后才安装。
rem ============================================================

cd /d "%~dp0"

echo ============================================================
echo   SubMate 离线翻译 - 安装依赖
echo ============================================================
echo.
echo 本操作会安装以下包：
echo   ctranslate2 / sentencepiece / huggingface_hub   约 60 MB
echo   transformers                                    约 100 MB
echo   torch（转换模型用，CPU 版）                     约 2 GB 以上
echo.
echo 合计约占 2-3 GB 磁盘，需要联网下载，耗时取决于网速。
echo 只想离线拷贝现成模型、不想装 torch 的话，按 N 退出即可。
echo.
set "ANSWER="
set /p "ANSWER=确认安装请输入 Y 再回车，其它键退出： "
if /i not "%ANSWER%"=="Y" (
    echo 已取消，没有安装任何东西。
    echo.
    pause
    exit /b 0
)

if not exist "%~dp0run.py" (
    echo [错误] 当前目录没有 run.py：%~dp0
    echo 请把本文件放到 SubMate 文件夹（与 run.py 同级）后再双击。
    echo.
    pause
    exit /b 1
)

set "VENV_PY=%~dp0.venv\Scripts\python.exe"
if not exist "%VENV_PY%" (
    echo [提示] 还没有 .venv，先双击「一键启动SubMate.bat」完成一次初始化。
    echo.
    pause
    exit /b 1
)
if not exist "%~dp0requirements-extra.txt" (
    echo [错误] 没找到 requirements-extra.txt，请确认代码完整。
    echo.
    pause
    exit /b 1
)

echo.
echo [1/2] 升级 pip ...
"%VENV_PY%" -m pip install --upgrade pip
if errorlevel 1 (
    echo [错误] pip 升级失败，请检查网络或代理后重试。
    echo.
    pause
    exit /b 1
)

echo.
echo [2/2] 安装 requirements-extra.txt（大包，请耐心等待）...
"%VENV_PY%" -m pip install -r "%~dp0requirements-extra.txt"
if errorlevel 1 (
    echo.
    echo [错误] 依赖安装失败。可重试，或只装转换所需的最小集合：
    echo        "%VENV_PY%" -m pip install ctranslate2 sentencepiece huggingface_hub
    echo        只做推理不转换模型的话，可以不装 torch / transformers。
    echo.
    pause
    exit /b 1
)

echo.
echo 安装完成。可以回到应用设置页点「准备英到中模型」或「准备中到英模型」。
echo 也可以双击「检查本地翻译.bat」确认依赖与模型状态。
echo.
pause
endlocal
exit /b 0
