"""配置加载与启动校验的属性测试（Config Loader）。

覆盖任务 1.3 / 1.4 / 1.5：
- Property 28：配置加载往返保持一致（Req 10.1）
- Property 29：缺失必需配置项时报出具体项名（Req 10.4）
- Property 30：无效路径配置报出路径与项名（Req 10.5）
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.core.config import (
    InvalidPathConfigError,
    MissingConfigError,
    REQUIRED_KEYS,
    load_config,
)

# ---------------------------------------------------------------------------
# 生成器
# ---------------------------------------------------------------------------

# 简单模型标识（非空、无前后空白）。
_model_ids = st.text(
    alphabet=st.characters(min_codepoint=48, max_codepoint=122),
    min_size=1,
    max_size=20,
).map(lambda s: s.strip()).filter(lambda s: s != "")

# agent 角色名（非空标识）。
_agent_names = st.sampled_from(
    [
        "Router_Agent",
        "Knowledge_Retrieval_Agent",
        "Safety_Compliance_Agent",
        "Report_Agent",
    ]
)

# 非空的 agent -> model 映射。
_models_maps = st.dictionaries(_agent_names, _model_ids, min_size=1, max_size=4)

# 阈值：落在 [0, 1]。
_thresholds = st.floats(min_value=0.0, max_value=1.0)


def _write_config(tmp_path: Path, raw: dict) -> str:
    """将配置字典写入临时 JSON 文件并返回路径。"""
    config_file = tmp_path / "config.json"
    config_file.write_text(json.dumps(raw), encoding="utf-8")
    return str(config_file)


def _valid_raw(tmp_path: Path, models: dict) -> dict:
    """构造一份有效配置字典（路径均指向已存在目录）。"""
    pdf_dir = tmp_path / "manuals"
    pdf_dir.mkdir(exist_ok=True)
    # vector_store 目录本身允许尚未创建，但其父目录（tmp_path）已存在。
    vector_store_path = tmp_path / "chroma"
    return {
        "models": models,
        "pdf_dir": str(pdf_dir),
        "vector_store_path": str(vector_store_path),
    }


# ---------------------------------------------------------------------------
# Property 28: 配置加载往返保持一致（Req 10.1）
# ---------------------------------------------------------------------------


# Feature: glucose-meter-assistant, Property 28: 配置加载往返保持一致
@given(models=_models_maps, relevance=_thresholds, confidence=_thresholds)
def test_property_28_config_round_trip(tmp_path_factory, models, relevance, confidence):
    """任意有效配置：加载后读取的模型映射、PDF 目录、向量库路径与输入一致。"""
    tmp_path = tmp_path_factory.mktemp("cfg")
    raw = _valid_raw(tmp_path, models)
    raw["relevance_threshold"] = relevance
    raw["confidence_threshold"] = confidence
    config_path = _write_config(tmp_path, raw)

    cfg = load_config(config_path, env={})

    assert cfg.models == {str(k): str(v) for k, v in models.items()}
    assert cfg.pdf_dir == raw["pdf_dir"]
    assert cfg.vector_store_path == raw["vector_store_path"]
    assert cfg.relevance_threshold == pytest.approx(relevance)
    assert cfg.confidence_threshold == pytest.approx(confidence)


# ---------------------------------------------------------------------------
# Property 29: 缺失必需配置项时报出具体项名（Req 10.4）
# ---------------------------------------------------------------------------


# Feature: glucose-meter-assistant, Property 29: 缺失必需配置项时报出具体项名
@given(missing_key=st.sampled_from(REQUIRED_KEYS), drop=st.booleans())
def test_property_29_missing_required_reports_key(tmp_path_factory, missing_key, drop):
    """任意被置空或删除的必需项：校验失败且错误信息含该项名。"""
    tmp_path = tmp_path_factory.mktemp("cfg")
    raw = _valid_raw(tmp_path, {"Router_Agent": "light-model"})

    if drop:
        del raw[missing_key]  # 删除
    else:
        # 置空：models -> 空 dict，路径 -> 空串
        raw[missing_key] = {} if missing_key == "models" else ""

    with pytest.raises(MissingConfigError) as exc_info:
        load_config(_write_config(tmp_path, raw), env={})

    assert exc_info.value.config_key == missing_key
    assert missing_key in str(exc_info.value)


# ---------------------------------------------------------------------------
# Property 30: 无效路径配置报出路径与项名（Req 10.5）
# ---------------------------------------------------------------------------


# Feature: glucose-meter-assistant, Property 30: 无效路径配置报出路径与项名
@given(
    path_key=st.sampled_from(("pdf_dir", "vector_store_path")),
    bad_segment=st.text(
        alphabet=st.characters(min_codepoint=97, max_codepoint=122),
        min_size=1,
        max_size=12,
    ),
)
def test_property_30_invalid_path_reports_path_and_key(
    tmp_path_factory, path_key, bad_segment
):
    """任意指向不存在路径的路径类必需项：校验失败且错误信息含路径与项名。"""
    tmp_path = tmp_path_factory.mktemp("cfg")
    raw = _valid_raw(tmp_path, {"Router_Agent": "light-model"})

    # 指向一个多层不存在的路径：
    # - pdf_dir 需为已存在目录，指向不存在目录即触发错误；
    # - vector_store_path 要求其父目录存在，故让父目录也不存在。
    bad_path = str(tmp_path / "nonexistent" / bad_segment / "leaf")
    raw[path_key] = bad_path

    with pytest.raises(InvalidPathConfigError) as exc_info:
        load_config(_write_config(tmp_path, raw), env={})

    assert exc_info.value.config_key == path_key
    assert path_key in str(exc_info.value)
    assert bad_path in str(exc_info.value)
