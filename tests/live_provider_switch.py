"""T1.9 provider 切换验证：主接入点故障时自动切换到 fallback（第二 provider）。

仅一个真实密钥场景下，构造「不可达主接入点 + DeepSeek 备用」，验证 chat_as
在主接入点抛 ProviderError 后成功切换到 fallback，证明多 provider 可切换机制。

运行：conda run -n langchain1.2 --no-capture-output python tests/live_provider_switch.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from src.config.settings import (  # noqa: E402
    ModelsConfig,
    ProviderConfig,
    RoleBinding,
    get_settings,
)
from src.llm.base import ChatMessage  # noqa: E402
from src.llm.registry import ModelRegistry  # noqa: E402


def main() -> None:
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
                provider="unreachable", model="deepseek-chat", fallback="deepseek"
            ),
            "editor": RoleBinding(provider="deepseek", model="deepseek-chat"),
        },
    )
    registry = ModelRegistry(config)

    print("[switch] 以故障主接入点调用 writer（应自动切换到 deepseek fallback）...", flush=True)
    res = registry.chat_as(
        "writer",
        [ChatMessage(role="user", content="回复两个字：你好")],
        max_tokens=20,
    )
    assert res.content and res.content.strip(), "fallback 生成为空"
    assert res.provider_name == "deepseek", f"未切换到 fallback，实际={res.provider_name}"
    print(f"[switch] 已切换到 provider={res.provider_name}，内容={res.content.strip()!r}", flush=True)
    print("provider-switch-ok | fallback 生效，2 provider 可切换", flush=True)


if __name__ == "__main__":
    main()
