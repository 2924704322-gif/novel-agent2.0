"""自定义创作 Skill 测试（约束型，全局跨书复用）。

覆盖：①/api/custom-skills CRUD（新建/重名 409/非法 ID 400/更新/404/删除）
②_compose_skill_constraints 合并顺序与未知 ID 跳过 ③_apply_skills_to_novel
写入 settings/custom-skills.md（未选不落盘）④retrieve_context 注入
ctx.custom_constraints ⑤Writer/Editor 提示词渲染含约束、无文件时占位（无）
⑥server 与 memory_manager 的 REL 常量对齐。全程 Mock，不调用任何 API。

运行：
  $env:PYTHONUTF8="1"; $env:PYTHONIOENCODING="utf-8"
  conda run --no-capture-output -n langchain1.2 python tests/test_custom_skills.py
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

import warnings

warnings.filterwarnings("ignore")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

import src.web.server as srv  # noqa: E402
from src.agents.schemas import ReviewOutput  # noqa: E402
from src.agents.writer import Writer  # noqa: E402
from src.llm.base import ChatResult  # noqa: E402
from src.memory.embedder import ChromaDefaultEmbedder  # noqa: E402
from src.memory.md_store import MdStore  # noqa: E402
from src.memory.memory_manager import CUSTOM_SKILLS_REL, MemoryManager  # noqa: E402
from src.memory.retriever import VectorIndex  # noqa: E402

BOOK = "_skill_test_book"
CONSTRAINT_A = "多用短句与画面感描写。\n禁止网络流行语。"
CONSTRAINT_B = "对话占比不低于四成，句尾避免语气词堆砌。"

passed = 0


def check(cond, label):
    global passed
    if not cond:
        raise AssertionError(f"FAILED: {label}")
    passed += 1
    print(f"  ok - {label}")


class _CaptureRegistry:
    """记录 chat_as 收到的 prompt，返回固定内容。"""

    def __init__(self, reply: str = "mock 回复"):
        self.prompts: list[str] = []
        self._reply = reply

    def chat_as(self, role, messages, **kwargs):
        self.prompts.append(messages[-1].content)
        return ChatResult(content=self._reply, model="mock", provider_name="mock",
                          usage={"completion_tokens": 10})


# ---------- ①⑥ CRUD 端点 + 常量对齐 ----------

def test_crud(client: TestClient):
    check(srv.CUSTOM_SKILLS_REL == CUSTOM_SKILLS_REL,
          "server 与 memory_manager 的 CUSTOM_SKILLS_REL 对齐")

    r = client.get("/api/custom-skills")
    check(r.status_code == 200 and r.json()["skills"] == [], "初始列表为空")

    # 缺省 skill_id：由标题哈希生成
    r = client.post("/api/custom-skills",
                    json={"title": "文风约束", "content": CONSTRAINT_A})
    check(r.status_code == 200 and r.json()["skill_id"].startswith("sk-"),
          "新建 Skill（自动生成 skill_id）")
    sid_a = r.json()["skill_id"]

    # 显式 skill_id
    r = client.post("/api/custom-skills",
                    json={"title": "对话约束", "content": CONSTRAINT_B,
                          "skill_id": "dialog-rule"})
    check(r.status_code == 200 and r.json()["skill_id"] == "dialog-rule",
          "新建 Skill（显式 skill_id）")

    r = client.post("/api/custom-skills",
                    json={"title": "文风约束", "content": "x"})
    check(r.status_code == 409, "同名标题重复创建 409")

    r = client.post("/api/custom-skills",
                    json={"title": "坏 ID", "content": "x", "skill_id": "a/b"})
    check(r.status_code == 400, "非法 skill_id 400")

    r = client.post("/api/custom-skills", json={"title": "  ", "content": "x"})
    check(r.status_code == 400, "空标题 400")

    r = client.get("/api/custom-skills")
    skills = {s["skill_id"]: s for s in r.json()["skills"]}
    check(sid_a in skills and "dialog-rule" in skills, "列表枚举两个 Skill")
    check(skills[sid_a]["title"] == "文风约束"
          and "禁止网络流行语" in skills[sid_a]["content"],
          "列表项含标题与正文")

    r = client.put(f"/api/custom-skills/{sid_a}",
                   json={"title": "文风约束v2", "content": CONSTRAINT_A + "\n新增：多用比喻。"})
    check(r.status_code == 200, "更新 Skill 200")
    r = client.get("/api/custom-skills")
    skills = {s["skill_id"]: s for s in r.json()["skills"]}
    check(skills[sid_a]["title"] == "文风约束v2"
          and "多用比喻" in skills[sid_a]["content"], "更新后标题与正文生效")

    r = client.put("/api/custom-skills/not-exist",
                   json={"title": "x", "content": "y"})
    check(r.status_code == 404, "更新不存在的 Skill 404")

    r = client.delete("/api/custom-skills/dialog-rule")
    check(r.status_code == 200, "删除 Skill 200")
    r = client.delete("/api/custom-skills/dialog-rule")
    check(r.status_code == 404, "重复删除 404")
    return sid_a


# ---------- ②③ 约束合并与落盘 ----------

def test_compose_and_apply(tmp: Path, sid_a: str):
    text, titles = srv._compose_skill_constraints([sid_a, "ghost-skill"])
    check("## 文风约束v2" in text and "多用比喻" in text, "合并文本含标题小节与正文")
    check(titles == ["文风约束v2"], "未知 skill_id 被跳过")

    store = MdStore(tmp / "novel", auto_git=False)
    check(srv._apply_skills_to_novel(store, []) == []
          and not store.exists(CUSTOM_SKILLS_REL),
          "未选 Skill 不落盘")

    titles = srv._apply_skills_to_novel(store, [sid_a])
    check(titles == ["文风约束v2"] and store.exists(CUSTOM_SKILLS_REL),
          "选定 Skill 写入 settings/custom-skills.md")
    doc = store.read(CUSTOM_SKILLS_REL)
    check(doc.metadata.get("skills") == ["文风约束v2"]
          and "多用比喻" in doc.content, "落盘 frontmatter 与正文正确")
    return store


# ---------- ④⑤ retrieve_context 注入 + Writer/Editor 渲染 ----------

def test_context_and_prompts(tmp: Path, store: MdStore):
    index = VectorIndex(tmp / "chroma", "skill-test", ChromaDefaultEmbedder())
    mm = MemoryManager(store, index)

    ctx = mm.retrieve_context(1, "本章大纲", [])
    check("多用比喻" in ctx.custom_constraints, "有 custom-skills.md 时全量注入")

    reg = _CaptureRegistry()
    Writer(reg, target_words=300).write_chapter(ctx)
    check("## 自定义创作约束" in reg.prompts[0] and "多用比喻" in reg.prompts[0],
          "Writer 提示词渲染含自定义约束")
    check("以自定义约束为准" in reg.prompts[0], "Writer 提示词含冲突优先级说明")

    # Editor：monkeypatch chat_structured 捕获渲染后的 prompt
    import src.agents.editor as ed
    captured: list[str] = []
    orig = ed.chat_structured

    def _fake_structured(registry, role, messages, schema, **kwargs):
        captured.append(messages[-1].content)
        return ReviewOutput(consistency=9, plot=9, continuity=9, prose=9,
                            issues=[], comment="合格")

    ed.chat_structured = _fake_structured
    try:
        ed.Editor(None, store).review_chapter(ctx, "正文", attempt=1)
    finally:
        ed.chat_structured = orig
    check("多用比喻" in captured[0] and "『约束：』" in captured[0],
          "Editor 提示词含约束内容与标注规则")

    # 无 custom-skills.md：占位（无）且不报错
    store2 = MdStore(tmp / "novel-blank", auto_git=False)
    mm2 = MemoryManager(store2, VectorIndex(tmp / "chroma2", "skill-blank",
                                            ChromaDefaultEmbedder()))
    ctx0 = mm2.retrieve_context(1, "本章大纲", [])
    check(ctx0.custom_constraints == "", "无文件时 ctx.custom_constraints 为空")
    reg0 = _CaptureRegistry()
    Writer(reg0, target_words=300).write_chapter(ctx0)
    check("自定义创作约束（用户 Skill 预设，写作时严格遵循）\n（无）" in reg0.prompts[0],
          "无约束时 Writer 提示词占位（无）")


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="novel-skill-"))
    skills_dir = tmp / "custom_skills"
    skills_dir.mkdir(parents=True, exist_ok=True)
    orig_dir = srv._custom_skills_dir
    srv._custom_skills_dir = lambda: skills_dir   # 隔离全局 Skill 目录
    try:
        client = TestClient(srv.create_app(BOOK))
        sid_a = test_crud(client)
        store = test_compose_and_apply(tmp, sid_a)
        test_context_and_prompts(tmp, store)
    finally:
        srv._custom_skills_dir = orig_dir
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"custom-skills-tests-ok | {passed}/{passed} passed")


if __name__ == "__main__":
    main()
