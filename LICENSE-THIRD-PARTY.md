# 第三方组件与许可

本仓库不包含任何模型权重。运行时按需引用下列第三方组件，请自行遵守其许可。

## 运行依赖

| 组件 | 用途 | 许可 |
| --- | --- | --- |
| Flask | 本地 HTTP 服务 | BSD-3-Clause |
| imageio-ffmpeg（内含 ffmpeg 二进制） | 音视频解码 | BSD-2-Clause / ffmpeg 为 LGPL-2.1+（部分构建 GPL） |
| faster-whisper | ASR 推理封装 | MIT |
| CTranslate2 | int8 推理引擎 | MIT |
| ctranslate2 / sentencepiece（可选） | 离线翻译 | MIT / Apache-2.0 |
| huggingface_hub（可选） | 模型下载 | Apache-2.0 |

## 模型

| 模型 | 用途 | 许可与署名 |
| --- | --- | --- |
| Systran/faster-whisper-*（Whisper 的 CTranslate2 转换版） | 语音转写 | MIT；上游 openai/whisper 亦为 MIT |
| Helsinki-NLP/opus-mt-en-zh | 离线英中翻译 | **CC-BY-4.0**，署名：Helsinki-NLP / OPUS-MT 项目 |

使用 `ct2-opus` 通道时，请在你的分发物中保留上述署名，并附 CC-BY-4.0 许可全文：
<https://creativecommons.org/licenses/by/4.0/legalcode>

## 说明

- ffmpeg 由 `imageio-ffmpeg` 以二进制形式随包分发，若需重新分发请核对对应构建的许可；
- 本项目代码不包含上述组件的源码，仅通过依赖方式调用。
