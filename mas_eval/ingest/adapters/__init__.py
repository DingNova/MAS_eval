"""Trace 导出适配器包：导入即注册。"""
from .base import BaseAdapter, available_adapters, get_adapter, register_adapter
from .a2a import A2AAdapter
from .mcp import MCPAdapter
from .autogen import AutoGenAdapter
from .crewai import CrewAIAdapter
from .generic import GenericAdapter
from .langgraph import LangGraphAdapter

__all__ = [
    "BaseAdapter",
    "register_adapter",
    "get_adapter",
    "available_adapters",
    "A2AAdapter",
    "MCPAdapter",
    "AutoGenAdapter",
    "CrewAIAdapter",
    "LangGraphAdapter",
    "GenericAdapter",
]
