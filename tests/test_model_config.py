"""Agent 模型接入配置（工具页查看/修改各角色 API）测试。

覆盖：①GET /api/model-config 视图（角色绑定枚举、密钥掩码、占位符环境变量状态）
②PUT /api/model-config/roles/{role}（改绑生效、fallback 保留、未知角色 404、
非法 provider 引用 400 且原文件不动）③PUT /api/model-config/providers/{name}
（新建/更新、掩码回传保持原密钥、非法名 400）④DELETE providers（被引用 409、
删除成功、不存在 404）⑤写回 models.yaml 后 load_models_config 可正常解析。
全程隔离临时 models.yaml，不调用任何 API。

运行：
  $env:PYTHONUTF8="1"; $env:PYTHONIOENCODING="utf-8"
  conda run --no-capture-output -n langchain1.2 python tests/test_model_config.py
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import yaml  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import src.web.server as srv  # noqa: E402
from src.config.settings import load_models_config  # noqa: E402

BOOK = "_model_cfg_test_book"

# 典型配置：deepseek 用占位符密钥 + 一个明文密钥接入点 + editor 带 fallback
SEED_YAML = """\
providers:
  deepseek:
    type: openai_compat
    base_url: https://api.deepseek.com/v1
    api_key: ${DEEPSEEK_API_KEY}
  plain-kimi:
    type: openai_compat
    base_url: https://api.moonshot.cn/v1
    api_key: sk-abcd1234efgh5678
roles:
  architect:
    provider: deepseek
    model: deepseek-chat
    temperature: 0.8
  writer:
    provider: deepseek
    model: deepseek-chat
    temperature: 0.7
  editor:
    provider: deepseek
    model: deepseek-chat
    temperature: 0.0
    fallback:
      provider: plain-kimi
      model: moonshot-v1-8k
"""

passed = 0


def check(cond, label):
    global passed
    if not cond:
        raise AssertionError(f"FAILED: {label}")
    passed += 1
    print(f"  ok - {label}")


# ---------- ① GET 视图 ----------

def test_get(client: TestClient):
    r = client.get("/api/model-config")
    check(r.status_code == 200, "GET /api/model-config 200")
    data = r.json()
    roles = {x["role"]: x for x in data["roles"]}
    check(set(roles) == {"architect", "writer", "editor"}, "枚举三个角色绑定")
    check(roles["architect"]["provider"] == "deepseek"
          and roles["architect"]["model"] == "deepseek-chat", "角色绑定 provider/model 正确")
    check(roles["editor"]["fallback"]["provider"] == "plain-kimi", "角色 fallback 透出")

    providers = {x["name"]: x for x in data["providers"]}
    # 占位符原样保留、明文掩码
    check(providers["deepseek"]["api_key"] == "${DEEPSEEK_API_KEY}", "占位符密钥原样返回")
    check(providers["plain-kimi"]["api_key"] == "sk-a****", "明文密钥掩码（保留前 4 位）")
    # 占位符对应环境变量状态：DEEPSEEK_API_KEY 未设置 → False
    check(providers["deepseek"]["key_env_set"] is False, "占位符环境变量未配置标记 False")
    check(providers["plain-kimi"]["key_env_set"] is None, "非占位符 key_env_set 为 None")


# ---------- ② 角色绑定更新 ----------

def test_update_role(client: TestClient, yaml_path: Path):
    r = client.put("/api/model-config/roles/writer",
                   json={"provider": "plain-kimi", "model": "moonshot-v1-8k", "temperature": 0.9})
    check(r.status_code == 200, "PUT 角色绑定 200")
    roles = {x["role"]: x for x in r.json()["roles"]}
    check(roles["writer"]["provider"] == "plain-kimi"
          and roles["writer"]["model"] == "moonshot-v1-8k"
          and abs(roles["writer"]["temperature"] - 0.9) < 1e-6, "writer 改绑生效")
    # 落盘校验
    raw = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    check(raw["roles"]["writer"]["provider"] == "plain-kimi", "改绑已写回 models.yaml")

    # editor 改绑仍保留 fallback
    r = client.put("/api/model-config/roles/editor",
                   json={"provider": "deepseek", "model": "deepseek-reasoner", "temperature": 0.0})
    roles = {x["role"]: x for x in r.json()["roles"]}
    check(roles["editor"]["fallback"]["provider"] == "plain-kimi", "改绑保留既有 fallback")

    # 未知角色 404
    r = client.put("/api/model-config/roles/ghost",
                   json={"provider": "deepseek", "model": "x", "temperature": 0.5})
    check(r.status_code == 404, "未知角色 404")

    # 绑定未定义 provider → 校验失败 400，且原文件不被破坏
    before = yaml_path.read_text(encoding="utf-8")
    r = client.put("/api/model-config/roles/architect",
                   json={"provider": "no-such", "model": "x", "temperature": 0.5})
    check(r.status_code == 400, "绑定未定义接入点 400")
    check(yaml_path.read_text(encoding="utf-8") == before, "校验失败时 models.yaml 原文不动")


# ---------- ③ 接入点新建/更新 ----------

def test_upsert_provider(client: TestClient):
    # 新建接入点
    r = client.put("/api/model-config/providers/local-ollama",
                   json={"type": "openai_compat", "base_url": "http://localhost:11434/v1",
                         "api_key": "none"})
    check(r.status_code == 200, "新建接入点 200")
    providers = {x["name"]: x for x in r.json()["providers"]}
    check("local-ollama" in providers and providers["local-ollama"]["api_key"] == "none",
          "新建接入点入库")

    # 更新既有接入点：掩码回传 → 保持原明文密钥
    r = client.put("/api/model-config/providers/plain-kimi",
                   json={"type": "openai_compat", "base_url": "https://api.moonshot.cn/v1",
                         "api_key": "sk-a****"})
    check(r.status_code == 200, "掩码回传更新 200")
    # 直接读原始配置验证密钥未被 **** 覆盖
    raw = srv._load_models_raw()
    check(raw["providers"]["plain-kimi"]["api_key"] == "sk-abcd1234efgh5678",
          "掩码回传时保持原明文密钥不变")

    # 非法接入点名 400
    r = client.put("/api/model-config/providers/bad name",
                   json={"type": "openai_compat", "base_url": "x", "api_key": "none"})
    check(r.status_code == 400, "非法接入点名 400")


# ---------- ④ 接入点删除 ----------

def test_delete_provider(client: TestClient):
    # deepseek 仍被 architect/writer... 引用 → 409
    r = client.delete("/api/model-config/providers/deepseek")
    check(r.status_code == 409, "被角色引用的接入点删除 409")

    # local-ollama 未被引用 → 可删
    r = client.delete("/api/model-config/providers/local-ollama")
    check(r.status_code == 200, "未被引用的接入点删除 200")
    providers = {x["name"] for x in r.json()["providers"]}
    check("local-ollama" not in providers, "删除后不再枚举")

    # 不存在 404
    r = client.delete("/api/model-config/providers/local-ollama")
    check(r.status_code == 404, "重复删除 404")


# ---------- ⑤ 写回后可被 load_models_config 解析 ----------

def test_config_loadable(yaml_path: Path):
    os.environ["DEEPSEEK_API_KEY"] = "sk-test-key"
    try:
        cfg = load_models_config(yaml_path)
        check("architect" in cfg.roles and "editor" in cfg.roles,
              "写回后的 models.yaml 可被 load_models_config 正常加载")
        check(cfg.roles["editor"].fallback is not None, "加载后 editor fallback 仍在")
    finally:
        os.environ.pop("DEEPSEEK_API_KEY", None)


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="novel-modelcfg-"))
    yaml_path = tmp / "models.yaml"
    yaml_path.write_text(SEED_YAML, encoding="utf-8")
    orig = srv._models_yaml_path
    srv._models_yaml_path = lambda: yaml_path   # 隔离真实 configs/models.yaml
    # 确保占位符环境变量在测试初始未设置（GET 视图断言依赖）
    prev_key = os.environ.pop("DEEPSEEK_API_KEY", None)
    try:
        client = TestClient(srv.create_app(BOOK))
        test_get(client)
        test_update_role(client, yaml_path)
        test_upsert_provider(client)
        test_delete_provider(client)
        test_config_loadable(yaml_path)
    finally:
        srv._models_yaml_path = orig
        if prev_key is not None:
            os.environ["DEEPSEEK_API_KEY"] = prev_key
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"model-config-tests-ok | {passed}/{passed} passed")


if __name__ == "__main__":
    main()
