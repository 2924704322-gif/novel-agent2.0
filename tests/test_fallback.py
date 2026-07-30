"""接入点降级容错测试（C1）：验证 RoleBinding.fallback 在主接入点失败时切换。

覆盖场景：
  1. 主接入点失败 → 降级接入点成功（用降级点自己的 provider/model/temperature）
  2. 无 fallback → 主接入点失败直接抛错
  3. 主 + 降级均失败 → 抛合并错误信息
  4. 主接入点成功 → 降级点不被调用
  5. probe_all：主点探活 Fail-Fast；降级点探活失败仅告警不阻断

运行：
  $env:PYTHONUTF8="1"; $env:PYTHONIOENCODING="utf-8"
  conda run --no-capture-output -n langchain1.2 python tests/test_fallback.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.config.settings import ModelsConfig
from src.llm.base import ChatMessage, ChatResult, ModelProvider, ProviderError
from src.llm.registry import ModelRegistry


class _FakeProvider(ModelProvider):
    """可控制成功/失败的假接入点，记录每次 chat/probe 调用参数。"""

    def __init__(self, name: str, *, chat_ok: bool = True, probe_ok: bool = True):
        super().__init__(name)
        self.chat_ok = chat_ok
        self.probe_ok = probe_ok
        self.chat_calls: list[dict] = []
        self.probe_calls: list[str] = []

    def chat(
        self,
        messages,
        model,
        temperature=0.7,
        max_tokens=None,
        json_mode=False,
    ) -> ChatResult:
        self.chat_calls.append(
            dict(model=model, temperature=temperature, max_tokens=max_tokens)
        )
        if not self.chat_ok:
            raise ProviderError(self.name, "模拟调用失败")
        return ChatResult(
            content=f"reply-from-{self.name}",
            model=model,
            provider_name=self.name,
        )

    def probe(self, model: str) -> None:
        self.probe_calls.append(model)
        if not self.probe_ok:
            raise ProviderError(self.name, "模拟探活失败")


def _build_config() -> dict:
    return {
        "providers": {
            "primary": {
                "type": "openai_compat",
                "base_url": "http://primary.local/v1",
                "api_key": "none",
            },
            "backup": {
                "type": "openai_compat",
                "base_url": "http://backup.local/v1",
                "api_key": "none",
            },
        },
        "roles": {
            "architect": {
                "provider": "primary",
                "model": "m-primary",
                "temperature": 0.8,
                "fallback": {
                    "provider": "backup",
                    "model": "m-backup",
                    "temperature": 0.3,
                },
            },
            "writer": {"provider": "primary", "model": "m-primary"},
            "editor": {"provider": "primary", "model": "m-primary"},
        },
    }


def _make_registry(*, primary_chat=True, backup_chat=True,
                   primary_probe=True, backup_probe=True):
    config = ModelsConfig.model_validate(_build_config())
    reg = ModelRegistry(config)
    primary = _FakeProvider("primary", chat_ok=primary_chat, probe_ok=primary_probe)
    backup = _FakeProvider("backup", chat_ok=backup_chat, probe_ok=backup_probe)
    reg._providers = {"primary": primary, "backup": backup}  # noqa: SLF001
    return reg, primary, backup


def _msgs():
    return [ChatMessage(role="user", content="hi")]


passed = 0


def check(cond: bool, label: str) -> None:
    global passed
    assert cond, f"断言失败: {label}"
    passed += 1


def scenario_fallback_success():
    reg, primary, backup = _make_registry(primary_chat=False, backup_chat=True)
    result = reg.chat_as("architect", _msgs())
    check(result.content == "reply-from-backup", "降级返回 backup 结果")
    check(result.provider_name == "backup", "provider_name 为 backup")
    check(result.used_fallback is True, "降级结果 used_fallback=True")
    check(len(primary.chat_calls) == 1, "主点被调用一次")
    check(len(backup.chat_calls) == 1, "降级点被调用一次")
    # 降级点用自己的 model / temperature，而非复用主绑定
    check(backup.chat_calls[0]["model"] == "m-backup", "降级用 fallback 自己的 model")
    check(backup.chat_calls[0]["temperature"] == 0.3, "降级用 fallback 自己的 temperature")


def scenario_no_fallback_raises():
    reg, primary, backup = _make_registry(primary_chat=False)
    raised = False
    try:
        reg.chat_as("writer", _msgs())  # writer 无 fallback
    except ProviderError:
        raised = True
    check(raised, "无 fallback 时主点失败直接抛错")
    check(len(backup.chat_calls) == 0, "无 fallback 时降级点未被调用")


def scenario_both_fail_raises():
    reg, primary, backup = _make_registry(primary_chat=False, backup_chat=False)
    raised = False
    msg = ""
    try:
        reg.chat_as("architect", _msgs())
    except ProviderError as e:
        raised = True
        msg = str(e)
    check(raised, "主+降级均失败时抛错")
    check("均失败" in msg, "错误信息包含主+降级合并描述")
    check(len(primary.chat_calls) == 1 and len(backup.chat_calls) == 1, "两点各调用一次")


def scenario_primary_success_skip_fallback():
    reg, primary, backup = _make_registry(primary_chat=True)
    result = reg.chat_as("architect", _msgs())
    check(result.provider_name == "primary", "主点成功返回主点结果")
    check(result.used_fallback is False, "主点成功 used_fallback=False")
    check(len(backup.chat_calls) == 0, "主点成功时降级点不被调用")


def scenario_probe_fallback_warn_only():
    # 主点探活正常，降级点探活失败：probe_all 不应抛错
    reg, primary, backup = _make_registry(primary_probe=True, backup_probe=False)
    raised = False
    try:
        mapping = reg.probe_all()
    except ProviderError:
        raised = True
    check(not raised, "降级点探活失败不阻断 probe_all")
    check("architect (fallback)" in mapping, "probe_all 结果含降级点展示项")
    check(mapping["architect (fallback)"] == "backup/m-backup", "降级点展示 provider/model")

    # 主点探活失败：必须 Fail-Fast
    reg2, _, _ = _make_registry(primary_probe=False)
    raised2 = False
    try:
        reg2.probe_all()
    except ProviderError:
        raised2 = True
    check(raised2, "主点探活失败 Fail-Fast")


def main():
    scenario_fallback_success()
    scenario_no_fallback_raises()
    scenario_both_fail_raises()
    scenario_primary_success_skip_fallback()
    scenario_probe_fallback_warn_only()
    print(f"fallback-tests-ok | 5 scenarios, {passed} assertions passed")


if __name__ == "__main__":
    main()
