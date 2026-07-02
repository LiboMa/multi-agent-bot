"""Model_Router 的属性测试与单元测试。

覆盖任务 3.2 / 3.3 / 3.4：
- Property 21：模型按角色类别绑定（Req 6.1, 6.2）
- Property 22：模型解析忠于配置且无硬编码回退（Req 6.3, 6.5）
- 单元测试：模型调用失败 / 30s 超时处理（Req 6.6）
"""

from __future__ import annotations

import time

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.core.config import AppConfig
from app.core.model_router import (
    ERROR_MODEL_CALL_FAILED,
    ERROR_MODEL_CALL_TIMEOUT,
    ModelMappingMissingError,
    ModelRouter,
)

# ---------------------------------------------------------------------------
# 常量与生成器
# ---------------------------------------------------------------------------

# 轻量类别角色（意图分类 / 路由）。
LIGHT_ROLES = ("Router_Agent", "Safety_Compliance_Agent")
# 高能力类别角色（复杂医学解释 / 报告生成）。
STRONG_ROLES = ("Knowledge_Retrieval_Agent", "Report_Agent")

_model_ids = st.text(
    alphabet=st.characters(min_codepoint=48, max_codepoint=122),
    min_size=1,
    max_size=16,
).map(lambda s: s.strip()).filter(lambda s: s != "")


def _make_config(models: dict) -> AppConfig:
    """直接构造已校验的 AppConfig（跳过路径校验，聚焦模型映射逻辑）。"""
    return AppConfig(
        models={str(k): str(v) for k, v in models.items()},
        pdf_dir="/tmp/manuals",
        vector_store_path="/tmp/chroma",
    )


def _identity_factory(model_id: str) -> str:
    """测试用模型工厂：直接返回 model_id 本身作为“模型实例”。"""
    return model_id


# ---------------------------------------------------------------------------
# Property 21: 模型按角色类别绑定（Req 6.1, 6.2）
# ---------------------------------------------------------------------------


# Feature: glucose-meter-assistant, Property 21: 模型按角色类别绑定
@given(light_model=_model_ids, strong_model=_model_ids)
def test_property_21_role_category_binding(light_model, strong_model):
    """轻量角色解析到轻量类别模型，高能力角色解析到高能力类别模型。

    以标记不同类别的模型标识构造配置：轻量角色统一映射到 ``light_model``，
    高能力角色统一映射到 ``strong_model``；断言路由解析忠实反映该类别绑定。
    """
    models = {role: light_model for role in LIGHT_ROLES}
    models.update({role: strong_model for role in STRONG_ROLES})
    router = ModelRouter(config=_make_config(models), model_factory=_identity_factory)

    for role in LIGHT_ROLES:
        assert router.model_id_for(role) == light_model
        assert router.get_model(role) == light_model
    for role in STRONG_ROLES:
        assert router.model_id_for(role) == strong_model
        assert router.get_model(role) == strong_model


# ---------------------------------------------------------------------------
# Property 22: 模型解析忠于配置且无硬编码回退（Req 6.3, 6.5）
# ---------------------------------------------------------------------------


# Feature: glucose-meter-assistant, Property 22: 模型解析忠于配置且无硬编码回退
@given(
    models=st.dictionaries(
        st.sampled_from(LIGHT_ROLES + STRONG_ROLES),
        _model_ids,
        min_size=1,
        max_size=4,
    ),
    unknown_role=st.text(min_size=1, max_size=10).filter(
        lambda s: s not in (LIGHT_ROLES + STRONG_ROLES)
    ),
)
def test_property_22_faithful_to_config_no_fallback(models, unknown_role):
    """已配置角色返回恰为配置模型；未配置角色抛映射缺失且绝不回退默认模型。"""
    router = ModelRouter(config=_make_config(models), model_factory=_identity_factory)

    # 已配置角色：解析结果恒等于配置映射所指模型。
    for role, expected in models.items():
        assert router.model_id_for(role) == str(expected)
        assert router.get_model(role) == str(expected)

    # 未配置角色：抛出 ModelMappingMissingError，且不返回任何模型。
    assert not router.has_mapping(unknown_role)
    with pytest.raises(ModelMappingMissingError) as exc_info:
        router.get_model(unknown_role)
    assert exc_info.value.agent_role == unknown_role


# ---------------------------------------------------------------------------
# 单元测试：模型调用失败 / 30s 超时处理（Req 6.6）
# ---------------------------------------------------------------------------


def test_model_call_failure_preserves_request():
    """模型调用抛异常：返回失败结果、保留请求、不抛出。"""
    router = ModelRouter(
        config=_make_config({"Router_Agent": "light-model"}),
        model_factory=_identity_factory,
    )

    def _boom(_model):
        raise RuntimeError("provider exploded")

    request = {"message": "如何校准？"}
    result = router.invoke("Router_Agent", _boom, request=request)

    assert result.success is False
    assert result.error_code == ERROR_MODEL_CALL_FAILED
    assert result.preserved_request == request
    assert result.message


def test_model_call_timeout_preserves_request():
    """模型调用超过超时上限：返回超时失败结果并保留请求。"""
    router = ModelRouter(
        config=_make_config({"Router_Agent": "light-model"}),
        model_factory=_identity_factory,
        timeout_seconds=0.2,
    )

    def _slow(_model):
        time.sleep(1.0)
        return "too late"

    request = {"message": "如何校准？"}
    result = router.invoke("Router_Agent", _slow, request=request)

    assert result.success is False
    assert result.error_code == ERROR_MODEL_CALL_TIMEOUT
    assert result.preserved_request == request


def test_model_call_success_returns_output():
    """模型调用成功：返回成功结果并携带输出。"""
    router = ModelRouter(
        config=_make_config({"Router_Agent": "light-model"}),
        model_factory=_identity_factory,
    )

    result = router.invoke("Router_Agent", lambda model: f"used:{model}")

    assert result.success is True
    assert result.output == "used:light-model"


def test_invoke_missing_mapping_raises():
    """未配置角色调用 invoke：映射缺失属配置层错误，直接抛出而非失败结果。"""
    router = ModelRouter(
        config=_make_config({"Router_Agent": "light-model"}),
        model_factory=_identity_factory,
    )
    with pytest.raises(ModelMappingMissingError):
        router.invoke("Report_Agent", lambda model: "x")
