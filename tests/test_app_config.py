"""分层配置体系（T3.1）单元测试：Deep Merge / 环境选择 / 占位符 / Fail-Fast / 版本号。

运行：conda run -n langchain1.2 python tests/test_app_config.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config.app_config import (
    DEFAULT_ENV,
    deep_merge,
    load_app_config,
)


def check(cond, label):
    if not cond:
        raise AssertionError(f"FAILED: {label}")
    print(f"  ok - {label}")


def main() -> None:
    # 1) deep_merge：字典递归合并、标量/列表覆盖、不改入参
    base = {"a": 1, "n": {"x": 1, "y": 2}, "lst": [1, 2]}
    overlay = {"a": 9, "n": {"y": 20, "z": 30}, "lst": [9]}
    merged = deep_merge(base, overlay)
    check(merged == {"a": 9, "n": {"x": 1, "y": 20, "z": 30}, "lst": [9]},
          "deep_merge 递归合并 + 覆盖")
    check(base["a"] == 1 and base["n"]["y"] == 2, "deep_merge 不修改入参")

    # 2) 真实 configs：dev 环境（默认）
    cfg = load_app_config("dev")
    check(cfg.version == "1.0.0", f"dev version={cfg.version}")
    check(cfg.environment == "dev", "dev environment 覆盖生效")
    check(cfg.log_level == "DEBUG", "dev log_level 覆盖为 DEBUG")
    check(cfg.vector_store.type == "chroma", "dev vector_store=chroma")
    # base 未被覆盖的字段仍继承
    check(cfg.retrieval.rrf_k == 60 and cfg.retrieval.foreshadow_due_window == 2,
          "dev 继承 base retrieval 参数")
    check(cfg.generation.default_target_words == 3000, "dev 继承 base generation 参数")

    # 3) prod 环境 + ${ENV_VAR} 占位符解析
    os.environ["MILVUS_HOST"] = "milvus.internal"
    os.environ["MILVUS_PORT"] = "19530"
    prod = load_app_config("prod")
    check(prod.environment == "prod" and prod.log_level == "WARNING", "prod 覆盖生效")
    check(prod.vector_store.type == "milvus", "prod vector_store=milvus")
    check(prod.vector_store.host == "milvus.internal" and prod.vector_store.port == "19530",
          "prod ${ENV_VAR} 占位符解析")

    # 4) 默认环境 = dev
    check(DEFAULT_ENV == "dev", "DEFAULT_ENV=dev")
    prev = os.environ.pop("APP_ENV", None)
    try:
        check(load_app_config().environment == "dev", "无 APP_ENV 时默认 dev")
    finally:
        if prev is not None:
            os.environ["APP_ENV"] = prev

    # 5) Fail-Fast：非法环境
    try:
        load_app_config("staging")
        raise AssertionError("非法环境未抛异常")
    except ValueError:
        print("  ok - 非法环境抛 ValueError（Fail-Fast）")

    # 6) Fail-Fast：schema 校验（缺 version 的 base）
    with tempfile.TemporaryDirectory() as d:
        cdir = Path(d)
        (cdir / "base.yaml").write_text("log_level: INFO\n", encoding="utf-8")
        (cdir / "dev.yaml").write_text("environment: dev\n", encoding="utf-8")
        try:
            load_app_config("dev", configs_dir=cdir)
            raise AssertionError("缺 version 未抛异常")
        except Exception as exc:  # pydantic ValidationError
            check("version" in str(exc), "缺必填字段 version 触发 Fail-Fast")

    print("app-config-tests-ok | all passed")


if __name__ == "__main__":
    main()
