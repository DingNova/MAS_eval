"""云端裁判 preset 与密钥解析（跨入口共享）。

设计纪律（里程碑 1 P0 确定）：
- key 一律通过环境变量注入（本地终端 set/export），任何文件/命令行中只允许占位符；
- main.py（正式评测）与 experiments/anchor_kappa.py（κ 校准）共用同一份 preset 表，
  保证两处入口的 api_base / model / 密钥环境变量完全一致。
"""
from __future__ import annotations

import os

# 云端裁判 preset：api_base / model / 密钥环境变量名。
PRESETS: dict[str, dict[str, str]] = {
    "deepseek": {
        "api_base": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "api_key_env": "DEEPSEEK_API_KEY",
    },
    "dashscope": {
        "api_base": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
        "api_key_env": "DASHSCOPE_API_KEY",
    },
    "zhipu": {
        "api_base": "https://open.bigmodel.cn/api/paas/v4",
        "model": "glm-4-flash",
        "api_key_env": "ZHIPU_API_KEY",
    },
    "siliconflow": {
        "api_base": "https://api.siliconflow.cn/v1",
        "model": "Qwen/Qwen2.5-72B-Instruct",
        "api_key_env": "SILICONFLOW_API_KEY",
    },
}


def resolve_credentials(
    preset: str | None,
    api_base: str = "",
    model: str = "",
    api_key: str = "",
    api_key_env: str = "",
    judge: str = "mock",
) -> tuple[str, str, str]:
    """按 preset / 显式参数解析 (api_base, model, api_key)。

    key 解析优先级：显式 api_key > 环境变量（api_key_env 或 preset 默认）。
    judge="api" 且缺 api_base/model 时报错；缺 key 且目标为 DeepSeek 时
    给出本地终端注入提示（不把 key 落盘）。
    """
    p = PRESETS.get(preset or "", {})
    api_base = api_base or p.get("api_base", "")
    model = model or p.get("model", "")
    env_name = api_key_env or p.get("api_key_env", "")
    key = api_key or (os.environ.get(env_name, "") if env_name else "")

    if judge == "api":
        if not api_base or not model:
            raise SystemExit("--judge api 需要 --preset 或显式 --api-base / --model")
        if not key and "api.deepseek.com" in api_base:
            raise SystemExit(
                f"未检测到环境变量 {env_name or 'API_KEY'}。请先在本地终端注入（不要写入任何文件）：\n"
                f"  PowerShell: $env:{env_name or 'API_KEY'}=\"sk-xxxxxxxx\"\n"
                f"  bash:       export {env_name or 'API_KEY'}=sk-xxxxxxxx"
            )
    return api_base, model, key
