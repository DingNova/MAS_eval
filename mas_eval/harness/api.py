"""API 驱动：通过产品开放 HTTP API 自动下发任务并回收结果。

适用于提供 API 的平台（如千帆 AppBuilder、扣子等）。各平台响应格式
差异大，通过注入 parse 回调将原始响应解析为 RunRecord 字段。
"""
from __future__ import annotations

import asyncio
import json
import urllib.request
from typing import Any, Callable, Optional

from .record import RunRecord

# parse(raw_response_dict) -> {"final_output": str, "steps": [...], ...}
ParseFn = Callable[[dict[str, Any]], dict[str, Any]]


class ApiDriver:
    def __init__(self, endpoint: str, api_key: str = "",
                 parse: Optional[ParseFn] = None,
                 timeout: float = 300.0) -> None:
        self.endpoint = endpoint
        self.api_key = api_key
        self.parse = parse or (lambda raw: {"final_output": json.dumps(raw, ensure_ascii=False)})
        self.timeout = timeout

    async def run_task(self, task_id: str, task_input: str,
                       product: str = "", **extra: Any) -> RunRecord:
        """下发任务并等待结果，返回运行记录。"""
        payload = json.dumps({"input": task_input, **extra}).encode("utf-8")
        raw = await asyncio.wait_for(asyncio.to_thread(self._post, payload),
                                     timeout=self.timeout)
        fields = self.parse(raw)
        return RunRecord(task_id=task_id, product=product,
                         task_input=task_input, **fields)

    def _post(self, payload: bytes) -> dict[str, Any]:
        req = urllib.request.Request(
            self.endpoint, data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
        )
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read().decode("utf-8"))
