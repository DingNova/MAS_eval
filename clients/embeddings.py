"""M2 SIS 的 Embedding 后端实现。

三种后端：
- HashingEmbedding：字符 n-gram 哈希到固定维度，零依赖、确定性、离线可用。
  语义能力弱于真模型，用于流水线冒烟、CI 与可复现演示。
- OpenAICompatibleEmbedding：POST {api_base}/embeddings，兼容 Ollama / vLLM /
  Xinference / SiliconFlow 等任意 OpenAI 兼容服务，可接本地 BGE（信创路径）。
- 任意实现 `async def embed(text) -> list[float]` 的对象均可注入。

HTTP 传输通过 transport 参数注入，便于单测 Mock（无需真实网络）。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import struct
import urllib.request
from typing import Any, Callable, Optional

Transport = Callable[[str, str, dict, Optional[str]], dict]
"""transport(method, url, headers, body) -> dict（解析后的 JSON 响应）。"""


def _urllib_transport(method: str, url: str, headers: dict,
                      body: Optional[str]) -> dict:
    """默认传输：urllib 同步请求，在线程池中执行以保持 AsyncIO 友好。"""
    data = body.encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode("utf-8"))


class HashingEmbedding:
    """字符 bigram 哈希嵌入：确定性、零依赖。

    将文本切分为字符 bigram，每个 bigram 经 md5 映射到 [0, dim) 桶并
    按符号位累加，最后 L2 归一化。相同文本恒得相同向量（可复现），
    词汇重叠度高的文本对相似度更高——足够支撑流水线级演示与回归测试。
    """

    def __init__(self, dim: int = 256) -> None:
        self.dim = dim
        self._cache: dict[str, list[float]] = {}

    async def embed(self, text: str) -> list[float]:
        if text in self._cache:
            return self._cache[text]
        vec = await asyncio.to_thread(self._hash, text)
        self._cache[text] = vec
        return vec

    def _hash(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        gram = (text or "").replace(" ", "")
        for i in range(max(len(gram) - 1, 0)):
            token = gram[i:i + 2]
            digest = hashlib.md5(token.encode("utf-8")).digest()
            idx = struct.unpack("<I", digest[:4])[0] % self.dim
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(x * x for x in vec))
        return [x / norm for x in vec] if norm > 0 else vec


class OpenAICompatibleEmbedding:
    """OpenAI 兼容 /embeddings 客户端（零第三方依赖，urllib 实现）。

    典型接入：
      - 本地 BGE:  --api-base http://localhost:11434/v1 --embedding-model bge-m3（Ollama）
      - Xinference: --api-base http://host:9997/v1 --embedding-model bge-large-zh
      - 云端 API:  base_url + api_key 同理（含国产模型服务）
    """

    def __init__(self, api_base: str, model: str, api_key: str = "",
                 transport: Optional[Transport] = None) -> None:
        self.api_base = api_base.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.transport = transport or _urllib_transport

    # 请求/响应构造独立成函数，便于无网络单测
    def _build_request(self, text: str) -> tuple[str, dict, str]:
        url = f"{self.api_base}/embeddings"
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        body = json.dumps({"model": self.model, "input": text},
                          ensure_ascii=False)
        return url, headers, body

    @staticmethod
    def _parse_response(resp: dict) -> list[float]:
        return [float(x) for x in resp["data"][0]["embedding"]]

    async def embed(self, text: str) -> list[float]:
        url, headers, body = self._build_request(text)
        resp = await asyncio.to_thread(self.transport, "POST", url, headers, body)
        return self._parse_response(resp)


def build_embedder(backend: str, model: str = "", api_base: str = "",
                   api_key: str = "") -> Any:
    """按 CLI 参数构建 Embedding 后端。backend: hashing | api。"""
    if backend == "hashing":
        return HashingEmbedding()
    if backend == "api":
        if not api_base or not model:
            raise SystemExit("--embedding api 需要 --api-base 与 --embedding-model")
        return OpenAICompatibleEmbedding(api_base, model, api_key)
    raise SystemExit(f"未知 embedding 后端: {backend}（可选 hashing / api）")
