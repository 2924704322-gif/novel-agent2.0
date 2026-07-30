"""T1.9 provider 切换验证：多接入点可切换 + 真实第二 provider(Ollama) 冒烟。

场景 A（始终运行，需 DEEPSEEK_API_KEY）：构造「不可达主接入点 + DeepSeek 备用」，
验证 chat_as 在主接入点抛 ProviderError 后自动切换到 fallback，并断言
res.used_fallback is True（呼应 P0：降级可追溯的单一事实源）。

场景 B（仅当本机 Ollama 可用时运行）：以真实第二 provider(Ollama, OpenAI 兼容 /v1)
直接产出，断言 res.provider_name == "ollama" 且 res.used_fallback is False，
证明系统可对接 DeepSeek 之外的真实第二 provider。Ollama 不可用时优雅跳过并打印
接入方案（依赖外部环境，见 docs/DEPLOYMENT.md「多 provider 冒烟」）。

运行：conda run -n langchain1.2 --no-capture-output python tests/live_provider_switch.py

前置（场景 B，可选）：
  1) 安装并启动 Ollama（默认监听 http://localhost:11434）
  2) ollama pull <model>（默认 qwen2.5:0.5b，可用 OLLAMA_MODEL 覆盖）
"""

from __future__ import annotations

import os
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from src.config.settings import (  # noqa: E402
    FallbackBinding,
    ModelsConfig,
    ProviderConfig,
    RoleBinding,
    get_settings,
)
from src.llm.base import ChatMessage  # noqa: E402
from src.llm.registry import ModelRegistry  # noqa: E402

OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "localhost")
OLLAMA_PORT = int(os.environ.get("OLLAMA_PORT", "11434"))
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:0.5b")


def _ollama_reachable(timeout: float = 0.5) -> bool:
    """探测本机 Ollama 端口是否可连接（不可用时场景 B 优雅跳过）。"""
    try:
        with socket.create_connection((OLLAMA_HOST, OLLAMA_PORT), timeout=timeout):
            return True
    except OSError:
        return False


def scenario_fallback_switch() -> None:
    """场景 A：不可达主接入点 → DeepSeek 备用，断言降级成功且 used_fallback 为真。"""
    get_settings()  # 触发 load_dotenv，注入 DEEPSEEK_API_KEY 到 os.environ
    key = os.environ.get("DEEPSEEK_API_KEY", "")
    assert key and not key.startswith("${"), "未取到 DEEPSEEK_API_KEY"

    # 主接入点：不可达本地端口（必然失败）；备用：真实 DeepSeek
    config = ModelsConfig(
        providers={
            "unreachable": ProviderConfig(
                type="openai_compat", base_url="http://127.0.0.1:9/v1", api_key="none"
            ),
            "deepseek": ProviderConfig(
                type="openai_compat", base_url="https://api.deepseek.com/v1", api_key=key
            ),
        },
        roles={
            "architect": RoleBinding(provider="deepseek", model="deepseek-chat"),
            "writer": RoleBinding(
                provider="unreachable",
                model="deepseek-chat",
                fallback=FallbackBinding(provider="deepseek", model="deepseek-chat"),
            ),
            "editor": RoleBinding(provider="deepseek", model="deepseek-chat"),
        },
    )
    registry = ModelRegistry(config)

    print("[A] 以故障主接入点调用 writer（应自动切换到 deepseek fallback）...", flush=True)
    res = registry.chat_as(
        "writer",
        [ChatMessage(role="user", content="回复两个字：你好")],
        max_tokens=20,
    )
    assert res.content and res.content.strip(), "fallback 生成为空"
    assert res.provider_name == "deepseek", f"未切换到 fallback，实际={res.provider_name}"
    assert res.used_fallback is True, "降级产出未标记 used_fallback=True（P0 可追溯性回归）"
    print(
        f"[A] 已切换到 provider={res.provider_name}，used_fallback={res.used_fallback}，"
        f"内容={res.content.strip()!r}",
        flush=True,
    )


def scenario_ollama_second_provider() -> bool:
    """场景 B：真实第二 provider(Ollama) 直接产出。不可用返回 False（跳过）。"""
    if not _ollama_reachable():
        print(
            f"[B] Ollama 不可达（{OLLAMA_HOST}:{OLLAMA_PORT}），跳过真实第二 provider 冒烟。\n"
            f"    接入方案：安装并启动 Ollama → `ollama pull {OLLAMA_MODEL}` → 重跑本脚本。",
            flush=True,
        )
        return False

    config = ModelsConfig(
        providers={
            "ollama": ProviderConfig(
                type="openai_compat",
                base_url=f"http://{OLLAMA_HOST}:{OLLAMA_PORT}/v1",
                api_key="ollama",
            ),
        },
        roles={
            "architect": RoleBinding(provider="ollama", model=OLLAMA_MODEL),
            "writer": RoleBinding(provider="ollama", model=OLLAMA_MODEL),
            "editor": RoleBinding(provider="ollama", model=OLLAMA_MODEL),
        },
    )
    registry = ModelRegistry(config)

    print(f"[B] 以真实第二 provider Ollama({OLLAMA_MODEL}) 直接调用 writer...", flush=True)
    res = registry.chat_as(
        "writer",
        [ChatMessage(role="user", content="回复两个字：你好")],
        max_tokens=32,
    )
    assert res.content and res.content.strip(), "Ollama 生成为空"
    assert res.provider_name == "ollama", f"provider 名不符，实际={res.provider_name}"
    assert res.used_fallback is False, "主接入点直出不应标记 used_fallback"
    print(
        f"[B] Ollama 直出成功，provider={res.provider_name}，used_fallback={res.used_fallback}，"
        f"内容={res.content.strip()!r}",
        flush=True,
    )
    return True


def main() -> None:
    scenario_fallback_switch()
    ran_ollama = scenario_ollama_second_provider()
    tag = "2 provider 真实切换 + Ollama 直出" if ran_ollama else "fallback 生效（Ollama 跳过）"
    print(f"provider-switch-ok | {tag}", flush=True)


if __name__ == "__main__":
    main()
