"""可替换后端客户端包：Embedding 与 LLM Judge 的协议实现。

设计原则（对应 Spec 第 6 节技术约束）：
- 所有后端实现同一协议，评测器只依赖协议不依赖具体后端；
- Hashing / Mock 后端零依赖、确定性输出，保证离线复现与单元测试；
- OpenAI 兼容后端（/v1/embeddings、/v1/chat/completions）可对接
  BGE / Ollama / vLLM / Xinference / SiliconFlow 等，含国产模型信创路径；
- HTTP 传输函数可注入（transport 参数），单元测试无需真实网络。
"""
from .embeddings import HashingEmbedding, OpenAICompatibleEmbedding, build_embedder
from .llm_judge import OpenAICompatibleJudge, RubricMockJudge, build_judge

__all__ = [
    "HashingEmbedding",
    "OpenAICompatibleEmbedding",
    "OpenAICompatibleJudge",
    "RubricMockJudge",
    "build_embedder",
    "build_judge",
]
