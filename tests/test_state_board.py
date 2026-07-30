"""实体状态板单元测试（v2.0 P1）：追加/去重/防泄露过滤/回写串联。

覆盖 memory_manager 中确定性逻辑，不依赖真实 LLM：
- apply_state_ops 首次写入自动建表、追加硬事实、entity+fact 去重、空操作不落盘
- retrieve_context 只注入 chapter < 当前章的事实（防并行波次内未来事实泄露）
- writeback_chapter 透传 state_ops 到状态板
"""

import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.memory.md_store import MdStore
from src.memory.retriever import VectorIndex
from src.memory.memory_manager import MemoryManager, STATE_BOARD_REL
from src.memory.embedder import ChromaDefaultEmbedder


def _mk_manager(tmp: Path) -> tuple[MemoryManager, MdStore]:
    store = MdStore(tmp / "novel", auto_git=False)
    embedder = ChromaDefaultEmbedder()
    index = VectorIndex(tmp / "chroma", "sb-test", embedder)
    return MemoryManager(store, index), store


def _items(store: MdStore) -> list[dict]:
    return store.read(STATE_BOARD_REL).metadata.get("items", [])


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="novel-sb-"))
    try:
        mm, store = _mk_manager(tmp)

        # 1) 首次 apply 自动建表并追加
        mm.apply_state_ops(3, [
            {"entity": "老鬼", "fact": "被李正逮捕，关押于第九处"},
            {"entity": "时间线", "fact": "海城异能管制条例正式生效"},
        ])
        items = _items(store)
        assert len(items) == 2, f"首次追加失败: {items}"
        assert items[0]["chapter"] == 3, f"chapter 未记录: {items[0]}"

        # 2) 去重：同 entity+fact 再次 apply 应跳过（且不产生新落盘）
        mm.apply_state_ops(5, [{"entity": "老鬼", "fact": "被李正逮捕，关押于第九处"}])
        assert len(_items(store)) == 2, "entity+fact 去重失效"

        # 3) 状态演进以新条目记录（同 entity 不同 fact）
        mm.apply_state_ops(6, [{"entity": "老鬼", "fact": "从第九处越狱，下落不明"}])
        assert len(_items(store)) == 3, "状态演进条目未追加"

        # 4) 空/非法操作不落盘
        mm.apply_state_ops(7, [{"entity": "", "fact": "无实体"}, {"entity": "某人", "fact": ""}])
        assert len(_items(store)) == 3, "非法条目未被过滤"

        # 5) retrieve_context 防泄露过滤：第 4 章上下文只见 chapter<4 的事实
        ctx = mm.retrieve_context(4, "过渡章", [], total_chapters=20)
        facts = {i["fact"] for i in ctx.state_board}
        assert "被李正逮捕，关押于第九处" in facts, f"既有事实未注入: {facts}"
        assert "从第九处越狱，下落不明" not in facts, f"未来事实泄露: {facts}"

        # 6) 第 9 章上下文可见全部 3 条
        ctx2 = mm.retrieve_context(9, "后续章", [], total_chapters=20)
        assert len(ctx2.state_board) == 3, f"全量注入失败: {ctx2.state_board}"

        # 7) writeback_chapter 透传 state_ops
        mm.writeback_chapter(8, 1, "第8章摘要", {}, [], total_chapters=20,
                             state_ops=[{"entity": "苏晴", "fact": "身份揭露为第九处卧底"}])
        assert any(i["entity"] == "苏晴" for i in _items(store)), "writeback 未透传 state_ops"

        print("state-board-logic-ok")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
