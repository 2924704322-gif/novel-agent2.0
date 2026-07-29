"""T1.9 真实 API 联调冒烟：对 DeepSeek 发起一次真实 chat_as 调用，验证密钥与链路。

运行：conda run -n langchain1.2 --no-capture-output python tests/live_api_smoke.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from src.config.settings import load_models_config
from src.llm.base import ChatMessage
from src.llm.registry import ModelRegistry


def main() -> None:
    registry = ModelRegistry(load_models_config())

    # 1) 探活（内部为真实最小调用）
    bindings = registry.probe_all()
    print("PROBE-OK:", bindings)

    # 2) 真实短文本生成
    res = registry.chat_as(
        "writer",
        [ChatMessage(role="user", content="请用不超过 30 字，写一句武侠风格的开场白。")],
        max_tokens=100,
    )
    assert res.content and res.content.strip(), "生成内容为空"
    print(f"CHAT-OK: provider={res.provider_name} model={res.model}")
    print(f"CONTENT: {res.content.strip()}")

    # 3) JSON 模式可用性（architect 结构化输出依赖）
    print("JSON-MODE(architect):", registry.json_mode_available("architect"))

    print("live-api-smoke-ok | all passed")


if __name__ == "__main__":
    main()
