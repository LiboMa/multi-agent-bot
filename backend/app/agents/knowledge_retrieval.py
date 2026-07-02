"""Knowledge_Retrieval_Agent（RAG 检索与生成）。

本模块实现任务 8.3：

- 从 Chroma RAG_Index 检索**最多 top-5** 最相关片段（Req 2.3），并**仅基于检索内容**
  生成带来源引用的答案（Req 2.4、2.6）。
- 每条成功答案至少附 1 条 :class:`SourceCitation`，且每条引用均含文件名与页码或
  章节（Req 2.4）。
- 当检索片段的相关性得分**均低于阈值**（默认 0.7）时，返回固定提示
  "未在说明书中找到相关内容"，**不生成说明书之外内容、也不附任何引用**（Req 2.5、2.6）。
- 以 Strands ``@tool`` 封装为 ``knowledge_retrieval_tool``（Req 2.3–2.6），并使用
  **高能力模型**（Req 6.2）。

设计要点（保证在无 Strands SDK 的本地 Python 3.9 环境下可导入与测试）：

- **答案生成步骤可注入**：核心函数 :func:`retrieve_and_generate` 接受一个
  ``generate`` callable（:data:`AnswerGenerator`），因此无需真实 LLM 即可对
  检索、阈值过滤、引用装配等纯逻辑进行单元/属性测试。
- **strands 延迟导入**：``@tool`` 封装仅在调用
  :func:`make_knowledge_retrieval_tool` 时才惰性导入 ``strands``，模块本身的导入
  不依赖 SDK，不会硬失败。
- **高能力模型经 Model_Router 注入**：:func:`build_model_answer_generator` 由
  :class:`~app.core.model_router.ModelRouter` 按角色
  ``"Knowledge_Retrieval_Agent"`` 解析模型（Req 6.2），并在超时/失败保护下调用
  （复用 Model_Router 的 Req 6.6 处理）。

相关性得分约定（重要）：
    Chroma 的 ``distance`` 为**非负距离，值越小表示越相似**。本模块将其统一转换为
    落在 ``(0, 1]`` 的**相关性得分**（越大越相关），转换公式为
    ``relevance = 1 / (1 + distance)``（单调递减，``distance=0`` → ``relevance=1.0``）。
    当底层向量库未提供 ``distance``（为 ``None``）时，视该片段相关性为**未知**，
    在阈值过滤中予以**保留**（无法据此将其排除）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from app.core.config import DEFAULT_RELEVANCE_THRESHOLD
from app.core.models import SourceCitation
from app.rag.index import RagIndex

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

#: 该 Agent 在配置 ``models`` 映射中的角色名（用于 Model_Router 解析高能力模型）。
AGENT_ROLE = "Knowledge_Retrieval_Agent"

#: 检索片段数量上限（Req 2.3：最多 5 个）。
MAX_TOP_K = 5

#: 相关性全低于阈值时返回的固定提示（Req 2.5）。
NOT_FOUND_MESSAGE = "未在说明书中找到相关内容"

#: 引用片段的最大展示长度（字符）。
_SNIPPET_MAX_CHARS = 300

#: 系统提示词：限定仅基于检索内容作答、不虚构、且仅提供器械使用建议（Req 2.6、3.4）。
SYSTEM_PROMPT = (
    "你是血糖仪使用说明书的检索问答助手。"
    "你只能根据下方提供的说明书检索片段作答，"
    "不得虚构说明书中不存在的信息；若片段不足以回答，请如实说明。"
    "你仅提供器械使用方法相关建议，不做疾病诊断与用药剂量建议。"
)


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RetrievedChunk:
    """一条检索片段及其元数据与相关性得分。

    ``relevance`` 为由 ``distance`` 转换而来的相关性得分（越大越相关）；
    当底层向量库未提供 ``distance`` 时为 ``None``（未知）。
    """

    text: str
    metadata: Dict[str, Any]
    distance: Optional[float]
    relevance: Optional[float]


@dataclass
class RetrievalResult:
    """知识检索与生成的结构化结果。

    字段：
        answer: 生成的答案文本；未找到时为固定的 :data:`NOT_FOUND_MESSAGE`。
        citations: 来源引用列表；成功答案非空（Req 2.4），未找到时为空（Req 2.5）。
        found: 是否检索到相关性达到阈值的片段并成功生成答案。
        disclaimer_required: 免责声明标记。知识检索答案默认 ``False``，是否附加
            由上层（Router / Safety_Compliance）依 Req 3.3 决定；此处仅作为结构位
            透传，未找到时恒为 ``False``。
    """

    answer: str
    citations: List[SourceCitation] = field(default_factory=list)
    found: bool = False
    disclaimer_required: bool = False


#: 答案生成器：给定查询与相关片段，返回答案文本。可注入以便无 SDK 测试。
AnswerGenerator = Callable[[str, List[RetrievedChunk]], str]


# ---------------------------------------------------------------------------
# 相关性得分转换
# ---------------------------------------------------------------------------


def distance_to_relevance(distance: Optional[float]) -> Optional[float]:
    """将 Chroma 距离转换为相关性得分。

    约定：距离非负、越小越相似；相关性 ``= 1 / (1 + distance)`` 落在 ``(0, 1]``，
    单调递减（``distance=0`` → ``1.0``）。``distance`` 为 ``None`` 或不可解析时
    返回 ``None`` 表示未知。
    """
    if distance is None:
        return None
    try:
        d = float(distance)
    except (TypeError, ValueError):
        return None
    if d < 0:
        d = 0.0
    return 1.0 / (1.0 + d)


# ---------------------------------------------------------------------------
# 引用装配
# ---------------------------------------------------------------------------


def _truncate(text: str, limit: int = _SNIPPET_MAX_CHARS) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "…"


def _citation_from_chunk(chunk: RetrievedChunk) -> Optional[SourceCitation]:
    """由检索片段的 metadata 构建一条来源引用。

    仅当文件名存在且页码或章节至少其一存在时才生成（满足 :class:`SourceCitation`
    的结构约束，Req 2.4）；否则返回 ``None`` 由调用方跳过。
    """
    meta = chunk.metadata or {}
    file_name = meta.get("file_name")
    if not file_name or not str(file_name).strip():
        return None

    page = meta.get("page")
    if page is not None:
        try:
            page = int(page)
        except (TypeError, ValueError):
            page = None

    section = meta.get("section")
    if section is not None:
        section = str(section).strip() or None

    if page is None and not section:
        return None

    try:
        return SourceCitation(
            doc_id=str(meta.get("doc_id", "") or ""),
            file_name=str(file_name),
            page=page,
            section=section,
            snippet=_truncate(chunk.text),
        )
    except ValueError:
        return None


def _build_citations(chunks: List[RetrievedChunk]) -> List[SourceCitation]:
    """由相关片段装配去重后的来源引用列表。"""
    citations: List[SourceCitation] = []
    seen = set()
    for chunk in chunks:
        citation = _citation_from_chunk(chunk)
        if citation is None:
            continue
        key = (citation.doc_id, citation.file_name, citation.page, citation.section)
        if key in seen:
            continue
        seen.add(key)
        citations.append(citation)
    return citations


# ---------------------------------------------------------------------------
# 核心：检索 + 生成
# ---------------------------------------------------------------------------


def retrieve_and_generate(
    query: str,
    index: RagIndex,
    generate: AnswerGenerator,
    *,
    relevance_threshold: float = DEFAULT_RELEVANCE_THRESHOLD,
    top_k: int = MAX_TOP_K,
) -> RetrievalResult:
    """从 RAG_Index 检索并生成带引用的答案（Req 2.3–2.6）。

    流程：
    1. 从 ``index`` 检索**最多 top-5** 片段（``top_k`` 会被限制到 :data:`MAX_TOP_K`）。
    2. 将每个片段的 ``distance`` 转换为相关性得分（见模块级约定）。
    3. 过滤出相关性达到阈值的片段（``relevance`` 未知者予以保留，无法据此排除）。
    4. 若无任一片段达到阈值 → 返回固定的 "未在说明书中找到相关内容"，
       ``found=False`` 且**不附引用、不虚构**（Req 2.5、2.6）。
    5. 否则调用注入的 ``generate`` 基于相关片段生成答案，并装配至少 1 条引用
       （Req 2.4）。若相关片段无法产出任何合法引用，则回退为未找到（不给出无出处答案）。

    参数：
        query: 用户查询文本。
        index: 已构建的 :class:`~app.rag.index.RagIndex`。
        generate: 答案生成器；给定查询与相关片段返回答案文本（可注入以便测试）。
        relevance_threshold: 相关性阈值，默认 0.7（Req 2.5）。
        top_k: 检索片段数量上限，最终不超过 :data:`MAX_TOP_K`。

    返回：
        :class:`RetrievalResult`。
    """
    effective_top_k = max(0, min(int(top_k), MAX_TOP_K))
    raw_hits = index.query(query, effective_top_k)
    # 双重保险：绝不返回超过上限的片段数（Property 5 / Req 2.3）。
    raw_hits = list(raw_hits)[:effective_top_k]

    chunks: List[RetrievedChunk] = []
    for hit in raw_hits:
        distance = hit.get("distance")
        chunks.append(
            RetrievedChunk(
                text=str(hit.get("text", "") or ""),
                metadata=dict(hit.get("metadata") or {}),
                distance=distance,
                relevance=distance_to_relevance(distance),
            )
        )

    # 阈值过滤：relevance 未知（None）予以保留，无法据此排除。
    relevant = [
        c for c in chunks if c.relevance is None or c.relevance >= relevance_threshold
    ]

    if not relevant:
        # 相关性全低于阈值：返回固定提示，不生成说明书之外内容、不附引用。
        return RetrievalResult(
            answer=NOT_FOUND_MESSAGE,
            citations=[],
            found=False,
            disclaimer_required=False,
        )

    citations = _build_citations(relevant)
    if not citations:
        # 有相关片段但无法产出任何合法引用：不给出无出处答案（Req 2.4）。
        return RetrievalResult(
            answer=NOT_FOUND_MESSAGE,
            citations=[],
            found=False,
            disclaimer_required=False,
        )

    answer = generate(query, relevant)
    return RetrievalResult(
        answer=answer,
        citations=citations,
        found=True,
        disclaimer_required=False,
    )


# ---------------------------------------------------------------------------
# 基于 Model_Router 的默认答案生成器（高能力模型，Req 6.2）
# ---------------------------------------------------------------------------


def build_context_prompt(query: str, chunks: List[RetrievedChunk]) -> str:
    """将相关片段拼装为供 LLM 使用的、带出处标注的上下文提示。"""
    lines: List[str] = [SYSTEM_PROMPT, "", "【说明书检索片段】"]
    for idx, chunk in enumerate(chunks, start=1):
        meta = chunk.metadata or {}
        file_name = meta.get("file_name", "未知文件")
        page = meta.get("page")
        section = meta.get("section")
        locator = f"文件：{file_name}"
        if page is not None:
            locator += f"，第 {page} 页"
        if section:
            locator += f"，章节：{section}"
        lines.append(f"[片段{idx}] {locator}")
        lines.append(chunk.text.strip())
        lines.append("")
    lines.append(f"【用户问题】{query}")
    lines.append("请仅依据上述片段作答，并在末尾标注所依据的片段来源。")
    return "\n".join(lines)


def build_model_answer_generator(
    model_router: Any,
    agent_role: str = AGENT_ROLE,
) -> AnswerGenerator:
    """构建一个基于 Model_Router 高能力模型的答案生成器（Req 6.2、6.6）。

    返回的生成器会：
    - 通过 ``model_router`` 按 ``agent_role`` 解析并绑定模型（缺映射时由
      Model_Router 抛出映射缺失错误，绝不回退，见 Req 6.5）；
    - 在超时/失败保护下调用模型（复用 Model_Router 的 Req 6.6 处理）；
    - 将相关片段拼装为带出处的上下文提示后交由模型生成答案。

    模型的具体调用方式经由 ``model(prompt)`` 完成，作为可替换的接入点：不同
    Strands provider 的调用细节可由注入的 ``model_router.model_factory`` 决定。
    """

    def _generate(query: str, chunks: List[RetrievedChunk]) -> str:
        prompt = build_context_prompt(query, chunks)

        def _call(model: Any) -> str:
            # 兼容可调用 model（如 ``model(prompt)``）；具体 provider 交互细节
            # 由注入的 model_factory 决定，此处只依赖“可调用返回文本”这一最小契约。
            return str(model(prompt))

        result = model_router.invoke(agent_role, _call, request={"query": query})
        if not result.success:
            # 将失败信息透传为答案文本，上层可据 result 结构进一步处理（Req 6.6）。
            return result.message or "模型调用失败，请稍后重试"
        return str(result.output)

    return _generate


# ---------------------------------------------------------------------------
# Strands @tool 封装（延迟导入 SDK）
# ---------------------------------------------------------------------------


def make_knowledge_retrieval_tool(
    index: RagIndex,
    generate: AnswerGenerator,
    *,
    relevance_threshold: float = DEFAULT_RELEVANCE_THRESHOLD,
    top_k: int = MAX_TOP_K,
) -> Callable[..., RetrievalResult]:
    """构建 Strands ``@tool`` 封装的 ``knowledge_retrieval_tool``。

    ``strands`` 在此**惰性导入**，因此仅导入本模块不依赖 SDK；仅在真正需要将检索
    能力暴露为 Strands 工具时才需安装 ``strands-agents``。

    参数与 :func:`retrieve_and_generate` 一致：``index`` 与 ``generate`` 通过闭包
    绑定，工具本身对外暴露 ``(query, session_id)`` 签名（见 design.md 工具签名）。

    返回：
        经 ``@tool`` 装饰的可调用对象 ``knowledge_retrieval_tool``。

    异常：
        RuntimeError: 运行环境未安装 ``strands`` 时抛出（仅在调用本工厂时发生）。
    """
    try:
        from strands import tool  # 惰性导入，避免模块导入期硬失败
    except Exception as exc:  # ImportError 或导入期错误
        raise RuntimeError(
            "无法导入 strands SDK 以封装 knowledge_retrieval_tool；"
            "请在已安装 strands-agents 的环境中调用本工厂。"
        ) from exc

    @tool
    def knowledge_retrieval_tool(query: str, session_id: str) -> RetrievalResult:
        """从血糖仪说明书检索并生成带来源引用的答案。

        当说明书中无相关内容时返回"未在说明书中找到相关内容"，不虚构。
        """
        return retrieve_and_generate(
            query,
            index,
            generate,
            relevance_threshold=relevance_threshold,
            top_k=top_k,
        )

    return knowledge_retrieval_tool
