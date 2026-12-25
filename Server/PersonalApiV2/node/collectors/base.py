"""采集器基类。"""

from abc import ABC, abstractmethod
from typing import Any


class Collector(ABC):
    """所有采集器的基类。"""

    name: str = "base"
    description: str = ""

    def __init__(self, config: dict[str, Any] | None = None):
        self.config = config or {}

    @abstractmethod
    def collect(self) -> dict[str, Any]:
        """执行采集，返回数据字典。

        Returns:
            {
                "data": { ... },       # 采集到的数据
                "status": "ok" | "error",
                "error": "..." | null
            }
        """
        ...

    def safe_collect(self) -> dict[str, Any]:
        """带异常保护的采集。"""
        try:
            result = self.collect()
            if "status" not in result:
                result["status"] = "ok"
            return result
        except Exception as e:
            return {"data": None, "status": "error", "error": str(e)}
