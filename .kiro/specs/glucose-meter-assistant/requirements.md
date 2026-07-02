# Requirements Document

## Introduction

血糖仪智能使用助手（Glucose Meter Assistant）是一个基于 Strands Agents SDK 构建的本地多智能体（multi-agent）演示系统，面向糖尿病患者，针对血糖仪（glucometer）这一类医疗器械，提供科学、真实、可追溯来源的使用指导。

系统通过多个角色化 Agent 协作完成意图路由、本地 PDF 知识检索（RAG）、安全合规边界校验、咨询报告生成等能力，并结合短期/长期记忆与多模型路由，在保证回答质量的同时优化 Token 成本。

本阶段目标为本地 Demo：知识来源限定为本地 PDF（血糖仪厂商说明书/说明手册），前端为 React 本地开发服务，后端为本地运行的 FastAPI 服务，向量库与记忆存储使用本地文件、SQLite 或本地向量库。系统不做疾病诊断与用药剂量建议，超出器械使用范围的问题一律触发免责声明与人工转诊提示。

**不在本阶段范围内**：真实病历系统对接、多语言、移动端适配、正式合规认证（HIPAA/NMPA）、云端部署、多租户、用户账号体系与鉴权。但设计阶段需为合规免责声明与人工转诊机制、以及公网暴露所需的鉴权预留位置。

## Glossary

- **System（系统）**：血糖仪智能使用助手的整体后端服务与多智能体运行时。
- **Router_Agent（路由智能体）**：接收用户输入、判断意图并分发给相应子 Agent 的编排智能体（Orchestrator/Router）。
- **Knowledge_Retrieval_Agent（知识检索智能体）**：对本地 PDF 知识库执行检索增强生成（RAG）并返回带来源引用答案的智能体。
- **Safety_Compliance_Agent（安全合规智能体）**：识别超出器械使用建议范围的请求（诊断、用药剂量调整、紧急医疗等）并触发免责声明与转诊话术的智能体。
- **Report_Agent（报告智能体）**：将本次咨询汇总为结构化报告的智能体。
- **Memory_Manager（记忆管理器）**：基于 Strands SDK 管理短期记忆与长期记忆的组件。
- **Model_Router（模型路由）**：根据 Agent 角色与任务复杂度为各 Agent 绑定不同模型的配置化机制。
- **RAG_Index（向量索引）**：由本地 PDF 构建的向量检索索引。
- **Frontend（前端）**：基于 React 的本地聊天式用户界面。
- **Backend_API（后端接口）**：基于 FastAPI 的本地 HTTP 服务。
- **Source_Citation（来源引用）**：检索答案所依据的说明书出处，包含文件名与页码或章节。
- **Disclaimer（免责声明）**：说明系统仅提供器械使用建议、不构成医疗诊断，异常时请咨询医生或厂商客服的统一声明文本。
- **Out_Of_Scope_Request（超纲请求）**：涉及疾病诊断、用药剂量调整、紧急医疗处置等超出器械使用建议范围的用户请求。
- **Consultation_Report（咨询报告）**：包含问题列表、建议要点、引用来源与免责声明的结构化报告。
- **Session（会话）**：一次前端与后端之间的多轮对话交互周期。
- **Glucometer_Profile（血糖仪档案）**：用户已确认的血糖仪型号及历史常见问题等长期记忆信息。

## Requirements

### 需求 1：多智能体意图路由

**User Story:** 作为糖尿病患者，我希望系统能自动理解我的问题类型并分配给合适的处理智能体，以便我获得针对性的回答。

#### 验收标准（Acceptance Criteria）

1. WHEN 用户提交一条非空消息，THE Router_Agent SHALL 在 3 秒内将该消息分类为且仅分类为以下意图之一：使用指导、故障排查、数值解读、闲聊、超纲请求。
2. WHEN Router_Agent 完成意图分类，THE Router_Agent SHALL 在 1 秒内将请求分发给与该意图对应的处理单元。
3. WHERE 意图为使用指导或故障排查，THE Router_Agent SHALL 将请求分发给 Knowledge_Retrieval_Agent。
4. WHERE 意图为数值解读或超纲请求，THE Router_Agent SHALL 将请求分发给 Safety_Compliance_Agent。
5. WHERE 意图为闲聊，THE Router_Agent SHALL 直接返回简短的引导性回复而不分发给子 Agent。
6. IF Router_Agent 对消息的意图分类置信度低于 0.6，THEN THE System SHALL 将该请求作为 Out_Of_Scope_Request 处理并分发给 Safety_Compliance_Agent。
7. IF 用户提交的消息为空或仅包含空白字符，THEN THE Router_Agent SHALL 拒绝该请求并返回指示消息无效的提示。
8. IF Router_Agent 向目标处理单元分发请求失败，THEN THE System SHALL 保留该请求并返回指示分发失败的错误提示。

### 需求 2：本地 PDF 知识检索（RAG）

**User Story:** 作为糖尿病患者，我希望系统基于血糖仪说明书回答我的使用问题，以便我获得真实、可追溯的指导。

#### 验收标准（Acceptance Criteria）

1. WHEN System 启动，THE System SHALL 从配置指定的本地 PDF 目录加载文档并在 60 秒内完成 RAG_Index 构建。
2. IF 配置的 PDF 目录不存在、无法访问或不包含任何有效 PDF 文件，THEN THE System SHALL 中止 RAG_Index 构建、返回指示失败原因的提示并保持不提供服务的状态。
3. WHEN Knowledge_Retrieval_Agent 处理一个使用指导或故障排查请求，THE Knowledge_Retrieval_Agent SHALL 从 RAG_Index 检索最多 5 个最相关片段并在 10 秒内基于检索内容生成答案。
4. WHEN Knowledge_Retrieval_Agent 生成答案，THE Knowledge_Retrieval_Agent SHALL 为答案附带至少 1 条 Source_Citation，且每条 Source_Citation 均包含文件名与页码或章节。
5. IF 检索到的最相关片段的相关性得分均低于阈值（默认 0.7），THEN THE Knowledge_Retrieval_Agent SHALL 返回"未在说明书中找到相关内容"的提示，并且不生成说明书之外的内容。
6. THE Knowledge_Retrieval_Agent SHALL 仅基于检索到的说明书内容生成答案，不虚构说明书中不存在的信息。

### 需求 3：安全与合规边界

**User Story:** 作为糖尿病患者，我希望系统在遇到超出器械使用范围的问题时给出明确的安全提示，以便我知道应当咨询专业医生。

#### 验收标准（Acceptance Criteria）

1. WHEN Safety_Compliance_Agent 接收到 Out_Of_Scope_Request，THE Safety_Compliance_Agent SHALL 在 5 秒内返回一段说明该请求超出器械使用建议范围、并包含联系医生或厂商客服指引的回复。
2. IF 用户请求涉及疾病诊断、用药剂量调整或紧急医疗处置，THEN THE Safety_Compliance_Agent SHALL 拒绝给出诊断或剂量建议、返回转诊提示，且不存储任何医疗建议内容。
3. WHEN System 返回涉及数值解读或错误代码处理的回答，THE System SHALL 在回答中附带 Disclaimer，且该 Disclaimer 须说明系统不构成医疗诊断并建议异常时咨询医生。
4. THE System SHALL 在系统提示词层面限定各 Agent 仅提供器械使用方法相关建议，不做疾病诊断与用药剂量建议。
5. IF System 无法判定某请求是否超出器械使用建议范围，THEN THE System SHALL 将该请求作为 Out_Of_Scope_Request 处理。

### 需求 4：咨询报告生成

**User Story:** 作为糖尿病患者，我希望在咨询结束后生成一份摘要报告，以便我保存记录或在复诊时提供给医生参考。

#### 验收标准（Acceptance Criteria）

1. WHEN 用户请求生成本次咨询报告，THE Report_Agent SHALL 在 10 秒内生成一份 Consultation_Report 并返回给用户。
2. THE Consultation_Report SHALL 包含咨询涉及的问题列表、建议要点、引用来源（Source_Citation）与 Disclaimer 四个部分，且每个部分均不得为空。
3. WHEN Report_Agent 生成 Consultation_Report，THE Report_Agent SHALL 以 JSON 结构化数据格式返回报告。
4. WHERE 用户请求导出报告，THE Report_Agent SHALL 提供 Markdown 格式的报告导出。
5. THE Consultation_Report SHALL 仅汇总当前 Session 中已产生的问题与建议，不新增未讨论的内容。
6. IF 当前 Session 中不存在任何已产生的问题或建议，THEN THE Report_Agent SHALL 拒绝生成 Consultation_Report，并向用户返回提示当前咨询无可汇总内容的错误信息。
7. IF Consultation_Report 生成过程失败或在 10 秒内未完成，THEN THE Report_Agent SHALL 向用户返回生成失败的错误信息，并保留当前 Session 数据不做任何修改。

### 需求 5：记忆管理

**User Story:** 作为糖尿病患者，我希望系统记住我的血糖仪型号和历史问题，以便我在多轮对话和后续会话中不必重复提供基础信息。

#### 验收标准（Acceptance Criteria）

1. WHILE 一个 Session 处于活动状态，THE Memory_Manager SHALL 维护该 Session 内最近 20 轮用户与系统的对话记录作为短期记忆上下文，并在超过 20 轮时按时间顺序丢弃最早的对话记录。
2. WHEN 用户在对话中明确确认了其血糖仪型号，THE Memory_Manager SHALL 将该型号作为 Glucometer_Profile 持久化到本地长期记忆存储。
3. IF 将 Glucometer_Profile 持久化到本地长期记忆存储失败，THEN THE Memory_Manager SHALL 保留当前 Session 内已确认的型号信息，并向用户返回指示持久化失败的错误提示。
4. WHEN 新的 Session 开始且长期记忆中存在 Glucometer_Profile，THE Memory_Manager SHALL 将该 Glucometer_Profile 注入到当前对话上下文。
5. WHERE 长期记忆中已存在用户的血糖仪型号，THE System SHALL 复用该型号且不再重复询问基础型号信息。
6. WHEN 用户确认的血糖仪型号与长期记忆中已存在的 Glucometer_Profile 不同，THE Memory_Manager SHALL 以新确认的型号覆盖更新长期记忆中的 Glucometer_Profile。

### 需求 6：模型路由与 Token 成本优化

**User Story:** 作为系统运营者，我希望不同 Agent 根据任务复杂度使用不同规模的模型，以便在保证回答质量的同时降低 Token 成本。

#### 验收标准（Acceptance Criteria）

1. WHERE Agent 执行意图分类或路由任务，THE Model_Router SHALL 为该 Agent 绑定配置中标记为轻量类别的模型。
2. WHERE Agent 执行复杂医学解释或报告生成任务，THE Model_Router SHALL 为该 Agent 绑定配置中标记为高能力类别的模型。
3. THE Model_Router SHALL 从配置文件或环境变量读取各 Agent 与模型的映射关系，且不在代码中硬编码模型名称或默认模型。
4. WHEN System 处理一个请求，THE System SHALL 记录该请求所属的 Session 标识、分发到的 Agent、所使用的模型名称及输入与输出 Token 数。
5. IF 某 Agent 缺少对应的模型映射配置，THEN THE Model_Router SHALL 拒绝处理该请求并返回指示映射缺失的错误提示，且不回退到任何硬编码模型。
6. IF 某 Agent 的模型调用失败或在 30 秒内未返回，THEN THE System SHALL 返回指示模型调用失败的错误提示并保留该请求。

### 需求 7：可观察性

**User Story:** 作为系统运营者，我希望记录每次请求的路由与模型使用情况，以便验证多智能体协作与经济的 Token 使用。

#### 验收标准（Acceptance Criteria）

1. WHEN System 完成处理一个用户请求，THE System SHALL 为参与处理该请求的每一个 Agent 记录一条日志，且每条日志包含 Session 标识、Agent 名称、所用模型名称、输入 Token 数与输出 Token 数。
2. WHEN Router_Agent 将请求分发至一个目标 Agent，THE System SHALL 记录一条路由日志，且该日志包含 Session 标识、源 Agent 名称、目标 Agent 名称与分发时间戳。
3. WHEN System 完成处理一个用户请求，THE System SHALL 记录一条汇总日志，且该日志包含该请求所有 Agent 的 Token 消耗总量（输入 Token 与输出 Token 之和）。
4. IF 某个 Agent 的模型调用失败，THEN THE System SHALL 记录一条包含 Session 标识、Agent 名称与失败原因指示的日志，并保留该请求已产生的其他日志记录。

### 需求 8：前端聊天界面

**User Story:** 作为糖尿病患者，我希望通过简洁的聊天界面与系统交互并查看引用来源，以便我理解回答的依据。

#### 验收标准（Acceptance Criteria）

1. WHEN 系统产生用户消息或系统回答，THE Frontend SHALL 按时间先后将其追加到消息流并在 500 毫秒内展示，且以可区分的样式区分用户消息与系统回答。
2. WHEN 系统回答包含 Source_Citation，THE Frontend SHALL 展示引用来源并支持展开查看对应的 PDF 片段。
3. WHERE 系统回答不包含 Source_Citation，THE Frontend SHALL 不展示引用来源区域。
4. THE Frontend SHALL 提供生成咨询报告的入口。
5. WHEN 报告生成接口成功返回 Consultation_Report，THE Frontend SHALL 展示该 Consultation_Report。
6. IF 咨询报告生成失败或在 30 秒内未返回，THEN THE Frontend SHALL 展示生成失败的错误提示并保留当前会话消息流。
7. WHILE 系统正在处理一个请求，THE Frontend SHALL 展示处理中的进度指示。
8. WHEN 系统处理完一个请求，THE Frontend SHALL 展示该请求所使用的 Agent 及所用模型。

### 需求 9：后端接口

**User Story:** 作为前端开发者，我希望后端提供聊天、报告生成与知识库状态接口，以便前端完成完整的交互流程。

#### 验收标准（Acceptance Criteria）

1. WHEN Frontend 通过聊天接口提交用户消息，THE Backend_API SHALL 接收该消息并在 30 秒内返回系统回答。
2. IF 聊天接口收到的用户消息为空或长度超过 2000 个字符，THEN THE Backend_API SHALL 拒绝该请求并返回指示消息无效的错误响应，且不改变当前 Session 的状态。
3. WHEN Frontend 通过报告生成接口请求生成报告，THE Backend_API SHALL 返回对应 Session 的 Consultation_Report。
4. IF 报告生成接口请求所对应的 Session 不存在或缺少生成 Consultation_Report 所需的数据，THEN THE Backend_API SHALL 拒绝该请求并返回指示无法生成报告的错误响应。
5. WHEN Frontend 通过知识库状态接口发起请求，THE Backend_API SHALL 返回 RAG_Index 中当前已加载的文档列表，每个条目包含文档标识与文档名称。
6. WHERE RAG_Index 中无任何已加载文档，THE Backend_API SHALL 在知识库状态接口返回空文档列表。
7. WHERE 后端在本地 Demo 环境运行，THE Backend_API SHALL 在无鉴权的情况下提供全部接口的访问。

### 需求 10：可配置性与可复现性

**User Story:** 作为部署者，我希望通过配置管理关键参数并能一键启动系统，以便快速复现 Demo 环境。

#### 验收标准（Acceptance Criteria）

1. THE System SHALL 通过配置文件或环境变量管理 Model_Router 的模型选择标识、PDF 目录路径与 RAG_Index 向量库路径。
2. THE System SHALL 提供可通过单条命令执行的本地启动脚本，且该脚本按顺序启动 Backend_API 与 Frontend。
3. WHEN 系统以有效配置启动，THE System SHALL 完成启动并使 Frontend 可访问。
4. IF 任一必需配置项缺失或为空，THEN THE System SHALL 终止启动并返回指出具体缺失配置项名称的错误信息，且不变更原有环境。
5. IF 任一必需配置项指向无效或不存在的路径，THEN THE System SHALL 终止启动并返回指出具体路径及对应配置项名称的错误信息。
