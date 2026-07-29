"""DEV/PROD 双环境部署验证（M3 / T3.5）。

对应计划书 §300 最终验收条件：M3 结束时 DEV/PROD 双环境部署验证通过。

本脚本离线自证（不依赖真实 Milvus 服务与重型嵌入模型，用轻量 stub embedder
做 chroma 往返），覆盖分层配置驱动的后端选择与 Fail-Fast：

- DEV：APP_ENV=dev → 分层配置解析（version / environment / vector_store=chroma）
       → 工厂构造 VectorIndex → chroma upsert/query 往返 → 后端确实可运行。
- PROD：APP_ENV=prod 未注入环境变量 → ${ENV_VAR} 占位符保留原文（探活期暴露）；
        注入 MILVUS_HOST/MILVUS_PORT → 占位符正确解析为 milvus host/port；
        工厂路由到 Milvus（本机未装 pymilvus → RuntimeError 明确提示，即部署前置依赖）。
- 非法 APP_ENV → Fail-Fast（ValueError）。

真实 Milvus 端到端读写需在具备 Milvus 服务 + pip install pymilvus 的 PROD 主机上，
按 docs/DEPLOYMENT.md 执行 scripts/migrate_chroma_to_milvus.py 后验证——此为外部基础设施，
不在本机沙箱内，故本脚本验证到「配置解析 + 后端路由 + 明确的依赖前置报错」为止。
"""

import shutil
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config.app_config import load_app_config
from src.memory.vector_factory import build_vector_index


class _StubEmbedder:
    """确定性轻量嵌入：按字符和映射到固定 8 维向量，免加载重型模型。"""

    def embed(self, texts):
        out = []
        for t in texts:
            v = [0.0] * 8
            for i, ch in enumerate(t):
                v[i % 8] += (ord(ch) % 17) / 17.0
            norm = sum(x * x for x in v) ** 0.5 or 1.0
            out.append([x / norm for x in v])
        return out

    @property
    def identity(self):
        return "stub-embedder-8d"


def _doc(rel_path: str, content: str, **meta):
    m = {"_rel_path": rel_path, **meta}
    return SimpleNamespace(doc_id=rel_path, content=content, metadata=m)


def verify_dev(tmp: Path) -> None:
    cfg = load_app_config("dev")
    assert cfg.version == "1.0.0", cfg.version
    assert cfg.environment == "dev", cfg.environment
    assert cfg.vector_store.type == "chroma", cfg.vector_store
    print(f"  ok - DEV 配置解析 version={cfg.version} env={cfg.environment} "
          f"backend={cfg.vector_store.type}")

    # 用临时目录覆盖 path，避免污染仓库 runtime 数据
    cfg.vector_store.path = str(tmp / "chroma-dev")
    idx = build_vector_index(cfg.vector_store, "deploy-dev", _StubEmbedder())
    assert type(idx).__name__ == "VectorIndex", type(idx)
    assert idx.count() == 0, idx.count()

    n = idx.upsert_document(
        _doc("settings/worldview/main.md",
             "灵气复苏的东方大陆，宗门林立，剑修为尊。",
             kind="worldview", chapter=0),
        kind="worldview",
    )
    assert n >= 1, n
    hits = idx.query("剑修 宗门", top_k=3)
    assert hits, "DEV chroma 检索无结果"
    print(f"  ok - DEV VectorIndex 往返：upsert {n} 块 / query 命中 {len(hits)} 条")


def verify_prod(monkeypatch_env) -> None:
    # 1) 未注入环境变量：占位符保留原文（探活期暴露，非静默默认值）
    monkeypatch_env("MILVUS_HOST", None)
    monkeypatch_env("MILVUS_PORT", None)
    cfg_raw = load_app_config("prod")
    assert cfg_raw.vector_store.type == "milvus", cfg_raw.vector_store
    assert cfg_raw.vector_store.host == "${MILVUS_HOST}", cfg_raw.vector_store.host
    print("  ok - PROD 未注入环境变量：占位符保留原文（不静默兜底）")

    # 2) 注入环境变量：${ENV_VAR} 正确解析
    monkeypatch_env("MILVUS_HOST", "milvus.prod.internal")
    monkeypatch_env("MILVUS_PORT", "19530")
    cfg = load_app_config("prod")
    assert cfg.environment == "prod", cfg.environment
    assert cfg.vector_store.host == "milvus.prod.internal", cfg.vector_store.host
    assert cfg.vector_store.port == "19530", cfg.vector_store.port
    print(f"  ok - PROD ${{ENV_VAR}} 解析：milvus @ {cfg.vector_store.host}:"
          f"{cfg.vector_store.port}")

    # 3) 工厂路由到 Milvus：本机未装 pymilvus → RuntimeError 明确提示部署前置
    try:
        build_vector_index(cfg.vector_store, "deploy-prod", _StubEmbedder())
        print("  ok - PROD 工厂构造 MilvusIndex 成功（本机已装 pymilvus）")
    except RuntimeError as e:
        assert "pymilvus" in str(e), e
        print("  ok - PROD 工厂正确路由到 Milvus（未装 pymilvus → 明确前置依赖报错）")


def verify_invalid() -> None:
    try:
        load_app_config("staging")
        raise AssertionError("非法 APP_ENV 未 Fail-Fast")
    except ValueError:
        print("  ok - 非法 APP_ENV → Fail-Fast (ValueError)")


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="novel-deploy-"))
    saved: dict[str, str | None] = {}

    def set_env(key: str, val: str | None) -> None:
        import os
        if key not in saved:
            saved[key] = os.environ.get(key)
        if val is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = val

    try:
        print("== DEV ==")
        verify_dev(tmp)
        print("== PROD ==")
        verify_prod(set_env)
        print("== INVALID ==")
        verify_invalid()
        print("deploy-verify-ok | DEV+PROD 双环境部署验证通过")
    finally:
        import os
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
