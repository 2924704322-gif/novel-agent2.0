"""demo/confirm 可编辑回传测试：confirm 携用户编辑后的 demo 时以用户版本落盘。

不触发真实 LLM：monkeypatch chat_structured 返回罐头 DemoOutput，
用 FastAPI TestClient 校验 /api/demo/confirm 的 demo 字段（编辑版落盘、
非法 demo 400、缺省 body 向后兼容）。

运行：
  $env:PYTHONUTF8="1"; $env:PYTHONIOENCODING="utf-8"
  conda run --no-capture-output -n langchain1.2 python tests/test_demo_edit.py
"""

from __future__ import annotations

import os
import shutil
import sys
import time
import warnings

warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient  # noqa: E402

import src.agents.architect as arch_mod  # noqa: E402
from src.agents.schemas import CharacterProfile, DemoOutput, WorldviewDoc  # noqa: E402
from src.config.settings import get_settings  # noqa: E402
from src.memory.md_store import MdStore  # noqa: E402
from src.web.server import create_app  # noqa: E402

BOOK = "_demo_edit_book"

passed = 0


def check(cond: bool, label: str) -> None:
    global passed
    assert cond, f"断言失败: {label}"
    passed += 1
    print(f"  ok - {label}")


CANNED_DEMO = DemoOutput(
    book_title="AI 原版书名",
    synopsis="AI 原版梗概。",
    overview="AI 原版概要。",
    theme="AI 原版主题。",
    worldview=[
        WorldviewDoc(filename="power-system", title="力量体系",
                     content="## 等级\n炼气一至九层。"),
    ],
    characters=[
        CharacterProfile(
            name="林战", role="主角", appearance="黑发瘦削",
            personality="坚毅隐忍", background="灭门幸存者",
            level="炼气一层", location="青云宗", items=[], relations={},
        ),
    ],
)


def fake_chat_structured(registry, role, messages, schema, **kwargs):
    if schema is DemoOutput:
        return CANNED_DEMO
    raise AssertionError(f"不应触发 LLM: {schema.__name__}")


def _cleanup() -> None:
    shutil.rmtree(get_settings().novels_dir / BOOK, ignore_errors=True)


def _wait_done(client: TestClient, timeout: float = 5.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        snap = client.get("/api/demo").json()
        if snap["status"] == "done":
            return snap
        if snap["status"] == "error":
            raise AssertionError(f"Demo 生成失败: {snap['error']}")
        time.sleep(0.1)
    raise AssertionError("等待 Demo done 超时")


def main() -> None:
    _cleanup()
    arch_mod.chat_structured = fake_chat_structured

    try:
        app = create_app(BOOK)
        client = TestClient(app)

        client.post("/api/demo", json={"brief": "东方玄幻复仇", "chapters": 3})
        snap = _wait_done(client)

        # 1) 非法 demo 回传 → 400 且不落盘
        r = client.post("/api/demo/confirm", json={"demo": {"book_title": "缺字段"}})
        check(r.status_code == 400, "非法 demo 校验失败 400")
        store = MdStore(get_settings().novels_dir / BOOK, auto_git=False)
        check(not store.exists("settings/story-overview.md"),
              "校验失败不落盘")

        # 2) 用户编辑后的 demo 回传 → 以用户版本落盘
        edited = dict(snap["demo"])
        edited["book_title"] = "用户改名之书"
        edited["theme"] = "用户改写的主题。"
        edited["worldview"] = [dict(edited["worldview"][0],
                                    content="## 等级\n用户改写：凡境到帝境。")]
        edited["characters"] = [dict(edited["characters"][0],
                                     name="沈无咎", personality="用户改写：外冷内热")]
        r = client.post("/api/demo/confirm", json={"demo": edited})
        check(r.status_code == 200 and r.json()["book_title"] == "用户改名之书",
              "confirm 返回用户编辑后书名")
        check(client.get("/api/demo").json()["status"] == "confirmed",
              "confirm 后状态 confirmed")

        ov = store.read("settings/story-overview.md")
        check(ov.metadata.get("title") == "用户改名之书"
              and "用户改写的主题" in ov.content,
              "story-overview.md 以用户版本落盘")
        wv = store.read("settings/worldview/power-system.md")
        check("凡境到帝境" in wv.content, "世界观以用户版本落盘")
        check(store.exists("settings/characters/沈无咎.md")
              and not store.exists("settings/characters/林战.md"),
              "角色以用户改名落盘")

        # 3) 向后兼容：不带 body 的 confirm（全自动模式旧调用）仍可用
        shutil.rmtree(get_settings().novels_dir / BOOK, ignore_errors=True)
        client.post("/api/demo", json={"brief": "东方玄幻复仇", "chapters": 3})
        _wait_done(client)
        r = client.post("/api/demo/confirm")
        check(r.status_code == 200 and r.json()["book_title"] == "AI 原版书名",
              "缺省 body 沿用服务端缓存（向后兼容）")

        print(f"\n全部通过：{passed} 项断言")
    finally:
        _cleanup()


if __name__ == "__main__":
    main()
