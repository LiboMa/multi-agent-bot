"""报告智能体（Report_Agent）。

本模块实现任务 12.1，覆盖需求 4（咨询报告生成）的报告装配部分：

- Req 4.1：在 10 秒内生成一份 :class:`~app.core.models.ConsultationReport`
  （LLM 汇总步骤在超时保护下执行，见 :data:`REPORT_TIMEOUT_SECONDS`）。
- Req 4.2：报告的**问题列表 / 建议要点 / 引用来源 / 免责声明**四部分均**非空**。
- Req 4.3：以 **JSON 结构化数据**格式返回报告（见 :func:`report_to_json` /
  :func:`report_to_dict`）。
- Req 4.5：报告内容**仅为当前 Session 已产生问答的子集**，不新增未讨论内容
  （四部分均从 :class:`~app.core.models.SessionContext.qa_entries` 确定性派生）。
- Req 4.6：Session **无任何问答**时拒绝生成，返回
  :data:`EMPTY_SESSION_MESSAGE`（"当前咨询无可汇总内容"）。
- Req 4.7：生成失败或超时时返回失败提示，且**不修改 Session 数据**
  （本模块对 Session 只读，绝不写入 ``turns`` / ``qa_entries``）。

使用**高能力模型**（Req 6.2）：Report_Agent 在配置 ``models`` 映射中的角色名为
:data:`AGENT_ROLE`，通过 :class:`~app.core.model_router.ModelRouter` 按角色解析
高能力模型。模型用于对已有问答做自然语言**汇总润色**（可选），其结果仅作为
辅助 ``summary`` 返回；结构化报告的四部分始终由**确定性子集装配**保证正确性与
不虚构（Req 4.5）。

设计要点（保证在无 Strands SDK 的本地 Python 3.9 环境下可导入与测试）：

- **汇总步骤可注入**：:class:`ReportAgent` 接受一个可选 ``llm`` callable，
  签名为 ``(system_prompt, qa_text) -> str``。未提供或调用失败/超时时，回退到
  确定性装配，合规与子集不变量**不依赖 LLM**。
- **strands 延迟导入**：``@tool`` 封装仅在调用 :func:`build_report_tool` 时才惰性
  导入 ``strands``；未安装 SDK 时回退为未装饰的 :func:`report_tool`。
- **Session 只读**：所有函数都不修改传入的 :class:`SessionContext`，从而 Req 4.7 的
  "失败/超时不修改 Session 数据"对任意执行路径天然成立。
"""

from __future__ import annotations

import concurrent.futures
import json
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from app.agents.prompts import (
    BOUNDARY_CONSTRAINT,
    DISCLAIMER,
    build_disclaimer,
    build_system_prompt,
)
from app.core.models import ConsultationReport, SessionContext, SourceCitation

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

#: Agent 名称（用于日志与返回结构，Req 7.1）。
REPORT_AGENT_NAME = "Report_Agent"

#: 该 Agent 在配置 ``models`` 映射中的角色名（Model_Router 解析高能力模型，Req 6.2）。
AGENT_ROLE = "Report_Agent"

#: Session 无可汇总内容时返回的固定提示（Req 4.6）。
EMPTY_SESSION_MESSAGE = "当前咨询无可汇总内容"

#: 报告生成超时上限（秒），见 Req 4.1 / 4.7。
REPORT_TIMEOUT_SECONDS = 10.0

#: 统一错误码（用于向上层/前端返回结构化错误提示）。
ERROR_EMPTY_SESSION = "empty_session"
ERROR_INSUFFICIENT_DATA = "insufficient_report_data"
ERROR_GENERATION_FAILED = "report_generation_failed"
ERROR_GENERATION_TIMEOUT = "report_generation_timeout"

#: 该 Agent 的角色专属指令；与统一边界约束一起拼装成系统提示词（Req 3.4）。
_ROLE_INSTRUCTIONS = (
    "你是血糖仪智能使用助手中的报告智能体（Report_Agent）。"
    "你的职责是把本次咨询中已经产生的问答，汇总成一份结构化的咨询报告，"
    "包含问题列表、建议要点、引用来源与免责声明四个部分。"
    "你只能汇总本次会话中已经讨论过的内容，不得新增任何未讨论的问题或建议，"
    "也不得虚构说明书之外的信息。"
)

#: 完整系统提示词（Req 3.4）。任意 Agent 均通过 build_system_prompt 注入边界约束。
SYSTEM_PROMPT = build_system_prompt(_ROLE_INSTRUCTIONS)

#: 可注入的 LLM callable 类型：``(system_prompt, qa_text) -> str``。
LLMCallable = Callable[[str, str], str]


# ---------------------------------------------------------------------------
# 返回结构
# ---------------------------------------------------------------------------


@dataclass
class ReportResult:
    """报告生成结果。

    - 成功时 ``success=True`` 且 ``report`` 为装配好的 :class:`ConsultationReport`；
      ``summary`` 为可选的高能力模型自然语言汇总（不属于结构化四部分）。
    - 失败/拒绝时 ``success=False``，``error_code`` / ``message`` 指示原因
      （空会话见 Req 4.6；生成失败/超时见 Req 4.7）。
    """

    success: bool
    report: Optional[ConsultationReport] = None
    summary: Optional[str] = None
    error_code: Optional[str] = None
    message: Optional[str] = None
    agent_name: str = REPORT_AGENT_NAME

    @classmethod
    def ok(
        cls,
        report: ConsultationReport,
        summary: Optional[str] = None,
    ) -> "ReportResult":
        return cls(success=True, report=report, summary=summary)

    @classmethod
    def failure(cls, error_code: str, message: str) -> "ReportResult":
        return cls(success=False, error_code=error_code, message=message)

    def to_dict(self) -> Dict[str, Any]:
        """转换为可序列化字典（供 @tool 返回与接口层组装，Req 4.3）。"""
        return {
            "agent_name": self.agent_name,
            "success": self.success,
            "report": report_to_dict(self.report) if self.report else None,
            "summary": self.summary,
            "error_code": self.error_code,
            "message": self.message,
        }


# ---------------------------------------------------------------------------
# JSON 序列化（Req 4.3；同时为任务 12.2 Markdown 导出暴露干净的数据结构）
# ---------------------------------------------------------------------------


def citation_to_dict(citation: SourceCitation) -> Dict[str, Any]:
    """将 :class:`SourceCitation` 转换为可序列化字典。"""
    return {
        "doc_id": citation.doc_id,
        "file_name": citation.file_name,
        "page": citation.page,
        "section": citation.section,
        "snippet": citation.snippet,
    }


def citation_from_dict(data: Dict[str, Any]) -> SourceCitation:
    """由字典重建 :class:`SourceCitation`（JSON 往返用）。"""
    return SourceCitation(
        doc_id=str(data.get("doc_id", "") or ""),
        file_name=str(data.get("file_name", "")),
        page=data.get("page"),
        section=data.get("section"),
        snippet=str(data.get("snippet", "") or ""),
    )


def report_to_dict(report: ConsultationReport) -> Dict[str, Any]:
    """将 :class:`ConsultationReport` 转换为 JSON 可序列化字典（Req 4.3）。"""
    return {
        "session_id": report.session_id,
        "questions": list(report.questions),
        "advice_points": list(report.advice_points),
        "citations": [citation_to_dict(c) for c in report.citations],
        "disclaimer": report.disclaimer,
    }


def report_to_json(report: ConsultationReport, *, indent: Optional[int] = None) -> str:
    """将报告序列化为 JSON 字符串（Req 4.3）。"""
    return json.dumps(report_to_dict(report), ensure_ascii=False, indent=indent)


def report_from_dict(data: Dict[str, Any]) -> ConsultationReport:
    """由字典重建 :class:`ConsultationReport`（JSON 往返用，Property 12）。"""
    return ConsultationReport(
        session_id=str(data.get("session_id", "")),
        questions=list(data.get("questions", [])),
        advice_points=list(data.get("advice_points", [])),
        citations=[citation_from_dict(c) for c in data.get("citations", [])],
        disclaimer=str(data.get("disclaimer", "")),
    )


def report_from_json(text: str) -> ConsultationReport:
    """由 JSON 字符串反序列化为 :class:`ConsultationReport`。"""
    return report_from_dict(json.loads(text))


# ---------------------------------------------------------------------------
# 确定性子集装配（Req 4.2、4.5）
# ---------------------------------------------------------------------------


def _dedup_strings(values: List[str]) -> List[str]:
    """过滤空白项并按出现顺序去重。"""
    seen = set()
    result: List[str] = []
    for value in values:
        text = (value or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        result.append(text)
    return result


def _dedup_citations(citations: List[SourceCitation]) -> List[SourceCitation]:
    """按 (doc_id, file_name, page, section) 去重，保留出现顺序。"""
    seen = set()
    result: List[SourceCitation] = []
    for citation in citations:
        key = (citation.doc_id, citation.file_name, citation.page, citation.section)
        if key in seen:
            continue
        seen.add(key)
        result.append(citation)
    return result


def assemble_report(
    session: SessionContext,
    *,
    disclaimer: Optional[str] = None,
) -> ConsultationReport:
    """由 Session 已有问答**确定性**装配结构化报告（Req 4.2、4.5）。

    - 问题列表、建议要点、引用来源均直接取自 ``session.qa_entries``，因此报告内容
      恒为 Session 已产生问答的**子集**，不新增未讨论内容（Req 4.5）。
    - 免责声明默认使用统一的 :data:`~app.agents.prompts.DISCLAIMER`，恒非空。

    参数：
        session: 待汇总的会话上下文（本函数只读，不修改）。
        disclaimer: 可选的自定义免责声明；为空时使用统一免责声明。

    返回：
        :class:`ConsultationReport`。

    异常：
        ValueError: 当任一必需部分为空（如所有问答的问题/建议均为空白，或无任何
            引用来源）时由 :class:`ConsultationReport` 的结构约束抛出（Req 4.2）。
            调用方（:func:`generate_report`）会将其转换为失败结果（Req 4.7）。
    """
    questions = _dedup_strings([entry.question for entry in session.qa_entries])
    advice_points = _dedup_strings([entry.advice for entry in session.qa_entries])

    all_citations: List[SourceCitation] = []
    for entry in session.qa_entries:
        all_citations.extend(entry.citations or [])
    citations = _dedup_citations(all_citations)

    resolved_disclaimer = disclaimer if (disclaimer and disclaimer.strip()) else DISCLAIMER

    # 四部分非空由 ConsultationReport.__post_init__ 强制校验（Req 4.2）。
    return ConsultationReport(
        session_id=session.session_id,
        questions=questions,
        advice_points=advice_points,
        citations=citations,
        disclaimer=resolved_disclaimer,
    )


# ---------------------------------------------------------------------------
# Report_Agent 实现
# ---------------------------------------------------------------------------


@dataclass
class ReportAgent:
    """报告智能体。

    参数：
        llm: 可选的 LLM callable，签名为 ``(system_prompt, qa_text) -> str``。
            若提供，用于对已有问答做自然语言**汇总润色**，其结果作为
            :attr:`ReportResult.summary` 返回；**不影响**结构化四部分的确定性装配，
            因此子集不变量（Req 4.5）与四部分非空（Req 4.2）不依赖 LLM。
        system_prompt: 系统提示词（默认 :data:`SYSTEM_PROMPT`，含边界约束，Req 3.4）。
        timeout_seconds: 汇总步骤超时上限（Req 4.1 / 4.7）。
    """

    llm: Optional[LLMCallable] = None
    system_prompt: str = SYSTEM_PROMPT
    timeout_seconds: float = REPORT_TIMEOUT_SECONDS
    agent_name: str = REPORT_AGENT_NAME

    def __post_init__(self) -> None:
        # 断言：系统提示词必须包含统一边界约束（Req 3.4 / Property 10）。
        if BOUNDARY_CONSTRAINT not in self.system_prompt:
            raise ValueError("Report_Agent 的系统提示词必须包含统一边界约束")

    # ----- 主处理入口 -----------------------------------------------------

    def generate(
        self,
        session: Optional[SessionContext],
        *,
        disclaimer: Optional[str] = None,
    ) -> ReportResult:
        """生成一份咨询报告（Req 4.1–4.3, 4.5–4.7）。

        流程：
        1. Session 为空或无任何问答记录 → 拒绝生成，返回
           :data:`EMPTY_SESSION_MESSAGE`（Req 4.6）。
        2. 确定性装配四部分报告（Req 4.2、4.5）；任一部分为空则视为数据不足，
           返回失败提示且不修改 Session（Req 4.7）。
        3. 若提供了 LLM，则在超时保护下生成辅助汇总文本（Req 4.1）；失败/超时时
           安全回退（不影响结构化报告，Req 4.7）。

        本方法对 ``session`` **只读**，任何路径都不修改其数据（Req 4.7）。
        """
        # Req 4.6：无可汇总内容。
        if session is None or not session.qa_entries:
            return ReportResult.failure(ERROR_EMPTY_SESSION, EMPTY_SESSION_MESSAGE)

        # Req 4.2 / 4.5：确定性装配四部分。
        try:
            report = assemble_report(session, disclaimer=disclaimer)
        except ValueError as exc:
            # 有问答记录但缺少生成合规报告所需的数据（如无任何引用来源）。
            return ReportResult.failure(ERROR_INSUFFICIENT_DATA, str(exc))

        # 可选：高能力模型自然语言汇总（Req 4.1 超时保护；失败安全回退，Req 4.7）。
        summary = self._maybe_summarize(session)
        return ReportResult.ok(report, summary=summary)

    # ----- LLM 汇总（可选，不影响结构化四部分）----------------------------

    def _maybe_summarize(self, session: SessionContext) -> Optional[str]:
        """在提供 LLM 时生成辅助汇总文本；未提供/失败/超时时返回 ``None``。

        本步骤严格只读 Session，且在 :attr:`timeout_seconds` 内超时保护执行；
        任何异常或超时都被吞掉并回退为 ``None``，从而不影响已装配的结构化报告，
        也不修改 Session 数据（Req 4.7）。
        """
        if self.llm is None:
            return None

        qa_text = self._format_qa(session)

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(self.llm, self.system_prompt, qa_text)
            try:
                summary = future.result(timeout=self.timeout_seconds)
            except concurrent.futures.TimeoutError:
                future.cancel()
                return None
            except Exception:  # noqa: BLE001 - LLM 失败时安全回退，不影响报告
                return None

        if not summary or not str(summary).strip():
            return None
        return str(summary).strip()

    @staticmethod
    def _format_qa(session: SessionContext) -> str:
        """将 Session 已有问答拼装为供 LLM 汇总的纯文本（只读）。"""
        lines: List[str] = ["【本次咨询已产生的问答】"]
        for idx, entry in enumerate(session.qa_entries, start=1):
            lines.append(f"{idx}. 问题：{(entry.question or '').strip()}")
            lines.append(f"   建议：{(entry.advice or '').strip()}")
        lines.append("")
        lines.append("请仅基于以上已讨论内容做简要汇总，不要新增未讨论的内容。")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# 便捷函数
# ---------------------------------------------------------------------------


def generate_report(
    session: Optional[SessionContext],
    *,
    llm: Optional[LLMCallable] = None,
    disclaimer: Optional[str] = None,
    timeout_seconds: float = REPORT_TIMEOUT_SECONDS,
) -> ReportResult:
    """无状态便捷入口：构建 :class:`ReportAgent` 并生成报告。"""
    agent = ReportAgent(llm=llm, timeout_seconds=timeout_seconds)
    return agent.generate(session, disclaimer=disclaimer)


def build_model_summarizer(
    model_router: Any,
    agent_role: str = AGENT_ROLE,
) -> LLMCallable:
    """构建一个基于 Model_Router 高能力模型的汇总器（Req 6.2、6.6）。

    返回的 callable 会通过 ``model_router`` 按 ``agent_role`` 解析并绑定**高能力
    模型**（缺映射时由 Model_Router 抛出映射缺失错误，绝不回退，见 Req 6.5），
    并在超时/失败保护下调用（复用 Model_Router 的 Req 6.6 处理）。

    模型交互采用最小契约 ``model(prompt)`` -> 文本，具体 provider 细节由注入的
    ``model_router.model_factory`` 决定。
    """

    def _summarize(system_prompt: str, qa_text: str) -> str:
        prompt = system_prompt + "\n\n" + qa_text

        def _call(model: Any) -> str:
            return str(model(prompt))

        result = model_router.invoke(agent_role, _call, request={"qa_text": qa_text})
        if not result.success:
            # 失败信息透传；ReportAgent._maybe_summarize 会将非空文本作为 summary。
            return result.message or ""
        return str(result.output)

    return _summarize


# ---------------------------------------------------------------------------
# Strands @tool 封装（惰性导入 SDK）
# ---------------------------------------------------------------------------


def report_tool(session: SessionContext, disclaimer: str = "") -> Dict[str, Any]:
    """报告工具（供 Router 以 Agents-as-Tools 方式显式调用）。

    这是**未经装饰**的纯函数形式，始终可被导入与调用（不依赖 strands）。
    以确定性子集装配生成结构化报告并返回其 JSON 可序列化字典（Req 4.3）。

    参数：
        session: 待汇总的会话上下文（只读，不修改，Req 4.7）。
        disclaimer: 可选的自定义免责声明；为空时使用统一免责声明。

    返回：
        :meth:`ReportResult.to_dict` 的可序列化字典。
    """
    result = generate_report(session, disclaimer=(disclaimer or None))
    return result.to_dict()


def build_report_tool(agent: Optional[ReportAgent] = None):
    """惰性构建 Strands ``@tool`` 封装的报告工具。

    仅在本函数被调用时才尝试导入 ``strands``；未安装 SDK 时回退为未装饰的
    等价可调用对象，从而保证开发环境可用。

    参数：
        agent: 可选的自定义 :class:`ReportAgent`（如注入了高能力模型汇总器的实例）。
            提供时工具将复用该实例；否则使用默认（确定性）实例。

    返回：
        可调用的工具对象（若 strands 可用则为 ``@tool`` 装饰后的版本）。
    """
    active_agent = agent or ReportAgent()

    def _tool(session: SessionContext, disclaimer: str = "") -> Dict[str, Any]:
        result = active_agent.generate(session, disclaimer=(disclaimer or None))
        return result.to_dict()

    _tool.__name__ = "report_tool"
    _tool.__doc__ = report_tool.__doc__

    try:  # 惰性导入，避免开发环境硬失败
        from strands import tool as strands_tool  # type: ignore
    except Exception:  # noqa: BLE001 - 未安装 SDK 时回退未装饰版本
        return _tool
    return strands_tool(_tool)


__all__: List[str] = [
    "REPORT_AGENT_NAME",
    "AGENT_ROLE",
    "EMPTY_SESSION_MESSAGE",
    "REPORT_TIMEOUT_SECONDS",
    "SYSTEM_PROMPT",
    "ReportResult",
    "ReportAgent",
    "assemble_report",
    "generate_report",
    "build_model_summarizer",
    "citation_to_dict",
    "citation_from_dict",
    "report_to_dict",
    "report_to_json",
    "report_from_dict",
    "report_from_json",
    "report_tool",
    "build_report_tool",
]
