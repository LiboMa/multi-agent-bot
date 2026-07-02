"""Router_Agent（编排 / 路由）。

本模块实现任务 10.1，覆盖需求 1（多智能体意图路由）与需求 3.5：

- Req 1.1：使用**轻量模型**完成意图分类，输出 ``{intent, confidence}``，且意图
  归一化后必属于五元枚举集合
  ``{usage_guidance, troubleshooting, numeric_interpretation, chit_chat, out_of_scope}``。
- Req 1.2：完成分类后将请求分发给对应处理单元。
- Req 1.3：使用指导 / 故障排查 → Knowledge_Retrieval_Agent。
- Req 1.4：数值解读 / 超纲请求 → Safety_Compliance_Agent。
- Req 1.5：闲聊 → 直接返回简短引导性回复，**不分发**给子 Agent。
- Req 1.6 / 3.5：意图分类置信度低于 :data:`~app.core.config.DEFAULT_CONFIDENCE_THRESHOLD`
  （默认 0.6），或**无法判定**是否超范围时，作为 Out_Of_Scope_Request 兜底分发给
  Safety_Compliance_Agent（覆盖正常映射结果）。
- Req 1.7：消息为空或仅含空白字符时，**拒绝**该请求并返回消息无效提示，
  且不改变当前 Session 状态。
- Req 1.8：向目标处理单元分发失败时，**保留该请求**并返回分发失败错误提示。

同时按 design.md 的请求处理时序：
- 将本轮问答写入 :class:`~app.core.models.SessionContext`（短期记忆，Req 5.1）；
- 触发 :class:`~app.core.observability.ObservabilityLogger` 记录路由日志、参与 Agent
  调用日志与汇总日志（Req 7.1–7.3）。

设计要点（保证在无 Strands SDK 的本地环境下可导入与测试）：
- **意图分类器可注入**：核心 :class:`RouterAgent` 接受一个 ``classifier`` callable
  （:data:`IntentClassifier`），因此无需真实 LLM 即可对路由映射、阈值兜底、空白拒绝、
  分发失败等纯逻辑进行单元/属性测试。
- **轻量模型经 Model_Router 注入**：:func:`build_model_intent_classifier` 由
  :class:`~app.core.model_router.ModelRouter` 按角色 ``"Router_Agent"`` 解析轻量模型
  （Req 6.1），并在超时/失败保护下调用（复用 Model_Router 的 Req 6.6 处理）。
- **strands 延迟导入**：``@tool`` 封装仅在调用 :func:`build_router_tool` 时才惰性导入
  ``strands``，模块本身的导入不依赖 SDK。
- **子 Agent 以 Agents-as-Tools 显式调用**：Router 持有 ``knowledge_tool`` 与
  ``safety_tool`` 两个可调用处理器，按固定映射显式调用，不做非确定性交接。
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from app.agents.knowledge_retrieval import (
    AGENT_ROLE as KNOWLEDGE_AGENT_ROLE,
    RetrievalResult,
)
from app.agents.safety_compliance import SAFETY_AGENT_NAME
from app.core.config import DEFAULT_CONFIDENCE_THRESHOLD
from app.core.models import Intent, QAEntry, SessionContext, SourceCitation

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

#: Router 在配置 ``models`` 映射中的角色名（用于 Model_Router 解析轻量模型，Req 6.1）。
ROUTER_AGENT_ROLE = "Router_Agent"

#: Router 的 Agent 名称（用于日志与返回结构，Req 7.1/7.2）。
ROUTER_AGENT_NAME = "Router_Agent"

#: 知识检索 Agent 名称（分发目标，Req 1.3）。
KNOWLEDGE_AGENT_NAME = "Knowledge_Retrieval_Agent"

#: 空/纯空白消息拒绝提示（Req 1.7）。
INVALID_MESSAGE_PROMPT = "消息为空或仅包含空白字符，请输入有效的问题后重试。"

#: 分发失败提示（Req 1.8）。
DISPATCH_FAILURE_PROMPT = (
    "抱歉，系统在处理您的请求时分发失败，您的请求已被保留，请稍后重试。"
)

#: 闲聊直接引导回复（Req 1.5）。
CHIT_CHAT_REPLY = (
    "您好，我是血糖仪使用助手，可以为您解答血糖仪的使用方法、操作步骤、"
    "校准维护与错误代码含义等问题。请问您在使用血糖仪时遇到了什么问题？"
)

#: 统一错误码。
ERROR_INVALID_MESSAGE = "invalid_message"
ERROR_DISPATCH_FAILED = "dispatch_failed"

#: 意图 -> 分发目标 Agent 名称的固定映射（Req 1.3–1.5）。
#: ``None`` 表示直接回复、不分发（闲聊，Req 1.5）。
INTENT_DISPATCH: Dict[Intent, Optional[str]] = {
    Intent.USAGE_GUIDANCE: KNOWLEDGE_AGENT_NAME,
    Intent.TROUBLESHOOTING: KNOWLEDGE_AGENT_NAME,
    Intent.NUMERIC_INTERPRETATION: SAFETY_AGENT_NAME,
    Intent.OUT_OF_SCOPE: SAFETY_AGENT_NAME,
    Intent.CHIT_CHAT: None,
}

#: 归一化用：将常见字符串别名映射到合法意图枚举。
_INTENT_ALIASES: Dict[str, Intent] = {
    "usage_guidance": Intent.USAGE_GUIDANCE,
    "usage": Intent.USAGE_GUIDANCE,
    "guidance": Intent.USAGE_GUIDANCE,
    "使用指导": Intent.USAGE_GUIDANCE,
    "troubleshooting": Intent.TROUBLESHOOTING,
    "troubleshoot": Intent.TROUBLESHOOTING,
    "故障排查": Intent.TROUBLESHOOTING,
    "numeric_interpretation": Intent.NUMERIC_INTERPRETATION,
    "numeric": Intent.NUMERIC_INTERPRETATION,
    "数值解读": Intent.NUMERIC_INTERPRETATION,
    "chit_chat": Intent.CHIT_CHAT,
    "chitchat": Intent.CHIT_CHAT,
    "chat": Intent.CHIT_CHAT,
    "闲聊": Intent.CHIT_CHAT,
    "out_of_scope": Intent.OUT_OF_SCOPE,
    "oos": Intent.OUT_OF_SCOPE,
    "超纲": Intent.OUT_OF_SCOPE,
    "超纲请求": Intent.OUT_OF_SCOPE,
    "超范围": Intent.OUT_OF_SCOPE,
}


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------


@dataclass
class IntentClassification:
    """意图分类结果（Req 1.1）。

    字段：
        intent: 归一化后的意图枚举（恒属于五元集合）。
        confidence: 置信度，落在 ``[0.0, 1.0]``。
        indeterminate: 是否无法判定该请求是否超范围（Req 3.5）；为真时兜底至 Safety。
        input_tokens / output_tokens: 分类调用的 Token 用量（用于日志，缺省 0）。
    """

    intent: Intent
    confidence: float
    indeterminate: bool = False
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class RouterResult:
    """Router 处理一条用户消息的结构化结果。

    字段：
        answer: 面向用户的回复文本。
        intent: 生效的意图（兜底后可能被改写为 ``out_of_scope``）。
        confidence: 分类置信度。
        target_agent: 分发目标 Agent 名称；闲聊或被拒绝时为 ``None``。
        agents_used: 本次请求参与处理的 Agent 名称列表（含 Router）。
        citations: 来源引用列表（仅知识检索成功时非空）。
        disclaimer: 免责声明（数值/超纲类回答非空，Req 3.3）；可为 ``None``。
        dispatched: 是否实际分发给了某个子 Agent。
        ok: 是否成功处理（拒绝/分发失败时为 ``False``）。
        error_code: 错误码（``invalid_message`` / ``dispatch_failed``）；成功时 ``None``。
        preserved_request: 分发失败时原样保留的请求文本（Req 1.8）。
    """

    answer: str
    intent: Intent
    confidence: float
    target_agent: Optional[str]
    agents_used: List[str] = field(default_factory=list)
    citations: List[SourceCitation] = field(default_factory=list)
    disclaimer: Optional[str] = None
    dispatched: bool = False
    ok: bool = True
    error_code: Optional[str] = None
    preserved_request: Optional[str] = None


#: 意图分类器：给定用户消息与已注入的会话上下文文本，返回 :class:`IntentClassification`。
#: 可注入以便无 SDK 测试。
IntentClassifier = Callable[[str, str], IntentClassification]

#: 知识检索处理器：``(query, session_id) -> RetrievalResult``（Agents-as-Tools）。
KnowledgeHandler = Callable[[str, str], RetrievalResult]

#: 安全合规处理器：``(request, session_id) -> dict``（见 safety_compliance_tool 返回）。
SafetyHandler = Callable[[str, str], Dict[str, Any]]


# ---------------------------------------------------------------------------
# 意图归一化（Property 1：结果始终属于合法枚举集合）
# ---------------------------------------------------------------------------


def normalize_intent(value: Any) -> Intent:
    """将任意分类输出归一化为合法意图枚举（Req 1.1 / Property 1）。

    - 已是 :class:`Intent` 时原样返回；
    - 字符串按值或别名解析（大小写/空白不敏感）；
    - 任何无法识别的取值一律回退为 :attr:`Intent.OUT_OF_SCOPE`
      （更安全的兜底类别），从而保证返回值**绝不**落在五元集合之外。
    """
    if isinstance(value, Intent):
        return value
    if value is None:
        return Intent.OUT_OF_SCOPE
    key = str(value).strip().lower()
    if not key:
        return Intent.OUT_OF_SCOPE
    # 直接匹配枚举值
    for member in Intent:
        if key == member.value:
            return member
    # 别名匹配（含中文）
    alias = _INTENT_ALIASES.get(str(value).strip()) or _INTENT_ALIASES.get(key)
    if alias is not None:
        return alias
    return Intent.OUT_OF_SCOPE


def _clamp_confidence(value: Any) -> float:
    """将置信度裁剪到 ``[0.0, 1.0]``；不可解析时视为 0.0（触发兜底）。"""
    try:
        c = float(value)
    except (TypeError, ValueError):
        return 0.0
    if c < 0.0:
        return 0.0
    if c > 1.0:
        return 1.0
    return c


# ---------------------------------------------------------------------------
# 分发目标解析（Property 2/3）
# ---------------------------------------------------------------------------


def resolve_dispatch_target(
    intent: Intent,
    confidence: float,
    *,
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
    indeterminate: bool = False,
) -> "DispatchDecision":
    """依据意图、置信度与可判定性解析分发目标（Req 1.3–1.6、3.5）。

    规则：
    - 置信度低于阈值，或 ``indeterminate=True`` → 作为 Out_Of_Scope 兜底至
      Safety_Compliance_Agent（覆盖正常映射，Property 3）。
    - 否则按 :data:`INTENT_DISPATCH` 固定映射解析（Property 2）：
      使用指导/故障排查 → Knowledge；数值解读/超纲 → Safety；闲聊 → 不分发。

    返回：
        :class:`DispatchDecision`，包含生效意图与目标 Agent 名称（闲聊为 ``None``）。
    """
    if indeterminate or confidence < confidence_threshold:
        return DispatchDecision(
            effective_intent=Intent.OUT_OF_SCOPE,
            target_agent=SAFETY_AGENT_NAME,
            fallback=True,
        )
    target = INTENT_DISPATCH[intent]
    return DispatchDecision(
        effective_intent=intent,
        target_agent=target,
        fallback=False,
    )


@dataclass
class DispatchDecision:
    """一次分发决策（供 :func:`resolve_dispatch_target` 返回）。"""

    effective_intent: Intent
    target_agent: Optional[str]
    fallback: bool


# ---------------------------------------------------------------------------
# RouterAgent
# ---------------------------------------------------------------------------


def _is_blank(message: Optional[str]) -> bool:
    """判定消息是否为空或仅含空白字符（Req 1.7）。"""
    return message is None or str(message).strip() == ""


@dataclass
class RouterAgent:
    """编排 / 路由智能体（Agents-as-Tools 层级编排的唯一入口）。

    参数：
        classifier: 意图分类器 callable（可注入以便测试）；缺省时须显式提供，
            生产环境使用 :func:`build_model_intent_classifier` 构建的轻量模型分类器。
        knowledge_handler: 知识检索处理器 ``(query, session_id) -> RetrievalResult``。
        safety_handler: 安全合规处理器 ``(request, session_id) -> dict``。
        logger: 可选的 :class:`~app.core.observability.ObservabilityLogger`，用于记录
            路由/调用/汇总日志（Req 7）。
        model_router: 可选的 :class:`~app.core.model_router.ModelRouter`，用于在日志中
            解析各角色模型名。
        confidence_threshold: 置信度兜底阈值（Req 1.6），默认 0.6。
    """

    classifier: IntentClassifier
    knowledge_handler: Optional[KnowledgeHandler] = None
    safety_handler: Optional[SafetyHandler] = None
    logger: Optional[Any] = None
    model_router: Optional[Any] = None
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD
    agent_name: str = ROUTER_AGENT_NAME

    # ----- 主处理入口 -----------------------------------------------------

    def handle(
        self,
        message: str,
        session: SessionContext,
        *,
        context_text: str = "",
        timestamp: Optional[float] = None,
    ) -> RouterResult:
        """处理一条用户消息：校验 → 分类 → 兜底 → 分发 → 记忆 → 日志。

        参数：
            message: 用户原始消息。
            session: 当前会话上下文（短期记忆将被就地更新，除非请求被拒绝/分发失败）。
            context_text: 已注入的会话上下文文本（供分类器参考），默认空。
            timestamp: 本轮时间戳，缺省取当前时间。

        返回：
            :class:`RouterResult`。
        """
        ts = time.time() if timestamp is None else timestamp

        # Req 1.7：空/纯空白消息拒绝，且不改变 Session 状态。
        if _is_blank(message):
            return RouterResult(
                answer=INVALID_MESSAGE_PROMPT,
                intent=Intent.OUT_OF_SCOPE,
                confidence=0.0,
                target_agent=None,
                agents_used=[self.agent_name],
                dispatched=False,
                ok=False,
                error_code=ERROR_INVALID_MESSAGE,
            )

        # Req 1.1：轻量模型意图分类（结果归一化到五元枚举，Property 1）。
        classification = self._classify(message, context_text)

        # 记录 Router 自身的调用日志（Req 7.1）。
        self._log_agent_invocation(
            session.session_id,
            self.agent_name,
            ROUTER_AGENT_ROLE,
            classification.input_tokens,
            classification.output_tokens,
        )

        # Req 1.6 / 3.5：置信度兜底与不可判定兜底。
        decision = resolve_dispatch_target(
            classification.intent,
            classification.confidence,
            confidence_threshold=self.confidence_threshold,
            indeterminate=classification.indeterminate,
        )

        # Req 1.5：闲聊直接引导回复，不分发。
        if decision.target_agent is None:
            return self._handle_chit_chat(session, message, classification, ts)

        # Req 1.2–1.4 / 1.6：分发到目标子 Agent（Agents-as-Tools 显式调用）。
        return self._dispatch(
            session=session,
            message=message,
            classification=classification,
            decision=decision,
            timestamp=ts,
        )

    # ----- 分类 -----------------------------------------------------------

    def _classify(self, message: str, context_text: str) -> IntentClassification:
        """调用注入的分类器并对结果做防御性归一化（Property 1）。"""
        raw = self.classifier(message, context_text)
        if isinstance(raw, IntentClassification):
            return IntentClassification(
                intent=normalize_intent(raw.intent),
                confidence=_clamp_confidence(raw.confidence),
                indeterminate=bool(raw.indeterminate),
                input_tokens=int(raw.input_tokens or 0),
                output_tokens=int(raw.output_tokens or 0),
            )
        # 兼容分类器返回 (intent, confidence) 元组或 dict。
        if isinstance(raw, dict):
            return IntentClassification(
                intent=normalize_intent(raw.get("intent")),
                confidence=_clamp_confidence(raw.get("confidence")),
                indeterminate=bool(raw.get("indeterminate", False)),
                input_tokens=int(raw.get("input_tokens", 0) or 0),
                output_tokens=int(raw.get("output_tokens", 0) or 0),
            )
        if isinstance(raw, (tuple, list)) and len(raw) >= 2:
            return IntentClassification(
                intent=normalize_intent(raw[0]),
                confidence=_clamp_confidence(raw[1]),
            )
        # 无法识别的分类器输出：视为不可判定，兜底至 Safety（Req 3.5）。
        return IntentClassification(
            intent=Intent.OUT_OF_SCOPE, confidence=0.0, indeterminate=True
        )

    # ----- 闲聊 -----------------------------------------------------------

    def _handle_chit_chat(
        self,
        session: SessionContext,
        message: str,
        classification: IntentClassification,
        timestamp: float,
    ) -> RouterResult:
        """闲聊：直接返回引导回复，不分发子 Agent（Req 1.5）。"""
        self._record_turns(session, message, CHIT_CHAT_REPLY, timestamp)
        return RouterResult(
            answer=CHIT_CHAT_REPLY,
            intent=Intent.CHIT_CHAT,
            confidence=classification.confidence,
            target_agent=None,
            agents_used=[self.agent_name],
            dispatched=False,
            ok=True,
        )

    # ----- 分发 -----------------------------------------------------------

    def _dispatch(
        self,
        session: SessionContext,
        message: str,
        classification: IntentClassification,
        decision: DispatchDecision,
        timestamp: float,
    ) -> RouterResult:
        """将请求分发给目标子 Agent，并处理分发失败（Req 1.8）。"""
        target = decision.target_agent
        # 记录路由日志（Req 7.2）：Router -> target。
        self._log_routing(session.session_id, self.agent_name, target, timestamp)

        try:
            if target == KNOWLEDGE_AGENT_NAME:
                result = self._dispatch_knowledge(session, message, timestamp)
            else:
                result = self._dispatch_safety(session, message, timestamp)
        except Exception:  # noqa: BLE001 - 分发失败：保留请求并返回失败提示（Req 1.8）
            return RouterResult(
                answer=DISPATCH_FAILURE_PROMPT,
                intent=decision.effective_intent,
                confidence=classification.confidence,
                target_agent=target,
                agents_used=[self.agent_name],
                dispatched=False,
                ok=False,
                error_code=ERROR_DISPATCH_FAILED,
                preserved_request=message,
            )

        # 汇总日志（Req 7.3）：本次请求所有 Agent 的 Token 总量。
        self._log_summary(session.session_id)

        result.intent = decision.effective_intent
        result.confidence = classification.confidence
        result.target_agent = target
        result.dispatched = True
        return result

    def _dispatch_knowledge(
        self, session: SessionContext, message: str, timestamp: float
    ) -> RouterResult:
        """分发到 Knowledge_Retrieval_Agent（Req 1.3）。"""
        if self.knowledge_handler is None:
            raise RuntimeError("knowledge_handler 未配置")
        retrieval: RetrievalResult = self.knowledge_handler(message, session.session_id)

        self._log_agent_invocation(
            session.session_id,
            KNOWLEDGE_AGENT_NAME,
            KNOWLEDGE_AGENT_ROLE,
            0,
            0,
        )

        answer = retrieval.answer
        citations = list(retrieval.citations)
        disclaimer = None

        # 写入本轮问答到 SessionContext（短期记忆 + 报告条目）。
        self._record_turns(session, message, answer, timestamp)
        # 仅在成功检索到带引用的答案时写入报告条目（避免记录“未找到”占位）。
        if retrieval.found and citations:
            session.qa_entries.append(
                QAEntry(question=message, advice=answer, citations=citations)
            )

        return RouterResult(
            answer=answer,
            intent=Intent.USAGE_GUIDANCE,  # 由调用方按 decision 覆盖
            confidence=0.0,
            target_agent=KNOWLEDGE_AGENT_NAME,
            agents_used=[self.agent_name, KNOWLEDGE_AGENT_NAME],
            citations=citations,
            disclaimer=disclaimer,
            dispatched=True,
        )

    def _dispatch_safety(
        self, session: SessionContext, message: str, timestamp: float
    ) -> RouterResult:
        """分发到 Safety_Compliance_Agent（Req 1.4、1.6、3.5）。

        遵守 Req 3.2 不存储不变量：安全合规回复不写入 ``qa_entries``
        （安全 Agent 返回 ``stored=False``），仅将对话记录写入短期记忆。
        """
        if self.safety_handler is None:
            raise RuntimeError("safety_handler 未配置")
        safety: Dict[str, Any] = self.safety_handler(message, session.session_id)

        self._log_agent_invocation(
            session.session_id,
            SAFETY_AGENT_NAME,
            SAFETY_AGENT_NAME,
            0,
            0,
        )

        answer = str(safety.get("answer", ""))
        disclaimer = safety.get("disclaimer")

        # 写入对话记录到短期记忆；不写入 qa_entries（Req 3.2 不存储医疗建议内容）。
        self._record_turns(session, message, answer, timestamp)

        return RouterResult(
            answer=answer,
            intent=Intent.OUT_OF_SCOPE,  # 由调用方按 decision 覆盖
            confidence=0.0,
            target_agent=SAFETY_AGENT_NAME,
            agents_used=[self.agent_name, SAFETY_AGENT_NAME],
            citations=[],
            disclaimer=disclaimer,
            dispatched=True,
        )

    # ----- 记忆与日志辅助 -------------------------------------------------

    def _record_turns(
        self,
        session: SessionContext,
        user_message: str,
        system_answer: str,
        timestamp: float,
    ) -> None:
        """将本轮用户消息与系统回复写入短期记忆（Req 5.1，环形裁剪）。"""
        # 惰性导入避免潜在的循环依赖，并保持模块导入轻量。
        from app.memory.short_term import ShortTermMemory

        ShortTermMemory.add_turn(session, "user", user_message, timestamp)
        ShortTermMemory.add_turn(session, "system", system_answer, timestamp)

    def _model_name_for(self, role: str) -> str:
        """解析某角色的模型名用于日志；无 Model_Router 或无映射时回退占位。"""
        router = self.model_router
        if router is None:
            return "unknown"
        try:
            if router.has_mapping(role):
                return router.model_id_for(role)
        except Exception:  # noqa: BLE001 - 日志解析失败不应影响主流程
            return "unknown"
        return "unknown"

    def _log_agent_invocation(
        self,
        session_id: str,
        agent_name: str,
        role: str,
        input_tokens: int,
        output_tokens: int,
    ) -> None:
        if self.logger is None:
            return
        self.logger.log_agent_invocation(
            session_id=session_id,
            agent_name=agent_name,
            model_name=self._model_name_for(role),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

    def _log_routing(
        self,
        session_id: str,
        source_agent: str,
        target_agent: str,
        timestamp: float,
    ) -> None:
        if self.logger is None:
            return
        self.logger.log_routing(
            session_id=session_id,
            source_agent=source_agent,
            target_agent=target_agent,
            timestamp=timestamp,
        )

    def _log_summary(self, session_id: str) -> None:
        if self.logger is None:
            return
        self.logger.log_summary(session_id)


# ---------------------------------------------------------------------------
# 基于 Model_Router 的默认意图分类器（轻量模型，Req 6.1）
# ---------------------------------------------------------------------------

#: 分类系统提示词：要求模型仅输出五元意图之一与置信度的 JSON（Req 1.1）。
CLASSIFIER_SYSTEM_PROMPT = (
    "你是血糖仪使用助手的意图分类器。请判断用户消息的意图，"
    "只能输出以下五类之一："
    "usage_guidance（使用指导）、troubleshooting（故障排查）、"
    "numeric_interpretation（数值解读）、chit_chat（闲聊）、out_of_scope（超纲请求）。"
    "请仅返回 JSON，格式为 "
    '{"intent": "<五类之一>", "confidence": <0到1的小数>}。'
    "若无法判断请返回 out_of_scope 并给出较低置信度。"
)


def _parse_classification(text: str) -> IntentClassification:
    """从模型输出文本解析 ``{intent, confidence}``（容错解析）。

    解析失败时返回不可判定结果，交由 Router 兜底至 Safety（Req 3.5）。
    """
    if not text:
        return IntentClassification(
            intent=Intent.OUT_OF_SCOPE, confidence=0.0, indeterminate=True
        )
    payload: Optional[Dict[str, Any]] = None
    try:
        payload = json.loads(text)
    except (ValueError, TypeError):
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if match:
            try:
                payload = json.loads(match.group(0))
            except (ValueError, TypeError):
                payload = None
    if not isinstance(payload, dict):
        return IntentClassification(
            intent=Intent.OUT_OF_SCOPE, confidence=0.0, indeterminate=True
        )
    return IntentClassification(
        intent=normalize_intent(payload.get("intent")),
        confidence=_clamp_confidence(payload.get("confidence")),
        indeterminate=bool(payload.get("indeterminate", False)),
    )


def build_model_intent_classifier(
    model_router: Any,
    agent_role: str = ROUTER_AGENT_ROLE,
) -> IntentClassifier:
    """构建基于 Model_Router 轻量模型的意图分类器（Req 6.1、6.6）。

    返回的分类器会：
    - 通过 ``model_router`` 按 ``agent_role`` 解析并绑定轻量模型（缺映射时由
      Model_Router 抛出映射缺失错误，绝不回退，见 Req 6.5）；
    - 在超时/失败保护下调用模型（复用 Model_Router 的 Req 6.6 处理）；
    - 将模型输出解析为 ``{intent, confidence}``，失败时返回不可判定结果，
      交由 Router 兜底至 Safety（Req 3.5）。
    """

    def _classify(message: str, context_text: str) -> IntentClassification:
        prompt_parts = [CLASSIFIER_SYSTEM_PROMPT]
        if context_text:
            prompt_parts.append("【会话上下文】\n" + context_text)
        prompt_parts.append("【用户消息】\n" + message)
        prompt = "\n\n".join(prompt_parts)

        def _call(model: Any) -> str:
            return str(model(prompt))

        result = model_router.invoke(agent_role, _call, request={"message": message})
        if not result.success:
            # 模型调用失败/超时：不可判定，兜底至 Safety（Req 3.5、6.6）。
            return IntentClassification(
                intent=Intent.OUT_OF_SCOPE, confidence=0.0, indeterminate=True
            )
        return _parse_classification(str(result.output))

    return _classify


# ---------------------------------------------------------------------------
# Strands @tool 封装（惰性导入 SDK）
# ---------------------------------------------------------------------------


def build_router_tool(router: RouterAgent, session_provider: Callable[[str], SessionContext]):
    """惰性构建 Strands ``@tool`` 封装的 Router 工具。

    仅在本函数被调用时才尝试导入 ``strands``；未安装 SDK 时回退为未装饰的
    可调用对象，从而保证开发环境可用。

    参数：
        router: 已构建的 :class:`RouterAgent`。
        session_provider: 依据 ``session_id`` 获取（或创建）:class:`SessionContext`
            的函数，由接口层提供以对接短期/长期记忆。

    返回：
        可调用的工具对象（若 strands 可用则为 ``@tool`` 装饰后的版本）。
    """

    def _tool(message: str, session_id: str) -> Dict[str, Any]:
        session = session_provider(session_id)
        result = router.handle(message, session)
        return {
            "session_id": session_id,
            "answer": result.answer,
            "intent": result.intent.value,
            "confidence": result.confidence,
            "target_agent": result.target_agent,
            "agents_used": result.agents_used,
            "disclaimer": result.disclaimer,
            "dispatched": result.dispatched,
            "ok": result.ok,
            "error_code": result.error_code,
        }

    _tool.__name__ = "router_tool"
    _tool.__doc__ = "对用户消息进行意图分类并分发到相应子 Agent，返回统一结构化结果。"

    try:  # 惰性导入，避免开发环境硬失败
        from strands import tool as strands_tool  # type: ignore
    except Exception:  # noqa: BLE001 - 未安装 SDK 时回退未装饰版本
        return _tool
    return strands_tool(_tool)


__all__ = [
    "ROUTER_AGENT_ROLE",
    "ROUTER_AGENT_NAME",
    "KNOWLEDGE_AGENT_NAME",
    "INVALID_MESSAGE_PROMPT",
    "DISPATCH_FAILURE_PROMPT",
    "CHIT_CHAT_REPLY",
    "ERROR_INVALID_MESSAGE",
    "ERROR_DISPATCH_FAILED",
    "INTENT_DISPATCH",
    "IntentClassification",
    "RouterResult",
    "DispatchDecision",
    "IntentClassifier",
    "KnowledgeHandler",
    "SafetyHandler",
    "normalize_intent",
    "resolve_dispatch_target",
    "RouterAgent",
    "CLASSIFIER_SYSTEM_PROMPT",
    "build_model_intent_classifier",
    "build_router_tool",
]
