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
>"%CHK%" echo import sys, os, json, hashlib, sqlite3
>>"%CHK%" echo root = sys.argv[1]
>>"%CHK%" echo problems = []
>>"%CHK%" echo def say(tag, msg):
>>"%CHK%" echo     print("  [" + str(tag) + "] " + str(msg))
>>"%CHK%" echo say("SubMate 目录", root)
>>"%CHK%" echo say("Python 版本", sys.version.split()[0])
>>"%CHK%" echo for name in ("ctranslate2", "sentencepiece"):
>>"%CHK%" echo     try:
>>"%CHK%" echo         mod = __import__(name)
>>"%CHK%" echo         say("OK", name + " 已安装，版本 " + str(getattr(mod, "__version__", "未知")))
>>"%CHK%" echo     except Exception:
>>"%CHK%" echo         say("缺失", name + " 未安装")
>>"%CHK%" echo         problems.append(name + " 未安装")
>>"%CHK%" echo mdir = os.path.join(root, "models", "opus-mt-en-zh-ct2")
>>"%CHK%" echo say("模型目录", mdir)
>>"%CHK%" echo if not os.path.isdir(mdir):
>>"%CHK%" echo     say("缺失", "模型目录不存在")
>>"%CHK%" echo     problems.append("模型目录不存在：" + mdir)
>>"%CHK%" echo need = ["model.bin", "config.json", "shared_vocabulary.json", "source.spm", "target.spm"]
>>"%CHK%" echo for f in need:
>>"%CHK%" echo     p = os.path.join(mdir, f)
>>"%CHK%" echo     if os.path.isfile(p):
>>"%CHK%" echo         size = os.path.getsize(p)
>>"%CHK%" echo         say("OK", f + " 存在，" + str(round(size / 1048576.0, 1)) + " MB")
>>"%CHK%" echo     else:
>>"%CHK%" echo         say("缺失", f)
>>"%CHK%" echo         problems.append("缺少模型文件 " + f)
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
>>"%CHK%" echo mf = os.path.join(mdir, "opus-mt-en-zh.sha256.json")
>>"%CHK%" echo if os.path.isfile(mf):
>>"%CHK%" echo     say("哈希清单", mf)
>>"%CHK%" echo     data = {}
>>"%CHK%" echo     try:
>>"%CHK%" echo         data = json.load(open(mf, encoding="utf-8"))
>>"%CHK%" echo     except Exception:
>>"%CHK%" echo         say("提示", "哈希清单无法解析，已跳过")
>>"%CHK%" echo     matched = 0
>>"%CHK%" echo     for name in sorted(data.keys()):
>>"%CHK%" echo         p = os.path.join(mdir, name)
>>"%CHK%" echo         if not os.path.isfile(p):
>>"%CHK%" echo             continue
>>"%CHK%" echo         actual = sha256_of(p)
>>"%CHK%" echo         if actual == data[name]:
>>"%CHK%" echo             say("OK", "SHA256 匹配 " + name)
>>"%CHK%" echo             matched = matched + 1
>>"%CHK%" echo         else:
>>"%CHK%" echo             say("不匹配", name + " 实际 " + actual)
>>"%CHK%" echo     if matched == 0:
>>"%CHK%" echo         say("提示", "清单里没有能对上的文件（转换后 config.json 会被重写，属已知情况）")
>>"%CHK%" echo     if "model.bin" not in data:
>>"%CHK%" echo         say("提示", "清单未记录 model.bin，下面给出实际哈希供人工比对")
>>"%CHK%" echo         p = os.path.join(mdir, "model.bin")
>>"%CHK%" echo         if os.path.isfile(p):
>>"%CHK%" echo             say("model.bin SHA256", sha256_of(p))
>>"%CHK%" echo else:
>>"%CHK%" echo     say("提示", "没有 opus-mt-en-zh.sha256.json，可以继续用，只是没有哈希对照")
>>"%CHK%" echo dbp = os.path.join(root, "data", "submate.db")
>>"%CHK%" echo if os.path.isfile(dbp):
>>"%CHK%" echo     say("设置库", dbp)
>>"%CHK%" echo     try:
>>"%CHK%" echo         con = sqlite3.connect(dbp)
>>"%CHK%" echo         rows = con.execute("select key, value from settings where key in ('translate_channel', 'opus_ct2_dir', 'online_confirmed')").fetchall()
>>"%CHK%" echo         con.close()
>>"%CHK%" echo         kv = {}
>>"%CHK%" echo         for k, v in rows:
>>"%CHK%" echo             kv[k] = v
>>"%CHK%" echo             say("设置", k + " = " + str(v))
>>"%CHK%" echo         if kv.get("translate_channel") != "ct2-opus":
>>"%CHK%" echo             problems.append("设置里的翻译通道不是 ct2-opus（当前 " + str(kv.get("translate_channel")) + "），请到设置页选中后点「保存设置」")
>>"%CHK%" echo     except Exception:
>>"%CHK%" echo         say("提示", "读取设置库失败（SubMate 正在运行时可能被占用，请关掉服务再试）")
>>"%CHK%" echo else:
>>"%CHK%" echo     say("提示", "还没有 data\\submate.db，启动过一次后才会生成")
>>"%CHK%" echo print("")
>>"%CHK%" echo if len(problems) == 0:
>>"%CHK%" echo     print("结论：自检通过，可以到设置页选择 ct2-opus，点「保存设置」后回项目点「翻译」。")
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
