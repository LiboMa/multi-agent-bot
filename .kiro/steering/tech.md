# 技术栈

## 运行时与语言

- Python。目标运行时为 3.10+（见 `requires-python = ">=3.10"`），但本地开发环境
  可能运行 Python 3.9。因此务必：
  - 为使用类型注解的模块添加 `from __future__ import annotations`。
  - 在运行时求值的位置优先使用 `typing.List` / `typing.Optional`，而非 3.10+ 的
    内置泛型（`list[...]`、`X | None`）。

## 核心库

- **FastAPI** + **uvicorn[standard]** —— HTTP API 层（后端服务）。
- **Strands Agents SDK**（`strands-agents`）—— 多智能体运行时；各 Agent 通过 `@tool`
  装饰器封装为工具（Agents-as-Tools 模式）。
- **ChromaDB**（`chromadb`）—— 用于 RAG 的持久化向量库。
- **pypdf** —— 本地知识库的 PDF 文本抽取。
- **SQLite**（标准库 `sqlite3`）—— 长期记忆（血糖仪档案持久化）。
- **pytest** + **Hypothesis** —— 单元测试与属性测试（开发依赖）。

## 关键约定：重型/可选依赖的惰性导入

重型或可选依赖（`strands`、`chromadb`、`pypdf`）一律**在函数内部惰性导入**，绝不放在
模块顶层。这样能保证模块在未安装 SDK/向量库的环境中仍可导入——且纯逻辑仍可测试。
任何触及这些库的新模块都应遵循此模式。请提供可注入的工厂（如 `model_factory`、
`store_factory`、可注入的 `classifier`），以便测试替换为内存实现或伪实现。

## 配置

- 所有运行时配置来自 JSON 配置文件和/或 `GMA_` 前缀的环境变量（环境变量覆盖文件）。
  通过 `app/core/config.py` 加载与校验。
- 必需键：`models`（`agent -> model` 映射）、`pdf_dir`、`vector_store_path`。
- 可选阈值：`relevance_threshold`（默认 0.7）、`confidence_threshold`（默认 0.6）。
- **不得硬编码模型名或默认模型回退。** 模型选择完全由 `models` 配置经 `ModelRouter`
  解析；缺失映射时抛出错误，而非回退。
- 启动校验快速失败：缺失/为空的必需键抛出 `MissingConfigError`，无效路径抛出
  `InvalidPathConfigError`。

## 常用命令

所有命令均在 `backend/` 目录下执行。

```bash
# 环境准备
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 运行测试（属性测试每个至少运行 100 次；见 [tool.hypothesis]）
pytest
```

- **不要**通过阻塞式命令运行长期进程（如 `uvicorn ... --reload`）；需要开发服务器时
  请在终端中手动启动。
- Pytest 配置位于 `pyproject.toml`（`testpaths = ["tests"]`，测试文件为 `test_*.py`）。
  Hypothesis 每个属性上限为 `max_examples = 100`。

## 编码约定

- 文档字符串与行内注释使用中文书写，并显式标注其满足的需求/属性
  （例如"Req 6.5"、"Property 1"）。请遵循此风格：将新代码回溯到其需求，并保持
  单一事实来源的引用完整（合规文案位于 `app/agents/prompts.py`）。
- 对共享数据结构使用 frozen/`@dataclass` 模型，并在 `__post_init__` 中校验结构不变量。
- 错误以带类型的异常层级建模；模型调用失败/超时返回保留请求的结果对象，而非被静默吞掉。
