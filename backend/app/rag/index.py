"""PDF 加载与 Chroma 向量索引构建（RAG_Index）。

本模块负责任务 8.1：

- 从配置指定的本地 PDF 目录加载文档，逐页抽取文本并切分为片段，
  以 Chroma ``PersistentClient`` 持久化到 ``vector_store_path``；
  文件名、页码、章节作为 metadata 随片段一并存储（Req 2.1、Req 2.4 的存储侧）。
- 当 PDF 目录不存在、不可访问或不包含任何有效 PDF 文件时，中止索引构建、
  抛出含失败原因的 :class:`RagIndexBuildError`，从而使系统保持不提供服务的状态
  （Req 2.2）。
- 提供 :meth:`RagIndex.list_documents` 以列出已加载文档（doc_id + file_name），
  供后续 ``/knowledge-status`` 接口使用（Req 9.5、9.6）。

依赖说明：``chromadb`` 与 ``pypdf`` 是较重的可选依赖，且在本地 Python 3.9
虚拟环境中可能尚未安装。为保证本模块可被无副作用地导入（便于纯逻辑测试与
静态检查），所有对二者的导入均**延迟到函数内部**执行；仅在真正需要抽取文本
或写入向量库时才加载。

向量库通过 :class:`VectorStore` 协议抽象。默认实现 :class:`ChromaVectorStore`
基于 Chroma 持久化集合；:func:`build_index` 接受可选的 ``store_factory`` 参数，
测试可注入一个纯内存的假实现（如 :class:`InMemoryVectorStore`），从而在未安装
``chromadb``/``pypdf`` 的环境中验证加载、切分与元数据装配等纯逻辑。
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Callable,
    Dict,
    List,
    Optional,
    Sequence,
    Tuple,
)

try:  # Protocol 在 3.8+ 标准库可用；此处仅为保险
    from typing import Protocol, runtime_checkable
except ImportError:  # pragma: no cover - 环境相关
    from typing_extensions import Protocol, runtime_checkable  # type: ignore

if TYPE_CHECKING:  # 仅用于类型检查，避免运行时导入重依赖
    from app.core.config import AppConfig


# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

#: Chroma 集合名称（RAG_Index）
COLLECTION_NAME = "rag_index"

#: 片段切分的目标字符数与重叠字符数（简单字符级切分，MVP 足够）
_CHUNK_SIZE = 800
_CHUNK_OVERLAP = 100


# ---------------------------------------------------------------------------
# 异常类型
# ---------------------------------------------------------------------------


class RagIndexBuildError(Exception):
    """RAG_Index 构建失败（Req 2.2）。

    在以下情形抛出，错误信息须清晰指示失败原因：
    - PDF 目录不存在；
    - PDF 目录不可访问（无读取权限）；
    - PDF 目录中不包含任何有效 PDF 文件。
    """


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LoadedDocument:
    """已加载并纳入索引的文档标识。

    供知识库状态接口返回（每个条目含文档标识与文档名称，Req 9.5）。
    """

    doc_id: str
    file_name: str


@dataclass(frozen=True)
class _Chunk:
    """待写入向量库的单个片段及其 metadata。"""

    chunk_id: str
    text: str
    doc_id: str
    file_name: str
    page: int
    section: Optional[str] = None

    def metadata(self) -> Dict[str, object]:
        """构建 Chroma metadata（不含值为 None 的键）。"""
        meta: Dict[str, object] = {
            "doc_id": self.doc_id,
            "file_name": self.file_name,
            "page": self.page,
        }
        if self.section:
            meta["section"] = self.section
        return meta


# ---------------------------------------------------------------------------
# 向量库抽象（可被测试替换）
# ---------------------------------------------------------------------------


@runtime_checkable
class VectorStore(Protocol):
    """向量库最小接口。

    将 RAG_Index 的底层存储抽象为该协议，使 :func:`build_index` 与
    :class:`RagIndex` 不直接依赖具体向量库实现。生产环境使用
    :class:`ChromaVectorStore`；测试可注入纯内存实现（如
    :class:`InMemoryVectorStore`），从而无需安装 ``chromadb``。
    """

    def add(
        self,
        ids: Sequence[str],
        documents: Sequence[str],
        metadatas: Sequence[Dict[str, object]],
    ) -> None:
        """写入一批片段（id、文本、metadata 一一对应）。"""
        ...

    def query(self, query_text: str, top_k: int) -> List[Dict[str, object]]:
        """检索最多 ``top_k`` 个片段，返回含 text/metadata/distance 的字典列表。"""
        ...


class ChromaVectorStore:
    """基于 Chroma 持久化集合的 :class:`VectorStore` 实现。"""

    def __init__(self, collection: object) -> None:
        self._collection = collection

    @property
    def collection(self) -> object:
        """底层 Chroma 集合对象。"""
        return self._collection

    def add(
        self,
        ids: Sequence[str],
        documents: Sequence[str],
        metadatas: Sequence[Dict[str, object]],
    ) -> None:
        self._collection.add(  # type: ignore[attr-defined]
            ids=list(ids),
            documents=list(documents),
            metadatas=list(metadatas),
        )

    def query(self, query_text: str, top_k: int) -> List[Dict[str, object]]:
        if top_k <= 0:
            return []
        result = self._collection.query(  # type: ignore[attr-defined]
            query_texts=[query_text],
            n_results=top_k,
        )
        documents = (result.get("documents") or [[]])[0]
        metadatas = (result.get("metadatas") or [[]])[0]
        distances = (result.get("distances") or [[]])[0]
        hits: List[Dict[str, object]] = []
        for idx, text in enumerate(documents):
            hits.append(
                {
                    "text": text,
                    "metadata": metadatas[idx] if idx < len(metadatas) else {},
                    "distance": distances[idx] if idx < len(distances) else None,
                }
            )
        return hits


class InMemoryVectorStore:
    """纯内存的 :class:`VectorStore` 实现，供测试使用。

    不做真正的向量相似度计算：``query`` 以朴素的子串重叠计数作为打分，
    仅用于验证片段与 metadata 是否被正确写入与返回，无需外部依赖。
    """

    def __init__(self) -> None:
        self._ids: List[str] = []
        self._documents: List[str] = []
        self._metadatas: List[Dict[str, object]] = []

    def add(
        self,
        ids: Sequence[str],
        documents: Sequence[str],
        metadatas: Sequence[Dict[str, object]],
    ) -> None:
        self._ids.extend(ids)
        self._documents.extend(documents)
        self._metadatas.extend(dict(m) for m in metadatas)

    def query(self, query_text: str, top_k: int) -> List[Dict[str, object]]:
        if top_k <= 0:
            return []
        needle = (query_text or "").lower()
        scored = [
            (doc.lower().count(needle) if needle else 0, idx)
            for idx, doc in enumerate(self._documents)
        ]
        scored.sort(key=lambda pair: pair[0], reverse=True)
        hits: List[Dict[str, object]] = []
        for _, idx in scored[:top_k]:
            hits.append(
                {
                    "text": self._documents[idx],
                    "metadata": self._metadatas[idx],
                    "distance": None,
                }
            )
        return hits


#: 向量库工厂：由持久化路径构建一个 :class:`VectorStore`。
StoreFactory = Callable[[str], VectorStore]


class RagIndex:
    """已构建的 RAG_Index 句柄。

    持有底层向量库（:class:`VectorStore`）与已加载文档清单，向上层暴露最小接口：
    - :meth:`list_documents`：返回已加载文档（doc_id + file_name）。
    - :meth:`query`：基于查询文本检索最相关片段（供知识检索 Agent 使用）。
    """

    def __init__(self, store: VectorStore, documents: List[LoadedDocument]) -> None:
        self._store = store
        self._documents = list(documents)

    @property
    def store(self) -> VectorStore:
        """底层向量库对象。"""
        return self._store

    def list_documents(self) -> List[LoadedDocument]:
        """返回已加载文档列表（doc_id + file_name）。

        当索引中无任何文档时返回空列表（而非 ``None``），符合 Req 9.6。
        """
        return list(self._documents)

    def query(self, query_text: str, top_k: int = 5) -> List[Dict[str, object]]:
        """检索与 ``query_text`` 最相关的最多 ``top_k`` 个片段。

        返回的每个条目包含 ``text``、``metadata`` 与 ``distance`` 字段，
        供上层（Knowledge_Retrieval_Agent）进一步做阈值过滤与答案生成。
        """
        return self._store.query(query_text, top_k)


# ---------------------------------------------------------------------------
# PDF 发现与文本抽取
# ---------------------------------------------------------------------------


def _discover_pdfs(pdf_dir: str) -> List[Path]:
    """校验目录并返回其中的 PDF 文件列表（按文件名排序）。

    异常：
        RagIndexBuildError: 目录不存在、不可访问或不含任何 PDF 文件（Req 2.2）。
    """
    directory = Path(pdf_dir).expanduser()

    if not directory.exists():
        raise RagIndexBuildError(
            f"PDF 目录不存在，无法构建 RAG_Index：'{pdf_dir}'"
        )
    if not directory.is_dir():
        raise RagIndexBuildError(
            f"配置的 PDF 路径不是目录，无法构建 RAG_Index：'{pdf_dir}'"
        )
    if not os.access(directory, os.R_OK | os.X_OK):
        raise RagIndexBuildError(
            f"PDF 目录不可访问（缺少读取权限），无法构建 RAG_Index：'{pdf_dir}'"
        )

    pdfs = sorted(
        p for p in directory.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"
    )
    if not pdfs:
        raise RagIndexBuildError(
            f"PDF 目录中不包含任何有效 PDF 文件，无法构建 RAG_Index：'{pdf_dir}'"
        )
    return pdfs


def _make_doc_id(file_name: str, used: Dict[str, int]) -> str:
    """由文件名生成稳定、去重后的 doc_id。"""
    stem = Path(file_name).stem
    slug = re.sub(r"[^0-9a-zA-Z_\u4e00-\u9fff]+", "_", stem).strip("_")
    if not slug:
        slug = "doc"
    count = used.get(slug, 0)
    used[slug] = count + 1
    return slug if count == 0 else f"{slug}_{count}"


def _extract_pages(pdf_path: Path) -> List[Tuple[int, str]]:
    """逐页抽取 PDF 文本。

    返回 ``(page_number, text)`` 列表（页码从 1 开始，仅保留非空文本页）。
    解析失败时返回空列表，交由调用方判定该文件是否有效。

    ``pypdf`` 在此延迟导入，保证模块本身可在未安装该依赖时正常导入。
    """
    try:
        from pypdf import PdfReader  # 延迟导入重依赖
    except ImportError as exc:  # pragma: no cover - 环境相关
        raise RagIndexBuildError(
            "缺少 PDF 解析依赖 'pypdf'，无法构建 RAG_Index"
        ) from exc

    pages: List[Tuple[int, str]] = []
    try:
        reader = PdfReader(str(pdf_path))
    except Exception:  # noqa: BLE001 - 单个文件损坏不应中断整体
        return pages

    for page_number, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception:  # noqa: BLE001 - 跳过无法抽取的页
            text = ""
        if text.strip():
            pages.append((page_number, text))
    return pages


def _detect_section(text: str) -> Optional[str]:
    """从页面文本中启发式地识别章节标题（best-effort）。

    简单策略：取首个较短、且形如带编号标题的行作为章节；识别不到则返回 None。
    """
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if len(stripped) <= 40 and re.match(
            r"^(第?\s*[0-9一二三四五六七八九十]+[\.、章节]|[0-9]+(\.[0-9]+)*)",
            stripped,
        ):
            return stripped
        # 仅检查页面前几行
        break
    return None


def _chunk_text(text: str) -> List[str]:
    """将单页文本按固定字符窗口切分（带重叠）。"""
    normalized = re.sub(r"[ \t]+", " ", text).strip()
    if not normalized:
        return []
    if len(normalized) <= _CHUNK_SIZE:
        return [normalized]

    chunks: List[str] = []
    start = 0
    length = len(normalized)
    step = max(1, _CHUNK_SIZE - _CHUNK_OVERLAP)
    while start < length:
        end = min(start + _CHUNK_SIZE, length)
        chunk = normalized[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= length:
            break
        start += step
    return chunks


def _build_chunks(pdf_path: Path, doc_id: str) -> List[_Chunk]:
    """将单个 PDF 文件转换为片段列表。"""
    file_name = pdf_path.name
    chunks: List[_Chunk] = []
    for page_number, page_text in _extract_pages(pdf_path):
        section = _detect_section(page_text)
        for chunk_idx, piece in enumerate(_chunk_text(page_text)):
            chunks.append(
                _Chunk(
                    chunk_id=f"{doc_id}::p{page_number}::c{chunk_idx}",
                    text=piece,
                    doc_id=doc_id,
                    file_name=file_name,
                    page=page_number,
                    section=section,
                )
            )
    return chunks


# ---------------------------------------------------------------------------
# 索引构建
# ---------------------------------------------------------------------------


def _default_chroma_store_factory(vector_store_path: str) -> VectorStore:
    """打开（并重建）Chroma 持久化集合并包装为 :class:`ChromaVectorStore`。

    为保证重复构建时不产生重复片段，若集合已存在则先删除再创建。
    ``chromadb`` 在此延迟导入。
    """
    try:
        import chromadb  # 延迟导入重依赖
    except ImportError as exc:  # pragma: no cover - 环境相关
        raise RagIndexBuildError(
            "缺少向量库依赖 'chromadb'，无法构建 RAG_Index"
        ) from exc

    store_dir = Path(vector_store_path).expanduser()
    store_dir.mkdir(parents=True, exist_ok=True)

    client = chromadb.PersistentClient(path=str(store_dir))
    try:
        client.delete_collection(COLLECTION_NAME)
    except Exception:  # noqa: BLE001 - 集合不存在时忽略
        pass
    collection = client.get_or_create_collection(name=COLLECTION_NAME)
    return ChromaVectorStore(collection)


def build_index(
    config: "AppConfig",
    store_factory: Optional[StoreFactory] = None,
) -> RagIndex:
    """从配置的 PDF 目录构建 RAG_Index。

    步骤：
    1. 发现并校验 PDF 目录（不存在/不可访问/无有效 PDF 时中止，Req 2.2）。
    2. 逐个 PDF 抽取每页文本并切分为片段，记录 doc_id/file_name/page/section。
    3. 将片段写入向量库（默认 Chroma 持久化到 ``vector_store_path``）。
    4. 返回 :class:`RagIndex`，其 :meth:`RagIndex.list_documents` 可列出已加载文档。

    参数：
        config: 已校验的应用配置，需提供 ``pdf_dir`` 与 ``vector_store_path``。
        store_factory: 可选的向量库工厂，接受持久化路径并返回 :class:`VectorStore`。
            默认使用基于 Chroma 的实现；测试可注入内存实现以避免重依赖。

    返回：
        构建完成的 :class:`RagIndex`。

    异常：
        RagIndexBuildError: 目录无效、无有效 PDF，或没有任何可抽取内容（Req 2.2）。
    """
    pdf_paths = _discover_pdfs(config.pdf_dir)

    used_ids: Dict[str, int] = {}
    all_chunks: List[_Chunk] = []
    documents: List[LoadedDocument] = []

    for pdf_path in pdf_paths:
        doc_id = _make_doc_id(pdf_path.name, used_ids)
        chunks = _build_chunks(pdf_path, doc_id)
        if not chunks:
            # 该 PDF 无法抽取任何文本，视为无效，跳过
            continue
        all_chunks.extend(chunks)
        documents.append(LoadedDocument(doc_id=doc_id, file_name=pdf_path.name))

    if not all_chunks:
        raise RagIndexBuildError(
            f"PDF 目录中的文件均无法抽取有效文本，无法构建 RAG_Index："
            f"'{config.pdf_dir}'"
        )

    factory = store_factory or _default_chroma_store_factory
    store = factory(config.vector_store_path)
    store.add(
        ids=[c.chunk_id for c in all_chunks],
        documents=[c.text for c in all_chunks],
        metadatas=[c.metadata() for c in all_chunks],
    )

    return RagIndex(store=store, documents=documents)
