"""P2 Milvus 端到端冒烟：对真实 Milvus 服务做 upsert→query→filter→clear 往返。

依赖外部环境，默认优雅跳过（对齐 tests/live_provider_switch.py 的 Ollama 场景）：
- 前置未满足（pymilvus 未安装 或 Milvus 端口不可达）时打印接入方案并以退出码 0 跳过；
- 满足时用零依赖 ChromaDefaultEmbedder（无需 EMBEDDING_API_KEY）走真实 MilvusIndex
  往返，验证 prod 档向量后端与 dev 档 Chroma 行为一致（同接口、同过滤语义）。

运行：conda run -n langchain1.2 --no-capture-output python tests/live_milvus_e2e.py

前置（可选）：
  1) pip install pymilvus
  2) 启动 Milvus（standalone / docker，默认监听 localhost:19530）
  3) 可用 MILVUS_HOST / MILVUS_PORT 覆盖端点
"""

from __future__ import annotations

import importlib.util
import os
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from src.memory.embedder import ChromaDefaultEmbedder  # noqa: E402
from src.memory.md_store import MdDocument  # noqa: E402

MILVUS_HOST = os.environ.get("MILVUS_HOST", "localhost")
MILVUS_PORT = os.environ.get("MILVUS_PORT", "19530")


def _reachable(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _doc(rel_path: str, content: str, *, chapter: int = 0, title: str = "",
         characters: list[str] | None = None) -> MdDocument:
    meta = {"_rel_path": rel_path, "chapter": chapter, "title": title,
            "characters": characters or []}
    return MdDocument(Path(rel_path), meta, content)


def _skip(reason: str) -> None:
    print(
        f"[milvus-e2e] 跳过：{reason}\n"
        f"    接入方案：pip install pymilvus → 启动 Milvus（默认 {MILVUS_HOST}:{MILVUS_PORT}）\n"
        f"    → 重跑本脚本（可用 MILVUS_HOST/MILVUS_PORT 覆盖端点）。\n"
        f"    详见 docs/DEPLOYMENT.md「Milvus 端到端 / 并行压测（P2）」。",
        flush=True,
    )
    print("milvus-e2e-skipped | 依赖外部环境未满足", flush=True)


def main() -> None:
    if importlib.util.find_spec("pymilvus") is None:
        _skip("未安装 pymilvus")
        return
    if not _reachable(MILVUS_HOST, int(MILVUS_PORT)):
        _skip(f"Milvus 不可达（{MILVUS_HOST}:{MILVUS_PORT}）")
        return

    from src.memory.milvus_index import MilvusIndex

    embedder = ChromaDefaultEmbedder()
    idx = MilvusIndex(MILVUS_HOST, MILVUS_PORT, "p2-milvus-e2e", embedder)

    print(f"[milvus-e2e] 连接 {MILVUS_HOST}:{MILVUS_PORT}，清空后写入 ...", flush=True)
    idx.clear()
    assert idx.count() == 0, "clear 后 count 应为 0"

    n1 = idx.upsert_document(
        _doc("settings/worldview/rules.md", "灵气复苏的世界，禁止对凡人动用术法。",
             title="世界规则"),
        kind="worldview",
    )
    n2 = idx.upsert_document(
        _doc("chapters/vol-01/ch-001.md", "少年林风在后山拾得残破功法，踏上修行之路。",
             chapter=1, title="第一章", characters=["林风"]),
        kind="chapter",
    )
    assert n1 > 0 and n2 > 0, "upsert 应返回正的分块数"
    assert idx.count() == n1 + n2, f"count 应为 {n1 + n2}，实际 {idx.count()}"

    hits = idx.query("林风得到功法", top_k=3)
    assert hits and any("林风" in h.text for h in hits), "向量检索未召回相关块"

    # 过滤语义：max_chapter=0 应排除第 1 章内容，仅保留设定
    filtered = idx.query("术法规则", top_k=3, max_chapter=0)
    assert all(h.metadata.get("chapter", 0) == 0 for h in filtered), \
        "max_chapter 过滤未生效"

    corpus = idx.get_corpus()
    assert len(corpus) == n1 + n2, "get_corpus 数量与写入不符"

    idx.clear()
    assert idx.count() == 0, "收尾 clear 后 count 应为 0"

    print(
        f"[milvus-e2e] 往返成功：写入 {n1 + n2} 块，检索/过滤/导出/清空全通过。",
        flush=True,
    )
    print("milvus-e2e-ok | 真实 Milvus 端到端往返通过", flush=True)


if __name__ == "__main__":
    main()
