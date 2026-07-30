"""卷级并行主流程驱动器（parallel_runner）单元测试。

覆盖：大纲复用/生成+人审循环、波次执行、断点续跑跳过、人工打回重稿、
定稿回写、总线事件发布、跨卷一致性审查（R2）触发与幂等跳过。
全程 Mock 三 Agent 与存储，不调用任何 API。
运行：conda run -n langchain1.2 python tests/test_parallel_runner.py
"""

from __future__ import annotations

import sys
import threading
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.agents.schemas import CrossVolumeReviewOutput, ReviewOutput, SummaryOutput
from src.orchestrator import parallel_runner as pr
from src.skills.memory_bus import (
    EVENT_CHAPTER_COMMITTED,
    EVENT_OUTLINE_APPROVED,
)


# ---------- 测试用大纲 ----------

def _outline_diamond() -> dict:
    """菱形依赖：v1 → (v2, v3) → v4，共 5 章。"""
    return {
        "book_title": "T",
        "theme": "测试",
        "volumes": [
            {"volume": 1, "title": "起", "depends_on": [],
             "chapters": [{"chapter": 1, "title": "c1", "outline": "o", "characters": []},
                          {"chapter": 2, "title": "c2", "outline": "o", "characters": []}]},
            {"volume": 2, "title": "承A", "depends_on": [1],
             "chapters": [{"chapter": 3, "title": "c3", "outline": "o", "characters": []}]},
            {"volume": 3, "title": "承B", "depends_on": [1],
             "chapters": [{"chapter": 4, "title": "c4", "outline": "o", "characters": []}]},
            {"volume": 4, "title": "合", "depends_on": [2, 3],
             "chapters": [{"chapter": 5, "title": "c5", "outline": "o", "characters": []}]},
        ],
    }


# ---------- Mock 依赖 ----------

class _Doc:
    def __init__(self, content: str, metadata: dict):
        self.content = content
        self.metadata = metadata


class _MockStore:
    """内存版 MdStore：满足 parallel_runner/finalize 用到的接口子集。"""

    def __init__(self):
        self.docs: dict[str, _Doc] = {}
        self._lock = threading.Lock()

    @staticmethod
    def chapter_rel_path(volume, chapter):
        return f"chapters/vol-{volume:02d}/ch-{chapter:03d}.md"

    @staticmethod
    def summary_rel_path(chapter):
        return f"summaries/ch-{chapter:03d}.md"

    def exists(self, rel):
        return rel in self.docs

    def read(self, rel):
        return self.docs[rel]

    def write(self, rel, content, metadata=None, commit_message=None):
        with self._lock:
            self.docs[rel] = _Doc(content, dict(metadata or {}))

    def update_metadata(self, rel, patch, commit_message=None):
        with self._lock:
            self.docs[rel].metadata.update(patch)

    def list_chapters(self):
        return [d for r, d in sorted(self.docs.items()) if r.startswith("chapters/")]

    def iter_documents(self, subdir=""):
        for rel, doc in sorted(self.docs.items()):
            if rel.startswith(subdir):
                yield doc


class _MockMemory:
    def __init__(self, store):
        self._store = store
        self.rebuilds = 0
        self.syncs = 0
        self.writebacks: list[int] = []

    def retrieve_context(self, chapter, chapter_outline="", characters=None, **kwargs):
        from src.memory.memory_manager import ChapterContext
        return ChapterContext(chapter=chapter, outline=chapter_outline)

    def rebuild_index(self):
        self.rebuilds += 1
        return 0

    def sync_changed(self):
        self.syncs += 1
        return 0

    def writeback_chapter(self, chapter, volume, summary_content,
                          character_updates, foreshadow_ops, total_chapters,
                          state_ops=None):
        self.writebacks.append(chapter)
        self._store.write(self._store.summary_rel_path(chapter), summary_content,
                          metadata={"chapter": chapter})


class _Result:
    def __init__(self, content):
        self.content = content
        self.provider_name = "mock"
        self.model = "mock-1"
        self.used_fallback = False


class _MockWriter:
    def __init__(self):
        self.calls = 0
        self.revision_notes: list[str] = []
        self._lock = threading.Lock()

    def write_chapter(self, ctx, revision_notes=None, previous_text=None):
        with self._lock:
            self.calls += 1
            if revision_notes:
                self.revision_notes.append(revision_notes)
        return _Result(f"第{ctx.chapter}章正文")


class _MockEditor:
    def __init__(self, store, cross_consistent=True):
        self._store = store
        self._consistent = cross_consistent
        self.cross_calls: list[tuple[int, list[int]]] = []
        self._lock = threading.Lock()

    def review_chapter(self, ctx, chapter_text, attempt):
        return ReviewOutput(consistency=9, plot=9, continuity=9, prose=9,
                            issues=[], comment="ok")

    def cross_volume_review(self, wave, volume_summaries, outline_digest,
                            worldview_rules):
        with self._lock:
            self.cross_calls.append((wave, sorted(volume_summaries)))
        # 与真实 Editor 一致：报告落盘（供断点续跑幂等跳过）
        self._store.write(f"reviews/cross-vol-wave-{wave:02d}.review.md", "report",
                          metadata={"wave": wave})
        return CrossVolumeReviewOutput(consistent=self._consistent, issues=[],
                                       comment="mock")


class _MockSummarizer:
    def summarize(self, chapter, chapter_text, unresolved_foreshadowing,
                  total_chapters=0, is_finale=False, state_board=None):
        return SummaryOutput(summary=f"摘要{chapter}", characters_present=["主角"],
                             character_updates=[], foreshadow_ops=[])


class _MockArchitect:
    def __init__(self, store, outline: dict):
        self._store = store
        self._outline = outline
        self.calls = 0
        self.briefs: list[str] = []

    def generate_settings(self, brief, total_chapters):
        self.calls += 1
        self.briefs.append(brief)
        # 与真实 Architect 一致：大纲落盘（frontmatter 含 volumes）
        self._store.write(pr.OUTLINE_REL, "outline",
                          metadata={"title": self._outline["book_title"],
                                    "theme": self._outline["theme"],
                                    "volumes": self._outline["volumes"]})
        outline = self._outline

        class _Out:
            def model_dump(self):
                return dict(outline)
        return _Out()


class _MockBus:
    def __init__(self):
        self.events: list[tuple[str, dict]] = []
        self._lock = threading.Lock()

    def publish(self, event, payload):
        with self._lock:
            self.events.append((event, payload))


def _pipe(store, outline, cross_consistent=True):
    memory = _MockMemory(store)
    return types.SimpleNamespace(
        store=store,
        memory=memory,
        writer=_MockWriter(),
        editor=_MockEditor(store, cross_consistent=cross_consistent),
        summarizer=_MockSummarizer(),
        architect=_MockArchitect(store, outline),
        bus=_MockBus(),
        skills=None,
    )


def check(cond, label):
    if not cond:
        raise AssertionError(f"FAILED: {label}")
    print(f"  ok - {label}")


# ---------- 人审回调工厂 ----------

def _outline_cb_reject_once():
    """大纲第一次打回、第二次通过。"""
    state = {"n": 0}

    def cb(payload):
        state["n"] += 1
        if state["n"] == 1:
            return {"action": "reject", "feedback": "结构再紧凑些"}
        return {"action": "approve"}
    return cb


def _approve_all(payload):
    return {"action": "approve"}


def _reject_chapter_once(target_chapter: int):
    """指定章节打回一次后通过，其余章节直接通过。"""
    hit = {"done": False}

    def cb(payload):
        if payload["chapter"] == target_chapter and not hit["done"]:
            hit["done"] = True
            return {"action": "reject", "feedback": "补充动机描写"}
        return {"action": "approve"}
    return cb


# ---------- 场景 ----------

def scenario_full_run():
    """从零跑完菱形大纲：大纲打回一次→通过，5 章全通过，3 波次。"""
    outline = _outline_diamond()
    store = _MockStore()
    store.write("settings/worldview/rules.md", "灵气复苏，禁止杀戮平民。",
                metadata={"title": "规则"})
    pipe = _pipe(store, outline)

    result = pr.run_parallel(
        pipe, novel_id="t", brief="测试题材", total_chapters=5,
        outline_cb=_outline_cb_reject_once(), review_cb=_approve_all,
        max_workers=2,
    )
    check(result == {"chapters_done": 5, "waves": 3}, f"run_parallel 结果 == {result}")
    check(pipe.architect.calls == 2, "大纲打回一次后重生成（architect 调 2 次）")
    # 大纲通过事件 + 每章 committed 事件
    approved_evt = [e for e in pipe.bus.events if e[0] == EVENT_OUTLINE_APPROVED]
    committed = [e for e in pipe.bus.events if e[0] == EVENT_CHAPTER_COMMITTED]
    check(len(approved_evt) == 1, "发布 1 次 EVENT_OUTLINE_APPROVED")
    check(len(committed) == 5, "发布 5 次 EVENT_CHAPTER_COMMITTED")
    check(sorted(pipe.memory.writebacks) == [1, 2, 3, 4, 5], "5 章均触发记忆回写")
    # 5 章 frontmatter 终态 approved + first_review_passed
    approved_meta = [d for d in store.list_chapters()
                     if d.metadata.get("status") == "approved"]
    check(len(approved_meta) == 5, "5 章 frontmatter status=approved")
    check(all(d.metadata.get("first_review_passed") for d in approved_meta),
          "全部一次通过 first_review_passed=True")
    # 跨卷审查：仅波次2（卷2、3）触发一次
    check(pipe.editor.cross_calls == [(2, [2, 3])], "跨卷审查仅波次2触发(卷2,3)")
    return outline


def scenario_resume_skip(outline):
    """已有大纲 + 已通过章节：复用大纲、跳过已通过章、幂等跳过跨卷报告。"""
    store = _MockStore()
    store.write("settings/worldview/rules.md", "规则", metadata={"title": "r"})
    # 预置大纲（frontmatter 含 volumes）
    store.write(pr.OUTLINE_REL, "outline",
                metadata={"title": outline["book_title"], "theme": outline["theme"],
                          "volumes": outline["volumes"]})
    # 预置第 1、2 章为 approved（卷1 已完成）
    for ch in (1, 2):
        store.write(store.chapter_rel_path(1, ch), "old",
                    metadata={"chapter": ch, "volume": 1, "status": "approved",
                              "first_review_passed": True})
    # 预置波次2 跨卷报告（应被幂等跳过）
    store.write("reviews/cross-vol-wave-02.review.md", "old", metadata={"wave": 2})
    pipe = _pipe(store, outline)

    result = pr.run_parallel(
        pipe, novel_id="t", brief="", total_chapters=5,
        outline_cb=_approve_all, review_cb=_approve_all, max_workers=2,
    )
    check(pipe.architect.calls == 0, "既有大纲复用（architect 未调用）")
    check(sorted(pipe.memory.writebacks) == [3, 4, 5], "仅起草未通过的 3、4、5 章")
    check(result["chapters_done"] == 5, "断点续跑最终完成 5 章")
    # 波次2 报告已存在 → cross_volume_review 不再调用
    check(pipe.editor.cross_calls == [], "既有跨卷报告被幂等跳过")


def scenario_reject_revise(outline):
    """章节人工打回一次：触发携人工意见重稿，最终通过并定稿。"""
    store = _MockStore()
    store.write("settings/worldview/rules.md", "规则", metadata={"title": "r"})
    pipe = _pipe(store, outline)

    result = pr.run_parallel(
        pipe, novel_id="t", brief="题材", total_chapters=5,
        outline_cb=_approve_all, review_cb=_reject_chapter_once(3), max_workers=2,
    )
    check(result["chapters_done"] == 5, "打回重稿后仍完成 5 章")
    check(any("人工审阅打回意见" in n for n in pipe.writer.revision_notes),
          "打回后 writer 收到人工意见重稿")
    # 第 3 章被打回：first_review_passed 应为 False
    ch3 = store.read(store.chapter_rel_path(2, 3))
    check(ch3.metadata.get("first_review_passed") is False,
          "打回章 first_review_passed=False")


def main() -> None:
    outline = scenario_full_run()
    scenario_resume_skip(outline)
    scenario_reject_revise(outline)
    print("parallel-runner-tests-ok | 3 scenarios passed")


if __name__ == "__main__":
    main()
