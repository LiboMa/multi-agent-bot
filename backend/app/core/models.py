"""核心数据模型（Data Models）。

本模块定义血糖仪智能使用助手在各 Agent 之间共享的核心数据结构，
以及其结构约束校验，覆盖设计文档 "Data Models" 章节。

关联需求：
- Req 2.4：SourceCitation 含文件名与页码或章节（page/section 至少其一非空）
- Req 4.2：ConsultationReport 四部分（问题、建议、引用、免责声明）均非空
- Req 5.1：SessionContext 短期记忆上限 MAX_TURNS=20
- Req 7.1：AgentInvocationLog 含 session/agent/model/输入输出 Token

说明：本地开发环境 Python 为 3.9，但目标运行环境为 3.10+。
使用 ``from __future__ import annotations`` 保证注解在 3.9 下惰性求值，
并使用 ``typing.List``/``typing.Optional`` 以避免运行时评估新式泛型语法。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import ClassVar, List, Optional


class Intent(str, Enum):
    """用户意图枚举（Req 1.1）。

    Router_Agent 归一化后的意图必属于以下五元集合之一。
    继承 ``str`` 以便直接序列化为字符串值。
    """

    USAGE_GUIDANCE = "usage_guidance"
    TROUBLESHOOTING = "troubleshooting"
    NUMERIC_INTERPRETATION = "numeric_interpretation"
    CHIT_CHAT = "chit_chat"
    OUT_OF_SCOPE = "out_of_scope"


@dataclass
class SourceCitation:
    """来源引用（Req 2.4）。

    结构约束：
    - ``file_name`` 非空；
    - ``page`` 与 ``section`` 至少其一非空。
    """

    doc_id: str
    file_name: str
    page: Optional[int] = None
    section: Optional[str] = None
    snippet: str = ""

    def __post_init__(self) -> None:
        if not self.file_name or not self.file_name.strip():
            raise ValueError("SourceCitation.file_name 不能为空")
        has_page = self.page is not None
        has_section = self.section is not None and self.section.strip() != ""
        if not (has_page or has_section):
            raise ValueError(
                "SourceCitation 的 page 与 section 至少其一必须非空"
            )


@dataclass
class ConversationTurn:
    """单轮对话记录（短期记忆的基本单元）。"""

    role: str  # "user" | "system"
    content: str
    timestamp: float

    def __post_init__(self) -> None:
        if self.role not in ("user", "system"):
            raise ValueError(
                f"ConversationTurn.role 必须为 'user' 或 'system'，收到：{self.role!r}"
            )


@dataclass
class GlucometerProfile:
    """血糖仪档案（长期记忆，Req 5.2）。"""

    user_key: str
    model_name: str
    updated_at: float

    def __post_init__(self) -> None:
        if not self.user_key or not self.user_key.strip():
            raise ValueError("GlucometerProfile.user_key 不能为空")
        if not self.model_name or not self.model_name.strip():
            raise ValueError("GlucometerProfile.model_name 不能为空")


@dataclass
class QAEntry:
    """问答条目（报告汇总来源，Req 4.5）。"""

    question: str
    advice: str
    citations: List[SourceCitation] = field(default_factory=list)


@dataclass
class SessionContext:
    """跨 Agent 共享的会话状态。

    ``turns`` 为短期记忆环形缓冲，最多保留最近 ``MAX_TURNS`` 轮
    （Req 5.1 的实际裁剪逻辑由 Memory_Manager 在任务 4.1 中实现）。
    """

    MAX_TURNS: ClassVar[int] = 20

    session_id: str
    turns: List[ConversationTurn] = field(default_factory=list)
    qa_entries: List[QAEntry] = field(default_factory=list)
    profile: Optional[GlucometerProfile] = None


@dataclass
class ConsultationReport:
    """咨询报告（Req 4.2）。

    结构约束：问题列表、建议要点、引用来源、免责声明四部分均不得为空。
    """

    session_id: str
    questions: List[str]
    advice_points: List[str]
    citations: List[SourceCitation]
    disclaimer: str

    def __post_init__(self) -> None:
        if not self.questions:
            raise ValueError("ConsultationReport.questions 不能为空")
        if not self.advice_points:
            raise ValueError("ConsultationReport.advice_points 不能为空")
        if not self.citations:
            raise ValueError("ConsultationReport.citations 不能为空")
        if not self.disclaimer or not self.disclaimer.strip():
            raise ValueError("ConsultationReport.disclaimer 不能为空")


@dataclass
class AgentInvocationLog:
    """Agent 调用日志（Req 7.1）。

    包含 session 标识、agent 名称、模型名称、输入与输出 Token 数。
    """

    session_id: str
    agent_name: str
    model_name: str
    input_tokens: int
    output_tokens: int


@dataclass
class RoutingLog:
    """路由日志（Req 7.2）。

    包含 session 标识、源 Agent、目标 Agent 与分发时间戳。
    """

    session_id: str
    source_agent: str
    target_agent: str
    timestamp: float
