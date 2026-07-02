"""脚手架健全性测试（scaffold sanity test）。

验证测试框架（pytest + hypothesis）已正确配置且可运行。
后续任务将替换/补充为真实的单元测试与属性测试。
"""

from hypothesis import given, strategies as st

import app  # noqa: F401  确认 app 包可导入


def test_app_package_importable():
    """app 包应可被导入（验证项目结构与打包配置）。"""
    import app.agents  # noqa: F401
    import app.core  # noqa: F401
    import app.memory  # noqa: F401
    import app.rag  # noqa: F401


@given(st.integers(), st.integers())
def test_hypothesis_available(a, b):
    """验证 Hypothesis 可用：加法交换律。"""
    assert a + b == b + a
