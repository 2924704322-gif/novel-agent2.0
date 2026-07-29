"""M2 检索增强测试：混合检索（向量+BM25 RRF 融合）、时间衰减、伏笔主动召回。

运行：conda run -n langchain1.2 python tests/test_hybrid.py
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

PASSED = 0


def check(name: str, fn) -> None:
    global PASSED
    fn()
    PASSED += 1
    print(f"  ok - {name}")


def _build_memory(tmp: Path):
    from src.memory.embedder import ChromaDefaultEmbedder
    from src.memory.md_store import MdStore
    from src.memory.memory_manager import MemoryManager
    from src.memory.retriever import VectorIndex

    store = MdStore(tmp / "novel", auto_git=False)
    index = VectorIndex(tmp / "chroma", "hybrid-test", ChromaDefaultEmbedder())
    return store, MemoryManager(store, index)


def t_bm25_tokenize():
    from src.memory.hybrid import _tokenize

    toks = _tokenize("林风在青云村修炼灵气")
    assert any("灵" in t or "林风" in t or "青云" in t for t in toks), toks


def t_hybrid_recall():
    """写入若干摘要，混合检索应召回与 query 主题最相关的块。"""
    tmp = Path(tempfile.mkdtemp(prefix="hybrid-"))
    try:
        store, memory = _build_memory(tmp)
        summaries = {
            1: "林风在青云村意外获得祖传玉佩，觉醒灵气，踏入修炼之路。",
            2: "林风前往灵剑宗参加入门考核，凭借玉佩异动通过测试。",
            3: "宗门大比在即，林风与同门切磋，展现剑法天赋。",
            4: "林风深入后山秘境，遭遇妖兽，玉佩再次显现神秘力量。",
        }
        for ch, text in summaries.items():
            rel = store.summary_rel_path(ch)
            store.write(rel, text, metadata={"chapter": ch, "volume": 1})
        memory.rebuild_index()

        # 查询"玉佩神秘力量" → 应召回第 1/4 章（玉佩相关）
        hits = memory.hybrid.query(
            "祖传玉佩的神秘力量", top_k=3, kind="summary", current_chapter=5
        )
        assert hits, "混合检索应有结果"
        chapters = {h.metadata.get("chapter") for h in hits}
        assert chapters & {1, 4}, f"应召回玉佩相关章节，实际={chapters}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def t_time_decay():
    """时间衰减：内容相近时，距当前章更近的块得分更高（排序更靠前）。"""
    tmp = Path(tempfile.mkdtemp(prefix="decay-"))
    try:
        store, memory = _build_memory(tmp)
        # 两章内容高度相似，仅章节号不同
        base = "林风在秘境中修炼剑法，感悟灵气流转之道。"
        store.write(store.summary_rel_path(1), base, metadata={"chapter": 1, "volume": 1})
        store.write(store.summary_rel_path(9), base + "剑意渐成。", metadata={"chapter": 9, "volume": 1})
        memory.rebuild_index()

        hits = memory.hybrid.query(
            "林风修炼剑法感悟灵气", top_k=2, kind="summary", current_chapter=10
        )
        chs = [h.metadata.get("chapter") for h in hits]
        assert chs and chs[0] == 9, f"距当前章更近的第9章应排首位，实际={chs}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def t_due_foreshadowing():
    """伏笔主动召回：到达预期回收章窗口内的伏笔应进入 due_foreshadowing。"""
    tmp = Path(tempfile.mkdtemp(prefix="fs-"))
    try:
        store, memory = _build_memory(tmp)
        store.write(
            "settings/foreshadowing.md",
            "# 伏笔表",
            metadata={
                "items": [
                    {"id": "f001", "desc": "玉佩秘密", "planted_ch": 1, "resolve_ch": 10, "status": "open"},
                    {"id": "f002", "desc": "身世之谜", "planted_ch": 2, "resolve_ch": 3, "status": "open"},
                    {"id": "f003", "desc": "已回收线索", "planted_ch": 1, "resolve_ch": 4, "status": "resolved"},
                ]
            },
        )
        memory.rebuild_index()

        # 第 9 章：f002(resolve_ch=3,已超期) 与... f001(resolve_ch=10, 距=1≤2) 应临期
        ctx = memory.retrieve_context(chapter=9, chapter_outline="决战", characters=[])
        unresolved_ids = {i["id"] for i in ctx.unresolved_foreshadowing}
        due_ids = {i["id"] for i in ctx.due_foreshadowing}
        assert unresolved_ids == {"f001", "f002"}, unresolved_ids
        assert "f001" in due_ids and "f002" in due_ids, f"临期/超期伏笔={due_ids}"
        assert "f003" not in unresolved_ids  # 已回收不再提醒

        # 第 5 章：f001(resolve_ch=10,距=5>2) 不临期
        ctx2 = memory.retrieve_context(chapter=5, chapter_outline="过渡", characters=[])
        due2 = {i["id"] for i in ctx2.due_foreshadowing}
        assert "f001" not in due2 and "f002" in due2, f"第5章临期={due2}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    tests = [
        ("BM25 中文分词", t_bm25_tokenize),
        ("混合检索召回相关章节", t_hybrid_recall),
        ("时间衰减重排", t_time_decay),
        ("伏笔主动召回（临期/超期）", t_due_foreshadowing),
    ]
    for name, fn in tests:
        check(name, fn)
    print(f"\nhybrid-tests-ok | {PASSED}/{len(tests)} passed")
