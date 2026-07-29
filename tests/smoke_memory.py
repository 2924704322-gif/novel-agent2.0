"""临时冒烟测试：MD 存储 + 分块 + 向量索引 + 四维检索。"""

import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.memory.md_store import MdStore, slugify
from src.memory.retriever import VectorIndex, chunk_markdown
from src.memory.memory_manager import MemoryManager, kind_for_path
from src.memory.embedder import ChromaDefaultEmbedder

tmp = Path(tempfile.mkdtemp(prefix="novel-smoke-"))
try:
    # --- MdStore ---
    store = MdStore(tmp / "novel", auto_git=False)
    store.write(
        "settings/worldview/power-system.md",
        "# 力量体系\n\n灵气分九阶，每阶三层。突破需要天材地宝辅助。",
        metadata={"title": "力量体系"},
    )
    store.write(
        f"settings/characters/{slugify('林潇')}.md",
        "# 林潇\n\n主角，孤儿出身。",
        metadata={"title": "林潇", "level": "炼气三层", "location": "青云宗", "characters": ["林潇"]},
    )
    store.write(
        "summaries/ch-001.summary.md",
        "林潇入青云宗，获得神秘玉佩。",
        metadata={"chapter": 1, "volume": 1, "characters": ["林潇"]},
    )
    doc = store.read("settings/characters/林潇.md")
    assert doc.metadata["level"] == "炼气三层"
    assert kind_for_path(doc.doc_id) == "character"
    assert store.detect_changed() == [], store.detect_changed()

    # --- 分块 ---
    chunks = chunk_markdown("# A\n\n" + "内容段落。" * 200)
    assert all(len(c) <= 600 for c in chunks)

    # --- 向量索引 + 检索 ---
    embedder = ChromaDefaultEmbedder()
    index = VectorIndex(tmp / "chroma", "smoke-novel", embedder)
    mm = MemoryManager(store, index)
    n = mm.rebuild_index()
    assert n > 0, "索引应有向量块"

    ctx = mm.retrieve_context(2, "林潇尝试突破炼气四层", ["林潇", "无名者"])
    assert "林潇" in ctx.character_states
    assert "无名者" in ctx.character_states
    assert ctx.recent_summaries, "应读到第1章摘要"
    assert ctx.worldview_rules, "应召回世界观规则"

    # --- 回写 ---
    mm.writeback_chapter(
        2, 1,
        "林潇突破炼气四层，玉佩异动。",
        {"林潇": {"level": "炼气四层"}},
        [{"action": "plant", "desc": "玉佩来历", "resolve_ch": 10}],
    )
    assert store.read("settings/characters/林潇.md").metadata["level"] == "炼气四层"
    stats = mm.foreshadowing_stats()
    assert stats["total"] == 1 and stats["resolved"] == 0
    print("memory-layer-ok | chunks:", index.count())
finally:
    shutil.rmtree(tmp, ignore_errors=True)
