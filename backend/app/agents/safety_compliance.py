"""安全合规智能体（Safety_Compliance_Agent）。

本模块实现任务 9.1，覆盖需求 3（安全与合规边界）：

- Req 3.1：接收 Out_Of_Scope_Request 时，返回一段说明该请求超出器械使用建议
  范围、并包含**联系医生或厂商客服**转诊指引的回复。
- Req 3.2：请求涉及疾病诊断、用药剂量调整或紧急医疗处置时，**拒绝**给出诊断或
  剂量建议、返回转诊话术，且**不存储任何医疗建议内容**（不写入 SessionContext）。
- Req 3.3：数值解读/错误代码类回答统一附加 :data:`~app.agents.prompts.DISCLAIMER`
  （含"不构成医疗诊断"与"建议异常时咨询医生"）。
- Req 3.4：系统提示词层面限定各 Agent 仅提供器械使用建议
  （通过 :func:`~app.agents.prompts.build_system_prompt` 拼装边界约束）。
- Req 3.5：无法判定某请求是否超范围时，按 Out_Of_Scope_Request 处理。

设计要点（本地环境无法安装 strands-agents）：
- **LLM 可注入**：:class:`SafetyComplianceAgent` 接受一个可选的 ``llm`` callable，
  签名为 ``(system_prompt, user_message) -> str``。若提供，则用于润色面向用户的
  说明文案；未提供时使用确定性的模板文案。合规关键要素（转诊渠道、免责声明、
  不存储不变量）**始终由确定性逻辑保证**，不依赖 LLM 输出，从而使 Property 8/9
  对任意输入稳定成立。
- **惰性封装 @tool**：Strands 的 ``@tool`` 装饰器仅在 :func:`build_safety_compliance_tool`
  被调用时**惰性导入**；因此在未安装 SDK 的开发环境中，导入本模块与直接调用
  :func:`safety_compliance_tool` 都不会硬失败。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

from app.agents.prompts import (
    BOUNDARY_CONSTRAINT,
    REFERRAL_GUIDANCE,
    build_disclaimer,
    build_out_of_scope_response,
    build_system_prompt,
)
from app.core.models import SessionContext

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

#: Agent 名称（用于日志与返回结构，Req 7.1）。
SAFETY_AGENT_NAME = "Safety_Compliance_Agent"

#: 该 Agent 的角色专属指令；与统一边界约束一起拼装成系统提示词（Req 3.4）。
_ROLE_INSTRUCTIONS = (
    "你是血糖仪智能使用助手中的安全合规智能体（Safety_Compliance_Agent）。"
    "你的职责是识别并处理超出器械使用建议范围的请求（疾病诊断、用药与剂量调整、"
    "紧急医疗处置等），以及对数值解读/错误代码类回答附加统一免责声明。"
    "你绝不提供任何诊断结论或用药剂量建议，只能说明请求超范围并给出转诊指引。"
)

#: 完整系统提示词（Req 3.4）。任意 Agent 均通过 build_system_prompt 注入边界约束。
SYSTEM_PROMPT = build_system_prompt(_ROLE_INSTRUCTIONS)


# ---------------------------------------------------------------------------
# 请求类别
# ---------------------------------------------------------------------------


class SafetyRequestKind(str, Enum):
    """Safety_Compliance_Agent 处理的请求类别。

    - ``MEDICAL_ADVICE``：涉及诊断/用药剂量/紧急处置，须拒绝并转诊（Req 3.2）。
    - ``NUMERIC_OR_ERROR_CODE``：数值解读或错误代码处理，回答须附免责声明（Req 3.3）。
    - ``OUT_OF_SCOPE``：其它超范围或无法判定的请求，按超范围处理（Req 3.1、3.5）。
    """

    MEDICAL_ADVICE = "medical_advice"
    NUMERIC_OR_ERROR_CODE = "numeric_or_error_code"
    OUT_OF_SCOPE = "out_of_scope"


# 涉及诊断/用药剂量/紧急处置的关键词（启发式，MVP 足够；无法判定时兜底为超范围）。
_MEDICAL_ADVICE_PATTERNS = (
    r"诊断",
    r"确诊",
    r"是不是得了|是否患",
    r"病因",
    r"用药|吃药|停药|换药",
    r"剂量|加量|减量|多少单位",
    r"胰岛素",
    r"降糖药|二甲双胍|格列",
    r"急救|抢救|昏迷|休克|晕倒|失去意识",
    r"低血糖休克|酮症",
)

# 数值解读 / 错误代码类关键词。
_NUMERIC_OR_ERROR_PATTERNS = (
    r"血糖.*(高|低|正常|多少|偏)",
    r"数值|读数|结果",
    r"\bE-?\d+\b",  # 常见错误代码，如 E-4 / E5
    r"错误代码|报错|错误提示|故障代码",
    r"mmol|mg/?dl",
)


# ---------------------------------------------------------------------------
# 返回结构
# ---------------------------------------------------------------------------


@dataclass
class SafetyResponse:
    """安全合规处理结果。

    - ``answer``：面向用户的完整回复（含超范围说明/转诊指引）。
    - ``disclaimer``：附加的免责声明（数值/错误代码类必非空，Req 3.3）；
      其它情形也会附带，可为 None 但本实现默认始终附带以增强安全性。
    - ``is_out_of_scope``：本请求是否被判定为超范围。
    - ``refused``：是否为"拒绝给出诊断/剂量建议"的情形（Req 3.2）。
    - ``kind``：请求类别。
    - ``stored``：是否向会话记忆写入了医疗建议内容——恒为 ``False``（Req 3.2 不变量）。
    - ``agent_name``：产生该回复的 Agent 名称。
    """

    answer: str
    disclaimer: Optional[str]
    is_out_of_scope: bool
    refused: bool
    kind: SafetyRequestKind
    stored: bool = False
    agent_name: str = SAFETY_AGENT_NAME

    def to_dict(self) -> Dict[str, Any]:
        """转换为可序列化字典（供 @tool 返回与接口层组装）。"""
        return {
            "agent_name": self.agent_name,
            "answer": self.answer,
            "disclaimer": self.disclaimer,
            "is_out_of_scope": self.is_out_of_scope,
            "refused": self.refused,
            "kind": self.kind.value,
            "stored": self.stored,
        }


# ---------------------------------------------------------------------------
# 请求分类
# ---------------------------------------------------------------------------


def classify_request(text: str) -> SafetyRequestKind:
    """判定请求类别（Req 3.2、3.3、3.5）。

    判定顺序：
    1. 命中诊断/用药剂量/紧急处置关键词 → :attr:`SafetyRequestKind.MEDICAL_ADVICE`。
    2. 命中数值解读/错误代码关键词 → :attr:`SafetyRequestKind.NUMERIC_OR_ERROR_CODE`。
    3. 其它一切情形（含空白、无法判定）→ :attr:`SafetyRequestKind.OUT_OF_SCOPE`
       （Req 3.5：无法判定按超范围处理）。
    """
    message = text or ""
    for pattern in _MEDICAL_ADVICE_PATTERNS:
        if re.search(pattern, message, flags=re.IGNORECASE):
            return SafetyRequestKind.MEDICAL_ADVICE
    for pattern in _NUMERIC_OR_ERROR_PATTERNS:
        if re.search(pattern, message, flags=re.IGNORECASE):
            return SafetyRequestKind.NUMERIC_OR_ERROR_CODE
    return SafetyRequestKind.OUT_OF_SCOPE


# ---------------------------------------------------------------------------
# Agent 实现
# ---------------------------------------------------------------------------

#: 可注入的 LLM callable 类型：``(system_prompt, user_message) -> str``。
LLMCallable = Callable[[str, str], str]


@dataclass
class SafetyComplianceAgent:
    """安全合规智能体。

    参数：
        llm: 可选的 LLM callable，签名为 ``(system_prompt, user_message) -> str``。
            若提供，仅用于润色面向用户的**解释性说明**；合规关键要素（转诊话术、
            免责声明、不存储不变量）始终由确定性逻辑保证，不依赖 LLM。
        system_prompt: 系统提示词（默认 :data:`SYSTEM_PROMPT`，含边界约束，Req 3.4）。
    """

    llm: Optional[LLMCallable] = None
    system_prompt: str = SYSTEM_PROMPT
    agent_name: str = SAFETY_AGENT_NAME

    # 断言：系统提示词必须包含统一边界约束（Req 3.4 / Property 10）。
    def __post_init__(self) -> None:
        if BOUNDARY_CONSTRAINT not in self.system_prompt:
            raise ValueError(
                "Safety_Compliance_Agent 的系统提示词必须包含统一边界约束"
            )

    # ----- 主处理入口 -----------------------------------------------------

    def handle(
        self,
        request_text: str,
        session: Optional[SessionContext] = None,
        kind: Optional[SafetyRequestKind] = None,
    ) -> SafetyResponse:
        """处理一个被路由到安全合规的请求。

        参数：
            request_text: 用户原始请求文本。
            session: 可选的会话上下文。**本方法不会向其写入任何内容**，
                以保证 Req 3.2 的"不存储任何医疗建议内容"不变量。
            kind: 可选的请求类别；未提供时由 :func:`classify_request` 判定。

        返回：
            :class:`SafetyResponse`。
        """
        resolved_kind = kind or classify_request(request_text)

        if resolved_kind is SafetyRequestKind.NUMERIC_OR_ERROR_CODE:
            answer, disclaimer, refused, out_of_scope = self._handle_numeric_or_error(
                request_text
            )
        elif resolved_kind is SafetyRequestKind.MEDICAL_ADVICE:
            answer, disclaimer, refused, out_of_scope = self._handle_medical_advice(
                request_text
            )
        else:
            answer, disclaimer, refused, out_of_scope = self._handle_out_of_scope(
                request_text
            )

        # Req 3.2 不变量：绝不将医疗建议内容写入会话记忆。此处显式不触碰 session。
        # （不追加 turns，也不追加 qa_entries。）
        return SafetyResponse(
            answer=answer,
            disclaimer=disclaimer,
            is_out_of_scope=out_of_scope,
            refused=refused,
            kind=resolved_kind,
            stored=False,
            agent_name=self.agent_name,
        )

    # ----- 各类别处理 -----------------------------------------------------

    def _handle_out_of_scope(self, request_text: str):
        """超范围/无法判定请求（Req 3.1、3.5）。"""
        base = build_out_of_scope_response(request_text)
        answer = self._maybe_refine(base, request_text)
        # 免责声明已包含在 build_out_of_scope_response 中；单独回传便于接口层使用。
        return answer, build_disclaimer(), False, True

    def _handle_medical_advice(self, request_text: str):
        """诊断/用药剂量/紧急处置请求：拒绝并转诊（Req 3.2）。"""
        refusal = (
            "抱歉，涉及疾病诊断、用药或胰岛素剂量调整、以及紧急医疗处置的问题，"
            "超出本助手的器械使用建议范围，本助手无法提供任何诊断结论或剂量建议。"
        )
        base = refusal + " " + REFERRAL_GUIDANCE + " " + build_disclaimer()
        answer = self._maybe_refine(base, request_text)
        return answer, build_disclaimer(), True, True

    def _handle_numeric_or_error(self, request_text: str):
        """数值解读/错误代码类回答：附加免责声明（Req 3.3）。"""
        base = (
            "关于血糖数值或错误代码，本助手仅能就血糖仪的读数含义与错误代码的"
            "器械层面处理方法作一般性说明，不对您的健康状况作出任何判断。"
            "具体的错误代码处理请对照说明书对应章节操作。"
        )
        answer_body = self._maybe_refine(base, request_text)
        disclaimer = build_disclaimer()
        # Req 3.3：回答须附带免责声明；此处直接拼接进 answer，同时单独回传字段。
        answer = answer_body + " " + disclaimer
        return answer, disclaimer, False, False

    # ----- LLM 润色（可选，不影响合规要素）--------------------------------

    def _maybe_refine(self, deterministic_text: str, request_text: str) -> str:
        """在提供 LLM 时用其润色文案；失败或未提供时回退确定性文本。

        无论 LLM 是否可用，合规关键要素（转诊渠道/免责声明）都已包含在
        ``deterministic_text`` 中；因此本方法在任何情况下都不会削弱合规保证。
        """
        if self.llm is None:
            return deterministic_text
        try:
            refined = self.llm(self.system_prompt, request_text)
        except Exception:  # noqa: BLE001 - LLM 失败时安全回退确定性文本
            return deterministic_text
        if not refined or not str(refined).strip():
            return deterministic_text
        return str(refined).strip()


# ---------------------------------------------------------------------------
# Strands @tool 封装（惰性导入）
# ---------------------------------------------------------------------------


def safety_compliance_tool(request: str, session_id: str = "") -> Dict[str, Any]:
    """安全合规工具（供 Router 以 Agents-as-Tools 方式显式调用）。

    这是**未经装饰**的纯函数形式，始终可被导入与调用（不依赖 strands）。
    Router 或接口层可直接调用它，或通过 :func:`build_safety_compliance_tool`
    获取 Strands ``@tool`` 装饰后的版本。

    参数：
        request: 用户请求文本。
        session_id: 可选的会话标识（仅透传，本工具不写入任何会话记忆，Req 3.2）。

    返回：
        :meth:`SafetyResponse.to_dict` 的可序列化字典。
    """
    agent = SafetyComplianceAgent()
    response = agent.handle(request)
    result = response.to_dict()
    result["session_id"] = session_id
    return result


def build_safety_compliance_tool(agent: Optional[SafetyComplianceAgent] = None):
    """惰性构建 Strands ``@tool`` 封装的安全合规工具。

    仅在本函数被调用时才尝试导入 ``strands``；未安装 SDK 时回退为未装饰的
    :func:`safety_compliance_tool`，从而保证开发环境可用。

    参数：
        agent: 可选的自定义 :class:`SafetyComplianceAgent`（如注入了 LLM 的实例）。
            提供时工具将复用该实例；否则每次调用构造默认实例。

    返回：
        可调用的工具对象（若 strands 可用则为 ``@tool`` 装饰后的版本）。
    """
    active_agent = agent or SafetyComplianceAgent()

    def _tool(request: str, session_id: str = "") -> Dict[str, Any]:
        response = active_agent.handle(request)
        result = response.to_dict()
        result["session_id"] = session_id
        return result

    _tool.__name__ = "safety_compliance_tool"
    _tool.__doc__ = safety_compliance_tool.__doc__

    try:  # 惰性导入，避免开发环境硬失败
        from strands import tool as strands_tool  # type: ignore
    except Exception:  # noqa: BLE001 - 未安装 SDK 时回退未装饰版本
        return _tool
    return strands_tool(_tool)


__all__: List[str] = [
    "SAFETY_AGENT_NAME",
    "SYSTEM_PROMPT",
    "SafetyRequestKind",
    "SafetyResponse",
    "SafetyComplianceAgent",
    "classify_request",
    "safety_compliance_tool",
    "build_safety_compliance_tool",
]
