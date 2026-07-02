"""多智能体运行时（Router / Knowledge_Retrieval / Safety_Compliance / Report）。

本包内公开：
- :mod:`app.agents.prompts`：所有 Agent 复用的系统提示词边界约束、统一免责声明与
  转诊话术（需求 3 的单一事实来源）。
- :mod:`app.agents.router`：编排 / 路由智能体（Agents-as-Tools 唯一入口），负责
  意图分类、置信度兜底、分发到子 Agent，并触发短期记忆写入与可观察性日志。
- :mod:`app.agents.knowledge_retrieval`：知识检索智能体与其 Strands ``@tool`` 封装。
- :mod:`app.agents.safety_compliance`：安全合规智能体与其 Strands ``@tool`` 封装。
- :mod:`app.agents.report`：报告智能体与其 Strands ``@tool`` 封装。
"""

from __future__ import annotations

from app.agents.prompts import (
    BOUNDARY_CONSTRAINT,
    BOUNDARY_PHRASE,
    DISCLAIMER,
    OUT_OF_SCOPE_NOTICE,
    REFERRAL_GUIDANCE,
    build_disclaimer,
    build_out_of_scope_response,
    build_system_prompt,
)
from app.agents.report import (
    AGENT_ROLE as REPORT_AGENT_ROLE,
    EMPTY_SESSION_MESSAGE,
    REPORT_AGENT_NAME,
    ReportAgent,
    ReportResult,
    assemble_report,
    build_model_summarizer,
    build_report_tool,
    generate_report,
    report_from_dict,
    report_from_json,
    report_to_dict,
    report_to_json,
    report_tool,
)
from app.agents.safety_compliance import (
    SAFETY_AGENT_NAME,
    SYSTEM_PROMPT,
    SafetyComplianceAgent,
    SafetyRequestKind,
    SafetyResponse,
    build_safety_compliance_tool,
    classify_request,
    safety_compliance_tool,
)

from app.agents.router import (
    CHIT_CHAT_REPLY,
    DISPATCH_FAILURE_PROMPT,
    INVALID_MESSAGE_PROMPT,
    KNOWLEDGE_AGENT_NAME,
    ROUTER_AGENT_NAME,
    ROUTER_AGENT_ROLE,
    DispatchDecision,
    IntentClassification,
    RouterAgent,
    RouterResult,
    build_model_intent_classifier,
    build_router_tool,
    normalize_intent,
    resolve_dispatch_target,
)

__all__ = [
    # prompts
    "BOUNDARY_CONSTRAINT",
    "BOUNDARY_PHRASE",
    "DISCLAIMER",
    "OUT_OF_SCOPE_NOTICE",
    "REFERRAL_GUIDANCE",
    "build_disclaimer",
    "build_out_of_scope_response",
    "build_system_prompt",
    # safety_compliance
    "SAFETY_AGENT_NAME",
    "SYSTEM_PROMPT",
    "SafetyComplianceAgent",
    "SafetyRequestKind",
    "SafetyResponse",
    "classify_request",
    "safety_compliance_tool",
    "build_safety_compliance_tool",
    # report
    "REPORT_AGENT_NAME",
    "REPORT_AGENT_ROLE",
    "EMPTY_SESSION_MESSAGE",
    "ReportAgent",
    "ReportResult",
    "assemble_report",
    "generate_report",
    "build_model_summarizer",
    "build_report_tool",
    "report_tool",
    "report_to_dict",
    "report_to_json",
    "report_from_dict",
    "report_from_json",
    # router
    "ROUTER_AGENT_ROLE",
    "ROUTER_AGENT_NAME",
    "KNOWLEDGE_AGENT_NAME",
    "INVALID_MESSAGE_PROMPT",
    "DISPATCH_FAILURE_PROMPT",
    "CHIT_CHAT_REPLY",
    "IntentClassification",
    "RouterResult",
    "DispatchDecision",
    "RouterAgent",
    "normalize_intent",
    "resolve_dispatch_target",
    "build_model_intent_classifier",
    "build_router_tool",
]
