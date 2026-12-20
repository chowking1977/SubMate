"""openai-compatible 通道：本地 Ollama（/v1）或云端 API。

只使用标准库 urllib，避免额外依赖；API Key 仅存本地 SQLite，日志中只出现掩码。
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from .base import Translator

SYSTEM_PROMPT = (
    "You are a professional subtitle translator. Translate the user's English subtitle "
    "text into concise Simplified Chinese. Keep placeholders like @@0@@ unchanged, "
    "do not add explanations, output only the translation."
)


def mask_key(key: str) -> str:
    if not key:
        return "(未设置)"
    if len(key) <= 6:
        return "***"
    return key[:3] + "***" + key[-2:]


class OpenAICompatTranslator(Translator):
    channel = "openai-compatible"
    label = "在线翻译（OpenAI 兼容接口 / Ollama）"
    online = True

    def __init__(self, base_url: str, model: str, api_key: str = "",
                 timeout: float = 60.0) -> None:
        self.base_url = (base_url or "").rstrip("/")
        self.model = model or "qwen2.5:7b"
        self.api_key = api_key or ""
        self.timeout = timeout
        self.requests_sent = 0
        self.last_error: Optional[str] = None

    def is_ready(self) -> Dict[str, Any]:
        local = any(host in self.base_url for host in ("127.0.0.1", "localhost", "::1"))
        return {
            "ready": bool(self.base_url and self.model),
            "detail": "已配置 %s（%s）" % (self.base_url, self.model),
            "channel": self.channel,
            "local": local,
            "api_key": mask_key(self.api_key),
        }

    def _post(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        url = self.base_url + "/chat/completions"
        data = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        self.requests_sent += 1
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            self.last_error = "HTTP %s: %s" % (exc.code, detail)
            raise RuntimeError("在线翻译请求失败：%s" % self.last_error)
        except Exception as exc:
            self.last_error = str(exc)
            raise RuntimeError("在线翻译连接失败：%s" % exc)
        try:
            return json.loads(body)
        except ValueError:
            raise RuntimeError("在线翻译返回非 JSON：%s" % body[:200])

    def translate_batch(self, texts: List[str]) -> List[str]:
        out: List[str] = []
        for text in texts:
            data = self._post({
                "model": self.model,
                "temperature": 0,
                "stream": False,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": text},
                ],
            })
            try:
                content = data["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError):
                raise RuntimeError("在线翻译返回结构异常：%s" % json.dumps(data)[:200])
            out.append((content or "").strip())
        return out

    def probe(self) -> Dict[str, Any]:
        """连通性检查（会真实发出一次极短请求）。"""
        try:
            result = self.translate_batch(["ping"])
            return {"ok": True, "sample": result[0][:40]}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
