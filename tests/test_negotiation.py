"""对话协商协作模式测试（v2.0 P4-A）。

覆盖：①协商产出仲裁指令注入 revision_notes ②dispute→waive 项不进指令
③全 waive 直接送人审 ④开关关闭走旧 digest ⑤graph 与 scheduler 两条路径
⑥重试上限从配置读取。全程 Mock，不调用任何 API。

运行：conda run -n langchain1.2 python tests/test_negotiation.py
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import threading
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.agents.editor import Editor, negotiate_revision
from src.agents.schemas import (
    ArbitrationItem,
    ArbitrationOutput,
    IssueResponse,
    NegotiationOutput,
    ReviewIssue,
    ReviewOutput,
)
from src.config.app_config import GenerationConfig
from src.memory.memory_manager import ChapterContext
from src.orchestrator import scheduler as sch


# ---------- 测试数据 ----------

def _review_with_issues(score: float = 7.0) -> ReviewOutput:
    return ReviewOutput(
        consistency=score, plot=score, continuity=score, prose=score,
        comment="人物动机交代不足",
        issues=[
            ReviewIssue(dimension="plot", severity="major",
                        description="主角动机模糊", quote="他就这么走了",
                        suggestion="补充内心活动"),
            ReviewIssue(dimension="prose", severity="minor",
                        description="比喻堆砌过密", suggestion="删减一半比喻"),
        ],
    )


def _negotiation() -> NegotiationOutput:
    return NegotiationOutput(responses=[
        IssueResponse(index=1, stance="accept", reply="补一段动机独白"),
        IssueResponse(index=2, stance="dispute", reply="比喻是本章意象刻意为之"),
    ])


def _arb_revise_and_waive() -> ArbitrationOutput:
    return ArbitrationOutput(items=[
        ArbitrationItem(index=1, final="revise", directive="在开头补充林风的动机独白"),
        ArbitrationItem(index=2, final="waive"),
    ])


def _arb_all_waive() -> ArbitrationOutput:
    return ArbitrationOutput(items=[
        ArbitrationItem(index=1, final="waive"),
        ArbitrationItem(index=2, final="waive"),
    ])


# ---------- Mock Agents（scheduler 路径）----------

class _Result:
    def __init__(self, content):
        self.content = content
        self.provider_name = "mock"
        self.model = "mock-1"
        self.used_fallback = False


class _MockWriter:
    """记录每次 write_chapter 收到的 revision_notes；支持协商回应。"""

    def __init__(self, negotiation=None, respond_error=False):
        self.notes_seen: list = []
        self.respond_calls = 0
        self._negotiation = negotiation or _negotiation()
        self._respond_error = respond_error

    def write_chapter(self, ctx, revision_notes=None, previous_text=None):
        self.notes_seen.append(revision_notes)
        return _Result(f"第{ctx.chapter}章正文（第{len(self.notes_seen)}稿）")

    def respond_issues(self, ctx, review, chapter_text):
        self.respond_calls += 1
        if self._respond_error:
            raise RuntimeError("mock LLM 异常")
        return self._negotiation


class _MockEditor:
    """按评分序列返回审查结果（带问题清单）；支持仲裁。"""

    def __init__(self, scores, arb=None):
        self._scores = scores
        self._idx = 0
        self._arb = arb
        self.arbitrate_calls = 0

    def review_chapter(self, ctx, chapter_text, attempt):
        score = self._scores[min(self._idx, len(self._scores) - 1)]
        self._idx += 1
        return _review_with_issues(score)

    def arbitrate(self, ctx, review, negotiation):
        self.arbitrate_calls += 1
        return self._arb


class _MockStore:
    @staticmethod
    def chapter_rel_path(volume, chapter):
        return f"chapters/vol-{volume:02d}/ch-{chapter:03d}.md"

    def write(self, rel, content, metadata=None, commit_message=None):
        pass


def _pipe(writer, editor, gen: GenerationConfig):
    return types.SimpleNamespace(writer=writer, editor=editor,
                                 store=_MockStore(), memory=None, gen_config=gen)


def _draft(pipe, chapter=1):
    return sch.draft_chapter(pipe, {"chapter": chapter, "volume": 1, "title": "c"},
                             ChapterContext(chapter=chapter, outline="o"))


# ---------- 断言 ----------

def check(cond, label):
    if not cond:
        raise AssertionError(f"FAILED: {label}")
    print(f"  ok - {label}")


# ---------- 单元：negotiate_revision / arbitration_digest ----------

def test_unit():
    review = _review_with_issues()
    ctx = ChapterContext(chapter=1, outline="o")

    # ①② 仲裁指令：仅 revise 项进清单，waive 项不出现
    pipe = types.SimpleNamespace(writer=_MockWriter(),
                                 editor=_MockEditor([7.0], _arb_revise_and_waive()))
    notes = negotiate_revision(pipe, ctx, review, "正文")
    check(notes and "经协商仲裁后的定向修改清单" in notes and "动机独白" in notes,
          "negotiate_revision 产出仲裁定向指令")
    check("比喻" not in notes, "waive 项不进修改指令")
    check("原文「他就这么走了」" in notes, "revise 项保留问题原文引用")

    # ③ 全部豁免 → 空串
    pipe2 = types.SimpleNamespace(writer=_MockWriter(),
                                  editor=_MockEditor([7.0], _arb_all_waive()))
    check(negotiate_revision(pipe2, ctx, review, "正文") == "",
          "全部 waive 返回空串（豁免信号）")

    # 仲裁结果为空 → None（回退，不误判豁免）
    pipe3 = types.SimpleNamespace(writer=_MockWriter(),
                                  editor=_MockEditor([7.0], ArbitrationOutput(items=[])))
    check(negotiate_revision(pipe3, ctx, review, "正文") is None,
          "仲裁 items 为空返回 None 回退")

    # 协商链路异常 → None
    pipe4 = types.SimpleNamespace(writer=_MockWriter(respond_error=True),
                                  editor=_MockEditor([7.0], _arb_revise_and_waive()))
    check(negotiate_revision(pipe4, ctx, review, "正文") is None,
          "协商异常返回 None 回退")

    # 无问题清单 → None
    empty = ReviewOutput(consistency=7, plot=7, continuity=7, prose=7,
                         issues=[], comment="ok")
    check(negotiate_revision(pipe, ctx, empty, "正文") is None,
          "无 issues 返回 None 不协商")

    # directive 缺省回退 issue.suggestion
    arb = ArbitrationOutput(items=[ArbitrationItem(index=1, final="revise")])
    check("补充内心活动" in Editor.arbitration_digest(review, arb),
          "directive 为空回退问题 suggestion")


# ---------- scheduler.draft_chapter 路径 ----------

def test_scheduler_path():
    on = GenerationConfig(negotiation_enabled=True)

    # ①⑤ 协商开启：7.0(partial) → 协商 revise → 重写 → 8.5(pass)
    w = _MockWriter()
    e = _MockEditor([7.0, 8.5], _arb_revise_and_waive())
    rec = _draft(_pipe(w, e, on))
    check(rec["attempt"] == 2 and rec["verdict"] == "pass",
          "scheduler 协商后重写通过 attempt=2")
    notes = w.notes_seen[1]
    check(notes.startswith("【局部重写】") and "定向修改清单" in notes
          and "动机独白" in notes, "仲裁指令注入 revision_notes")
    check("比喻" not in notes, "scheduler 路径 waive 项不进指令")
    check(w.respond_calls == 1 and e.arbitrate_calls == 1,
          "协商链路 respond/arbitrate 各调用一次")

    # ③⑤ 全部豁免：跳过重写直接送人审
    w2 = _MockWriter()
    e2 = _MockEditor([7.0], _arb_all_waive())
    rec2 = _draft(_pipe(w2, e2, on))
    check(rec2["attempt"] == 1 and rec2["verdict"] == "partial_rewrite"
          and not rec2["retry_exceeded"] and len(w2.notes_seen) == 1,
          "全 waive 直接送人审 attempt=1 不重写")

    # 协商异常 → 回退旧 issues_digest 重写
    w3 = _MockWriter(respond_error=True)
    e3 = _MockEditor([7.0, 8.5], _arb_revise_and_waive())
    rec3 = _draft(_pipe(w3, e3, on))
    check(rec3["attempt"] == 2 and "定向修改清单" not in w3.notes_seen[1]
          and "主角动机模糊" in w3.notes_seen[1], "协商异常回退 issues_digest")

    # ④ 开关关闭：走旧 digest，不触发协商
    off = GenerationConfig(negotiation_enabled=False)
    w4 = _MockWriter()
    e4 = _MockEditor([7.0, 8.5], _arb_revise_and_waive())
    rec4 = _draft(_pipe(w4, e4, off))
    check(rec4["attempt"] == 2 and w4.respond_calls == 0
          and e4.arbitrate_calls == 0, "开关关闭不触发协商")
    check("定向修改清单" not in w4.notes_seen[1]
          and "主角动机模糊" in w4.notes_seen[1], "开关关闭走旧 issues_digest")

    # ⑥ 重试上限从配置读取：max_partial_retries=1 → attempt=1+1 即超限
    cfg1 = GenerationConfig(max_partial_retries=1, negotiation_enabled=False)
    rec5 = _draft(_pipe(_MockWriter(), _MockEditor([7.0]), cfg1))
    check(rec5["retry_exceeded"] and rec5["attempt"] == 2,
          "max_partial_retries=1 生效 attempt=2 超限")

    # ⑥ max_full_retries=0 → 低分不重写直接超限
    cfg2 = GenerationConfig(max_full_retries=0, negotiation_enabled=False)
    rec6 = _draft(_pipe(_MockWriter(), _MockEditor([4.0]), cfg2))
    check(rec6["retry_exceeded"] and rec6["attempt"] == 1
          and rec6["verdict"] == "full_rewrite", "max_full_retries=0 生效直接送审")

    # ⑥ mock pipe 无 gen_config 属性 → 回退全局配置（默认协商关闭）
    bare = types.SimpleNamespace(writer=_MockWriter(),
                                 editor=_MockEditor([9.0]), store=_MockStore(),
                                 memory=None)
    rec7 = sch.draft_chapter(bare, {"chapter": 1, "volume": 1, "title": "c"},
                             ChapterContext(chapter=1))
    check(rec7["verdict"] == "pass", "无 gen_config 属性回退全局配置不报错")


# ---------- graph 路径（真实 LangGraph + MdStore，Mock Agents）----------

class _GraphWriter:
    def __init__(self):
        self.notes_by_chapter: dict[int, list] = {}

    def write_chapter(self, ctx, revision_notes=None, previous_text=None):
        from src.llm.base import ChatResult
        self.notes_by_chapter.setdefault(ctx.chapter, []).append(revision_notes)
        return ChatResult(content=f"# 第{ctx.chapter}章\n\n正文。" * 5,
                          model="mock-model", provider_name="mock",
                          usage={"completion_tokens": 10})

    def respond_issues(self, ctx, review, chapter_text):
        return _negotiation()


class _GraphEditor:
    """第 1/2 章首稿均 7 分触发协商：第 1 章仲裁 revise、第 2 章全 waive。"""

    def review_chapter(self, ctx, chapter_text, attempt):
        if attempt == 1 and ctx.chapter in (1, 2):
            return _review_with_issues(7.0)
        return ReviewOutput(consistency=9, plot=9, continuity=9, prose=9,
                            issues=[], comment="合格")

    def arbitrate(self, ctx, review, negotiation):
        return _arb_revise_and_waive() if ctx.chapter == 1 else _arb_all_waive()


class _GraphArchitect:
    def __init__(self, store):
        self._store = store

    def generate_settings(self, brief, total_chapters):
        from src.agents.schemas import ChapterPlan, OutlineOutput, VolumePlan
        outline = OutlineOutput(
            book_title="协商测试之书", theme="测试",
            volumes=[VolumePlan(volume=1, title="卷一", chapters=[
                ChapterPlan(chapter=i, title=f"第{i}章", outline="事件",
                            characters=[]) for i in range(1, total_chapters + 1)
            ])],
            foreshadowing=[],
        )
        self._store.write("settings/outline.md", f"# {outline.book_title}",
                          metadata={"title": outline.book_title,
                                    "volumes": [v.model_dump() for v in outline.volumes]},
                          commit_message="mock 大纲")
        self._store.write("settings/foreshadowing.md", "# 伏笔表",
                          metadata={"items": []}, commit_message="mock 伏笔表")
        return outline


class _GraphSummarizer:
    def summarize(self, chapter, text, foreshadowing, **kwargs):
        from src.agents.schemas import SummaryOutput
        return SummaryOutput(summary=f"第{chapter}章摘要。", characters_present=[],
                             character_updates=[], foreshadow_ops=[])


def test_graph_path():
    from langgraph.types import Command

    from src.memory.embedder import ChromaDefaultEmbedder
    from src.memory.md_store import MdStore
    from src.memory.memory_manager import MemoryManager
    from src.memory.retriever import VectorIndex
    from src.orchestrator.graph import Pipeline, build_graph

    tmp = Path(tempfile.mkdtemp(prefix="novel-nego-"))
    try:
        store = MdStore(tmp / "novel", auto_git=False)
        index = VectorIndex(tmp / "chroma", "nego-test", ChromaDefaultEmbedder())
        writer = _GraphWriter()
        pipe = Pipeline(
            registry=None, store=store, memory=MemoryManager(store, index),
            architect=_GraphArchitect(store), writer=writer, editor=_GraphEditor(),
            summarizer=_GraphSummarizer(),
            gen_config=GenerationConfig(negotiation_enabled=True),
        )
        graph = build_graph(pipe, tmp / "ckpt.sqlite")
        config = {"configurable": {"thread_id": "nego"}, "recursion_limit": 100}

        result = graph.invoke({"novel_id": "nego-test", "brief": "测试",
                               "total_chapters": 2, "target_words": 300}, config)
        assert result["__interrupt__"][0].value["type"] == "outline_review"

        # ①⑤ 第 1 章：7 分 → 协商 revise → 重写（attempt=2）且指令为仲裁清单
        result = graph.invoke(Command(resume={"action": "approve"}), config)
        payload = result["__interrupt__"][0].value
        check(payload["type"] == "chapter_review" and payload["chapter"] == 1
              and payload["attempt"] == 2, "graph 第1章协商后重写送审 attempt=2")
        notes = writer.notes_by_chapter[1][1]
        check("定向修改清单" in notes and "动机独白" in notes and "比喻" not in notes,
              "graph 路径仲裁指令注入 revision_notes（waive 项剔除）")

        # ③⑤ 第 2 章：7 分 → 协商全 waive → 直接送人审（attempt=1）
        result = graph.invoke(Command(resume={"action": "approve"}), config)
        payload = result["__interrupt__"][0].value
        check(payload["type"] == "chapter_review" and payload["chapter"] == 2
              and payload["attempt"] == 1
              and len(writer.notes_by_chapter[2]) == 1,
              "graph 第2章全 waive 直接送人审 attempt=1")

        result = graph.invoke(Command(resume={"action": "approve"}), config)
        check(result.get("done") is True and "__interrupt__" not in result,
              "graph 全书完成正常终止")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> None:
    test_unit()
    test_scheduler_path()
    test_graph_path()
    print("negotiation-tests-ok | 23/23 passed")


if __name__ == "__main__":
    main()
