"""互动创作模式端到端演示后端（Mock LLM，真实 server/MdStore/ChromaDB）。

用途：无 API Key 情况下启动真实 FastAPI 后端，供浏览器走通
"需求→编辑世界观→入库→选卡→写章→审核入库→下一章出卡"全流程。
Demo/剧情卡/写作/审查/摘要全部为罐头输出，落盘与状态机均为真实链路。

运行：conda run --no-capture-output -n langchain1.2 python tests/serve_e2e_interactive.py
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import warnings
from pathlib import Path
from types import SimpleNamespace

warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import src.agents.architect as arch_mod  # noqa: E402
import src.agents.plotter as plotter_mod  # noqa: E402
import src.orchestrator.bootstrap as bootstrap_mod  # noqa: E402
from src.agents.schemas import (  # noqa: E402
    CharacterProfile,
    DemoOutput,
    PlotCard,
    PlotCardsOutput,
    ReviewIssue,
    ReviewOutput,
    SummaryOutput,
    WorldviewDoc,
)
from src.config.settings import get_settings  # noqa: E402
from src.llm.base import ChatResult  # noqa: E402

NOVEL_ID = "e2e-interactive-demo"

CANNED_DEMO = DemoOutput(
    book_title="灵潮纪元",
    synopsis="灵气复苏的都市，少年顾云舟意外融合上古剑灵，卷入修行界暗流。",
    overview="全书以都市修行为主线：觉醒、入世、宗门争锋、灵潮真相四阶段递进。",
    theme="平凡少年在灵潮时代守护本心的成长史。",
    worldview=[
        WorldviewDoc(filename="power-system", title="力量体系",
                     content="## 境界\n淬体、凝气、金丹、元婴。\n\n## 规则\n灵潮每十年一涨。"),
        WorldviewDoc(filename="factions", title="势力格局",
                     content="## 势力\n天枢阁、青冥剑宗、市井散修联盟。"),
    ],
    characters=[
        CharacterProfile(
            name="顾云舟", role="主角", appearance="清瘦少年，眼神明亮",
            personality="外柔内刚，重情重义", background="旧城书店店主之子",
            level="淬体三层", location="临海市", items=["残破剑灵玉简"], relations={},
        ),
        CharacterProfile(
            name="沈青梧", role="女主", appearance="白衣长发",
            personality="清冷自持", background="青冥剑宗真传弟子",
            level="凝气七层", location="临海市", items=[], relations={"顾云舟": "监察对象"},
        ),
    ],
)


def fake_arch_chat_structured(registry, role, messages, schema, **kwargs):
    if schema is DemoOutput:
        return CANNED_DEMO
    raise AssertionError(f"e2e 演示不应触发 LLM: {schema.__name__}")


_card_round = {"n": 0}


def fake_plotter_chat_structured(registry, role, messages, schema, **kwargs):
    assert schema is PlotCardsOutput
    _card_round["n"] += 1
    n = _card_round["n"]
    tags = ["主线推进", "冲突爆发", "伏笔支线"]
    return PlotCardsOutput(cards=[
        PlotCard(
            card_id=f"c{i}",
            title=f"第{n}轮·{tags[i - 1]}走向{i}",
            tag=tags[i - 1],
            outline=f"（第 {n} 轮出卡）顾云舟沿{tags[i - 1]}方向推进：遭遇新的对手与抉择，"
                    f"剑灵玉简再度异动，与沈青梧的关系出现微妙变化。",
            hook=f"结尾钩子{i}：一道陌生剑意锁定了顾云舟。",
            characters=["顾云舟", "沈青梧"],
        )
        for i in (1, 2, 3)
    ])


class MockWriter:
    def write_chapter(self, ctx, revision_notes=None, previous_text=None) -> ChatResult:
        tag = "重写稿" if revision_notes else "初稿"
        body = (
            f"# 第{ctx.chapter}章\n\n"
            f"（{tag}）临海市的夜色被霓虹染成暗紫。顾云舟握紧怀中的剑灵玉简，"
            f"依照既定剧情推进：{ctx.outline}\n\n"
            "沈青梧立于楼顶，剑意如潮。「你身上的东西，不属于这个时代。」\n\n"
            "顾云舟深吸一口气——灵潮翻涌，命运的抉择已经到来。\n"
        )
        return ChatResult(content=body * 2, model="mock-model",
                          provider_name="mock", usage={"completion_tokens": 200})


class MockEditor:
    def __init__(self, store):
        self._store = store

    def review_chapter(self, ctx, chapter_text: str, attempt: int) -> ReviewOutput:
        review = ReviewOutput(
            consistency=9, plot=8, continuity=9, prose=8,
            comment="整体质量合格：主线推进清晰，人物关系张力到位。",
            issues=[ReviewIssue(dimension="prose", severity="minor",
                                description="个别段落句式略重复",
                                suggestion="润色开头两段的节奏")],
        )
        self._store.write(
            self._store.review_rel_path(ctx.chapter),
            f"# 第 {ctx.chapter} 章审查报告（第 {attempt} 稿）\n\n**总评**：{review.comment}",
            metadata={
                "chapter": ctx.chapter, "attempt": attempt,
                "overall": review.overall,
                "scores": {"consistency": 9, "plot": 8, "continuity": 9, "prose": 8},
            },
        )
        return review


class MockSummarizer:
    def summarize(self, chapter: int, text: str, foreshadowing: list, **kwargs) -> SummaryOutput:
        return SummaryOutput(
            summary=f"第{chapter}章摘要：顾云舟直面新的对手，剑灵玉简异动加剧。",
            characters_present=["顾云舟", "沈青梧"],
            character_updates=[{"name": "顾云舟", "updates": {"level": f"淬体{chapter + 3}层"}}],
            foreshadow_ops=[],
        )


def fake_build_pipeline(novel_id: str, target_words: int = 3000, **kwargs):
    from src.memory.embedder import ChromaDefaultEmbedder
    from src.memory.md_store import MdStore
    from src.memory.memory_manager import MemoryManager
    from src.memory.retriever import VectorIndex
    from src.orchestrator.graph import Pipeline

    store = MdStore(get_settings().novels_dir / novel_id, auto_git=False)
    chroma_dir = Path(tempfile.mkdtemp(prefix="novel-e2e-chroma-"))
    index = VectorIndex(chroma_dir, f"e2e-{novel_id}", ChromaDefaultEmbedder())
    memory = MemoryManager(store, index)
    registry = SimpleNamespace(probe_all=lambda: None)
    return Pipeline(
        registry=registry, store=store, memory=memory,
        architect=None, writer=MockWriter(), editor=MockEditor(store),
        summarizer=MockSummarizer(),
    )


def main() -> None:
    import uvicorn

    from src.web.server import create_app

    # 干净起步：清理上次演示数据
    shutil.rmtree(get_settings().novels_dir / NOVEL_ID, ignore_errors=True)

    arch_mod.chat_structured = fake_arch_chat_structured
    plotter_mod.chat_structured = fake_plotter_chat_structured
    bootstrap_mod.build_pipeline = fake_build_pipeline

    app = create_app(NOVEL_ID)
    print(f"e2e-serve | novel={NOVEL_ID} | http://127.0.0.1:8000")
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")


if __name__ == "__main__":
    main()
