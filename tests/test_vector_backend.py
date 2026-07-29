"""向量后端工厂与 Milvus 适配层单元测试（T3.2）。

不依赖运行中的 Milvus：
- 工厂按 type 选择 ChromaDB（真实构造）/ Milvus / 非法类型 Fail-Fast。
- type=milvus 且缺 host/port → ValueError。
- MilvusIndex 与 VectorIndex 公共接口一致（方法签名对齐，上层零改动切换）。
- 未安装 pymilvus 时构造 MilvusIndex 抛清晰 RuntimeError（惰性依赖降级）。
"""

import importlib
import inspect
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config.app_config import VectorStoreConfig
from src.memory.embedder import ChromaDefaultEmbedder
from src.memory.milvus_index import MilvusIndex
from src.memory.retriever import VectorIndex
from src.memory.vector_factory import build_vector_index

PUBLIC = ("upsert_document", "delete_document", "clear", "query", "get_corpus", "count")


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="novel-vec-"))
    try:
        embedder = ChromaDefaultEmbedder()

        # 1) type=chroma → 真实 VectorIndex
        vs = VectorStoreConfig(type="chroma", path=str(tmp / "chroma"))
        idx = build_vector_index(vs, "vec-test", embedder)
        assert isinstance(idx, VectorIndex), "chroma 工厂未返回 VectorIndex"
        assert idx.count() == 0

        # 2) type=milvus 缺 host/port → Fail-Fast
        try:
            build_vector_index(VectorStoreConfig(type="milvus"), "x", embedder)
            raise AssertionError("milvus 缺 host/port 未 Fail-Fast")
        except ValueError:
            pass

        # 3) 非法 type → Fail-Fast
        try:
            build_vector_index(VectorStoreConfig(type="weaviate"), "x", embedder)
            raise AssertionError("非法 type 未 Fail-Fast")
        except ValueError:
            pass

        # 4) 接口一致性：MilvusIndex 覆盖 VectorIndex 全部公共方法且签名一致
        for name in PUBLIC:
            assert hasattr(MilvusIndex, name), f"MilvusIndex 缺方法 {name}"
            vsig = inspect.signature(getattr(VectorIndex, name))
            msig = inspect.signature(getattr(MilvusIndex, name))
            assert list(vsig.parameters) == list(msig.parameters), \
                f"{name} 签名不一致: {vsig} vs {msig}"

        # 5) 未安装 pymilvus → 构造抛 RuntimeError（惰性依赖降级）
        if importlib.util.find_spec("pymilvus") is None:
            try:
                MilvusIndex("localhost", "19530", "x", embedder)
                raise AssertionError("缺 pymilvus 未抛 RuntimeError")
            except RuntimeError as e:
                assert "pymilvus" in str(e)

        print("vector-backend-ok")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
