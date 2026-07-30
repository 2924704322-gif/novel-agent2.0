"""卷级并行调度（T2.2）单元测试：依赖分层 / 并行起草 / 状态合并。

全程用 Mock 三 Agent，不调用任何 API。
运行：conda run -n langchain1.2 python tests/test_scheduler.py
"""

from __future__ import annotations

import sys
import threading
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.agents.schemas import ReviewOutput
from src.memory.memory_manager import ChapterContext
from src.orchestrator import scheduler as sch


# ---------- 测试用大纲 ----------

def _outline_diamond() -> dict:
    """菱形依赖：v1 → (v2, v3) → v4。"""
    return {
        "book_title": "T",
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


# ---------- Mock Agents ----------

class _Result:
    def __init__(self, content):
        self.content = content
        self.provider_name = "mock"
        self.model = "mock-1"
        self.used_fallback = False


class _MockWriter:
    def __init__(self):
        self.calls = 0
        self._lock = threading.Lock()

    def write_chapter(self, ctx, revision_notes=None, previous_text=None):
        with self._lock:
            self.calls += 1
        tag = "改" if revision_notes else "初"
        return _Result(f"第{ctx.chapter}章正文({tag}稿)")


def _review(score: float) -> ReviewOutput:
    return ReviewOutput(consistency=score, plot=score, continuity=score,
                        prose=score, issues=[], comment="ok")


class _MockEditor:
    """按 (章节号 → 每次调用评分序列) 返回评分，模拟打回后改善。"""

    def __init__(self, score_map):
        self._map = score_map            # {chapter: [s1, s2, ...]}
        self._idx: dict[int, int] = {}
        self._lock = threading.Lock()

    def review_chapter(self, ctx, chapter_text, attempt):
        with self._lock:
            seq = self._map.get(ctx.chapter, [9.0])
            i = self._idx.get(ctx.chapter, 0)
            score = seq[min(i, len(seq) - 1)]
            self._idx[ctx.chapter] = i + 1
        return _review(score)


class _MockStore:
    def __init__(self):
        self.writes = []
        self._lock = threading.Lock()

    @staticmethod
    def chapter_rel_path(volume, chapter):
        return f"chapters/vol-{volume:02d}/ch-{chapter:03d}.md"

    def write(self, rel, content, metadata=None, commit_message=None):
        with self._lock:
            self.writes.append((rel, metadata.get("attempt") if metadata else None))


class _MockMemory:
    def retrieve_context(self, chapter, chapter_outline="", characters=None, **kwargs):
        # 接受 top_k / total_chapters / is_finale 等扩展参数（与真实签名保持向后兼容）
        return ChapterContext(chapter=chapter, outline=chapter_outline)


def _pipe(writer, editor, store, memory):
    return types.SimpleNamespace(writer=writer, editor=editor, store=store, memory=memory)


# ---------- 断言 ----------

def check(cond, label):
    if not cond:
        raise AssertionError(f"FAILED: {label}")
    print(f"  ok - {label}")


def main() -> None:
    out = _outline_diamond()

    # 1) 依赖分层：菱形 → [[1],[2,3],[4]]
    waves = sch.compute_waves(out)
    check(waves == [[1], [2, 3], [4]], f"compute_waves 菱形分层 == {waves}")

    # 2) 全独立 → 单波次全并行
    indep = {"volumes": [{"volume": v, "depends_on": [],
                          "chapters": [{"chapter": v, "title": "t", "outline": "o", "characters": []}]}
                         for v in (1, 2, 3)]}
    check(sch.compute_waves(indep) == [[1, 2, 3]], "compute_waves 全独立单波次")

    # 3) 环依赖 → ValueError
    cyc = {"volumes": [
        {"volume": 1, "depends_on": [2], "chapters": []},
        {"volume": 2, "depends_on": [1], "chapters": []}]}
    try:
        sch.compute_waves(cyc)
        raise AssertionError("环依赖未抛异常")
    except ValueError:
        print("  ok - compute_waves 环依赖抛 ValueError")

    # 4) chapters_of_volume 升序
    ch = sch.chapters_of_volume(out, 1)
    check([c["chapter"] for c in ch] == [1, 2], "chapters_of_volume 卷1章序 [1,2]")

    # 5) 一次通过：attempt=1 / verdict=pass
    store = _MockStore()
    pipe = _pipe(_MockWriter(), _MockEditor({1: [9.0]}), store, _MockMemory())
    ctx = ChapterContext(chapter=1, outline="o")
    rec = sch.draft_chapter(pipe, {"chapter": 1, "volume": 1, "title": "c1"}, ctx)
    check(rec["attempt"] == 1 and rec["verdict"] == "pass" and not rec["retry_exceeded"],
          "draft_chapter 一次通过 attempt=1/pass")

    # 6) 先局部打回后通过：7.0(partial) → 8.5(pass)，attempt=2
    pipe2 = _pipe(_MockWriter(), _MockEditor({2: [7.0, 8.5]}), _MockStore(), _MockMemory())
    rec2 = sch.draft_chapter(pipe2, {"chapter": 2, "volume": 1, "title": "c2"},
                             ChapterContext(chapter=2))
    check(rec2["attempt"] == 2 and rec2["verdict"] == "pass", "draft_chapter 局部重写后通过 attempt=2")

    # 7) 持续低分 → 局部重试超限强制送审：7.0×N，attempt=1+2、retry_exceeded
    pipe3 = _pipe(_MockWriter(), _MockEditor({3: [7.0]}), _MockStore(), _MockMemory())
    rec3 = sch.draft_chapter(pipe3, {"chapter": 3, "volume": 1, "title": "c3"},
                             ChapterContext(chapter=3))
    check(rec3["retry_exceeded"] and rec3["attempt"] == 1 + sch.MAX_PARTIAL_RETRIES,
          f"draft_chapter 局部重试超限 attempt={rec3['attempt']}/retry_exceeded")

    # 8) 并行起草一个波次（v2,v3 各一章）+ 状态合并按章节号升序
    store4 = _MockStore()
    pipe4 = _pipe(_MockWriter(), _MockEditor({3: [9.0], 4: [9.0]}), store4, _MockMemory())
    state = {"outline": out}
    wave_res = sch.parallel_draft_wave(pipe4, state, [2, 3], max_workers=2)
    check(set(wave_res.keys()) == {2, 3}, "parallel_draft_wave 覆盖卷 {2,3}")
    merged = sch.merge_draft_records(wave_res)
    check([r["chapter"] for r in merged] == [3, 4], "merge_draft_records 章节升序 [3,4]")

    # 9) schedule_all 结构
    plan = sch.schedule_all(out)
    check(len(plan) == 3 and plan[0]["volumes"] == [1]
          and plan[2]["chapters"] == {4: 1}, "schedule_all 波次结构")

    print("scheduler-tests-ok | 9/9 passed")


if __name__ == "__main__":
    main()
