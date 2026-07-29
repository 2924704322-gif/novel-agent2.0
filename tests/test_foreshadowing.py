"""伏笔机制单元测试（T2.5 修复）：埋设过滤 / 回收合法性校验 / 完本收尾扫描。

覆盖 memory_manager 中确定性逻辑，不依赖真实 LLM：
- retrieve_context 只暴露 planted_ch<=当前章的已埋设伏笔（止住提前误回收）
- retrieve_context 完结章把全部已埋设 open 伏笔纳入 due（强制收尾）
- _apply_foreshadow_ops 去重 / resolve 合法性 / resolve_ch 钳制 / 末章拒种
"""

import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.memory.md_store import MdStore
from src.memory.retriever import VectorIndex
from src.memory.memory_manager import MemoryManager
from src.memory.embedder import ChromaDefaultEmbedder

FS_REL = "settings/foreshadowing.md"


def _mk_manager(tmp: Path) -> tuple[MemoryManager, MdStore]:
    store = MdStore(tmp / "novel", auto_git=False)
    embedder = ChromaDefaultEmbedder()
    index = VectorIndex(tmp / "chroma", "fs-test", embedder)
    return MemoryManager(store, index), store


def _seed_foreshadowing(store: MdStore, items: list[dict]) -> None:
    store.write(FS_REL, "# 伏笔表\n\n结构化条目见 frontmatter items。", metadata={"items": items})


def _items(store: MdStore) -> list[dict]:
    return store.read(FS_REL).metadata.get("items", [])


def _by_id(store: MdStore, fid: str) -> dict:
    return next(i for i in _items(store) if i.get("id") == fid)


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="novel-fs-"))
    try:
        mm, store = _mk_manager(tmp)
        # f_future 计划第 10 章埋设，f_now 第 2 章已埋设
        _seed_foreshadowing(store, [
            {"id": "f_now", "desc": "已埋设悬念", "planted_ch": 2, "resolve_ch": 8, "status": "open"},
            {"id": "f_future", "desc": "未来悬念", "planted_ch": 10, "resolve_ch": 15, "status": "open"},
        ])
        mm.index_document(FS_REL)

        # 1) 第 5 章检索：只应看到 f_now，f_future(planted_ch=10) 被过滤
        ctx = mm.retrieve_context(5, "过渡章", [], total_chapters=20)
        ids = {i["id"] for i in ctx.unresolved_foreshadowing}
        assert ids == {"f_now"}, f"planted_ch 过滤失效: {ids}"

        # 2) 完结章(is_finale)：全部已埋设 open 进入 due 强制回收
        ctx2 = mm.retrieve_context(20, "大结局", [], total_chapters=20, is_finale=True)
        due_ids = {i["id"] for i in ctx2.due_foreshadowing}
        assert "f_now" in due_ids, f"完本收尾未纳入 f_now: {due_ids}"

        # 3) 非法回收：resolve 一个 planted_ch>当前章 的伏笔应被拒绝（防脏数据）
        mm.writeback_chapter(3, 1, "第3章摘要", {},
                             [{"action": "resolve", "id": "f_future"}], total_chapters=20)
        assert _by_id(store, "f_future")["status"] == "open", "planted_ch>章 的非法回收未被拒绝"

        # 4) 合法回收：resolve f_now（planted_ch=2<=3），设置 resolved_ch=3
        mm.writeback_chapter(3, 1, "第3章摘要", {},
                             [{"action": "resolve", "id": "f_now"}], total_chapters=20)
        it = _by_id(store, "f_now")
        assert it["status"] == "resolved" and it["resolved_ch"] == 3, f"合法回收失败: {it}"

        # 5) 去重：plant 一个 desc 已存在的伏笔应跳过
        before = len(_items(store))
        mm.writeback_chapter(4, 1, "第4章摘要", {},
                             [{"action": "plant", "desc": "未来悬念", "resolve_ch": 12}],
                             total_chapters=20)
        assert len(_items(store)) == before, "重复 desc 未去重"

        # 6) resolve_ch 钳制：plant 时 resolve_ch 超过总章数 -> 钳到总章数
        mm.writeback_chapter(5, 1, "第5章摘要", {},
                             [{"action": "plant", "desc": "新坑A", "resolve_ch": 99}],
                             total_chapters=20)
        newa = next(i for i in _items(store) if i.get("desc") == "新坑A")
        assert newa["resolve_ch"] == 20, f"resolve_ch 未钳制: {newa}"

        # 7) 末章窗口拒种：第 20 章（total=20）plant 新伏笔应被拒绝
        before2 = len(_items(store))
        mm.writeback_chapter(20, 1, "结局摘要", {},
                             [{"action": "plant", "desc": "结局新坑", "resolve_ch": 25}],
                             total_chapters=20)
        assert len(_items(store)) == before2, "末章窗口未拒绝新种伏笔"

        print("foreshadowing-logic-ok")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
