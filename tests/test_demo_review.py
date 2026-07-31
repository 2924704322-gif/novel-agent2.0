"""创作向导设定 Demo 先审后入库测试。

不触发真实 LLM：monkeypatch chat_structured 返回罐头 DemoOutput/OutlineOutput，
用 FastAPI TestClient 校验 /api/demo 生成-轮询-确认闭环、落盘格式与
Architect.generate_settings 对已确认设定的复用（不再推翻世界观/角色）。

运行：
  $env:PYTHONUTF8="1"; $env:PYTHONIOENCODING="utf-8"
  conda run --no-capture-output -n langchain1.2 python tests/test_demo_review.py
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
from src.agents.architect import Architect, _section_of  # noqa: E402
from src.agents.schemas import (  # noqa: E402
    ChapterPlan,
    CharacterProfile,
    DemoOutput,
    ForeshadowItem,
    OutlineOutput,
    VolumePlan,
    WorldviewDoc,
    WorldviewOutput,
    CharactersOutput,
)
from src.config.settings import get_settings  # noqa: E402
from src.memory.md_store import MdStore  # noqa: E402
from src.web.server import create_app  # noqa: E402

BOOK = "_demo_test_book"
BOOK_EMPTY = "_demo_test_empty"

passed = 0


def check(cond: bool, label: str) -> None:
    global passed
    assert cond, f"断言失败: {label}"
    passed += 1
    print(f"  ok - {label}")


CANNED_DEMO = DemoOutput(
    book_title="测试之书",
    synopsis="少年林战遭灭门之祸，踏上复仇修行路，终于巅峰对决中手刃仇敌。",
    overview="开端：灭门。发展：拜师修行。高潮：宗门大战。结局：复仇与放下。",
    theme="仇恨可以驱动人前行，唯有放下才能真正强大。",
    worldview=[
        WorldviewDoc(
            filename="power-system",
            title="力量体系",
            content="## 等级\n炼气一至九层，之上为筑基。突破需引雷淬体。",
        ),
        WorldviewDoc(
            filename="geo-factions",
            title="地理与势力",
            content="## 势力\n青云宗与血魔教对峙于苍澜山脉两侧。",
        ),
    ],
    characters=[
        CharacterProfile(
            name="林战",
            role="主角",
            appearance="黑发瘦削，左颊刀疤",
            personality="坚毅隐忍，欲望是复仇，缺陷是易被仇恨蒙蔽",
            background="灭门惨案唯一幸存者，被青云宗收留",
            level="炼气一层",
            location="青云宗外门",
            items=["父亲的断剑"],
            relations={"苏瑶": "同门师妹"},
        ),
        CharacterProfile(
            name="血手屠",
            role="反派",
            appearance="赤发魁梧",
            personality="残忍多疑，欲望是夺取断剑中的秘密",
            background="血魔教长老，灭门惨案主谋",
            level="筑基三层",
            location="血魔教总坛",
            items=[],
            relations={"林战": "仇敌"},
        ),
    ],
)

CANNED_OUTLINE = OutlineOutput(
    book_title="测试之书",
    theme="仇恨可以驱动人前行，唯有放下才能真正强大。",
    volumes=[
        VolumePlan(
            volume=1,
            title="外门风云",
            chapters=[
                ChapterPlan(chapter=i, title=f"第{i}章", outline="事件推进。",
                            characters=["林战"])
                for i in (1, 2, 3)
            ],
        )
    ],
    foreshadowing=[
        ForeshadowItem(id="f001", desc="断剑中的秘密", planted_ch=1, resolve_ch=3)
    ],
)

FORBIDDEN_SCHEMAS: list = []


def fake_chat_structured(registry, role, messages, schema, **kwargs):
    """罐头结构化输出：Demo/大纲放行，世界观/角色 schema 出现即失败。"""
    if schema is DemoOutput:
        return CANNED_DEMO
    if schema is OutlineOutput:
        return CANNED_OUTLINE
    FORBIDDEN_SCHEMAS.append(schema.__name__)
    raise AssertionError(f"不应调用 LLM 重新生成: {schema.__name__}")


def _cleanup() -> None:
    for nid in (BOOK, BOOK_EMPTY):
        shutil.rmtree(get_settings().novels_dir / nid, ignore_errors=True)


def _wait_demo(client: TestClient, status: str, timeout: float = 5.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        snap = client.get("/api/demo").json()
        if snap["status"] == status:
            return snap
        if snap["status"] == "error":
            raise AssertionError(f"Demo 生成失败: {snap['error']}")
        time.sleep(0.1)
    raise AssertionError(f"等待 Demo 状态 {status} 超时")


def main() -> None:
    _cleanup()
    arch_mod.chat_structured = fake_chat_structured  # 全程不触发真实 LLM

    try:
        app = create_app(BOOK)
        client = TestClient(app)

        # 1) 入参校验与初始状态
        r = client.post("/api/demo", json={"brief": "  ", "chapters": 3})
        check(r.status_code == 400, "空 brief 返回 400")
        check(client.get("/api/demo").json()["status"] == "idle", "初始状态 idle")
        r = client.post("/api/demo/confirm")
        check(r.status_code == 409, "无待确认 Demo 时 confirm 返回 409")

        # 2) 发起 Demo 生成并轮询到 done
        r = client.post("/api/demo", json={"brief": "东方玄幻复仇", "chapters": 3})
        check(r.status_code == 200 and r.json()["ok"], "发起 Demo 生成 200")
        snap = _wait_demo(client, "done")
        demo = snap["demo"]
        check(demo["book_title"] == "测试之书", "Demo 含书名")
        check(demo["synopsis"] and demo["overview"] and demo["theme"],
              "Demo 含故事梗概/整体概要/核心主题")
        check(len(demo["worldview"]) == 2, "Demo 含 2 份世界观文档")
        check([c["name"] for c in demo["characters"]] == ["林战", "血手屠"],
              "Demo 含主要人物清单")

        # 3) 人工同意 → 写入资料库
        r = client.post("/api/demo/confirm")
        check(r.status_code == 200 and r.json()["book_title"] == "测试之书",
              "confirm 返回 200 与书名")
        check(client.get("/api/demo").json()["status"] == "confirmed",
              "confirm 后状态 confirmed")
        r = client.post("/api/demo/confirm")
        check(r.status_code == 409, "重复 confirm 返回 409")

        store = MdStore(get_settings().novels_dir / BOOK, auto_git=False)
        ov = store.read("settings/story-overview.md")
        check(ov.metadata.get("demo_confirmed") is True
              and ov.metadata.get("title") == "测试之书",
              "story-overview.md 落盘且带确认标记")
        check("## 故事梗概" in ov.content and "## 整体概要" in ov.content
              and "## 核心主题" in ov.content, "story-overview.md 含三大板块")
        check(store.exists("settings/worldview/power-system.md")
              and store.exists("settings/worldview/geo-factions.md"),
              "世界观文档落盘")
        lin = store.read("settings/characters/林战.md")
        check(lin.metadata.get("role") == "主角"
              and lin.metadata.get("relations") == {"苏瑶": "同门师妹"},
              "角色档案落盘（frontmatter 完整）")
        check(_section_of(lin.content, "性格").startswith("坚毅隐忍"),
              "_section_of 可从正文回读性格小节")

        # 4) 正式生成复用已确认设定：只生成大纲，不再推翻世界观/角色
        architect = Architect(None, store)  # registry 不会被触达（chat_structured 已替换）
        loaded = architect._load_confirmed_settings()
        check(loaded is not None, "确认标记存在时可回读设定")
        wv, chars = loaded
        check(isinstance(wv, WorldviewOutput) and len(wv.docs) == 2,
              "回读世界观 2 份")
        check(isinstance(chars, CharactersOutput)
              and {c.name for c in chars.characters} == {"林战", "血手屠"},
              "回读角色 2 人")
        outline = architect.generate_settings("东方玄幻复仇", 3)
        check(outline.book_title == "测试之书", "generate_settings 返回大纲")
        check(not FORBIDDEN_SCHEMAS, "未触发世界观/角色重新生成")
        check(store.exists("settings/outline.md")
              and store.exists("settings/foreshadowing.md"),
              "大纲与伏笔表落盘")

        # 5) 无确认标记的书：回读返回 None（走原三步生成）
        store2 = MdStore(get_settings().novels_dir / BOOK_EMPTY, auto_git=False)
        store2.write("settings/worldview/x.md", "内容", {"title": "x"})
        check(Architect(None, store2)._load_confirmed_settings() is None,
              "无 story-overview.md 标记时不复用")

        print(f"\n全部通过：{passed} 项断言")
    finally:
        _cleanup()


if __name__ == "__main__":
    main()
