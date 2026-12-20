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
转换模型时还需要 transformers + torch）。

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

### 4.2 离线翻译模型（ct2-opus，可选）

`Helsinki-NLP/opus-mt-en-zh` → CTranslate2 int8：

- 在设置页点「下载并转换离线模型」，或调用 `POST /api/translate/setup {"step": "all"}`；
- 下载后逐个文件记录并校验 SHA256（`models/opus-mt-en-zh-ct2/opus-mt-en-zh.sha256.json`）；
- 转换产物落在 `models/opus-mt-en-zh-ct2/`，运行时纯本地推理，无网络请求。

上游模型许可 **CC-BY-4.0**，署名信息见 [LICENSE-THIRD-PARTY.md](LICENSE-THIRD-PARTY.md)。

## 5. 使用流程

1. 「导入文件」：填/选本地绝对路径，登记项目（只记路径，不复制文件）；
2. 「开始转写」：进度按 `segment.end / duration` 实时上报，可随时取消（3 秒内释放）；
3. 在「字幕编辑」里改文本与时间、合并/拆分/删除/插入、±50ms 微调、全局偏移；
4. 右侧校验会实时给出 CPS / 时长 / 行宽 / 重叠 / 空文本问题，点「下一个问题」跳转；
5. 需要中文时，设置页选翻译通道 → 点「翻译」；
6. 「导出」：英文 SRT、英文 ASS、双语 SRT、双语 ASS。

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
pytest                     # 90 passed（另有 1 个长音频压测默认跳过）
SUBMATE_SLOW=1 pytest tests/test_long_hour.py -q -s   # 1 小时音频压测
```

覆盖：断句规则、SRT/ASS（含 ffmpeg 真实解析）、校验、假管线、批量 20 文件、
编辑器全部操作、翻译三通道与句群回填、术语占位符、UTF-8 BOM、取消与重试。
所有数字都来自真实运行；ASR 用确定性假引擎（`FakeEngine`）代替真模型，
但音频解码、ffmpeg、SQLite、HTTP、导出解析都是真实链路。

## 10. 已知限制

- 本机没有可用 GPU 时只跑 CPU int8；`small` 在长音频上会比 `base.en` 慢数倍；
- 本仓库不带模型权重，首次使用必须自己放 `models/base.en`；本沙箱无法访问
  HuggingFace，因此未用真模型跑过端到端，测试使用假引擎；
- `ct2-opus` 通道的下载/转换需要额外依赖与联网，仓库内未包含转换产物；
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
