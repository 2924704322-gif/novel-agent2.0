"""端到端流程测试（Mock 三 Agent，真实 MdStore/ChromaDB/MemoryManager/LangGraph）。

验证：大纲人审打回→重生成→通过 → 章节循环（Editor 分级打回自动重写 →
人审打回重写 → 通过）→ 记忆回写 → 全书完成。全程无真实 API 调用。

运行：conda run -n langchain1.2 python tests/e2e_mock.py
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from langgraph.types import Command

from src.agents.schemas import (
    ChapterPlan,
    ForeshadowItem,
    OutlineOutput,
    ReviewIssue,
    ReviewOutput,
    SummaryOutput,
    VolumePlan,
)
from src.llm.base import ChatResult

TOTAL_CHAPTERS = 3


# ---------- Mock Agents ----------

class MockArchitect:
    """写入真实 settings/ MD 文件，返回固定大纲；记录打回次数。"""

    def __init__(self, store):
        self._store = store
        self.calls = 0

    def generate_settings(self, brief: str, total_chapters: int) -> OutlineOutput:
        self.calls += 1
        suffix = "（修订版）" if "打回" in brief or self.calls > 1 else ""
        self._store.write(
            "settings/worldview/power-system.md",
            "# 力量体系\n\n灵气分九阶，突破需渡雷劫。灵石为通用货币。",
            metadata={"title": "力量体系"},
            commit_message="mock 世界观",
        )
        self._store.write(
            "settings/characters/林风.md",
            "# 林风\n\n## 定位\n主角\n\n## 性格\n坚韧不拔\n",
            metadata={
                "title": "林风", "role": "主角", "level": "炼气一层",
                "location": "青云村", "items": ["祖传玉佩"], "relations": {},
                "characters": ["林风"],
            },
            commit_message="mock 角色",
        )
        outline = OutlineOutput(
            book_title=f"测试之书{suffix}",
            theme="废柴逆袭",
            volumes=[
                VolumePlan(
                    volume=1,
                    title="第一卷",
                    chapters=[
                        ChapterPlan(
                            chapter=i,
                            title=f"第{i}章标题",
                            outline=f"第{i}章的核心事件与冲突",
                            characters=["林风"],
                        )
                        for i in range(1, total_chapters + 1)
                    ],
                )
            ],
            foreshadowing=[
                ForeshadowItem(id="f001", desc="祖传玉佩的秘密", planted_ch=1, resolve_ch=3)
            ],
        )
        # 与真实 Architect 一致：大纲与伏笔表落盘
        self._store.write(
            "settings/outline.md",
            f"# {outline.book_title}",
            metadata={
                "title": outline.book_title,
                "theme": outline.theme,
                "volumes": [v.model_dump() for v in outline.volumes],
            },
            commit_message="mock 大纲",
        )
        self._store.write(
            "settings/foreshadowing.md",
            "# 伏笔表",
            metadata={"items": [{**f.model_dump(), "status": "open"} for f in outline.foreshadowing]},
            commit_message="mock 伏笔表",
        )
        return outline


class MockWriter:
    def __init__(self):
        self.calls: list[tuple[int, bool]] = []  # (chapter, is_rewrite)

    def write_chapter(self, ctx, revision_notes=None, previous_text=None) -> ChatResult:
        self.calls.append((ctx.chapter, revision_notes is not None))
        tag = "重写稿" if revision_notes else "初稿"
        return ChatResult(
            content=f"# 第{ctx.chapter}章\n\n这是第{ctx.chapter}章的{tag}正文。" * 5,
            model="mock-model",
            provider_name="mock",
            usage={"completion_tokens": 100},
        )


class MockEditor:
    """第 1 章首稿给 7 分（触发局部重写），其余全部 9 分通过。"""

    def __init__(self):
        self.calls = 0

    def review_chapter(self, ctx, chapter_text: str, attempt: int) -> ReviewOutput:
        self.calls += 1
        if ctx.chapter == 1 and attempt == 1:
            return ReviewOutput(
                consistency=7, plot=7, continuity=7, prose=7,
                comment="人物动机交代不足",
                issues=[ReviewIssue(
                    dimension="plot", severity="major",
                    description="主角动机模糊", suggestion="补充内心活动",
                )],
            )
        return ReviewOutput(
            consistency=9, plot=9, continuity=9, prose=9, comment="质量合格", issues=[]
        )


class MockSummarizer:
    def summarize(self, chapter: int, text: str, foreshadowing: list, **kwargs) -> SummaryOutput:
        # 接受 total_chapters / is_finale 等扩展参数（与真实签名向后兼容）
        ops = []
        if chapter == 3:
            ops.append({"action": "resolve", "id": "f001", "desc": ""})
        return SummaryOutput(
            summary=f"第{chapter}章摘要：林风在青云村历练，实力提升。",
            characters_present=["林风"],
            character_updates=[{"name": "林风", "updates": {"level": f"炼气{chapter + 1}层"}}],
            foreshadow_ops=ops,
        )


# ---------- 驱动 ----------

def run() -> None:
    from src.memory.embedder import ChromaDefaultEmbedder
    from src.memory.md_store import MdStore
    from src.memory.memory_manager import MemoryManager
    from src.memory.retriever import VectorIndex
    from src.orchestrator.graph import Pipeline, build_graph

    tmp = Path(tempfile.mkdtemp(prefix="novel-e2e-"))
    try:
        store = MdStore(tmp / "novel", auto_git=False)
        index = VectorIndex(tmp / "chroma", "e2e-test", ChromaDefaultEmbedder())
        memory = MemoryManager(store, index)
        architect = MockArchitect(store)
        writer = MockWriter()
        editor = MockEditor()
        pipe = Pipeline(
            registry=None, store=store, memory=memory,
            architect=architect, writer=writer, editor=editor,
            summarizer=MockSummarizer(),
        )
        graph = build_graph(pipe, tmp / "ckpt.sqlite")
        config = {"configurable": {"thread_id": "e2e"}, "recursion_limit": 200}

        # 1) 启动 → 大纲人审 interrupt
        result = graph.invoke(
            {"novel_id": "e2e-test", "brief": "东方玄幻", "total_chapters": TOTAL_CHAPTERS,
             "target_words": 500},
            config,
        )
        payload = result["__interrupt__"][0].value
        assert payload["type"] == "outline_review", payload
        print("  ok - 大纲人审 interrupt 触发")

        # 2) 打回大纲 → 重新生成 → 再次 interrupt
        result = graph.invoke(
            Command(resume={"action": "reject", "feedback": "打回：主线不够清晰"}), config
        )
        payload = result["__interrupt__"][0].value
        assert payload["type"] == "outline_review"
        assert architect.calls == 2, f"打回后应重新生成，calls={architect.calls}"
        assert "修订版" in payload["outline"]["book_title"]
        print("  ok - 大纲打回后重新生成")

        # 3) 通过大纲 → 第 1 章：Editor 7 分自动局部重写 → 第 2 稿 9 分 → 章节人审
        result = graph.invoke(Command(resume={"action": "approve"}), config)
        payload = result["__interrupt__"][0].value
        assert payload["type"] == "chapter_review" and payload["chapter"] == 1
        assert payload["attempt"] == 2, f"7 分应自动重写一次，attempt={payload['attempt']}"
        print("  ok - Editor 分级打回：7 分自动局部重写后送人审")

        # 4) 人工打回第 1 章 → 重写 → 再次送审
        result = graph.invoke(
            Command(resume={"action": "reject", "feedback": "结尾钩子太弱"}), config
        )
        payload = result["__interrupt__"][0].value
        assert payload["type"] == "chapter_review" and payload["chapter"] == 1
        assert payload["attempt"] == 3
        print("  ok - 人工打回后重写再送审")

        # 5) 逐章 approve 直至完成
        while True:
            result = graph.invoke(Command(resume={"action": "approve"}), config)
            if "__interrupt__" not in result:
                break
            payload = result["__interrupt__"][0].value
            assert payload["type"] == "chapter_review"
        assert result.get("done") is True
        print("  ok - 三章全部完成，图正常终止")

        # 6) 验证落盘产物与记忆回写
        ch1 = store.read(store.chapter_rel_path(1, 1))
        assert ch1.metadata["status"] == "approved"
        assert ch1.metadata["first_review_passed"] is False  # 第 1 章被人工打回过
        ch2 = store.read(store.chapter_rel_path(1, 2))
        assert ch2.metadata["first_review_passed"] is True
        assert store.exists(store.summary_rel_path(3))
        hero = store.read("settings/characters/林风.md")
        assert hero.metadata["level"] == "炼气4层", hero.metadata["level"]
        items = store.read("settings/foreshadowing.md").metadata["items"]
        assert items[0]["status"] == "resolved", items
        print("  ok - 章节终态/摘要/角色状态/伏笔回收全部正确回写")

        # 7) 断点续写：同 thread 再查状态
        snapshot = graph.get_state(config)
        assert snapshot.values.get("done") is True
        print("  ok - checkpointer 状态持久化")

        print(f"\ne2e-mock-ok | writer调用{len(writer.calls)}次 editor调用{editor.calls}次")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    run()
