# 设计文档（Design Document）

## Overview

血糖仪智能使用助手是一个基于 **Strands Agents SDK** 构建的本地多智能体系统。系统通过一个编排型 Agent（Router/Orchestrator）对用户意图进行分类，并将请求分发给三个角色化子 Agent（Knowledge_Retrieval、Safety_Compliance、Report），在本地 PDF 说明书知识库上完成检索增强生成（RAG），并结合短期/长期记忆与多模型路由，输出带来源引用、附带免责声明的器械使用指导，同时可汇总生成结构化咨询报告。

本设计覆盖 requirements.md 中全部 10 个需求及其验收标准，明确以下关键技术决策：

| 决策点 | 选型 | 一句话理由 |
| --- | --- | --- |
| 多智能体编排模式 | **Agents-as-Tools（层级编排）** | 医疗场景需要**确定性、可审计**的路由与安全边界控制，Router 作为唯一入口显式调用子 Agent，可控性最强。 |
| 向量库 | **Chroma** | 原生支持**持久化 + 元数据过滤**，可将文件名/页码作为 metadata 随片段存储，直接满足来源引用（Req 2.4）。 |
| 后端通信 | **FastAPI 非流式（请求/响应）** | 需在回答完成后统一附加引用、免责声明、所用 Agent/模型信息；非流式实现最可靠，符合 Demo 目标。 |
| 记忆存储 | **SQLite（长期）+ 内存环形缓冲（短期）** | 无需外部数据库；SQLite 满足跨会话持久化 Glucometer_Profile。 |
| 模型绑定 | **Strands model provider 抽象，按角色注入不同 model 实例** | 同一套 Agent 代码，不同角色绑定不同模型，全部来自配置，无硬编码。 |

### 技术调研要点

- **Strands 多智能体模式**：Strands 原生提供 Agents-as-Tools、Graph、Workflow、Swarm 四种编排模式（参考 [Strands 多智能体概念文档](https://strandsagents.com/docs/user-guide/concepts/multi-agent/swarm/) 与 [模式选型指南](https://hidekazu-konishi.com/entry/strands_agents_multi_agent_patterns_guide.html)）。内容已改写以符合许可要求。
- **模型 provider 抽象**：Strands 提供统一的 model 接口，可在创建每个 `Agent` 时传入不同的 model 实例（如 `BedrockModel`、`OllamaModel`、`LiteLLMModel` 等），从而实现模型无关与按角色绑定（参考 [Strands Model Providers 文档](https://strandsagents.com/docs/user-guide/concepts/model-providers/)）。内容已改写以符合许可要求。
- **记忆机制**：使用 Strands 的记忆管理抽象封装短期会话上下文与长期用户档案，支持 recall（按需检索）与 injection（自动注入到 prompt）。

### 编排模式选型论证（Agents-as-Tools）

| 模式 | 特征 | 是否适合本系统 |
| --- | --- | --- |
| **Agents-as-Tools** | 层级式；编排 Agent 将子 Agent 封装为可调用工具，显式决定调用谁 | ✅ **选用**。路由确定、边界可控、易于审计与观察，契合 Req 1 的"分类→分发到唯一处理单元" |
| Graph | 显式 DAG，节点间固定边 | ⚠️ 适合固定流水线，但本系统按意图动态选择单一分支，DAG 过于刚性 |
| Workflow | 任务依赖编排（串行/并行） | ⚠️ 偏向多任务依赖调度，本系统为单跳分发，收益有限 |
| Swarm | 自治的 Agent 间交接，共享工作记忆 | ❌ 非确定性交接，在医疗安全边界场景下难以保证可控与可审计 |

**结论**：选用 **Agents-as-Tools**。Router_Agent 是系统唯一编排入口，使用轻量模型完成意图分类后，以工具调用形式显式调用对应子 Agent。这种层级结构使得"哪个请求走到哪个 Agent、用了哪个模型"完全可控、可记录（满足 Req 7 可观察性），并能在 Router 层强制执行安全边界（低置信度/不可判定一律转 Safety_Compliance，满足 Req 1.6、3.5）。

**Agent 间通信与状态传递**：
- **通信**：子 Agent 以 Strands `@tool` 封装，Router 通过工具调用传参（用户消息、意图、Session 标识）并接收结构化返回（答案、引用、免责声明标记、Token 用量）。
- **状态传递**：所有 Agent 共享一个 `SessionContext` 对象（承载短期对话、Glucometer_Profile、已产生的问答条目），由 `Memory_Manager` 统一读写；子 Agent 不直接互调，避免耦合与不可控的交接。

## Architecture

### 系统整体架构

```mermaid
graph TB
    subgraph Frontend["前端 (React)"]
        UI[聊天界面 / 报告面板 / 知识库状态]
    end

    subgraph Backend["后端 (FastAPI)"]
        API[REST 接口层<br/>/chat /report /knowledge-status]
        subgraph Runtime["多智能体运行时 (Strands)"]
            Router[Router_Agent<br/>轻量模型]
            KR[Knowledge_Retrieval_Agent<br/>高能力模型]
            SC[Safety_Compliance_Agent<br/>轻量/中等模型]
            RP[Report_Agent<br/>高能力模型]
        end
        MM[Memory_Manager]
        MR[Model_Router]
        OBS[Observability / Logger]
    end

    subgraph Stores["本地存储"]
        VDB[(Chroma 向量库)]
        SQL[(SQLite 长期记忆)]
        PDF[/本地 PDF 目录/]
    end

    UI -->|HTTP JSON| API
    API --> Router
    Router -->|Agents-as-Tools 调用| KR
    Router -->|Agents-as-Tools 调用| SC
    Router -->|Agents-as-Tools 调用| RP
    KR --> VDB
    PDF -.启动时构建索引.-> VDB
    Router --> MM
    KR --> MM
    RP --> MM
    MM --> SQL
    Router --> MR
    KR --> MR
    SC --> MR
    RP --> MR
    Router --> OBS
    KR --> OBS
    SC --> OBS
    RP --> OBS
```

### 请求处理时序（聊天）

```mermaid
sequenceDiagram
    participant F as Frontend
    participant A as Backend_API
    participant R as Router_Agent
    participant M as Memory_Manager
    participant K as Knowledge_Retrieval_Agent
    participant S as Safety_Compliance_Agent
    participant L as Logger

    F->>A: POST /chat {session_id, message}
    A->>A: 校验非空 & 长度<=2000 (Req 9.2)
    A->>M: 加载短期上下文 + 注入 Glucometer_Profile (Req 5.4)
    A->>R: 处理(message, context)
    R->>R: 意图分类 (轻量模型, Req 1.1)
    alt 置信度 < 0.6 或不可判定
        R->>S: 作为 Out_Of_Scope 分发 (Req 1.6, 3.5)
    else 使用指导 / 故障排查
        R->>K: 分发 (Req 1.3)
        K->>K: RAG 检索 top-5 + 生成带引用答案 (Req 2.3, 2.4)
    else 数值解读 / 超纲
        R->>S: 分发 (Req 1.4)
        S->>S: 返回边界话术 + 转诊 + Disclaimer (Req 3.1-3.3)
    else 闲聊
        R-->>A: 简短引导回复 (Req 1.5)
    end
    R->>M: 写入本轮问答到 SessionContext (Req 5.1)
    R->>L: 记录每 Agent 日志 + 路由日志 + 汇总日志 (Req 7)
    A-->>F: {answer, citations, disclaimer, agents_used, models_used, tokens}
```

### 启动与索引构建流程

```mermaid
graph LR
    Start([启动脚本]) --> Cfg{校验必需配置}
    Cfg -->|缺失/空| Err1[终止并报出缺失项名称<br/>Req 10.4]
    Cfg -->|路径无效| Err2[终止并报出路径+配置项<br/>Req 10.5]
    Cfg -->|有效| Load[加载 PDF 目录]
    Load -->|目录无效/无有效PDF| Err3[中止索引构建, 保持不提供服务<br/>Req 2.2]
    Load -->|成功| Index[构建 Chroma RAG_Index<br/>≤60s, Req 2.1]
    Index --> Serve[启动 Backend_API + Frontend<br/>Req 10.2, 10.3]
```

## Components and Interfaces

### 1. Backend_API（FastAPI）

选择**非流式**请求/响应模型。理由：系统回答需要在多 Agent 编排完成后统一组装引用来源、免责声明、所用 Agent/模型与 Token 汇总（Req 8.8、7.3），这些信息只有在处理完成后才确定；非流式实现更可靠、易观察，符合 Demo 目标。前端通过"处理中进度指示"（Req 8.7）覆盖等待体验。未来公网暴露时可扩展 SSE 流式（见错误处理与安全占位）。

接口定义：

| 方法 | 路径 | 说明 | 关联需求 |
| --- | --- | --- | --- |
| POST | `/chat` | 提交用户消息，返回系统回答 | 9.1, 9.2 |
| POST | `/report` | 为指定 Session 生成咨询报告 | 9.3, 9.4 |
| GET | `/report/{session_id}/export` | 以 Markdown 导出报告 | 4.4 |
| GET | `/knowledge-status` | 返回 RAG_Index 已加载文档列表 | 9.5, 9.6 |

`POST /chat` 请求/响应：

```jsonc
// Request
{ "session_id": "string", "message": "如何校准血糖仪？" }

// Response 200
{
  "session_id": "string",
  "answer": "……",
  "intent": "usage_guidance",
  "citations": [
    { "doc_id": "manual_a", "file_name": "GlucoA说明书.pdf", "page": 12, "section": "4.2 校准", "snippet": "……" }
  ],
  "disclaimer": "本系统仅提供器械使用建议，不构成医疗诊断……",   // 可为 null
  "agents_used": ["Router_Agent", "Knowledge_Retrieval_Agent"],
  "models_used": { "Router_Agent": "light-model-id", "Knowledge_Retrieval_Agent": "strong-model-id" },
  "tokens": { "input": 1234, "output": 567, "total": 1801 }
}

// Response 400 (消息无效)
{ "error": "invalid_message", "message": "消息为空或超过 2000 字符" }
```

> 本地 Demo 下所有接口**无鉴权**（Req 9.7）。**安全占位**：若暴露到公网，必须在此接口层前置身份验证与访问控制中间件（认证令牌校验 + 速率限制），本阶段不实现但在代码中以 `# TODO(auth-placeholder)` 明确标注。

### 2. Router_Agent（编排/路由）

- 使用**轻量模型**（Req 6.1），输入用户消息 + 短期上下文，输出 `{intent, confidence}`。
- 意图集合固定为：`usage_guidance | troubleshooting | numeric_interpretation | chit_chat | out_of_scope`（Req 1.1）。
- 分发规则（Req 1.3–1.6）：

```
usage_guidance | troubleshooting      -> Knowledge_Retrieval_Agent
numeric_interpretation | out_of_scope -> Safety_Compliance_Agent
chit_chat                             -> 直接返回简短引导回复（不分发）
confidence < 0.6                      -> Safety_Compliance_Agent（作为 Out_Of_Scope）
```

- 子 Agent 通过 Strands `@tool` 封装为 `knowledge_retrieval_tool`、`safety_compliance_tool`、`report_tool`，由 Router 显式调用。
- 分发失败保留请求并返回分发失败提示（Req 1.8）。

### 3. Knowledge_Retrieval_Agent（RAG）

- 使用**高能力模型**（Req 6.2）。
- 从 Chroma 检索 top-5 最相关片段（Req 2.3），基于检索内容生成答案，附至少 1 条来源引用（Req 2.4）。
- 相关性得分均低于阈值（默认 0.7）时返回"未在说明书中找到相关内容"，不虚构（Req 2.5, 2.6）。

接口（工具签名）：

```python
@tool
def knowledge_retrieval_tool(query: str, session_id: str) -> RetrievalResult: ...
```

### 4. Safety_Compliance_Agent（安全合规）

- 接收 Out_Of_Scope_Request，返回超范围说明 + 医生/厂商客服转诊指引（Req 3.1）。
- 涉及诊断、剂量、紧急处置时拒绝给建议、返回转诊话术且不存储任何医疗建议内容（Req 3.2）。
- 数值解读/错误代码类回答统一附加 Disclaimer（Req 3.3）。
- 系统提示词层面限定各 Agent 仅提供器械使用建议（Req 3.4）。

### 5. Report_Agent（报告）

- 使用高能力模型，汇总当前 Session 已产生问答，输出结构化 `Consultation_Report`（JSON），含问题列表、建议要点、引用来源、免责声明四部分且均非空（Req 4.1–4.3, 4.5）。
- Session 无内容时拒绝生成并返回提示（Req 4.6）。
- 支持 Markdown 导出（Req 4.4）；PDF 为 stretch goal（不在本阶段实现）。
- 生成失败或超时不修改 Session 数据（Req 4.7）。

### 6. Model_Router（模型路由）

- 从配置文件/环境变量读取 `agent -> model` 映射，无硬编码模型名与默认模型（Req 6.3）。
- 按角色返回对应的 Strands model 实例，注入到各 Agent 构造中（利用 model provider 抽象）。
- 缺少映射时拒绝处理并返回映射缺失错误，不回退硬编码模型（Req 6.5）。
- 模型调用失败或 30 秒未返回，返回失败提示并保留请求（Req 6.6）。

```python
class ModelRouter:
    def get_model(self, agent_role: str) -> Model:
        if agent_role not in self._mapping:
            raise ModelMappingMissingError(agent_role)   # 不回退 (Req 6.5)
        return self._build_model(self._mapping[agent_role])
```

### 7. Memory_Manager（记忆管理）

- **短期记忆**：每个 Session 维护最近 20 轮对话的环形缓冲，超过 20 轮按时间顺序丢弃最早记录（Req 5.1）。用于多轮上下文注入（injection）。
- **长期记忆**：Glucometer_Profile 持久化到 SQLite（Req 5.2）；持久化失败时保留 Session 内已确认型号并返回失败提示（Req 5.3）。
- 新 Session 开始且长期记忆存在 Profile 时注入到上下文（Req 5.4）；已存在型号则复用不再询问（Req 5.5）；新型号覆盖更新（Req 5.6）。
- **recall**：Report/Knowledge 需要历史型号时按 session/user 键检索；**injection**：会话开始与每轮处理前将 Profile 与近 20 轮上下文注入 prompt。

### 8. Observability / Logger

- 每个参与 Agent 记录一条日志：session_id、agent 名、模型名、输入/输出 Token（Req 7.1）。
- 路由日志：session_id、源 Agent、目标 Agent、时间戳（Req 7.2）。
- 汇总日志：该请求所有 Agent 的 Token 总量（Req 7.3）。
- 模型调用失败日志：session_id、agent 名、失败原因，并保留其他日志（Req 7.4）。

### 9. Frontend（React）

- 消息流按时间追加，用户/系统消息样式区分，500ms 内展示（Req 8.1）。
- 有引用时展示可展开的 PDF 片段引用区，无引用时不展示引用区（Req 8.2, 8.3）。
- 报告生成入口与展示（Req 8.4, 8.5）；生成失败或 30s 未返回展示错误并保留消息流（Req 8.6）。
- 处理中进度指示（Req 8.7）；展示所用 Agent 与模型（Req 8.8）。

## Data Models

```python
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

class Intent(str, Enum):
    USAGE_GUIDANCE = "usage_guidance"
    TROUBLESHOOTING = "troubleshooting"
    NUMERIC_INTERPRETATION = "numeric_interpretation"
    CHIT_CHAT = "chit_chat"
    OUT_OF_SCOPE = "out_of_scope"

@dataclass
class SourceCitation:            # Req 2.4
    doc_id: str
    file_name: str
    page: Optional[int] = None
    section: Optional[str] = None
    snippet: str = ""
    # 约束：page 与 section 至少其一非空

@dataclass
class ConversationTurn:
    role: str                    # "user" | "system"
    content: str
    timestamp: float

@dataclass
class GlucometerProfile:         # Req 5.2 长期记忆
    user_key: str
    model_name: str
    updated_at: float

@dataclass
class QAEntry:                   # 报告汇总来源 (Req 4.5)
    question: str
    advice: str
    citations: list[SourceCitation] = field(default_factory=list)

@dataclass
class SessionContext:            # 跨 Agent 共享状态
    session_id: str
    turns: list[ConversationTurn] = field(default_factory=list)   # 最多 20 (Req 5.1)
    qa_entries: list[QAEntry] = field(default_factory=list)
    profile: Optional[GlucometerProfile] = None
    MAX_TURNS: int = 20

@dataclass
class ConsultationReport:        # Req 4.2
    session_id: str
    questions: list[str]         # 非空
    advice_points: list[str]     # 非空
    citations: list[SourceCitation]  # 非空
    disclaimer: str              # 非空

@dataclass
class AgentInvocationLog:        # Req 7.1
    session_id: str
    agent_name: str
    model_name: str
    input_tokens: int
    output_tokens: int

@dataclass
class RoutingLog:                # Req 7.2
    session_id: str
    source_agent: str
    target_agent: str
    timestamp: float
```

配置模型（Req 10.1）：

```jsonc
// config.example.json / 环境变量
{
  "models": {                         // Req 6.3 无硬编码，全部来自配置
    "Router_Agent": "light-model-id",
    "Knowledge_Retrieval_Agent": "strong-model-id",
    "Safety_Compliance_Agent": "light-model-id",
    "Report_Agent": "strong-model-id"
  },
  "pdf_dir": "./data/manuals",         // Req 10.1
  "vector_store_path": "./data/chroma", // Req 10.1
  "relevance_threshold": 0.7,          // Req 2.5
  "confidence_threshold": 0.6          // Req 1.6
}
```

## Correctness Properties

*属性（property）是指在系统所有有效执行中都应成立的特征或行为——本质上是关于"系统应当做什么"的形式化陈述。属性充当了人类可读规格与机器可验证正确性保证之间的桥梁。*

以下属性来自对验收标准的可测试性分析（prework），已合并逻辑冗余项，每条均为全称量化陈述，供后续基于属性的测试（PBT）实现。适用于本系统纯逻辑层（路由、记忆、报告装配、Token 聚合、配置校验、结构约束）；涉及 LLM 语义质量、UI 渲染、时限与外部 IO 的验收标准改用示例/集成/冒烟测试（见测试策略）。

### Property 1: 意图分类结果始终属于合法枚举集合

*对任意*用户消息，Router_Agent 归一化后的意图取值必属于 `{usage_guidance, troubleshooting, numeric_interpretation, chit_chat, out_of_scope}` 五元集合，绝不产生集合之外的值。

**Validates: Requirements 1.1**

### Property 2: 意图到处理单元的分发映射固定

*对任意*意图取值，分发目标严格遵循映射表：`usage_guidance`/`troubleshooting` → Knowledge_Retrieval_Agent；`numeric_interpretation`/`out_of_scope` → Safety_Compliance_Agent；`chit_chat` → 直接回复且不调用任何子 Agent。

**Validates: Requirements 1.3, 1.4, 1.5**

### Property 3: 低置信度或不可判定请求兜底到安全合规

*对任意*(意图, 置信度) 组合，当置信度低于 0.6，或请求被标记为无法判定是否超范围时，分发目标恒为 Safety_Compliance_Agent，覆盖正常映射结果。

**Validates: Requirements 1.6, 3.5**

### Property 4: 空白消息一律被拒绝且状态不变

*对任意*仅由空白字符组成（含空串）的消息，Router 拒绝该请求、返回消息无效提示，且当前 Session 状态保持不变。

**Validates: Requirements 1.7**

### Property 5: 检索结果数量不超过上限

*对任意*向量索引与查询，Knowledge_Retrieval_Agent 检索返回的片段数量不超过 5。

**Validates: Requirements 2.3**

### Property 6: 成功答案的引用结构完整

*对任意*成功生成的知识检索答案，其来源引用列表非空，且每条引用的文件名非空、页码与章节至少其一非空。

**Validates: Requirements 2.4**

### Property 7: 相关性全低于阈值时返回未找到且不虚构

*对任意*检索片段集合，若所有片段的相关性得分均低于阈值（默认 0.7），则返回固定的"未在说明书中找到相关内容"提示，且不产生任何说明书之外的生成内容。

**Validates: Requirements 2.5, 2.6**

### Property 8: 超范围请求的转诊话术与不存储不变量

*对任意*涉及诊断、用药剂量或紧急处置的 Out_Of_Scope 请求，返回文本包含联系医生或厂商客服的转诊指引，且处理后 Session 的问答记录中不新增任何被拒的医疗建议内容。

**Validates: Requirements 3.1, 3.2**

### Property 9: 数值/错误代码回答附带合规免责声明

*对任意*归类为数值解读或错误代码处理的系统回答，其 Disclaimer 字段非空，且包含"不构成医疗诊断"与"建议异常时咨询医生"的表述。

**Validates: Requirements 3.3**

### Property 10: 各 Agent 系统提示词包含边界约束

*对任意* Agent 角色，其构建出的系统提示词均包含"仅提供器械使用建议、不做疾病诊断与用药剂量建议"的边界约束语句。

**Validates: Requirements 3.4**

### Property 11: 报告四部分均非空

*对任意*至少含一条问答记录的 Session，生成的 Consultation_Report 的问题列表、建议要点、引用来源、免责声明四个部分均非空。

**Validates: Requirements 4.2**

### Property 12: 报告 JSON 序列化往返保持等价

*对任意* Consultation_Report，将其序列化为 JSON 再反序列化，应得到与原对象等价的报告。

**Validates: Requirements 4.3**

### Property 13: Markdown 导出包含报告全部内容

*对任意* Consultation_Report，其 Markdown 导出文本包含全部问题、建议要点、引用来源与免责声明内容。

**Validates: Requirements 4.4**

### Property 14: 报告内容是 Session 已有内容的子集

*对任意* Session，生成的报告中的问题与建议集合均为该 Session 已产生问答记录的子集，不含任何未讨论的新增内容。

**Validates: Requirements 4.5**

### Property 15: 无内容 Session 拒绝生成报告

*对任意*不含任何问答记录的 Session，报告生成被拒绝并返回"无可汇总内容"的提示。

**Validates: Requirements 4.6**

### Property 16: 报告生成失败时 Session 状态不变

*对任意* Session，当报告生成失败或超时，Session 状态在失败前后完全一致（不做任何修改）。

**Validates: Requirements 4.7**

### Property 17: 短期记忆环形缓冲不变量

*对任意*对话轮次追加序列，Session 短期记忆长度不超过 20，且当追加导致超出时，保留的恰为最近的 20 轮（按时间顺序丢弃最早记录）。

**Validates: Requirements 5.1**

### Property 18: 血糖仪型号持久化往返

*对任意*用户确认的血糖仪型号，持久化到长期记忆后再 recall，应得到相同的型号。

**Validates: Requirements 5.2**

### Property 19: 新 Session 注入已存型号

*对任意*已存在于长期记忆的 Glucometer_Profile，开启新 Session 后其上下文包含该型号。

**Validates: Requirements 5.4**

### Property 20: 型号更新遵循后写覆盖

*对任意*先后确认的两个不同型号，更新长期记忆后 recall 得到的恒为最后写入的型号。

**Validates: Requirements 5.6**

### Property 21: 模型按角色类别绑定

*对任意*有效模型配置，路由/分类角色解析到标记为轻量类别的模型，复杂医学解释/报告生成角色解析到标记为高能力类别的模型。

**Validates: Requirements 6.1, 6.2**

### Property 22: 模型解析忠于配置且无硬编码回退

*对任意*模型配置，对已配置角色 `get_model` 的返回恒等于配置映射所指模型；对任意未配置的角色，`get_model` 抛出映射缺失错误且绝不返回任何默认/硬编码模型。

**Validates: Requirements 6.3, 6.5**

### Property 23: 每个参与 Agent 产生完整日志

*对任意*请求的参与 Agent 集合，每个 Agent 恰产生一条日志，且该日志包含 Session 标识、Agent 名称、模型名称、输入 Token 数与输出 Token 数五个字段。

**Validates: Requirements 6.4, 7.1**

### Property 24: 路由日志字段完整

*对任意*一次分发，产生的路由日志包含 Session 标识、源 Agent 名称、目标 Agent 名称与分发时间戳。

**Validates: Requirements 7.2**

### Property 25: 汇总 Token 等于各 Agent 输入输出之和

*对任意* Agent 调用日志集合，汇总日志中的 Token 总量恒等于所有 Agent 输入 Token 与输出 Token 之和。

**Validates: Requirements 7.3**

### Property 26: 超长或空白消息被接口拒绝且不改变状态

*对任意*为空白或长度超过 2000 字符的消息，聊天接口返回消息无效错误响应，且不改变当前 Session 状态。

**Validates: Requirements 9.2**

### Property 27: 知识库状态返回结构完整

*对任意*已加载文档集合，知识库状态接口返回的每个条目均包含文档标识与文档名称；当无任何文档时返回空列表（而非 null）。

**Validates: Requirements 9.5, 9.6**

### Property 28: 配置加载往返保持一致

*对任意*有效配置，加载后读取的模型选择标识、PDF 目录路径与向量库路径均与输入设定一致。

**Validates: Requirements 10.1**

### Property 29: 缺失必需配置项时报出具体项名

*对任意*被置空或删除的必需配置项，启动校验失败并终止启动，且错误信息包含该缺失配置项的名称。

**Validates: Requirements 10.4**

### Property 30: 无效路径配置报出路径与项名

*对任意*指向不存在或无效路径的路径类必需配置项，启动校验失败并终止启动，且错误信息包含该无效路径及对应配置项名称。

**Validates: Requirements 10.5**

## Error Handling

错误处理遵循"保留请求状态、返回明确原因、不静默回退"的原则。

| 场景 | 处理策略 | 关联需求 |
| --- | --- | --- |
| 空/纯空白消息 | 接口层与 Router 双重校验，返回 `invalid_message`，Session 不变 | 1.7, 9.2 |
| 消息超过 2000 字符 | 接口层拒绝，返回 400，Session 不变 | 9.2 |
| 意图分类置信度 < 0.6 / 不可判定 | 兜底路由至 Safety_Compliance_Agent | 1.6, 3.5 |
| 分发到子 Agent 失败 | 保留请求，返回分发失败提示 | 1.8 |
| PDF 目录无效/无有效 PDF | 中止索引构建，返回失败原因，保持不提供服务 | 2.2 |
| 检索相关性全低于阈值 | 返回"未找到"，不虚构 | 2.5, 2.6 |
| 超范围（诊断/剂量/紧急） | 拒绝建议，返回转诊话术，不存储医疗建议 | 3.2 |
| 报告 Session 无内容 | 拒绝生成，返回无可汇总提示 | 4.6, 9.4 |
| 报告生成失败/超时 | 返回失败提示，Session 数据不变 | 4.7 |
| 长期记忆持久化失败 | 保留 Session 内型号，返回持久化失败提示 | 5.3 |
| 模型映射缺失 | 拒绝处理，返回映射缺失错误，不回退硬编码 | 6.5 |
| 模型调用失败/30s 超时 | 返回模型调用失败提示，保留请求，记失败日志 | 6.6, 7.4 |
| 必需配置缺失/路径无效 | 终止启动，报出具体项名/路径，不变更原环境 | 10.4, 10.5 |

统一错误响应结构：

```jsonc
{ "error": "<error_code>", "message": "<面向用户的中文说明>", "session_id": "<可选>" }
```

**安全占位说明**：本地 Demo 无鉴权（Req 9.7）。公网暴露前必须补充：接口鉴权中间件、访问控制、速率限制、请求体大小限制与审计日志。代码中以 `# TODO(auth-placeholder)` 标注入口位置。

## Testing Strategy

采用**双轨测试**：单元/示例测试覆盖具体场景、边界与错误路径；属性测试覆盖全称量化的通用正确性；集成与冒烟测试覆盖时限、外部 IO 与启动流程。

### 属性测试（Property-Based Testing）

- **适用性判定**：本系统含大量纯逻辑（路由映射、阈值兜底、记忆环形缓冲、报告装配、Token 聚合、配置校验、结构约束），**适合** PBT；而 LLM 语义质量、UI 渲染、时限、真实 IO **不适合** PBT，改用示例/集成/冒烟测试。
- **测试库**：后端 Python 使用 **Hypothesis**；不自行实现属性测试框架。
- **迭代次数**：每个属性测试至少运行 **100** 次随机迭代。
- **标注格式**：每个属性测试以注释标注对应设计属性：
  `# Feature: glucose-meter-assistant, Property {number}: {property_text}`
- **实现对应**：正确性属性章节的每条属性用**单个**属性测试实现（属性 1–30）。
- **生成器要点**：
  - 意图/置信度：枚举意图 × `[0.0, 1.0]` 浮点，覆盖 0.6 边界。
  - 消息字符串：含空白串、超长（>2000）、Unicode/特殊字符。
  - Session：随机轮数（覆盖 <20、=20、>20）与随机问答条目。
  - 报告：随机非空/空 Session；序列化往返使用等价性比较。
  - 配置：随机置空/删除各必需项、路径类项注入无效路径。
  - 日志集合：随机 Agent 数与 Token 数，验证聚合求和。

### 示例与边界单元测试

覆盖：分发失败（1.8）、PDF 目录三类无效场景（2.2）、仅基于检索生成的代表性用例（2.6）、持久化失败（5.3）、已存型号不再询问（5.5）、模型调用失败/超时（6.6）、失败日志保留（7.4）、报告接口有效/无效 Session（9.3, 9.4）。

### 前端组件测试

使用 React Testing Library + 快照测试覆盖：消息流追加与样式区分（8.1）、引用展开/无引用不展示（8.2, 8.3）、报告入口与展示（8.4, 8.5）、失败错误态与消息流保留（8.6）、处理中进度指示（8.7）、Agent 与模型展示（8.8）。

### 集成测试（1–3 个代表性示例）

覆盖时限与端到端：分发延迟（1.2）、报告生成时限（4.1）、chat 接口 30s 内返回（9.1）。使用 mock 模型降低成本，验证多 Agent 协作链路与 Token 记录。

### 冒烟测试（单次执行）

覆盖一次性配置与启动：RAG_Index 60s 内构建（2.1）、本地无鉴权访问（9.7）、单命令启动脚本按序启动前后端（10.2）、有效配置启动前端可访问（10.3）。

### 验收标准 → 测试类型映射总览

| 需求 | 属性测试 | 示例/单元 | 集成 | 冒烟 | 前端组件 |
| --- | --- | --- | --- | --- | --- |
| 1 | 1.1,1.3-1.7 | 1.8 | 1.2 | | |
| 2 | 2.3,2.4,2.5,2.6 | 2.2,2.6 | | 2.1 | |
| 3 | 3.1-3.5 | | | | |
| 4 | 4.2-4.7 | | 4.1 | | |
| 5 | 5.1,5.2,5.4,5.6 | 5.3,5.5 | | | |
| 6 | 6.1-6.5 | 6.6 | | | |
| 7 | 7.1-7.3 | 7.4 | | | |
| 8 | | | | | 8.1-8.8 |
| 9 | 9.2,9.5,9.6 | 9.3,9.4 | 9.1 | 9.7 | |
| 10 | 10.1,10.4,10.5 | | | 10.2,10.3 | |
