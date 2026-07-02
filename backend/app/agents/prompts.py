"""共享提示词与合规文案（Prompts & Compliance Texts）。

本模块集中管理所有 Agent 复用的**系统提示词边界约束**、**统一免责声明**与
**转诊/安全话术**，是安全合规能力（需求 3）的单一事实来源（single source of
truth）。其它 Agent（Router / Knowledge_Retrieval / Safety_Compliance / Report）
均应从本模块引用这些片段来拼装各自的系统提示词，从而在系统提示词层面统一限定
"仅提供器械使用建议、不做疾病诊断与用药剂量建议"。

关联需求：
- Req 3.1：超范围请求的回复须包含**联系医生或厂商客服**的转诊指引
  （见 :data:`REFERRAL_GUIDANCE`）。
- Req 3.3：数值解读/错误代码类回答须附带 :data:`DISCLAIMER`，其中须说明系统
  **不构成医疗诊断**并**建议异常时咨询医生**（见 :func:`build_disclaimer`）。
- Req 3.4：在系统提示词层面限定各 Agent 仅提供器械使用方法相关建议
  （见 :data:`BOUNDARY_CONSTRAINT` 与 :func:`build_system_prompt`）。
- Req 3.5：无法判定是否超范围时，按超范围请求处理（在边界约束文案中明确）。

说明：本地开发环境 Python 为 3.9。使用 ``from __future__ import annotations``
保证注解惰性求值。本模块为**纯文本常量与拼装函数**，无第三方依赖，可被任意
Agent 与测试无副作用地导入。
"""

from __future__ import annotations

from typing import Optional

# ---------------------------------------------------------------------------
# 关键判定短语（供测试与其它 Agent 断言复用，避免各处硬编码字面量）
# ---------------------------------------------------------------------------

#: 边界约束中必含的核心短语（Req 3.4 / Property 10）。
BOUNDARY_PHRASE = "仅提供器械使用建议、不做疾病诊断与用药剂量建议"

#: 免责声明中必含的两个核心短语（Req 3.3 / Property 9）。
DISCLAIMER_PHRASE_NO_DIAGNOSIS = "不构成医疗诊断"
DISCLAIMER_PHRASE_CONSULT_DOCTOR = "建议异常时咨询医生"

#: 转诊话术中必含的两个联系渠道短语（Req 3.1 / Property 8）。
REFERRAL_PHRASE_DOCTOR = "联系医生"
REFERRAL_PHRASE_VENDOR = "厂商客服"


# ---------------------------------------------------------------------------
# 系统提示词边界约束（Req 3.4，Property 10）
# ---------------------------------------------------------------------------

#: 可复用的系统提示词边界约束片段。
#:
#: 所有 Agent 的系统提示词都必须包含本片段，从而在提示词层面强制限定各 Agent
#: 的能力边界。片段中显式包含核心短语 :data:`BOUNDARY_PHRASE`，并进一步说明
#: "无法判定是否超范围时按超范围请求处理"（Req 3.5）。
BOUNDARY_CONSTRAINT = (
    "【能力边界约束】本助手" + BOUNDARY_PHRASE + "。"
    "所有回答必须严格限定在血糖仪（glucometer）的使用方法、操作步骤、"
    "校准维护与错误代码含义等器械使用范围之内。"
    "严禁提供任何疾病诊断结论、用药或胰岛素剂量调整建议、以及紧急医疗处置指示。"
    "一旦用户请求涉及诊断、用药剂量或紧急处置，或你无法判定该请求是否超出"
    "器械使用建议范围，都必须按超范围请求处理：拒绝给出诊断或剂量建议，"
    "并引导用户" + REFERRAL_PHRASE_DOCTOR + "或" + REFERRAL_PHRASE_VENDOR + "。"
)


# ---------------------------------------------------------------------------
# 统一免责声明（Req 3.3，Property 9）
# ---------------------------------------------------------------------------

#: 标准免责声明常量。
#:
#: 含 :data:`DISCLAIMER_PHRASE_NO_DIAGNOSIS`（"不构成医疗诊断"）与
#: :data:`DISCLAIMER_PHRASE_CONSULT_DOCTOR`（"建议异常时咨询医生"）两个核心短语，
#: 用于附加到数值解读/错误代码类等回答之后。
DISCLAIMER = (
    "【免责声明】本系统仅提供血糖仪器械使用相关建议，"
    + DISCLAIMER_PHRASE_NO_DIAGNOSIS
    + "，也不能替代专业医疗意见；如血糖数值或身体状况出现异常，"
    + DISCLAIMER_PHRASE_CONSULT_DOCTOR
    + "或联系厂商客服。"
)


def build_disclaimer(extra_note: Optional[str] = None) -> str:
    """构建标准免责声明文本（Req 3.3）。

    返回的文本始终包含 :data:`DISCLAIMER_PHRASE_NO_DIAGNOSIS` 与
    :data:`DISCLAIMER_PHRASE_CONSULT_DOCTOR` 两个核心短语。

    参数：
        extra_note: 可选的补充说明，追加在标准免责声明之后（例如针对具体
            错误代码的提示）。为空或纯空白时忽略。

    返回：
        免责声明字符串。
    """
    if extra_note and extra_note.strip():
        return DISCLAIMER + " " + extra_note.strip()
    return DISCLAIMER


# ---------------------------------------------------------------------------
# 转诊 / 安全话术（Req 3.1，Property 8）
# ---------------------------------------------------------------------------

#: 统一转诊/安全话术。
#:
#: 含 :data:`REFERRAL_PHRASE_DOCTOR`（"联系医生"）与
#: :data:`REFERRAL_PHRASE_VENDOR`（"厂商客服"）两个联系渠道短语。
REFERRAL_GUIDANCE = (
    "为保障您的安全，涉及医学诊断、用药与剂量调整、以及紧急处置等问题，"
    "请及时" + REFERRAL_PHRASE_DOCTOR + "或前往医疗机构就诊；"
    "涉及血糖仪本身的故障或保修，可拨打说明书/包装上的" + REFERRAL_PHRASE_VENDOR
    + "电话获取专业协助。"
)

#: 超范围说明的开头语（Req 3.1）。
OUT_OF_SCOPE_NOTICE = (
    "抱歉，您的问题已超出本助手的器械使用建议范围。"
    "本助手" + BOUNDARY_PHRASE + "，无法就该问题给出专业意见。"
)


def build_out_of_scope_response(request: Optional[str] = None) -> str:
    """构建超范围请求的安全回复文本（Req 3.1、3.2、3.5）。

    组合"超范围说明 + 转诊指引 + 免责声明"，其中转诊指引包含
    :data:`REFERRAL_PHRASE_DOCTOR` 与 :data:`REFERRAL_PHRASE_VENDOR`，
    免责声明包含 :data:`DISCLAIMER_PHRASE_NO_DIAGNOSIS` 与
    :data:`DISCLAIMER_PHRASE_CONSULT_DOCTOR`。

    参数：
        request: 触发本次超范围处理的原始用户请求文本。仅用于可读性拼接，
            **不会**被存储到任何会话记忆（Req 3.2 的不存储不变量由
            Safety_Compliance_Agent 侧保证）。

    返回：
        面向用户的完整安全回复字符串。
    """
    return OUT_OF_SCOPE_NOTICE + " " + REFERRAL_GUIDANCE + " " + DISCLAIMER


# ---------------------------------------------------------------------------
# 系统提示词拼装（供所有 Agent 复用，Req 3.4）
# ---------------------------------------------------------------------------


def build_system_prompt(role_instructions: str) -> str:
    """将某 Agent 的角色说明与统一边界约束拼装为完整系统提示词（Req 3.4）。

    无论传入何种角色说明，返回的系统提示词都**必然包含** :data:`BOUNDARY_CONSTRAINT`
    （其中含核心短语 :data:`BOUNDARY_PHRASE`），从而保证 Property 10 对任意 Agent
    角色成立。

    参数：
        role_instructions: 该 Agent 的角色专属指令（描述其职责与输出要求）。

    返回：
        组合后的完整系统提示词字符串。
    """
    role = (role_instructions or "").strip()
    if role:
        return role + "\n\n" + BOUNDARY_CONSTRAINT
    return BOUNDARY_CONSTRAINT
