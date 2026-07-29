"""ModelRegistry：角色 → Provider 映射、启动探活、按角色发起调用。"""

from __future__ import annotations

from typing import Optional

from src.config.settings import ModelsConfig, ProviderConfig
from src.llm.anthropic_provider import AnthropicProvider
from src.llm.base import ChatMessage, ChatResult, ModelProvider, ProviderError
from src.llm.openai_compat import OpenAICompatProvider
from src.utils.logger import get_logger

logger = get_logger(__name__)


def _build_provider(name: str, cfg: ProviderConfig) -> ModelProvider:
    if cfg.type == "openai_compat":
        return OpenAICompatProvider(name, base_url=cfg.base_url, api_key=cfg.api_key)
    if cfg.type == "anthropic":
        return AnthropicProvider(name, api_key=cfg.api_key, base_url=cfg.base_url)
    raise ValueError(f"未知接入点类型: {cfg.type}")


class ModelRegistry:
    """按 models.yaml 实例化所有接入点，提供 chat_as(role, ...) 统一入口。"""

    def __init__(self, config: ModelsConfig):
        self._config = config
        self._providers: dict[str, ModelProvider] = {}
        # 未解析的 ${ENV_VAR} 占位符 Fail-Fast（对应环境变量未设置）
        for name, pcfg in config.providers.items():
            if pcfg.api_key.startswith("${"):
                raise ProviderError(
                    name,
                    f"api_key 占位符 {pcfg.api_key} 对应的环境变量未设置，"
                    f"请在 .env 中填写",
                )
            self._providers[name] = _build_provider(name, pcfg)

    @property
    def roles(self) -> list[str]:
        return list(self._config.roles)

    def provider_for(self, role: str) -> ModelProvider:
        binding = self._binding(role)
        return self._providers[binding.provider]

    def probe_all(self) -> dict[str, str]:
        """探活所有角色绑定的 provider+model 组合，全部通过才返回；失败 Fail-Fast。

        返回 {角色: "provider/model"} 映射用于展示。
        """
        result: dict[str, str] = {}
        probed: set[tuple[str, str]] = set()
        for role, binding in self._config.roles.items():
            key = (binding.provider, binding.model)
            if key not in probed:
                logger.info(
                    "探活: 角色[%s] → %s / %s", role, binding.provider, binding.model
                )
                try:
                    self._providers[binding.provider].probe(binding.model)
                except ProviderError as e:
                    raise ProviderError(
                        binding.provider,
                        f"角色[{role}]绑定的接入点探活失败 → {e}",
                    ) from e
                probed.add(key)
            result[role] = f"{binding.provider}/{binding.model}"
        return result

    def chat_as(
        self,
        role: str,
        messages: list[ChatMessage],
        json_mode: bool = False,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> ChatResult:
        """以指定角色的绑定配置发起调用；主接入点失败时尝试 fallback。"""
        binding = self._binding(role)
        kwargs = dict(
            model=binding.model,
            temperature=temperature if temperature is not None else binding.temperature,
            max_tokens=max_tokens or binding.max_tokens,
            json_mode=json_mode,
        )
        try:
            return self._providers[binding.provider].chat(messages, **kwargs)
        except ProviderError as e:
            if not binding.fallback:
                raise
            logger.warning(
                "角色[%s]主接入点失败，切换 fallback [%s]: %s",
                role,
                binding.fallback,
                e,
            )
            result = self._providers[binding.fallback].chat(messages, **kwargs)
            return result

    def json_mode_available(self, role: str) -> bool:
        return self.provider_for(role).supports_json_mode()

    def _binding(self, role: str):
        if role not in self._config.roles:
            raise KeyError(f"未在 models.yaml 中绑定的角色: {role}")
        return self._config.roles[role]
