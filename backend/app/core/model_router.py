"""模型路由（Model_Router）。

依据 Agent 角色与配置中的 ``agent -> model`` 映射，返回对应的 Strands model
实例，实现"同一套 Agent 代码、不同角色绑定不同模型"的能力，且**全部来自配置、
无任何硬编码模型名或默认模型**。

关联需求：
- Req 6.1 / 6.2：路由/分类角色绑定轻量类别模型，复杂医学解释/报告生成角色绑定
  高能力类别模型（类别由配置映射决定，本模块忠实解析配置，不内置任何类别判断）。
- Req 6.3：从配置读取 ``agent -> model`` 映射，代码中不硬编码模型名或默认模型。
- Req 6.5：某 Agent 缺少映射时抛出 :class:`ModelMappingMissingError`，
  绝不回退到任何硬编码/默认模型。
- Req 6.6：模型调用失败或 30 秒内未返回时，返回指示模型调用失败的错误提示并保留
  该请求（不丢弃、不静默吞掉）。

设计要点（本地环境无法安装 strands-agents）：
- 模型实例化通过**可注入的工厂 callable** 完成（``model_factory``）。默认工厂在
  真正需要构建模型时才**惰性导入** ``strands``；因此在未安装 SDK 的开发环境下，
  仅导入本模块或仅做映射校验都不会硬失败。
- 测试与不同运行环境可注入自定义工厂以替换真实模型 provider。
"""

from __future__ import annotations

import concurrent.futures
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

from app.core.config import AppConfig, ConfigError

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

#: 模型调用超时上限（秒），见 Req 6.6。
MODEL_CALL_TIMEOUT_SECONDS = 30.0

#: 统一错误码（用于向上层/前端返回结构化错误提示）。
ERROR_MODEL_MAPPING_MISSING = "model_mapping_missing"
ERROR_MODEL_PROVIDER_UNAVAILABLE = "model_provider_unavailable"
ERROR_MODEL_CALL_FAILED = "model_call_failed"
ERROR_MODEL_CALL_TIMEOUT = "model_call_timeout"


# ---------------------------------------------------------------------------
# 异常类型
# ---------------------------------------------------------------------------


class ModelRouterError(ConfigError):
    """Model_Router 相关错误的基类。"""


class ModelMappingMissingError(ModelRouterError):
    """某 Agent 缺少对应的模型映射配置（Req 6.5）。

    抛出此异常表示拒绝处理该请求，且**绝不回退**到任何硬编码/默认模型。
    错误信息中包含缺失映射的 Agent 角色名称。
    """

    def __init__(self, agent_role: str) -> None:
        self.agent_role = agent_role
        self.error_code = ERROR_MODEL_MAPPING_MISSING
        super().__init__(
            f"Agent 角色 '{agent_role}' 缺少模型映射配置，拒绝处理且不回退默认模型"
        )


class ModelProviderUnavailableError(ModelRouterError):
    """模型 provider 不可用（如运行环境未安装 strands-agents SDK）。

    这不同于 :class:`ModelMappingMissingError`——映射存在但底层 provider
    无法构建。仍不回退到任何默认模型。
    """

    def __init__(self, model_id: str, detail: str) -> None:
        self.model_id = model_id
        self.error_code = ERROR_MODEL_PROVIDER_UNAVAILABLE
        super().__init__(
            f"无法为模型 '{model_id}' 构建 provider 实例：{detail}"
        )


# ---------------------------------------------------------------------------
# 模型调用结果
# ---------------------------------------------------------------------------


@dataclass
class ModelInvocationResult:
    """模型调用结果（Req 6.6）。

    - 成功时 ``success=True`` 且 ``output`` 为模型返回内容。
    - 失败或超时时 ``success=False``，``error_code``/``message`` 指示原因，
      ``preserved_request`` 原样保留调用请求以便上层重试或落库。
    """

    success: bool
    agent_role: str
    output: Any = None
    error_code: Optional[str] = None
    message: Optional[str] = None
    preserved_request: Any = None

    @classmethod
    def ok(cls, agent_role: str, output: Any) -> "ModelInvocationResult":
        return cls(success=True, agent_role=agent_role, output=output)

    @classmethod
    def failure(
        cls,
        agent_role: str,
        error_code: str,
        message: str,
        preserved_request: Any,
    ) -> "ModelInvocationResult":
        return cls(
            success=False,
            agent_role=agent_role,
            error_code=error_code,
            message=message,
            preserved_request=preserved_request,
        )


# ---------------------------------------------------------------------------
# 默认（惰性）模型工厂
# ---------------------------------------------------------------------------


def _default_model_factory(model_id: str) -> Any:
    """默认模型工厂：在调用时才惰性导入 strands 并构建 model 实例。

    未安装 strands-agents 的开发环境下，仅当真正需要构建模型（而非仅做映射
    校验）时才会触发导入错误，并转换为 :class:`ModelProviderUnavailableError`。

    真实运行环境通常会注入自定义工厂以选择具体 provider（Bedrock / Ollama /
    LiteLLM 等）。此默认实现尽量通用：优先尝试 ``strands.models`` 下的通用
    provider，构造失败则抛出可诊断的错误。
    """
    try:  # 惰性导入，避免模块导入期硬失败
        from strands.models import BedrockModel  # type: ignore
    except Exception as exc:  # ImportError 或其它导入期错误
        raise ModelProviderUnavailableError(model_id, str(exc)) from exc

    try:
        return BedrockModel(model_id=model_id)
    except Exception as exc:  # pragma: no cover - 依赖真实 SDK 行为
        raise ModelProviderUnavailableError(model_id, str(exc)) from exc


# ---------------------------------------------------------------------------
# ModelRouter
# ---------------------------------------------------------------------------


@dataclass
class ModelRouter:
    """按 Agent 角色解析并绑定模型的路由器。

    参数：
        config: 已校验的 :class:`AppConfig`，其 ``models`` 提供 ``agent -> model``
            映射（Req 6.3）。
        model_factory: 可注入的模型工厂 callable，签名为 ``(model_id) -> model``。
            默认使用 :func:`_default_model_factory`（惰性导入 strands）。
        timeout_seconds: 模型调用超时上限（Req 6.6），默认 30 秒。
    """

    config: AppConfig
    model_factory: Callable[[str], Any] = _default_model_factory
    timeout_seconds: float = MODEL_CALL_TIMEOUT_SECONDS

    # 已构建模型实例缓存：agent_role -> model 实例
    _model_cache: Dict[str, Any] = field(default_factory=dict, init=False, repr=False)

    # ----- 映射解析 -------------------------------------------------------

    def has_mapping(self, agent_role: str) -> bool:
        """判断某 Agent 角色是否存在模型映射配置。"""
        return self.config.model_for(agent_role) is not None

    def model_id_for(self, agent_role: str) -> str:
        """返回某 Agent 角色配置的模型标识（不构建实例）。

        缺少映射时抛出 :class:`ModelMappingMissingError`（Req 6.5），不回退。
        """
        model_id = self.config.model_for(agent_role)
        if model_id is None:
            raise ModelMappingMissingError(agent_role)
        return model_id

    def get_model(self, agent_role: str) -> Any:
        """返回某 Agent 角色对应的 Strands model 实例（Req 6.1–6.3, 6.5）。

        - 忠实按配置映射解析模型标识，绝不硬编码或回退默认模型。
        - 缺少映射时抛出 :class:`ModelMappingMissingError`。
        - 构建结果按角色缓存，避免重复实例化。
        """
        if agent_role in self._model_cache:
            return self._model_cache[agent_role]

        model_id = self.model_id_for(agent_role)  # 缺失映射在此抛出，绝不回退
        model = self.model_factory(model_id)
        self._model_cache[agent_role] = model
        return model

    # ----- 带超时/失败处理的调用 -----------------------------------------

    def invoke(
        self,
        agent_role: str,
        call: Callable[[Any], Any],
        request: Any = None,
    ) -> ModelInvocationResult:
        """在超时与失败保护下执行一次模型调用（Req 6.6）。

        参数：
            agent_role: 发起调用的 Agent 角色（用于解析并绑定模型）。
            call: 实际执行模型交互的 callable，签名为 ``(model) -> output``。
                由调用方决定如何使用 model 实例（如生成回答）。
            request: 原始请求对象，用于失败/超时时原样保留返回。

        返回：
            :class:`ModelInvocationResult`。成功时携带输出；失败或超过
            ``timeout_seconds`` 时返回失败提示并在 ``preserved_request`` 中保留请求，
            **不抛出异常吞掉请求**。

        说明：映射缺失（Req 6.5）属于配置层错误，仍以 :class:`ModelMappingMissingError`
        向上抛出，而非转为可重试的调用失败结果。
        """
        # 映射缺失：拒绝处理并抛出（不回退默认模型）。
        model = self.get_model(agent_role)

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(call, model)
            try:
                output = future.result(timeout=self.timeout_seconds)
            except concurrent.futures.TimeoutError:
                future.cancel()
                return ModelInvocationResult.failure(
                    agent_role=agent_role,
                    error_code=ERROR_MODEL_CALL_TIMEOUT,
                    message=(
                        f"模型调用在 {self.timeout_seconds:.0f} 秒内未返回，"
                        "请求已保留，可稍后重试"
                    ),
                    preserved_request=request,
                )
            except Exception as exc:  # 模型调用失败
                return ModelInvocationResult.failure(
                    agent_role=agent_role,
                    error_code=ERROR_MODEL_CALL_FAILED,
                    message=f"模型调用失败：{exc}；请求已保留，可稍后重试",
                    preserved_request=request,
                )

        return ModelInvocationResult.ok(agent_role=agent_role, output=output)
