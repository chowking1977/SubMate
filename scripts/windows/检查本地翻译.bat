@echo off
chcp 65001 >nul 2>nul
setlocal
title SubMate 本地翻译自检（只检查，不下载）

rem ============================================================
rem  SubMate 本地离线翻译 - 环境自检
rem  放在与 run.py 同一目录，双击即可。
rem  只读检查：不下载模型、不联网、不修改任何文件。
rem ============================================================

cd /d "%~dp0"

echo ============================================================
echo   SubMate 本地离线翻译 - 环境自检
echo   只做检查：不下载模型、不联网、不改文件
echo ============================================================
echo.

if not exist "%~dp0run.py" (
    echo [错误] 没有在下面这个目录找到 run.py：
    echo        %~dp0
    echo 请把本文件放到 SubMate 文件夹（与 run.py 同级）后再双击。
    echo.
    pause
    exit /b 1
)

set "VENV_PY=%~dp0.venv\Scripts\python.exe"
if not exist "%VENV_PY%" (
    echo [提示] 还没有虚拟环境 .venv
    echo 请先双击「一键启动SubMate.bat」完成一次初始化，再双击本文件。
    echo.
    pause
    exit /b 1
)

echo [信息] 解释器：%VENV_PY%
"%VENV_PY%" -V
echo.
echo 正在计算模型文件 SHA256，大文件可能要十几秒，请稍等...
echo.

set "CHK=%TEMP%\submate_opus_check.py"
>>"%CHK%" echo import sys, os, json, hashlib, sqlite3
>>"%CHK%" echo root = sys.argv[1]
>>"%CHK%" echo problems = []
>>"%CHK%" echo def say(tag, msg):
>>"%CHK%" echo     print("  [" + str(tag) + "] " + str(msg))
>>"%CHK%" echo def sha256_of(path):
>>"%CHK%" echo     d = hashlib.sha256()
>>"%CHK%" echo     fh = open(path, "rb")
>>"%CHK%" echo     while True:
>>"%CHK%" echo         chunk = fh.read(1048576)
>>"%CHK%" echo         if not chunk:
>>"%CHK%" echo             break
>>"%CHK%" echo         d.update(chunk)
>>"%CHK%" echo     fh.close()
>>"%CHK%" echo     return d.hexdigest()
>>"%CHK%" echo say("SubMate 目录", root)
>>"%CHK%" echo say("Python 版本", sys.version.split()[0])
>>"%CHK%" echo for name in ("ctranslate2", "sentencepiece", "huggingface_hub", "transformers", "torch"):
>>"%CHK%" echo     try:
>>"%CHK%" echo         mod = __import__(name)
>>"%CHK%" echo         say("OK", name + " 已安装，版本 " + str(getattr(mod, "__version__", "未知")))
>>"%CHK%" echo     except Exception:
>>"%CHK%" echo         say("缺失", name + " 未安装")
>>"%CHK%" echo         problems.append(name + " 未安装，请双击「安装翻译依赖.bat」")
>>"%CHK%" echo print("")
>>"%CHK%" echo print("== 离线翻译模型（两个方向）==")
>>"%CHK%" echo DIRS = ("en-zh", "opus-mt-en-zh-ct2", "opus-mt-en-zh.sha256.json"), ("zh-en", "opus-mt-zh-en-ct2", "opus-mt-zh-en.sha256.json")
>>"%CHK%" echo for direction, folder, manifest in DIRS:
>>"%CHK%" echo     mdir = os.path.join(root, "models", folder)
>>"%CHK%" echo     say("模型目录 " + direction, mdir)
>>"%CHK%" echo     if not os.path.isdir(mdir):
>>"%CHK%" echo         say("缺失", direction + " 模型目录不存在")
>>"%CHK%" echo         problems.append(direction + " 模型目录不存在：" + mdir)
>>"%CHK%" echo         continue
>>"%CHK%" echo     for f in ("model.bin", "config.json", "shared_vocabulary.json", "source.spm", "target.spm"):
>>"%CHK%" echo         p = os.path.join(mdir, f)
>>"%CHK%" echo         if os.path.isfile(p):
>>"%CHK%" echo             say("OK", direction + " " + f + " " + str(round(os.path.getsize(p) / 1048576.0, 1)) + " MB")
>>"%CHK%" echo         else:
>>"%CHK%" echo             say("缺失", direction + " 缺少 " + f)
>>"%CHK%" echo             problems.append(direction + " 缺少模型文件 " + f)
>>"%CHK%" echo     mf = os.path.join(mdir, manifest)
>>"%CHK%" echo     if os.path.isfile(mf):
>>"%CHK%" echo         data = {}
>>"%CHK%" echo         try:
>>"%CHK%" echo             data = json.load(open(mf, encoding="utf-8"))
>>"%CHK%" echo         except Exception:
>>"%CHK%" echo             say("提示", direction + " 哈希清单无法解析，已跳过")
>>"%CHK%" echo         bad = 0
>>"%CHK%" echo         for name in sorted(data.keys()):
>>"%CHK%" echo             p = os.path.join(mdir, name)
>>"%CHK%" echo             if not os.path.isfile(p):
>>"%CHK%" echo                 continue
>>"%CHK%" echo             if sha256_of(p) != data[name]:
>>"%CHK%" echo                 bad = bad + 1
>>"%CHK%" echo                 say("不匹配", direction + " " + name)
>>"%CHK%" echo         if bad == 0:
>>"%CHK%" echo             say("OK", direction + " SHA256 全部匹配")
>>"%CHK%" echo         else:
>>"%CHK%" echo             problems.append(direction + " 有 " + str(bad) + " 个文件哈希不匹配")
>>"%CHK%" echo     else:
>>"%CHK%" echo         say("提示", direction + " 没有 " + manifest + "，可以继续用，只是没有哈希对照")
>>"%CHK%" echo print("")
>>"%CHK%" echo print("== Whisper 转写模型 ==")
>>"%CHK%" echo for folder, label in (("base.en", "英文 base.en"), ("small", "中文多语言 small")):
>>"%CHK%" echo     wdir = os.path.join(root, "models", folder)
>>"%CHK%" echo     if os.path.isfile(os.path.join(wdir, "model.bin")):
>>"%CHK%" echo         say("OK", label + " " + wdir)
>>"%CHK%" echo     else:
>>"%CHK%" echo         say("缺失", label + " 未找到 " + wdir)
>>"%CHK%" echo         problems.append(label + " 模型目录缺失或没有 model.bin：" + wdir)
>>"%CHK%" echo dbp = os.path.join(root, "data", "submate.db")
>>"%CHK%" echo if os.path.isfile(dbp):
>>"%CHK%" echo     say("设置库", dbp)
>>"%CHK%" echo     try:
>>"%CHK%" echo         con = sqlite3.connect(dbp)
>>"%CHK%" echo         rows = con.execute("select key, value from settings where key in (?, ?, ?, ?)", ("translate_channel", "source_lang", "ui_lang", "opus_ct2_dir")).fetchall()
>>"%CHK%" echo         con.close()
>>"%CHK%" echo         kv = {}
>>"%CHK%" echo         for k, v in rows:
>>"%CHK%" echo             kv[k] = v
>>"%CHK%" echo             say("设置", k + " = " + str(v))
>>"%CHK%" echo         if kv.get("translate_channel") != "ct2-opus":
>>"%CHK%" echo             problems.append("设置里的翻译通道不是 ct2-opus，请到设置页选中后点「保存设置」")
>>"%CHK%" echo     except Exception:
>>"%CHK%" echo         say("提示", "读取设置库失败，服务运行中可能被占用，关掉服务再试")
>>"%CHK%" echo else:
>>"%CHK%" echo     say("提示", "还没有 data 目录下的 submate.db，启动过一次后才会生成")
>>"%CHK%" echo print("")
>>"%CHK%" echo if len(problems) == 0:
>>"%CHK%" echo     print("结论：自检通过。设置页选 ct2-opus 并保存，项目页点「翻译」即可。")
>>"%CHK%" echo else:
>>"%CHK%" echo     print("结论：有 " + str(len(problems)) + " 项需要处理：")
>>"%CHK%" echo     i = 1
>>"%CHK%" echo     for p in problems:
>>"%CHK%" echo         print("   " + str(i) + ". " + p)
>>"%CHK%" echo         i = i + 1

"%VENV_PY%" "%CHK%" "%~dp0"
set "CHK_RC=%errorlevel%"
del "%CHK%" >nul 2>nul

echo.
if not "%CHK_RC%"=="0" (
    echo [提示] 自检脚本退出码 %CHK_RC%，上面输出可能不完整，请把窗口内容发给开发者。
    echo.
)
echo 说明：本脚本不下载模型、不修改文件。
echo       模型准备步骤见「本地翻译配置说明.txt」第 5 节。
echo.
pause
endlocal
exit /b 0
