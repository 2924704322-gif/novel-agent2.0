"""ChromaDB → Milvus 向量迁移脚本（M3 / T3.2）。

把 dev 档已建好的 ChromaDB 集合（含向量、文本、元数据）整体搬迁到 prod 档 Milvus，
**不重新嵌入**（保真且零 API 成本）。集合命名规则与两个后端各自约定保持一致。

前置：pip install pymilvus，且 Milvus 服务可达。

用法：
  conda run -n langchain1.2 --no-capture-output python scripts/migrate_chroma_to_milvus.py \
      --novel-id full-30b \
      --chroma-path data/runtime/chroma \
      --milvus-uri http://localhost:19530
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

_META_FIELDS = ("rel_path", "kind", "chapter", "characters", "title")


def _chroma_name(novel_id: str) -> str:
    return "novel-" + hashlib.sha1(novel_id.encode("utf-8")).hexdigest()[:12]


def _milvus_name(novel_id: str) -> str:
    return "novel_" + hashlib.sha1(novel_id.encode("utf-8")).hexdigest()[:16]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--novel-id", required=True)
    parser.add_argument("--chroma-path", default="data/runtime/chroma")
    parser.add_argument("--milvus-uri", default="http://localhost:19530")
    parser.add_argument("--batch", type=int, default=256)
    args = parser.parse_args()

    import chromadb
    try:
        from pymilvus import MilvusClient
    except ImportError as e:
        raise SystemExit("需要 pip install pymilvus") from e

    # 1) 从 Chroma 读出全部块（含向量）
    client = chromadb.PersistentClient(path=args.chroma_path)
    col = client.get_collection(_chroma_name(args.novel_id))
    data = col.get(include=["documents", "metadatas", "embeddings"])
    ids = data["ids"]
    docs = data["documents"]
    metas = data["metadatas"]
    embs = data["embeddings"]
    if not ids:
        print("[migrate] Chroma 集合为空，无需迁移", flush=True)
        return
    dim = len(embs[0])
    print(f"[migrate] 读取 {len(ids)} 块，向量维度 {dim}", flush=True)

    # 2) 目标 Milvus 集合（重建）
    mc = MilvusClient(uri=args.milvus_uri)
    name = _milvus_name(args.novel_id)
    if mc.has_collection(name):
        mc.drop_collection(name)
    mc.create_collection(
        collection_name=name,
        dimension=dim,
        metric_type="COSINE",
        auto_id=False,
        id_type="string",
        max_length=512,
        primary_field_name="id",
        vector_field_name="vector",
        enable_dynamic_field=True,
        consistency_level="Strong",  # 与 MilvusIndex 建集对齐：迁移后立即可验证
    )

    # 3) 分批插入（保留原始向量与元数据）
    total = 0
    for start in range(0, len(ids), args.batch):
        rows = []
        for i in range(start, min(start + args.batch, len(ids))):
            meta = metas[i] or {}
            row = {"id": ids[i], "vector": list(map(float, embs[i])),
                   "text": docs[i] or ""}
            for f in _META_FIELDS:
                if f in meta:
                    row[f] = meta[f]
            rows.append(row)
        mc.insert(collection_name=name, data=rows)
        total += len(rows)
        print(f"[migrate] 已插入 {total}/{len(ids)}", flush=True)

    print(f"[migrate] 完成：{total} 块 → Milvus 集合 {name}", flush=True)
    print("migrate-chroma-to-milvus-ok", flush=True)


if __name__ == "__main__":
    main()
