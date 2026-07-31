"""互动创作模式（剧情卡选择）测试。

不触发真实 LLM：Mock Plotter/Writer/Editor/Summarizer，真实
MdStore/ChromaDB/MemoryManager/finalize_chapter，覆盖——
3 卡生成与落盘、选 AI 卡/自定义卡两条路径、打回重写携 feedback、
approve 后 writeback 与渐进大纲追加、断点恢复、InteractiveSession API 闭环、
新角色隔离约束注入。

运行：
  $env:PYTHONUTF8="1"; $env:PYTHONIOENCODING="utf-8"
  conda run --no-capture-output -n langchain1.2 python tests/test_interactive_mode.py
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.agents.schemas import (  # noqa: E402
    PlotCard,
    PlotCardsOutput,
    ReviewIssue,
    ReviewOutput,
    SummaryOutput,
)
from src.llm.base import ChatResult  # noqa: E402
from src.orchestrator.interactive import (  # noqa: E402
    HORIZON,
    INTERACTIVE_OUTLINE_REL,
    NEW_CHARACTER_RULE_HEADER,
    InteractiveRunner,
    cards_rel_path,
    is_interactive_book,
)

passed = 0


def check(cond: bool, label: str) -> None:
    global passed
    assert cond, f"断言失败: {label}"
    passed += 1
    print(f"  ok - {label}")


# ---------- Mock Agents ----------

class MockPlotter:
    """固定 3 张剧情卡；记录 feedback 供重抽断言。"""

    def __init__(self):
        self.feedbacks: list[str] = []

    def generate_cards(self, ctx, chapter: int, feedback: str = "") -> PlotCardsOutput:
        self.feedbacks.append(feedback)
        tag = "重抽" if feedback else "初抽"
        return PlotCardsOutput(cards=[
            PlotCard(card_id=f"c{i}", title=f"第{chapter}章卡{i}（{tag}）",
                     tag=["主线推进", "冲突爆发", "伏笔支线"][i - 1],
                     outline=f"第{chapter}章走向{i}：核心事件与冲突。",
                     hook=f"钩子{i}",
                     # c2 引入档案外新角色，供新角色隔离约束断言
                     characters=["林风", "黑衣人"] if i == 2 else ["林风"])
            for i in (1, 2, 3)
        ])


class MockWriter:
    def __init__(self):
        self.calls: list[tuple[int, bool]] = []   # (chapter, is_rewrite)
        self.constraints: list[str] = []          # 每次写作收到的 custom_constraints

    def write_chapter(self, ctx, revision_notes=None, previous_text=None) -> ChatResult:
        self.calls.append((ctx.chapter, revision_notes is not None))
        self.constraints.append(ctx.custom_constraints)
        tag = "重写稿" if revision_notes else "初稿"
        return ChatResult(
            content=f"# 第{ctx.chapter}章\n\n{tag}正文，依据剧情卡推进。" * 5,
            model="mock-model", provider_name="mock",
            usage={"completion_tokens": 100},
        )


class MockEditor:
    """与真实 Editor 一致：审查报告落盘（scores 供断点恢复回读）。"""

    def __init__(self, store):
        self._store = store

    def review_chapter(self, ctx, chapter_text: str, attempt: int) -> ReviewOutput:
        review = ReviewOutput(
            consistency=9, plot=9, continuity=9, prose=8,
            comment="质量合格",
            issues=[ReviewIssue(dimension="prose", severity="minor",
                                description="个别句式重复", suggestion="润色")],
        )
        self._store.write(
            self._store.review_rel_path(ctx.chapter),
            f"# 第 {ctx.chapter} 章审查报告",
            metadata={
                "chapter": ctx.chapter, "attempt": attempt,
                "overall": review.overall,
                "scores": {"consistency": 9, "plot": 9, "continuity": 9, "prose": 8},
            },
        )
        return review


class MockSummarizer:
    def summarize(self, chapter: int, text: str, foreshadowing: list, **kwargs) -> SummaryOutput:
        # 互动模式滚动地平线：绝不应触发完结语义
        assert kwargs.get("is_finale") is False, "HORIZON 应保证 is_finale 恒 False"
        assert kwargs.get("total_chapters") == chapter + HORIZON
        return SummaryOutput(
            summary=f"第{chapter}章摘要：林风推进主线。",
            characters_present=["林风"],
            character_updates=[{"name": "林风", "updates": {"level": f"炼气{chapter + 1}层"}}],
            foreshadow_ops=[],
        )


def build_pipe(tmp: Path):
    from src.memory.embedder import ChromaDefaultEmbedder
    from src.memory.md_store import MdStore
    from src.memory.memory_manager import MemoryManager
    from src.memory.retriever import VectorIndex
    from src.orchestrator.graph import Pipeline

    store = MdStore(tmp / "novel", auto_git=False)
    index = VectorIndex(tmp / "chroma", "interactive-test", ChromaDefaultEmbedder())
    memory = MemoryManager(store, index)
    # 互动模式前置：世界观已由 save_demo 确认入库（此处直接落盘等价设定）
    store.write("settings/story-overview.md",
                "# 测试之书\n\n## 故事梗概\n少年林风复仇修行。",
                metadata={"title": "测试之书", "demo_confirmed": True})
    store.write("settings/worldview/power-system.md",
                "# 力量体系\n\n灵气分九阶。", metadata={"title": "力量体系"})
    store.write("settings/characters/林风.md",
                "# 林风\n\n## 定位\n主角\n",
                metadata={"title": "林风", "role": "主角", "level": "炼气一层",
                          "location": "青云村", "items": [], "relations": {}})
    store.write("settings/foreshadowing.md", "# 伏笔表", metadata={"items": []})
    store.write("settings/custom-skills.md",
                "# 自定义创作约束\n\n- 禁止穿越元素。",
                metadata={"title": "自定义创作约束"})
    return Pipeline(
        registry=None, store=store, memory=memory,
        architect=None, writer=MockWriter(), editor=MockEditor(store),
        summarizer=MockSummarizer(),
    )


def test_runner(tmp: Path) -> None:
    print("== InteractiveRunner 单章循环 ==")
    pipe = build_pipe(tmp)
    store = pipe.store
    plotter = MockPlotter()
    runner = InteractiveRunner(pipe, plotter=plotter)

    # 1) 出卡与落盘
    check(runner.next_chapter() == 1, "空书下一章为第 1 章")
    check(not is_interactive_book(store), "出卡前不识别为互动书")
    cards = runner.generate_cards(1)
    check(len(cards) == 3 and [c["card_id"] for c in cards] == ["c1", "c2", "c3"],
          "生成恰好 3 张剧情卡")
    check(store.exists(cards_rel_path(1)), "剧情卡落盘 interactive/ch-001.cards.md")
    check(is_interactive_book(store), "落盘后识别为互动书")
    rec = runner.load_cards(1)
    check(len(rec["cards"]) == 3 and rec["chosen"] is None, "剧情卡可回读且未选")

    # 2) 重抽携意见
    cards = runner.generate_cards(1, feedback="三张都太平淡")
    check(plotter.feedbacks[-1] == "三张都太平淡", "重抽意见透传 Plotter")
    check("重抽" in cards[0]["title"], "重抽后卡片更新")

    # 3) 选卡校验
    try:
        runner.choose_card(1, "custom", "   ")
        raise AssertionError("自定义卡空内容应报错")
    except ValueError:
        check(True, "自定义卡空内容拒绝")
    try:
        runner.choose_card(1, "c9")
        raise AssertionError("不存在的卡应报错")
    except ValueError:
        check(True, "不存在的卡拒绝")

    # 4) 选 AI 卡 → 写章 → 草稿/审查落盘
    plan = runner.choose_card(1, "c2")
    check(plan["outline"] == "第1章走向2：核心事件与冲突。", "选卡返回本章计划")
    check(runner.load_cards(1)["chosen"] == "c2", "用户选择记录落盘")
    result = runner.write_chapter(1, plan)
    check(result["attempt"] == 1 and "初稿" in result["draft_text"], "首稿完成")
    cc = pipe.writer.constraints[-1]
    check(NEW_CHARACTER_RULE_HEADER in cc, "新角色隔离约束注入 Writer 上下文")
    check("本章剧情卡明确引入的新角色：黑衣人" in cc
          and "资料库已有角色档案：林风" in cc, "新/旧角色名单正确区分")
    check("禁止穿越元素" in cc and cc.index("禁止穿越元素") < cc.index(NEW_CHARACTER_RULE_HEADER),
          "与既有用户 Skill 约束合并而非覆盖")
    draft = runner.draft_snapshot(1)
    check(draft is not None and draft["attempt"] == 1, "草稿可回读（status=draft）")
    check(draft["review"] and draft["review"]["prose"] == 8,
          "审查报告 scores 可回读")

    # 5) 人工打回携 feedback 重写
    result = runner.write_chapter(1, plan, feedback="结尾钩子太弱",
                                  revision_mode="targeted")
    check(result["attempt"] == 2 and "重写稿" in result["draft_text"],
          "打回重写第 2 稿")
    check(pipe.writer.calls[-1] == (1, True), "重写走 revision_notes 链路")

    # 6) approve → finalize + 渐进大纲追加
    runner.commit(1)
    doc = store.read(store.chapter_rel_path(1, 1))
    check(doc.metadata["status"] == "approved", "commit 后章节 approved")
    check(doc.metadata["first_review_passed"] is False, "二稿定稿 first_review_passed=False")
    check(store.exists(store.summary_rel_path(1)), "摘要落盘")
    check(store.read("settings/characters/林风.md").metadata["level"] == "炼气2层",
          "角色状态回写")
    outline = store.read(INTERACTIVE_OUTLINE_REL)
    check(outline.metadata["chapters"][0]["chapter"] == 1
          and "第1章" in outline.content, "渐进式大纲追加第 1 章")
    check(runner.approved_count() == 1 and runner.next_chapter() == 2,
          "入库后进度推进到第 2 章")

    # 7) 第 2 章走自定义卡路径
    runner.generate_cards(2)
    plan2 = runner.choose_card(2, "custom", "林风夜探黑风寨\n遭遇伏击后反杀。")
    check(plan2["title"] == "林风夜探黑风寨" and "反杀" in plan2["outline"],
          "自定义卡转本章计划（首行为题）")
    runner.write_chapter(2, plan2)
    check("明确引入的新角色：（无）" in pipe.writer.constraints[-1],
          "自定义卡无新角色时约束标注（无）")
    runner.commit(2)
    check(store.read(store.chapter_rel_path(1, 2)).metadata["status"] == "approved",
          "自定义卡路径定稿入库")
    check(len(store.read(INTERACTIVE_OUTLINE_REL).metadata["chapters"]) == 2,
          "渐进式大纲累计 2 章")

    # 8) 断点恢复：新 Runner 从 MD 事实源自证
    runner2 = InteractiveRunner(pipe, plotter=plotter)
    check(runner2.next_chapter() == 3, "重启后进度恢复到第 3 章")
    runner2.generate_cards(3)
    runner2.choose_card(3, "c1")
    check(runner2.chosen_plan(3)["title"].startswith("第3章卡1"),
          "重启后已选卡计划可回读")
    runner2.write_chapter(3, runner2.chosen_plan(3))
    d3 = InteractiveRunner(pipe, plotter=plotter).draft_snapshot(3)
    check(d3 is not None and d3["attempt"] == 1, "重启后未定稿草稿恢复到审核断点")


def test_session_api(tmp: Path) -> None:
    print("== InteractiveSession + REST API 闭环 ==")
    from fastapi.testclient import TestClient

    from src.web.server import create_app

    pipe = build_pipe(tmp)
    runner = InteractiveRunner(pipe, plotter=MockPlotter())

    app = create_app("_itest_book")
    client = TestClient(app)
    sess = app.state.hub.get_or_create_interactive("_itest_book")
    sess._runner = runner   # 注入 mock 装配，避免 build_pipeline 重型依赖

    def wait(status: str, timeout: float = 10.0) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            snap = client.get("/api/interactive/state").json()
            if snap["status"] == status:
                return snap
            if snap["status"] == "error":
                raise AssertionError(f"会话异常: {snap['error']}")
            time.sleep(0.05)
        raise AssertionError(f"等待状态 {status} 超时")

    check(client.get("/api/interactive/state").json()["status"] == "idle",
          "初始状态 idle")
    r = client.post("/api/interactive/choose", json={"card_id": "c1"})
    check(r.status_code == 409, "未启动时选卡 409")
    r = client.post("/api/interactive/choose",
                    json={"card_id": "custom", "custom_text": "  "})
    check(r.status_code == 400, "自定义卡空内容 400")

    # start → 出卡 → 待选卡
    check(client.post("/api/interactive/start").json()["ok"], "start 200")
    snap = wait("awaiting_choice")
    check(snap["chapter"] == 1 and len(snap["cards"]) == 3, "第 1 章 3 张卡就绪")

    # 重抽
    check(client.post("/api/interactive/redraw",
                      json={"feedback": "来点大冲突"}).json()["ok"], "redraw 200")
    snap = wait("awaiting_choice")
    check("重抽" in snap["cards"][0]["title"], "重抽后卡片更新")

    # 选卡 → 写章 → 待人审
    check(client.post("/api/interactive/choose",
                      json={"card_id": "c1"}).json()["ok"], "choose 200")
    snap = wait("awaiting_review")
    check(snap["draft"]["attempt"] == 1 and snap["draft"]["review"], "草稿与审查就绪")

    # 打回未填意见 → 409；携意见 → 重写
    r = client.post("/api/interactive/decision", json={"action": "reject"})
    check(r.status_code == 409, "打回无意见 409")
    check(client.post("/api/interactive/decision",
                      json={"action": "reject", "feedback": "节奏拖沓"}).json()["ok"],
          "reject 200")
    snap = wait("awaiting_review")
    check(snap["draft"]["attempt"] == 2, "打回后第 2 稿")

    # approve → 入库并自动进入第 2 章出卡
    check(client.post("/api/interactive/decision",
                      json={"action": "approve"}).json()["ok"], "approve 200")
    snap = wait("awaiting_choice")
    check(snap["chapter"] == 2 and snap["approved_count"] == 1,
          "入库后自动进入第 2 章选卡")
    check(pipe.store.read(pipe.store.chapter_rel_path(1, 1)).metadata["status"]
          == "approved", "第 1 章已入库")


def main() -> None:
    tmp1 = Path(tempfile.mkdtemp(prefix="novel-interactive-"))
    tmp2 = Path(tempfile.mkdtemp(prefix="novel-isession-"))
    try:
        test_runner(tmp1)
        test_session_api(tmp2)
        print(f"\n全部通过：{passed} 项断言")
    finally:
        shutil.rmtree(tmp1, ignore_errors=True)
        shutil.rmtree(tmp2, ignore_errors=True)


if __name__ == "__main__":
    main()
