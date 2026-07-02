# 血糖仪智能使用助手 - 后端（Backend）

基于 **Python + FastAPI + Strands Agents SDK** 的本地多智能体系统后端。向量库使用 **Chroma**，长期记忆使用 **SQLite**，属性测试使用 **Hypothesis**。

## 目录结构

```
backend/
├── app/
│   ├── agents/   # 多智能体运行时（Router / Knowledge_Retrieval / Safety_Compliance / Report）
│   ├── memory/   # 记忆管理（短期环形缓冲 + SQLite 长期记忆）
│   ├── rag/      # 本地 PDF 知识检索与 Chroma 向量索引
│   └── core/     # 配置加载、数据模型、Model_Router、Logger
├── tests/        # 单元测试、属性测试、集成/冒烟测试
├── pyproject.toml
└── requirements.txt
```

## 环境准备

```bash
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## 运行测试

```bash
pytest
```

属性测试基于 Hypothesis，每个属性至少运行 100 次随机迭代（见 `pyproject.toml` 的 `[tool.hypothesis]`）。
