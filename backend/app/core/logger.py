"""可观察性 / 日志记录器（兼容层）。

历史实现以 ``app.core.logger`` 暴露 ``Logger`` 记录器。规范实现现已迁移至
:mod:`app.core.observability`（``ObservabilityLogger``）。本模块保留为向后兼容
的薄封装，直接从规范模块重导出符号，避免出现两份分叉实现。

新代码应优先从 :mod:`app.core.observability` 导入 ``ObservabilityLogger``。
"""

from __future__ import annotations

from app.core.observability import (
    DEMO_LOG_LEVEL,
    Logger,
    ModelFailureLog,
    ObservabilityLogger,
    SummaryLog,
)

__all__ = [
    "DEMO_LOG_LEVEL",
    "Logger",
    "ModelFailureLog",
    "ObservabilityLogger",
    "SummaryLog",
]
