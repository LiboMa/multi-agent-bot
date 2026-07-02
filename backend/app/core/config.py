"""配置加载与启动校验（Config Loader）。

从配置文件（JSON）与环境变量读取系统关键配置，并在启动阶段执行校验：

- 必需配置项（``models``、``pdf_dir``、``vector_store_path``）必须存在且非空，
  否则抛出含具体项名的 :class:`MissingConfigError`（Req 10.4）。
- 路径类配置项必须指向有效存在的路径，否则抛出含路径与项名的
  :class:`InvalidPathConfigError`（Req 10.5）。
- 加载后可读取的配置与输入设定保持一致（Req 10.1）。

环境变量优先级高于配置文件。阈值类配置（``relevance_threshold``、
``confidence_threshold``）为可选项，缺省时使用设计文档给定的默认值
（分别为 0.7 与 0.6，见 Req 2.5 / Req 1.6）。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

# ---------------------------------------------------------------------------
# 常量：配置项名称与默认值
# ---------------------------------------------------------------------------

#: 必需配置项名称（缺失或为空即终止启动）
REQUIRED_KEYS = ("models", "pdf_dir", "vector_store_path")

#: 路径类必需配置项名称
PATH_KEYS = ("pdf_dir", "vector_store_path")

#: 阈值默认值（设计文档：相关性阈值 0.7 / 置信度阈值 0.6）
DEFAULT_RELEVANCE_THRESHOLD = 0.7
DEFAULT_CONFIDENCE_THRESHOLD = 0.6

#: 环境变量名 -> 配置项名
_ENV_PREFIX = "GMA_"
_ENV_TO_KEY = {
    f"{_ENV_PREFIX}MODELS": "models",
    f"{_ENV_PREFIX}PDF_DIR": "pdf_dir",
    f"{_ENV_PREFIX}VECTOR_STORE_PATH": "vector_store_path",
    f"{_ENV_PREFIX}RELEVANCE_THRESHOLD": "relevance_threshold",
    f"{_ENV_PREFIX}CONFIDENCE_THRESHOLD": "confidence_threshold",
}

#: 指向配置文件的环境变量名
ENV_CONFIG_FILE = f"{_ENV_PREFIX}CONFIG_FILE"


# ---------------------------------------------------------------------------
# 异常类型
# ---------------------------------------------------------------------------


class ConfigError(Exception):
    """配置相关错误的基类。"""


class MissingConfigError(ConfigError):
    """必需配置项缺失或为空（Req 10.4）。

    错误信息中必须包含缺失配置项的名称。
    """

    def __init__(self, config_key: str) -> None:
        self.config_key = config_key
        super().__init__(f"缺失必需配置项或其值为空：'{config_key}'")


class InvalidPathConfigError(ConfigError):
    """路径类配置项指向无效或不存在的路径（Req 10.5）。

    错误信息中必须同时包含无效路径与对应配置项名称。
    """

    def __init__(self, config_key: str, path: str) -> None:
        self.config_key = config_key
        self.path = path
        super().__init__(
            f"配置项 '{config_key}' 指向无效或不存在的路径：'{path}'"
        )


class InvalidConfigValueError(ConfigError):
    """配置项存在但取值非法（如阈值不可解析或越界）。"""

    def __init__(self, config_key: str, detail: str) -> None:
        self.config_key = config_key
        super().__init__(f"配置项 '{config_key}' 取值非法：{detail}")


# ---------------------------------------------------------------------------
# 配置模型
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AppConfig:
    """已校验的应用配置（见 design.md 配置模型章节）。"""

    models: Dict[str, str]
    pdf_dir: str
    vector_store_path: str
    relevance_threshold: float = DEFAULT_RELEVANCE_THRESHOLD
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD

    def model_for(self, agent_role: str) -> Optional[str]:
        """返回指定 Agent 角色的模型标识；未配置时返回 ``None``。"""
        return self.models.get(agent_role)


# ---------------------------------------------------------------------------
# 加载逻辑
# ---------------------------------------------------------------------------


def _load_file(config_path: Path) -> Dict[str, Any]:
    """读取并解析 JSON 配置文件。"""
    if not config_path.exists():
        raise InvalidPathConfigError("config_file", str(config_path))
    try:
        with config_path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
    except json.JSONDecodeError as exc:  # pragma: no cover - 依赖具体输入
        raise InvalidConfigValueError(
            "config_file", f"无法解析 JSON：{exc}"
        ) from exc
    if not isinstance(data, dict):
        raise InvalidConfigValueError(
            "config_file", "配置文件顶层结构必须为 JSON 对象"
        )
    return data


def _apply_env_overrides(
    raw: Dict[str, Any], env: Mapping[str, str]
) -> Dict[str, Any]:
    """使用环境变量覆盖配置项（环境变量优先）。"""
    merged: Dict[str, Any] = dict(raw)
    for env_name, key in _ENV_TO_KEY.items():
        if env_name not in env:
            continue
        value = env[env_name]
        if key == "models":
            # models 以 JSON 字符串形式提供
            try:
                merged[key] = json.loads(value)
            except json.JSONDecodeError as exc:
                raise InvalidConfigValueError(
                    key, f"环境变量 {env_name} 必须是合法 JSON：{exc}"
                ) from exc
        else:
            merged[key] = value
    return merged


def _is_empty(value: Any) -> bool:
    """判定配置值是否视为“空”。"""
    if value is None:
        return True
    if isinstance(value, str) and value.strip() == "":
        return True
    if isinstance(value, (dict, list, tuple, set)) and len(value) == 0:
        return True
    return False


def _validate_required(raw: Mapping[str, Any]) -> None:
    """校验必需配置项存在且非空（Req 10.4）。"""
    for key in REQUIRED_KEYS:
        if key not in raw or _is_empty(raw[key]):
            raise MissingConfigError(key)


def _coerce_models(value: Any) -> Dict[str, str]:
    """将 models 归一化为 ``{agent: model}`` 字符串映射。"""
    if not isinstance(value, dict):
        raise InvalidConfigValueError("models", "必须为对象/字典映射")
    models: Dict[str, str] = {}
    for agent, model in value.items():
        if _is_empty(agent) or _is_empty(model):
            raise MissingConfigError("models")
        models[str(agent)] = str(model)
    return models


def _coerce_threshold(key: str, value: Any, default: float) -> float:
    """解析阈值配置，缺省时使用默认值，并校验落在 [0, 1]。"""
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return default
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise InvalidConfigValueError(key, f"无法解析为浮点数：{value!r}") from exc
    if not 0.0 <= result <= 1.0:
        raise InvalidConfigValueError(key, f"必须落在 [0, 1] 区间：{result}")
    return result


def _validate_paths(raw: Mapping[str, Any]) -> None:
    """校验路径类配置项指向有效存在的路径（Req 10.5）。

    - ``pdf_dir``：必须是一个已存在的目录。
    - ``vector_store_path``：其父目录必须存在（向量库本身允许在启动时创建）。
    """
    pdf_dir = str(raw["pdf_dir"])
    if not Path(pdf_dir).is_dir():
        raise InvalidPathConfigError("pdf_dir", pdf_dir)

    vector_store_path = str(raw["vector_store_path"])
    store_parent = Path(vector_store_path).expanduser().parent
    # 允许向量库目录尚未创建，但其父目录必须存在
    if not store_parent.exists():
        raise InvalidPathConfigError("vector_store_path", vector_store_path)


def load_config(
    config_path: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
) -> AppConfig:
    """加载并校验应用配置。

    优先级：环境变量 > 配置文件 > 内置默认（仅阈值有默认）。

    参数：
        config_path: 配置文件路径。若为 ``None``，则尝试读取环境变量
            ``GMA_CONFIG_FILE`` 指定的路径；两者皆无时仅使用环境变量构建配置。
        env: 环境变量映射，默认使用 ``os.environ``（便于测试注入）。

    返回：
        已校验的 :class:`AppConfig`。

    异常：
        MissingConfigError: 必需配置项缺失或为空（Req 10.4）。
        InvalidPathConfigError: 路径类配置项指向无效路径（Req 10.5）。
        InvalidConfigValueError: 配置项取值非法。
    """
    env = os.environ if env is None else env

    raw: Dict[str, Any] = {}

    resolved_path = config_path or env.get(ENV_CONFIG_FILE)
    if resolved_path:
        raw = _load_file(Path(resolved_path).expanduser())

    raw = _apply_env_overrides(raw, env)

    # 1) 必需项存在且非空（Req 10.4）
    _validate_required(raw)

    # 2) 路径类项指向有效路径（Req 10.5）
    _validate_paths(raw)

    # 3) 归一化并构建配置对象（Req 10.1 往返一致）
    models = _coerce_models(raw["models"])
    relevance_threshold = _coerce_threshold(
        "relevance_threshold",
        raw.get("relevance_threshold"),
        DEFAULT_RELEVANCE_THRESHOLD,
    )
    confidence_threshold = _coerce_threshold(
        "confidence_threshold",
        raw.get("confidence_threshold"),
        DEFAULT_CONFIDENCE_THRESHOLD,
    )

    return AppConfig(
        models=models,
        pdf_dir=str(raw["pdf_dir"]),
        vector_store_path=str(raw["vector_store_path"]),
        relevance_threshold=relevance_threshold,
        confidence_threshold=confidence_threshold,
    )
