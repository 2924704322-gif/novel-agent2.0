"""自然语言修订指令测试（v2.0 P3）。

覆盖 human_revision_notes 助手（定向/整体两种模式）与 Web /api/decision 的
revision_mode 透传。不触发真实生成。

运行：
  $env:PYTHONUTF8="1"; $env:PYTHONIOENCODING="utf-8"
  conda run --no-capture-output -n langchain1.2 python tests/test_revision.py
"""

from __future__ import annotations

import os
import sys
import warnings

warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.agents.writer import HUMAN_REVISION_HEADER, human_revision_notes  # noqa: E402

passed = 0


def check(cond: bool, label: str) -> None:
    global passed
    assert cond, f"断言失败: {label}"
    passed += 1


def test_notes_targeted():
    notes = human_revision_notes("把第二段打斗改紧凑", "targeted")
    check(notes.startswith(HUMAN_REVISION_HEADER), "保留人工打回固定前缀")
    check("把第二段打斗改紧凑" in notes, "包含用户原始意见")
    check("定向修订" in notes, "targeted 模式含定向修订指令")
    check("逐字保留" in notes, "targeted 强调未提及段落逐字保留")
    check("整体重写" not in notes, "targeted 不含整体重写措辞")


def test_notes_rewrite():
    notes = human_revision_notes("整体节奏太拖沓，请大改", "rewrite")
    check(notes.startswith(HUMAN_REVISION_HEADER), "rewrite 也保留固定前缀")
    check("整体重写" in notes, "rewrite 模式含整体重写指令")
    check("核心事件" in notes, "rewrite 仍要求保持大纲核心事件")


def test_default_mode():
    # 缺省 mode（老调用方，如既有测试）应等价于 targeted
    check(human_revision_notes("x") == human_revision_notes("x", "targeted"),
          "缺省 mode 等价于 targeted")


def test_decision_passthrough():
    from fastapi.testclient import TestClient

    from src.web.server import create_app

    captured = {}

    app = create_app("_revision_smoke_test")
    session = app.state.session

    def fake_submit(decision):
        captured.update(decision)
    session.submit_decision = fake_submit  # 拦截，不真正驱动生成

    client = TestClient(app)

    # reject 携带 revision_mode
    r = client.post("/api/decision", json={
        "action": "reject", "feedback": "改结尾", "revision_mode": "rewrite"})
    check(r.status_code == 200, "reject 决定 200")
    check(captured.get("revision_mode") == "rewrite", "revision_mode 透传到 payload")
    check(captured.get("feedback") == "改结尾", "feedback 透传")

    # 缺省 revision_mode 时后端补 targeted
    captured.clear()
    client.post("/api/decision", json={"action": "reject", "feedback": "微调"})
    check(captured.get("revision_mode") == "targeted", "缺省 revision_mode 默认 targeted")

    # approve 不带 revision_mode / feedback
    captured.clear()
    client.post("/api/decision", json={"action": "approve"})
    check("revision_mode" not in captured and "feedback" not in captured,
          "approve 不携带修订字段")


def main():
    test_notes_targeted()
    test_notes_rewrite()
    test_default_mode()
    test_decision_passthrough()
    print(f"revision-tests-ok | {passed} assertions passed")


if __name__ == "__main__":
    main()
