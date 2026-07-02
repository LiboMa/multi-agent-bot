"""pytest 共享夹具（fixtures）与测试配置。

在此注册并加载 Hypothesis 配置档（profile），保证每个属性测试至少运行 100 次
随机迭代（见 design.md 测试策略）。Hypothesis 不会自动读取 ``pyproject.toml`` 的
``[tool.hypothesis]``，故在此以代码方式显式注册。

同时提供后续单元测试、属性测试与集成测试可复用的共享夹具。
"""

from __future__ import annotations

from hypothesis import HealthCheck, settings

# 每个属性测试至少运行 100 次随机迭代（Req/设计测试策略）。
# deadline=None：涉及文件系统 / SQLite / 线程超时的 IO 类属性测试不因单例耗时判定失败。
settings.register_profile(
    "gma",
    max_examples=100,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
settings.load_profile("gma")
