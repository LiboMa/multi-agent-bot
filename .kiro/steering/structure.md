# 项目结构

## 顶层结构

```
multi-agent-bot/
├── .kiro/
│   ├── specs/            # 规格驱动开发文档（requirements/design/tasks）
│   ├── steering/         # 这些 steering 规则
│   └── hooks/            # Agent 钩子
├── backend/              # Python 后端（已实现的代码库）
├── raw-idea.md           # 原始产品想法
└── raw-prompt-spec.md    # 规格提示词笔记
```

## 后端布局

```
backend/
├── app/
│   ├── agents/           # 多智能体运行时
│   ├── core/             # 配置、数据模型、模型路由、日志
│   ├── memory/           # 短期（环形缓冲）+ 长期（SQLite）记忆
│   └── rag/              # PDF 加载 + Chroma 向量索引
├── tests/                # pytest + Hypothesis（单元 / 属性 / 集成）
├── pyproject.toml        # 构建、pytest 与 hypothesis 配置
└── requirements.txt      # 运行时 + 开发依赖
```

## 模块职责

### `app/core/`
- `config.py` —— 配置加载/校验（`AppConfig`、带类型的 `ConfigError`）。
- `models.py` —— 共享数据类：`Intent`、`SourceCitation`、`ConversationTurn`、
  `GlucometerProfile`、`QAEntry`、`SessionContext`、`ConsultationReport`、日志记录。
  结构不变量在 `__post_init__` 中强制校验。
- `model_router.py` —— `ModelRouter`：从配置解析 `agent -> model`，以 30s 超时调用，
  返回 `ModelInvocationResult`（绝不回退到默认模型）。
- `observability.py` —— `ObservabilityLogger`：Agent 调用、路由、汇总与模型失败日志
  （内存存储 + 标准库 logging）。`Logger` 为向后兼容别名。
- `logger.py` —— 日志辅助工具。

### `app/agents/`（Agents-as-Tools；每个 Agent 都有角色名 + `@tool` 构建器）
- `prompts.py` —— 边界约束、免责声明与转诊话术（安全/合规）的**单一事实来源**。
  所有 Agent 均从此处组装其系统提示词。
- `router.py` —— `RouterAgent`（角色 `Router_Agent`）：使用轻量模型将意图分类为
  五元 `Intent` 枚举，置信度不足/不可判定时兜底至 Safety，分发给子 Agent，写入短期
  记忆，并记录可观察性日志。
- `knowledge_retrieval.py` —— Knowledge_Retrieval_Agent：基于 RAG 的使用指导/故障排查
  回答，附带引用来源。
- `safety_compliance.py` —— Safety_Compliance_Agent：数值解读 / 超纲请求处理；强制执行
  医疗建议的不存储不变量。
- `report.py` —— Report_Agent：由会话问答装配 `ConsultationReport`。

### `app/memory/`
- `short_term.py` —— `ShortTermMemory`，基于 `SessionContext.turns` 的环形缓冲
  （上限 = `SessionContext.MAX_TURNS`，当前为 20）+ 提示词注入格式化。
- `long_term.py` —— `LongTermMemory`（SQLite）：血糖仪档案的持久化/recall/注入，
  UPSERT（后写覆盖）；持久化失败时保留 Session 内档案。

### `app/rag/`
- `index.py` —— `build_index` 从 `pdf_dir` 加载 PDF，按页切块，连同
  `file_name`/`page`/`section` 元数据存入 Chroma。向量库抽象在 `VectorStore` 协议
  之后（生产用 `ChromaVectorStore`，测试用 `InMemoryVectorStore`）。

## 命名与组织约定

- Agent **角色名**（配置 `models` 的键，如 `Router_Agent`）与 **Agent 名称**
  （用于日志/结果）定义为模块级常量——请复用它们，不要硬编码字符串字面量。
- 每个 Agent 模块导出其常量、数据类、核心类、纯辅助函数以及一个 `build_*_tool` 工厂；
  包的 `__init__.py` 重新导出公共接口。
- 保持纯逻辑与 SDK/IO 分离，以便在无重型依赖的情况下进行单元与属性测试
  （通过可注入的工厂/处理器）。
- 新测试放在 `backend/tests/`，命名为 `test_*.py`；通过 `conftest.py` 共享 fixture。
