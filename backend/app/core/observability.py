"""可观察性 / 日志记录器（Observability / Logger）。

本模块实现多智能体运行时的可观察性日志，覆盖设计文档
"Observability / Logger" 章节与需求 6.4、7.1–7.4：

- :meth:`ObservabilityLogger.log_agent_invocation`：为每个参与处理的 Agent
  记录一条调用日志，含 session_id、agent 名、模型名、输入/输出 Token
  （Req 6.4、7.1）。
- :meth:`ObservabilityLogger.log_routing`：记录一条路由日志，含 session_id、
  源/目标 Agent、时间戳（Req 7.2）。
- :meth:`ObservabilityLogger.log_summary`：记录一条汇总日志，含该请求所有
  Agent 的 Token 总量（输入与输出 Token 之和，Req 7.3）。
- :meth:`ObservabilityLogger.log_model_failure`：记录一条模型调用失败日志，
  含 session_id、agent 名、失败原因，并保留该请求已产生的其他日志记录
  （Req 7.4）。

实现要点：
- 使用 Python 标准库 ``logging`` 在 **demo 日志级别** 输出结构化文本日志，
  便于本地 Demo 观察多智能体协作与 Token 使用；
- 同时维护一个 **内存记录存储（in-memory record store）**，使日志可在测试中
  被断言、并可用于 API 响应检索（例如返回某 Session 的 Token 汇总）。

说明：本地开发环境 Python 为 3.9，故使用 ``from __future__ import annotations``
与 ``typing.List``/``typing.Optional`` 以保持兼容。
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import List, Optional

from app.core.models import AgentInvocationLog, RoutingLog

#: 模块级标准库 logger，供文本日志输出使用。
_LOGGER = logging.getLogger("glucose_meter_assistant.observability")

#: 本地 Demo 场景下用于输出可观察性日志的日志级别（demo 日志级别）。
#: 采用 ``INFO`` 使多智能体协作与 Token 使用在默认配置下即可见。
DEMO_LOG_LEVEL: int = logging.INFO


# ---------------------------------------------------------------------------
# 记录类型（内存存储用）
# ---------------------------------------------------------------------------


@dataclass
class SummaryLog:
    """汇总日志（Req 7.3）。

    记录一个请求内所有 Agent 的 Token 消耗总量：
    ``total_tokens == total_input_tokens + total_output_tokens``。
    """

    session_id: str
    total_input_tokens: int
    total_output_tokens: int
    total_tokens: int
    agent_count: int


@dataclass
class ModelFailureLog:
    """模型调用失败日志（Req 7.4）。

    包含 session 标识、agent 名称与失败原因指示。记录该日志不影响
    该请求已产生的其他日志记录。
    """

    session_id: str
    agent_name: str
    reason: str
    timestamp: float


# ---------------------------------------------------------------------------
# ObservabilityLogger
# ---------------------------------------------------------------------------


@dataclass
class ObservabilityLogger:
    """可观察性日志记录器。

    维护四类日志的内存记录存储，并通过标准库 ``logging`` 在 demo 日志级别
    输出文本日志。该类为本地 Demo 单进程场景设计，实例可在应用生命周期内共享。

    内存记录存储（``agent_invocations`` / ``routing_logs`` / ``summaries`` /
    ``failures``）使日志可被测试断言与 API 读回。
    """

    agent_invocations: List[AgentInvocationLog] = field(default_factory=list)
    routing_logs: List[RoutingLog] = field(default_factory=list)
    summaries: List[SummaryLog] = field(default_factory=list)
    failures: List[ModelFailureLog] = field(default_factory=list)

    # -- 记录方法 ---------------------------------------------------------

    def log_agent_invocation(
        self,
        session_id: str,
        agent_name: str,
        model_name: str,
        input_tokens: int,
        output_tokens: int,
    ) -> AgentInvocationLog:
        """记录一条参与 Agent 的调用日志（Req 6.4、7.1）。

        每条日志包含 session_id、agent 名、模型名、输入与输出 Token 数。
        """
        record = AgentInvocationLog(
            session_id=session_id,
            agent_name=agent_name,
            model_name=model_name,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
        self.agent_invocations.append(record)
        _LOGGER.log(
            DEMO_LOG_LEVEL,
            "agent_invocation session=%s agent=%s model=%s in_tokens=%d out_tokens=%d",
            session_id,
            agent_name,
            model_name,
            input_tokens,
            output_tokens,
        )
        return record

    def log_routing(
        self,
        session_id: str,
        source_agent: str,
        target_agent: str,
        timestamp: Optional[float] = None,
    ) -> RoutingLog:
        """记录一条路由日志（Req 7.2）。

        包含 session_id、源 Agent、目标 Agent 与分发时间戳。
        ``timestamp`` 缺省时使用当前时间。
        """
        ts = time.time() if timestamp is None else timestamp
        record = RoutingLog(
            session_id=session_id,
            source_agent=source_agent,
            target_agent=target_agent,
            timestamp=ts,
        )
        self.routing_logs.append(record)
        _LOGGER.log(
            DEMO_LOG_LEVEL,
            "routing session=%s source=%s target=%s ts=%s",
            session_id,
            source_agent,
            target_agent,
            ts,
        )
        return record

    def log_summary(self, session_id: str) -> SummaryLog:
        """记录一条汇总日志（Req 7.3）。

        汇总该 Session 已记录的全部 Agent 调用日志，Token 总量恒等于
        所有 Agent 输入 Token 与输出 Token 之和。
        """
        session_invocations = [
            inv for inv in self.agent_invocations if inv.session_id == session_id
        ]
        total_input = sum(inv.input_tokens for inv in session_invocations)
        total_output = sum(inv.output_tokens for inv in session_invocations)
        record = SummaryLog(
            session_id=session_id,
            total_input_tokens=total_input,
            total_output_tokens=total_output,
            total_tokens=total_input + total_output,
            agent_count=len(session_invocations),
        )
        self.summaries.append(record)
        _LOGGER.log(
            DEMO_LOG_LEVEL,
            "summary session=%s agents=%d total_in=%d total_out=%d total=%d",
            session_id,
            record.agent_count,
            total_input,
            total_output,
            record.total_tokens,
        )
        return record

    def log_model_failure(
        self,
        session_id: str,
        agent_name: str,
        reason: str,
        timestamp: Optional[float] = None,
    ) -> ModelFailureLog:
        """记录一条模型调用失败日志（Req 7.4）。

        包含 session_id、agent 名与失败原因。该记录不影响也不移除该请求
        已产生的其他日志记录（agent 调用日志、路由日志、汇总日志均保留）。
        """
        ts = time.time() if timestamp is None else timestamp
        record = ModelFailureLog(
            session_id=session_id,
            agent_name=agent_name,
            reason=reason,
            timestamp=ts,
        )
        self.failures.append(record)
        # 失败以 WARNING 级别输出（不低于 demo 日志级别），确保可见。
        _LOGGER.warning(
            "model_failure session=%s agent=%s reason=%s ts=%s",
            session_id,
            agent_name,
            reason,
            ts,
        )
        return record

    # -- 检索方法（供 API 响应 / 测试断言使用） --------------------------

    def get_agent_invocations(
        self, session_id: Optional[str] = None
    ) -> List[AgentInvocationLog]:
        """返回 Agent 调用日志；提供 ``session_id`` 时按 Session 过滤。"""
        if session_id is None:
            return list(self.agent_invocations)
        return [i for i in self.agent_invocations if i.session_id == session_id]

    def get_routing_logs(
        self, session_id: Optional[str] = None
    ) -> List[RoutingLog]:
        """返回路由日志；提供 ``session_id`` 时按 Session 过滤。"""
        if session_id is None:
            return list(self.routing_logs)
        return [r for r in self.routing_logs if r.session_id == session_id]

    def get_summaries(
        self, session_id: Optional[str] = None
    ) -> List[SummaryLog]:
        """返回汇总日志；提供 ``session_id`` 时按 Session 过滤。"""
        if session_id is None:
            return list(self.summaries)
        return [s for s in self.summaries if s.session_id == session_id]

    def get_failures(
        self, session_id: Optional[str] = None
    ) -> List[ModelFailureLog]:
        """返回模型调用失败日志；提供 ``session_id`` 时按 Session 过滤。"""
        if session_id is None:
            return list(self.failures)
        return [f for f in self.failures if f.session_id == session_id]

    def clear(self) -> None:
        """清空全部内存记录（主要用于测试隔离）。"""
        self.agent_invocations.clear()
        self.routing_logs.clear()
        self.summaries.clear()
        self.failures.clear()


#: 向后兼容别名：早期实现以 ``Logger`` 命名同一记录器。
Logger = ObservabilityLogger
