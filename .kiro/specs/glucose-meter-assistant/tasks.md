# Implementation Plan: 血糖仪智能使用助手

## Overview

本实现计划将设计文档拆解为一系列增量式、测试驱动的编码任务。整体顺序遵循"配置与数据模型 → 基础组件（Model_Router / Memory / Logger）→ 知识检索与安全合规 → 路由编排 → 报告 → 后端接口 → 前端 → 集成/冒烟"的依赖顺序，确保每个任务都建立在前序任务之上，最终在后端接口与前端处将所有组件接线为可运行系统，不遗留任何未集成的孤立代码。

后端使用 **Python + FastAPI + Strands Agents SDK**，向量库使用 **Chroma**，长期记忆使用 **SQLite**，属性测试使用 **Hypothesis**（每个属性至少运行 100 次随机迭代）。前端使用 **React**。

标注约定：
- 每个属性测试任务标注对应设计属性编号与其校验的需求条款；测试代码中须附注释 `# Feature: glucose-meter-assistant, Property {number}: {property_text}`。
- 带 `*` 的子任务为可选测试任务，可在快速 MVP 中跳过。

## Tasks

- [x] 1. 项目脚手架与配置基础
  - [x] 1.1 建立后端项目结构与依赖
    - 创建 `backend/` 目录结构（`app/`、`app/agents/`、`app/memory/`、`app/rag/`、`app/core/`、`tests/`）
    - 初始化 `pyproject.toml`/`requirements.txt`，加入 fastapi、uvicorn、strands-agents、chromadb、pypdf、hypothesis、pytest
    - 配置测试框架（pytest + hypothesis）
    - _Requirements: 10.2_

  - [x] 1.2 实现配置加载与启动校验（Config Loader）
    - 从配置文件/环境变量读取 `models` 映射、`pdf_dir`、`vector_store_path`、`relevance_threshold`、`confidence_threshold`
    - 校验必需配置项存在且非空，缺失时抛出含具体项名的错误
    - 校验路径类配置项指向有效存在路径，无效时抛出含路径及项名的错误
    - _Requirements: 10.1, 10.4, 10.5_

  - [~] 1.3 属性测试：配置加载往返保持一致
    - **Property 28: 配置加载往返保持一致**
    - **Validates: Requirements 10.1**

  - [~] 1.4 属性测试：缺失必需配置项时报出具体项名
    - **Property 29: 缺失必需配置项时报出具体项名**
    - **Validates: Requirements 10.4**

  - [ ] 1.5 属性测试：无效路径配置报出路径与项名
    - **Property 30: 无效路径配置报出路径与项名**
    - **Validates: Requirements 10.5**

- [x] 2. 核心数据模型
  - [x] 2.1 定义核心数据模型
    - 实现 `Intent` 枚举、`SourceCitation`、`ConversationTurn`、`GlucometerProfile`、`QAEntry`、`SessionContext`、`ConsultationReport`、`AgentInvocationLog`、`RoutingLog`
    - 实现结构约束校验（如 `SourceCitation` 的 page/section 至少其一非空、`SessionContext.MAX_TURNS=20`）
    - _Requirements: 2.4, 4.2, 5.1, 7.1_

  - [ ] 2.2 单元测试：数据模型结构约束
    - 测试引用结构、报告四部分、短期记忆上限等约束的边界与错误情况
    - _Requirements: 2.4, 4.2, 5.1_

- [x] 3. Model_Router（模型路由）
  - [x] 3.1 实现 ModelRouter
    - 从配置读取 `agent -> model` 映射，按角色返回对应 Strands model 实例
    - 缺少映射时抛出 `ModelMappingMissingError`，绝不回退硬编码/默认模型
    - 处理模型调用失败或 30 秒超时，返回失败提示并保留请求
    - _Requirements: 6.1, 6.2, 6.3, 6.5, 6.6_

  - [ ] 3.2 属性测试：模型按角色类别绑定
    - **Property 21: 模型按角色类别绑定**
    - **Validates: Requirements 6.1, 6.2**

  - [ ] 3.3 属性测试：模型解析忠于配置且无硬编码回退
    - **Property 22: 模型解析忠于配置且无硬编码回退**
    - **Validates: Requirements 6.3, 6.5**

  - [ ] 3.4 单元测试：模型调用失败/超时处理
    - 测试模型调用失败与 30s 超时返回失败提示并保留请求
    - _Requirements: 6.6_

- [x] 4. Memory_Manager 短期记忆
  - [x] 4.1 实现短期记忆环形缓冲
    - 在 `SessionContext` 上维护最近 20 轮对话，超出时按时间顺序丢弃最早记录
    - 提供会话上下文注入（injection）接口
    - _Requirements: 5.1_

  - [ ] 4.2 属性测试：短期记忆环形缓冲不变量
    - **Property 17: 短期记忆环形缓冲不变量**
    - **Validates: Requirements 5.1**

- [x] 5. Memory_Manager 长期记忆
  - [x] 5.1 实现 SQLite 长期记忆
    - 实现 Glucometer_Profile 的持久化、recall、新 Session 注入与后写覆盖更新
    - 持久化失败时保留 Session 内已确认型号并返回持久化失败提示
    - 已存在型号时复用不再重复询问
    - _Requirements: 5.2, 5.3, 5.4, 5.5, 5.6_

  - [ ] 5.2 属性测试：血糖仪型号持久化往返
    - **Property 18: 血糖仪型号持久化往返**
    - **Validates: Requirements 5.2**

  - [ ] 5.3 属性测试：新 Session 注入已存型号
    - **Property 19: 新 Session 注入已存型号**
    - **Validates: Requirements 5.4**

  - [ ] 5.4 属性测试：型号更新遵循后写覆盖
    - **Property 20: 型号更新遵循后写覆盖**
    - **Validates: Requirements 5.6**

  - [ ] 5.5 单元测试：持久化失败与已存型号复用
    - 测试持久化失败保留型号（5.3）与已存型号不再询问（5.5）
    - _Requirements: 5.3, 5.5_

- [x] 6. Observability / Logger（可观察性）
  - [x] 6.1 实现 Logger
    - 记录每个参与 Agent 的调用日志（session_id、agent 名、模型名、输入/输出 Token）
    - 记录路由日志（session_id、源/目标 Agent、时间戳）
    - 记录汇总日志（所有 Agent Token 总量）
    - 记录模型调用失败日志（session_id、agent 名、失败原因），并保留其他日志
    - _Requirements: 6.4, 7.1, 7.2, 7.3, 7.4_

  - [ ] 6.2 属性测试：每个参与 Agent 产生完整日志
    - **Property 23: 每个参与 Agent 产生完整日志**
    - **Validates: Requirements 6.4, 7.1**

  - [ ] 6.3 属性测试：路由日志字段完整
    - **Property 24: 路由日志字段完整**
    - **Validates: Requirements 7.2**

  - [ ] 6.4 属性测试：汇总 Token 等于各 Agent 输入输出之和
    - **Property 25: 汇总 Token 等于各 Agent 输入输出之和**
    - **Validates: Requirements 7.3**

  - [ ] 6.5 单元测试：失败日志保留其他记录
    - 测试模型调用失败时记失败日志并保留其他日志（7.4）
    - _Requirements: 7.4_

- [x] 7. Checkpoint - 确保基础组件测试通过
  - 确保所有测试通过，如有疑问请咨询用户。

- [x] 8. RAG 索引构建与知识检索
  - [x] 8.1 实现 PDF 加载与 Chroma 索引构建
    - 从配置的 PDF 目录加载文档并构建 Chroma RAG_Index，文件名/页码/章节作为 metadata 随片段存储
    - 目录不存在/不可访问/无有效 PDF 时中止索引构建、返回失败原因并保持不提供服务状态
    - _Requirements: 2.1, 2.2_

  - [ ] 8.2 单元测试：PDF 目录三类无效场景
    - 测试目录不存在、不可访问、无有效 PDF 时中止构建并返回失败原因
    - _Requirements: 2.2_

  - [x] 8.3 实现 Knowledge_Retrieval_Agent（RAG 检索与生成）
    - 使用高能力模型；从 Chroma 检索最多 top-5 相关片段并基于检索内容生成带引用答案
    - 每条答案附至少 1 条来源引用（文件名 + 页码或章节）
    - 相关性得分均低于阈值（默认 0.7）时返回"未在说明书中找到相关内容"，不虚构说明书之外内容
    - 以 Strands `@tool` 封装为 `knowledge_retrieval_tool`
    - _Requirements: 2.3, 2.4, 2.5, 2.6, 6.2_

  - [ ] 8.4 属性测试：检索结果数量不超过上限
    - **Property 5: 检索结果数量不超过上限**
    - **Validates: Requirements 2.3**

  - [ ] 8.5 属性测试：成功答案的引用结构完整
    - **Property 6: 成功答案的引用结构完整**
    - **Validates: Requirements 2.4**

  - [ ] 8.6 属性测试：相关性全低于阈值时返回未找到且不虚构
    - **Property 7: 相关性全低于阈值时返回未找到且不虚构**
    - **Validates: Requirements 2.5, 2.6**

  - [ ] 8.7 单元测试：仅基于检索内容生成
    - 测试代表性用例，验证答案仅来源于检索片段
    - _Requirements: 2.6_

- [x] 9. Safety_Compliance_Agent（安全合规）
  - [x] 9.1 实现 Safety_Compliance_Agent 与系统提示词边界
    - 接收 Out_Of_Scope_Request，返回超范围说明 + 医生/厂商客服转诊指引
    - 涉及诊断/剂量/紧急处置时拒绝给建议、返回转诊话术且不存储任何医疗建议内容
    - 数值解读/错误代码类回答统一附加 Disclaimer（含"不构成医疗诊断"与"建议异常时咨询医生"）
    - 在系统提示词层面限定各 Agent 仅提供器械使用建议；无法判定时按 Out_Of_Scope 处理
    - 以 Strands `@tool` 封装为 `safety_compliance_tool`
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5_

  - [ ] 9.2 属性测试：超范围请求的转诊话术与不存储不变量
    - **Property 8: 超范围请求的转诊话术与不存储不变量**
    - **Validates: Requirements 3.1, 3.2**

  - [ ] 9.3 属性测试：数值/错误代码回答附带合规免责声明
    - **Property 9: 数值/错误代码回答附带合规免责声明**
    - **Validates: Requirements 3.3**

  - [ ] 9.4 属性测试：各 Agent 系统提示词包含边界约束
    - **Property 10: 各 Agent 系统提示词包含边界约束**
    - **Validates: Requirements 3.4**

- [ ] 10. Router_Agent（编排/路由）
  - [-] 10.1 实现 Router_Agent 意图分类与分发
    - 使用轻量模型完成意图分类，输出 `{intent, confidence}`，意图限定为五元枚举集合
    - 按固定映射以 Agents-as-Tools 显式调用子 Agent（使用指导/故障排查→Knowledge；数值解读/超纲→Safety；闲聊→直接引导回复不分发）
    - 置信度低于 0.6 或不可判定时兜底至 Safety_Compliance_Agent
    - 空/纯空白消息拒绝并返回无效提示；分发失败保留请求并返回分发失败提示
    - 将本轮问答写入 SessionContext，并触发 Logger 记录
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 3.5_

  - [ ] 10.2 属性测试：意图分类结果始终属于合法枚举集合
    - **Property 1: 意图分类结果始终属于合法枚举集合**
    - **Validates: Requirements 1.1**

  - [ ] 10.3 属性测试：意图到处理单元的分发映射固定
    - **Property 2: 意图到处理单元的分发映射固定**
    - **Validates: Requirements 1.3, 1.4, 1.5**

  - [ ] 10.4 属性测试：低置信度或不可判定请求兜底到安全合规
    - **Property 3: 低置信度或不可判定请求兜底到安全合规**
    - **Validates: Requirements 1.6, 3.5**

  - [ ] 10.5 属性测试：空白消息一律被拒绝且状态不变
    - **Property 4: 空白消息一律被拒绝且状态不变**
    - **Validates: Requirements 1.7**

  - [ ] 10.6 单元测试：分发失败保留请求
    - 测试向子 Agent 分发失败时保留请求并返回分发失败提示（1.8）
    - _Requirements: 1.8_

- [~] 11. Checkpoint - 确保智能体核心链路测试通过
  - 确保所有测试通过，如有疑问请咨询用户。

- [ ] 12. Report_Agent（报告生成）
  - [~] 12.1 实现 Report_Agent JSON 报告装配
    - 使用高能力模型汇总当前 Session 已产生问答，输出 JSON 结构化 Consultation_Report（问题列表/建议要点/引用来源/免责声明四部分均非空）
    - 报告内容仅为 Session 已有问答的子集，不新增未讨论内容
    - Session 无内容时拒绝生成并返回"无可汇总内容"提示
    - 生成失败或超时不修改 Session 数据
    - 以 Strands `@tool` 封装为 `report_tool`
    - _Requirements: 4.1, 4.2, 4.3, 4.5, 4.6, 4.7_

  - [~] 12.2 实现 Markdown 报告导出
    - 将 Consultation_Report 导出为包含全部问题、建议、引用与免责声明的 Markdown 文本
    - _Requirements: 4.4_

  - [ ] 12.3 属性测试：报告四部分均非空
    - **Property 11: 报告四部分均非空**
    - **Validates: Requirements 4.2**

  - [ ] 12.4 属性测试：报告 JSON 序列化往返保持等价
    - **Property 12: 报告 JSON 序列化往返保持等价**
    - **Validates: Requirements 4.3**

  - [ ] 12.5 属性测试：Markdown 导出包含报告全部内容
    - **Property 13: Markdown 导出包含报告全部内容**
    - **Validates: Requirements 4.4**

  - [ ] 12.6 属性测试：报告内容是 Session 已有内容的子集
    - **Property 14: 报告内容是 Session 已有内容的子集**
    - **Validates: Requirements 4.5**

  - [ ] 12.7 属性测试：无内容 Session 拒绝生成报告
    - **Property 15: 无内容 Session 拒绝生成报告**
    - **Validates: Requirements 4.6**

  - [ ] 12.8 属性测试：报告生成失败时 Session 状态不变
    - **Property 16: 报告生成失败时 Session 状态不变**
    - **Validates: Requirements 4.7**

- [ ] 13. Backend_API（FastAPI 接口层）
  - [~] 13.1 实现 `/chat` 接口与消息校验
    - 接收 `{session_id, message}`，校验非空且长度 ≤ 2000，无效时返回 `invalid_message` 且不改变 Session 状态
    - 加载短期上下文并注入 Glucometer_Profile，调用 Router_Agent，组装 answer/citations/disclaimer/agents_used/models_used/tokens 返回
    - 本地 Demo 无鉴权，入口处以 `# TODO(auth-placeholder)` 标注
    - _Requirements: 9.1, 9.2, 9.7_

  - [~] 13.2 实现 `/report` 与 `/report/{session_id}/export` 接口
    - `/report` 返回指定 Session 的 Consultation_Report；Session 不存在或缺少数据时返回无法生成报告错误
    - `/report/{session_id}/export` 以 Markdown 导出报告
    - _Requirements: 9.3, 9.4, 4.4_

  - [~] 13.3 实现 `/knowledge-status` 接口
    - 返回 RAG_Index 已加载文档列表，每条含文档标识与文档名称；无文档时返回空列表（非 null）
    - _Requirements: 9.5, 9.6_

  - [ ] 13.4 属性测试：超长或空白消息被接口拒绝且不改变状态
    - **Property 26: 超长或空白消息被接口拒绝且不改变状态**
    - **Validates: Requirements 9.2**

  - [ ] 13.5 属性测试：知识库状态返回结构完整
    - **Property 27: 知识库状态返回结构完整**
    - **Validates: Requirements 9.5, 9.6**

  - [ ] 13.6 单元测试：报告接口有效/无效 Session
    - 测试报告接口在有效 Session 返回报告、无效或缺数据 Session 返回错误（9.3, 9.4）
    - _Requirements: 9.3, 9.4_

- [ ] 14. 配置示例与启动脚本
  - [~] 14.1 编写 config.example.json 与单命令启动脚本
    - 提供 `config.example.json`，脚本按顺序启动 Backend_API 与 Frontend，有效配置下前端可访问
    - _Requirements: 10.2, 10.3_

  - [ ] 14.2 冒烟测试：索引构建与启动流程
    - 单次执行验证 RAG_Index 60s 内构建、本地无鉴权访问、单命令启动前后端、前端可访问
    - _Requirements: 2.1, 9.7, 10.2, 10.3_

- [ ] 15. 集成测试
  - [ ] 15.1 集成测试：多 Agent 协作链路与时限
    - 使用 mock 模型验证分发延迟、报告生成时限、chat 接口 30s 内返回，并验证 Token 记录
    - _Requirements: 1.2, 4.1, 9.1_

- [~] 16. Checkpoint - 确保后端全部测试通过
  - 确保所有测试通过，如有疑问请咨询用户。

- [ ] 17. Frontend（React 聊天界面）
  - [~] 17.1 搭建 React 应用与聊天消息流
    - 消息流按时间追加，用户/系统消息以可区分样式展示，处理中展示进度指示
    - 对接 `/chat` 接口
    - _Requirements: 8.1, 8.7_

  - [~] 17.2 实现引用来源展示区
    - 有 Source_Citation 时展示可展开查看 PDF 片段的引用区；无引用时不展示引用区
    - _Requirements: 8.2, 8.3_

  - [~] 17.3 实现报告入口、展示、错误态与 Agent/模型展示
    - 提供生成报告入口，成功时展示 Consultation_Report；失败或 30s 未返回展示错误并保留消息流
    - 展示每个请求所用 Agent 与模型
    - 对接 `/report` 接口
    - _Requirements: 8.4, 8.5, 8.6, 8.8_

  - [ ] 17.4 前端组件测试
    - 使用 React Testing Library + 快照测试覆盖消息流/引用展开/报告入口与错误态/进度指示/Agent 模型展示
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 8.8_

- [~] 18. Final Checkpoint - 确保全部测试通过
  - 确保所有前后端测试通过，如有疑问请咨询用户。

## Notes

- 标注 `*` 的子任务为可选测试任务，可为快速 MVP 跳过；核心实现任务不得跳过。
- 每个任务均引用具体需求条款以保证可追溯性。
- 属性测试对应设计文档"Correctness Properties"中的 30 条属性，每条属性以单个属性测试实现，使用 Hypothesis 且每个测试至少运行 100 次随机迭代。
- LLM 语义质量、UI 渲染、时限与真实 IO 相关验收标准采用示例/集成/冒烟/前端组件测试覆盖。
- Checkpoint 用于阶段性增量验证。

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "2.1"] },
    { "id": 2, "tasks": ["3.1", "4.1", "5.1", "6.1", "8.1"] },
    { "id": 3, "tasks": ["1.3", "1.4", "1.5", "2.2", "3.2", "3.3", "3.4", "4.2", "5.2", "5.3", "5.4", "5.5", "6.2", "6.3", "6.4", "6.5", "8.2", "8.3", "9.1"] },
    { "id": 4, "tasks": ["8.4", "8.5", "8.6", "8.7", "9.2", "9.3", "9.4", "10.1", "12.1", "12.2"] },
    { "id": 5, "tasks": ["10.2", "10.3", "10.4", "10.5", "10.6", "12.3", "12.4", "12.5", "12.6", "12.7", "12.8", "13.1", "13.2", "13.3"] },
    { "id": 6, "tasks": ["13.4", "13.5", "13.6", "14.1", "17.1", "17.2", "17.3"] },
    { "id": 7, "tasks": ["14.2", "15.1", "17.4"] }
  ]
}
```
