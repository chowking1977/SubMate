# SubMate

本地双语字幕生成器。把一段英文音视频交给它，得到可用的英文 SRT/ASS，或中英双语字幕。
面向单机 Windows 桌面用户，离线优先：转写、断句、导出全在本机完成，翻译可以完全离线，也可以接本地 Ollama。

由本人主导，AI 协作开发。

---

## 1. 技术形态

| 层 | 选型 |
| --- | --- |
| 服务 | Python 3.9+ / Flask 本地 HTTP 服务，动态端口 + 单实例锁 |
| 前端 | 原生 HTML/CSS/JS，无框架、无构建步骤 |
| 存储 | SQLite（projects / segments / jobs / settings / glossary） |
| 解码 | ffmpeg（`imageio-ffmpeg` 自带二进制，缺失时回退系统 ffmpeg） |
| ASR | faster-whisper，默认 `base.en` int8，可切 `tiny/base/small` |
| 翻译 | 三通道：`none` / `ct2-opus` 离线 / `openai-compatible` |

媒体文件按**本地绝对路径**登记，不经过 HTTP 上传（1 小时以上的文件也不会撑爆内存）；
文件对话框不可用时，界面自动回退为路径输入框。

## 2. 安装

```bash
python -m venv .venv
.venv\Scripts\activate           # Windows
# source .venv/bin/activate      # macOS / Linux
pip install -r requirements.txt
```

`requirements.txt`：`Flask`、`imageio-ffmpeg`、`faster-whisper`。
离线翻译通道需要额外的 `requirements-extra.txt`（ctranslate2 / sentencepiece / huggingface_hub，
转换模型时还需要 transformers + torch，其中 torch 约 2 GB）。
Windows 用户可以直接双击 `scripts/windows/安装翻译依赖.bat`：它会先说明体积、要求输入 Y 确认，
再安装这些包，不会静默安装大包。

## 3. 启动

```bash
python run.py
```

启动后终端会打印实际地址（端口随机，例如 `http://127.0.0.1:51837/`），并自动打开浏览器。
同一份数据目录只允许一个实例：再次启动会复用已运行的实例地址并直接退出。

常用参数：

```bash
python run.py --no-browser      # 不自动开浏览器
python run.py --port 8765       # 固定端口（调试用）
```

环境变量：

| 变量 | 作用 | 默认 |
| --- | --- | --- |
| `SUBMATE_DATA` | 数据目录（SQLite、导出、锁文件） | `./data` |
| `SUBMATE_MODELS` | 模型根目录 | `./models` |
| `SUBMATE_EXPORTS` | 导出目录 | `$SUBMATE_DATA/exports` |
| `SUBMATE_OPUS_DIR` | 已转换的 CT2 离线翻译模型 | `models/opus-mt-en-zh-ct2` |
| `SUBMATE_ENGINE` | `whisper`（默认）或 `fake`（无模型的演示/测试引擎） | `whisper` |
| `SUBMATE_NO_DIALOG` | 设为 `1` 禁用原生文件对话框 | 未设置 |
| `SUBMATE_OPENAI_KEY` | 覆盖在线通道密钥（不写入数据库） | 未设置 |

## 3.1 Windows 快速启动（双击即用，不需要命令行）

`scripts/windows/` 里放了给 Windows 单机用户的双击文件：

| 文件 | 用途 |
| --- | --- |
| `一键启动SubMate.bat` | 放在 `run.py` 同级目录，双击启动 |
| `自动查找并启动SubMate.bat` | 不知道装在哪也能用：放到桌面/下载文件夹直接双击 |
| `检查本地翻译.bat` | 离线翻译环境自检（依赖、en-zh / zh-en 模型、Whisper 模型、SHA256、已保存通道） |
| `安装翻译依赖.bat` | 确认后安装 `requirements-extra.txt`（含 torch，约 2 GB） |
| `本地翻译配置说明.txt` | 离线翻译的图文顺序说明 |
| `启动说明.txt` | 双击启动的常见问题 |

`一键启动SubMate.bat` 会：切到脚本所在目录（用 `%~dp0`，不写死盘符）→ 找 `py -3`
（其次 `python`）→ 没有就提示去 python.org 安装并勾选 “Add Python to PATH”
（**不会**自动安装系统级 Python）→ 没有 `.venv` 就创建 → 用该解释器
`pip install -r requirements.txt`（失败会停住显示报错）→ 没有 `models\base.en`
就设 `SUBMATE_ENGINE=fake` 并提示“当前为演示模式，未加载真实模型”→ 运行 `run.py`，
非 0 退出码时 `pause` 保留窗口。

`自动查找并启动SubMate.bat` 会依次在 `D:\`、`%USERPROFILE%\Downloads`、
`Desktop`、`Documents` 下递归找 `run.py`（同目录需有 `requirements.txt`），
找到第一个就用上面的流程启动；找不到则去找 `SubMate*.zip` 并提示先解压，
再找不到就提示把文件夹路径发给开发者。

`检查本地翻译.bat` 只读检查、不下载、不联网，输出 `[OK]/[缺失]/[不匹配]` 明细后 `pause`。

这些 `.bat` 以 UTF-8 无 BOM + CRLF 入库，并在 `.gitattributes` 里用 `-text`
禁止换行规范化（否则从 GitHub 下载 ZIP 后换行被改掉，`goto`/`call` 标签可能失效）。
如果中文显示成乱码，用记事本「另存为」选 ANSI 覆盖保存即可，不影响功能。

## 4. 模型下载

### 4.1 转写模型（faster-whisper）

把 CTranslate2 格式的模型目录放到 `models/<模型名>/`，例如：

```
models/
└── base.en/
    ├── model.bin
    ├── config.json
    ├── tokenizer.json
    └── vocabulary.txt
```

获取方式（任选其一）：

```bash
# 方式一：整库下载（要联网）
pip install huggingface_hub
huggingface-cli download Systran/faster-whisper-base.en --local-dir models/base.en

# 方式二：在能联网的机器上下载后，把整个目录拷到离线机器的 models/base.en
```

程序只从 `models/` 加载（`local_files_only=True`），不会在后台偷偷联网下载。
`tiny.en` / `base.en` / `small.en` 以及多语的 `tiny/base/small` 都支持，模型缺失时
`/api/health` 与设置页会直接标出期望路径。

**中文音频**必须用多语言 Whisper，不能用 `*.en`：

```
models/
├── base.en/    # 英文默认，约 150 MB
└── small/      # 中文默认（多语言），约 500 MB
```

项目源语言选「中文」时，即便设置里留着 `base.en` 也会自动改成 `small`，
并向 ASR 传 `language=zh`、`task=transcribe`、`word_timestamps=True`、`vad_filter=True`。
模型缺失时任务错误会直接说明「缺少中文转写模型 small，请放到 models/small」。

### 4.2 本地离线翻译（ct2-opus，双向，可选）

两个方向各自一个模型，运行时纯本地推理，**不发任何网络请求**：

| 方向 | 上游 | 放置目录 | 体积 |
| --- | --- | --- | --- |
| 英→中 | `Helsinki-NLP/opus-mt-en-zh` | `models/opus-mt-en-zh-ct2/` | 约 80 MB |
| 中→英 | `Helsinki-NLP/opus-mt-zh-en` | `models/opus-mt-zh-en-ct2/` | 约 80 MB |

翻译方向由项目源语言自动决定（英文源 → en-zh，中文源 → zh-en），
项目页顶部会显示当前方向徽标。仓库不含模型权重，需要一次性准备。

**一次性下载（挑一种）**

1. 应用内：设置页「翻译通道」→「准备英→中模型」/「准备中→英模型」（或
   `POST /api/translate/setup {"step": "all", "direction": "en-zh"}`）。需要联网，
   并先装 `pip install -r requirements-extra.txt`；转换还要 `transformers` + `torch`（约 2 GB）。
2. 手动兜底：在任意一台能联网的机器上按上一步准备好，把整个
   `models/opus-mt-en-zh-ct2/`（或 `models/opus-mt-zh-en-ct2/`）目录用 U 盘拷到离线机器的同名位置。

**放置目录与文件**

```
models/
├── opus-mt-en-zh-src/                 # 下载暂存（转换完可删）
│   ├── config.json
│   ├── pytorch_model.bin              # 或 model.safetensors
│   ├── source.spm / target.spm / vocab.json
│   └── opus-mt-en-zh-upstream.sha256.json   # 上游文件哈希，仅用于核对下载内容
└── opus-mt-en-zh-ct2/                 # 运行时实际加载这里
    ├── model.bin
    ├── config.json
    ├── shared_vocabulary.json
    ├── source.spm
    ├── target.spm
    └── opus-mt-en-zh.sha256.json      # CT2 产物自身哈希，用于自检
```

两份清单用途不同：上游清单放下载目录、记录下载内容；产物清单放 CT2 目录、
记录转换后的文件。`config.json` 在转换时会被重写，所以**不能**拿上游哈希去比产物。

**设置页操作**

1. 「设置」→「翻译通道」→ 通道下拉选 `ct2-opus（离线）`（字段 `translate_channel`）；
   项目源语言决定方向：英文源走 en-zh，中文源走 zh-en；
2. 点「保存设置」（写入 `data/submate.db` 的 settings 表，不保存不生效）；
3. 回「字幕编辑」选中项目 → 点「翻译」→ 完成后出现「译文」列；
4. 导出选「双语 SRT / 双语 ASS」，可切中英顺序。

**没准备好时会发生什么**

- 设置页「翻译通道」会直接打印 `状态：未就绪` + 缺哪些模型文件 + 缺哪些依赖，
  旁边就是可点的「准备离线模型」按钮；依赖缺失时会给出要执行的 pip 命令；
- 在项目页点「翻译」若模型未就绪，接口返回 `409 needs_setup`，页面提示原因并
  自动切到设置页，不会排一个必然失败的任务；
- 「准备离线模型」在依赖不齐时同样返回 `409 needs_deps`（附 `missing_deps`、
  `install_hint`），而不是排任务后只留一句“未转换”；
- 下载/转换失败会在任务错误里写明原因（网络/代理、缺 torch、磁盘不足、校验不过）；
- 任务结束后前端会自动重新拉取状态，徽标从“未就绪”翻成“就绪”，无需手动刷新。

准备状态也可直接查：`GET /api/translate/setup` 返回 `ready / missing_files /
missing_deps / can_prepare / install_hint / size_hint / manual_hint`。

**断网验证**

通道显示 `ct2-opus`、页面不出现 Base URL / API Key 输入框 → 拔掉网线或关 Wi-Fi
后再点一次「翻译」，仍然成功即证明完全离线。也可直接双击
`scripts/windows/检查本地翻译.bat`：它显示依赖、5 个模型文件、SHA256 与已保存通道。

上游模型许可 **CC-BY-4.0**，署名：`Helsinki-NLP/opus-mt-en-zh (CC-BY-4.0)`，
详见 [LICENSE-THIRD-PARTY.md](LICENSE-THIRD-PARTY.md)。

## 5. 使用流程

1. 「导入文件」：填/选本地绝对路径，登记项目（只记路径，不复制文件）；
2. 选源语言（English / 中文）：中文会改用多语言 `small` 并走 CJK 断句规则
   （每行 ≤18 字、≤2 行、CPS ≤12、按 。！？；，、 与 >0.4s 停顿切分）；
3. 「开始转写」：进度按 `segment.end / duration` 实时上报，可随时取消（3 秒内释放）；
4. 在「字幕编辑」里改文本与时间、合并/拆分/删除/插入、±50ms 微调、全局偏移；
5. 右侧校验会实时给出 CPS / 时长 / 行宽 / 重叠 / 空文本问题，点「下一个问题」跳转；
6. 设置页选翻译通道 → 点「翻译」（en-zh 或 zh-en 自动路由）；
7. 「导出」：单语 SRT/ASS、双语 SRT/ASS；双语可选「英文行在上 / 中文行在上」，
   中文 ASS 使用 Microsoft YaHei，可用 `SUBMATE_ASS_FONT_ZH` 指定 Noto Sans CJK 等回退字体。

批量：左侧「批量导入」一次贴多行路径，串行排队；单条失败不影响后续，可单独重试；
同名文件自动变成 `name (2)`，不会覆盖已有项目。

## 6. 已实现范围

### M1 单文件转写

- 单文件 → ffmpeg 解码 16k 单声道 → faster-whisper（`word_timestamps=True`、`vad_filter=True`）→ 自研断句 → SRT/ASS 导出；
- 进度按 `segment.end / duration` 上报，单调不回退；
- 取消：任务令牌 + ffmpeg 子进程轮询，实测 3 秒内结束并释放模型；
- 失败原因回显到任务与项目（`error` 字段同时进列表和编辑器顶部）；
- 1 小时音频实测：918 条字幕，1.8 秒完成（假引擎、纯本地 CPU），进度单调，导出可被 ffmpeg 解析。

### M2 批量与编辑器

- 批量队列：20 文件串行，失败隔离，可取消/重试，文件名自动去重；
- 编辑器：改文本/起止时间实时保存；合并、拆分、删除、插入；±50ms 单条微调与全局偏移；
- 校验：CPS、时长、行宽、重叠、空文本，带错误码与跳转；
- 性能实测：1079 条字幕项目，读取 10ms、单条保存 8ms、全量校验 4ms。

### M3 翻译

- `none`（默认，不发音、不联网）、`ct2-opus`（离线，按需下载 + SHA256 + 许可署名）、
  `openai-compatible`（本地 Ollama 或云 API，OpenAI 兼容 `/chat/completions`）；
- 句群翻译：按句末标点或 ≤90 字符切句群，整群送翻，再按中文占比/长度回填到每条字幕；
- 术语表：先把术语替换成 `@@0@@` 占位符，翻译后回填，避免专名被意译；
- 编辑器带译文列；双语 SRT 单条两行、中英行序可切、UTF-8 BOM；双语 ASS 用 ZH/EN 两个样式；
- 在线通道首次启用要二次确认；关闭在线通道时清掉确认标记，翻译任务直接拒绝，不发外发请求；
- 密钥只存本地 SQLite（也可用 `SUBMATE_OPENAI_KEY`），日志中只有 `sk-***90` 这样的掩码。

## 7. 断句规则

`submate/core/textseg.py` 是纯函数实现，可独立测试：

- 句子切分：句末标点（`. ! ? …`）优先，其次静音停顿 > 0.45s；
- 单条上限 2 行 × 42 字符，超出按标点 > 停顿 > 并列连词 > 均衡位置顺序打分切分；
- 禁止在虚词前断行：行内折行的第二行绝不以硬虚词（冠词/介词/助动词）开头，
  条首发 `and`/`but` 等并列连词按字幕惯例放宽；行尾悬空 `... and` 重罚；
- 折行有硬约束：两行都不得超过 42 字符，且**不丢词**——装不下时宁可拆成两条字幕，
  绝不截断文本（有专门回归测试）；
- CPS（字符/秒）上限 20，不足时优先向后吃掉间隙，而不是压缩文本；
- 碎片合并：<3 词或 <0.9s 的条目并入相邻条目；
- 时间轴单调不重叠，并裁剪到媒体时长内。

## 8. API 概览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 版本、数据目录、ffmpeg、模型状态 |
| GET/PUT | `/api/settings` | 读/写设置（在线通道需 `confirm_online`） |
| GET/POST | `/api/projects` | 列表 / 按本地路径登记项目 |
| GET/DELETE | `/api/projects/<id>` | 详情（含 segments 与校验）/ 删除 |
| POST | `/api/projects/<id>/transcribe` | 入队转写 |
| POST | `/api/projects/<id>/translate` | 入队翻译 |
| GET | `/api/jobs` · `/api/jobs/<id>` | 任务列表 / 详情 |
| POST | `/api/jobs/<id>/cancel` · `/retry` | 取消 / 重试 |
| POST | `/api/batch` · `/api/batch/cancel` | 批量入队 / 全部取消 |
| PATCH | `/api/projects/<id>/segments/<sid>` | 改文本/时间/译文 |
| POST | `.../segments/merge` · `/split` · `/insert` · `/nudge` | 合并 / 拆分 / 插入 / ±50ms |
| POST | `/api/projects/<id>/offset` | 全局偏移 |
| POST | `/api/projects/<id>/export` | 导出 `srt_en`/`ass_en`/`srt_bi`/`ass_bi` |
| GET/POST/DELETE | `/api/glossary` | 术语表 |
| POST | `/api/system/pick-file` | 原生文件对话框（不可用时返回 `unsupported`） |

## 9. 测试

```bash
pytest                     # 116 passed（另有 1 个长音频压测默认跳过）
SUBMATE_SLOW=1 pytest tests/test_long_hour.py -q -s   # 1 小时音频压测
```

覆盖：断句规则、SRT/ASS（含 ffmpeg 真实解析）、校验、假管线、批量 20 文件、
编辑器全部操作、翻译三通道与句群回填、术语占位符、UTF-8 BOM、取消与重试，
以及离线翻译准备链路（清单写目录、权重白名单、`copy_files`、转换后就绪、产物哈希、
未就绪提示、缺依赖拦阻、下载/转换失败原因、准备成功后状态刷新），
中文链路（CJK 断句、行宽/CPS、方向路由、中文句群、zh-en 模型目录、中文源双语 SRT/ASS）
以及 i18n 键齐全（zh/en 字典键一致、HTML 与 app.js 引用的键都存在）。
所有数字都来自真实运行；ASR 用确定性假引擎（`FakeEngine`）代替真模型，
但音频解码、ffmpeg、SQLite、HTTP、导出解析都是真实链路。

## 10. 已知限制

- 本机没有可用 GPU 时只跑 CPU int8；`small` 在长音频上会比 `base.en` 慢数倍；
- 本仓库不带模型权重，首次使用必须自己放 `models/base.en`；本沙箱无法访问
  HuggingFace，因此未用真模型跑过端到端，测试使用假引擎；
- `ct2-opus` 的下载/转换需要额外依赖与联网；本沙箱访问不了 HuggingFace，
  真实下载与真实转换未验证，只用假 `snapshot_download` / 假 `TransformersConverter`
  覆盖了清单写入、权重白名单、`copy_files`、转换后就绪、哈希校验与失败原因；
- 仓库里没有可直接下载的预转换 CT2 模型地址（本环境无法核实第三方来源的可信度），
  因此仍走“现场下载+转换”，并用“整目录拷贝”当离线兜底；转换依赖 `torch` 约 2 GB；
- 中文断句用字符级规则，遇到口播长句、无标点连读仍需人工微调；中文 ASR 用假引擎验证过链路，
  真实 `small` 模型的中文识别效果未在本环境验证（无模型、无网络）；
- `zh-en` 模型的真实下载与转换同样未验证，逻辑由 mock 覆盖；
- 在线通道只实现 `/chat/completions`，不做流式；逐句群请求，吞吐取决于服务端；
- 断句是规则+打分的启发式方法，遇到重叠说话、强口音、无标点长句仍需人工微调；
- ASS 只输出基础样式（两种字号/对齐），不做花字、卡拉 OK、特效；
- 单实例锁基于文件锁，同一数据目录跨用户共享时行为未验证；
- 导出文件名会做非法字符替换，Windows 保留名（`CON`、`NUL` 等）未特殊处理。

## 11. 数据与备份

`data/submate.db`（SQLite，WAL 模式）保存全部项目、字幕、任务、设置与术语表；
`data/exports/` 是默认导出目录。备份时复制整个 `data/` 目录即可；
升级不会删除旧表，新增字段走 `CREATE TABLE IF NOT EXISTS` 与默认值。

## 12. 许可

本项目代码由本人主导、AI 协作开发。第三方模型与库的许可见
[LICENSE-THIRD-PARTY.md](LICENSE-THIRD-PARTY.md)。
