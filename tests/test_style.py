"""风格一致性引擎测试（v2.0 P4-D）。

覆盖：①有 style.md 时 ctx.style_guide 注入且 Writer/Editor 提示词渲染含指纹
②无 style.md 时占位（无）且不报错 ③generate_style 幂等（已存在跳过）
④mock 链路中文风问题以 prose issue 传导进 revision_notes
⑤maybe_generate_style 挂接点对 mock 管线/异常安全。全程 Mock，不调用任何 API。

运行：conda run -n langchain1.2 python tests/test_style.py
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.agents.architect import Architect, maybe_generate_style
from src.agents.schemas import ReviewIssue, ReviewOutput
from src.agents.writer import Writer
from src.llm.base import ChatResult
from src.memory.embedder import ChromaDefaultEmbedder
from src.memory.md_store import MdStore
from src.memory.memory_manager import STYLE_REL, ChapterContext, MemoryManager
from src.memory.retriever import VectorIndex
from src.orchestrator import scheduler as sch

FINGERPRINT = "## 叙事视角\n第三人称限知，紧贴主角视角。\n\n## 禁忌清单\n禁止大段心理独白。"


def check(cond, label):
    if not cond:
        raise AssertionError(f"FAILED: {label}")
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


# ---------- ①② retrieve_context 注入 + Writer/Editor 渲染 ----------

def test_context_and_prompts(tmp: Path):
    store = MdStore(tmp / "novel", auto_git=False)
    index = VectorIndex(tmp / "chroma", "style-test", ChromaDefaultEmbedder())
    mm = MemoryManager(store, index)

    # ② 无 style.md：style_guide 为空，Writer 渲染占位（无）且不报错
    ctx0 = mm.retrieve_context(1, "本章大纲", [])
    check(ctx0.style_guide == "", "无 style.md 时 ctx.style_guide 为空")
    reg0 = _CaptureRegistry()
    Writer(reg0, target_words=300).write_chapter(ctx0)
    check("## 文风指纹" in reg0.prompts[0]
          and "文风指纹（全书统一风格规范，写作时严格遵循）\n（无）" in reg0.prompts[0],
          "无指纹时 Writer 提示词占位（无）")

    # ① 有 style.md：全量直读注入
    store.write(STYLE_REL, FINGERPRINT, {"title": "文风指纹"})
    ctx = mm.retrieve_context(1, "本章大纲", [])
    check("第三人称限知" in ctx.style_guide and "禁忌清单" in ctx.style_guide,
          "有 style.md 时 ctx.style_guide 全量注入")

    reg = _CaptureRegistry()
    Writer(reg, target_words=300).write_chapter(ctx)
    check("第三人称限知" in reg.prompts[0] and "禁止大段心理独白" in reg.prompts[0],
          "Writer 提示词渲染含文风指纹")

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
    check("第三人称限知" in captured[0] and "文风指纹" in captured[0],
          "Editor 审查提示词渲染含文风指纹")
    check("以 prose 维度 issue 标注" in captured[0] and "『文风：』" in captured[0],
          "Editor 提示词含文风偏离标注要求")


# ---------- ③⑤ generate_style 幂等 + 挂接点安全 ----------

def test_generate_style_idempotent(tmp: Path):
    store = MdStore(tmp / "style-gen", auto_git=False)
    reg = _CaptureRegistry(reply=FINGERPRINT)
    architect = Architect(reg, store)
    outline = {"book_title": "风格之书", "theme": "测试",
               "volumes": [{"volume": 1, "title": "卷一", "chapters": [{}]}]}

    check(architect.generate_style("brief", outline) is True, "首次 generate_style 生成")
    check(store.exists(STYLE_REL)
          and "第三人称限知" in store.read(STYLE_REL).content,
          "style.md 落盘且含指纹内容")
    check("风格之书" in reg.prompts[0], "生成提示词含大纲概要")

    check(architect.generate_style("brief", outline) is False,
          "已存在时 generate_style 跳过（幂等）")
    check(len(reg.prompts) == 1, "幂等跳过不再调用 LLM")

    # ⑤ 挂接点安全：mock 管线无 generate_style / 生成异常均不抛出
    maybe_generate_style(types.SimpleNamespace(architect=object()), "b", outline)
    check(True, "mock 管线无 generate_style 静默跳过")

    class _Boom:
        def generate_style(self, brief, outline):
            raise RuntimeError("模拟 LLM 异常")

    maybe_generate_style(types.SimpleNamespace(architect=_Boom()), "b", outline)
    check(True, "generate_style 异常被挂接点隔离")

    # 挂接点复用幂等：经 maybe_generate_style 再调真实 Architect 也跳过
    maybe_generate_style(types.SimpleNamespace(architect=architect), "b", outline)
    check(len(reg.prompts) == 1, "挂接点对已有 style.md 幂等")


# ---------- ④ 文风问题以 prose issue 传导进 revision_notes ----------

class _Result:
    def __init__(self, content):
        self.content = content
        self.provider_name = "mock"
        self.model = "mock-1"
        self.used_fallback = False


class _MockWriter:
    def __init__(self):
        self.notes_seen: list = []

    def write_chapter(self, ctx, revision_notes=None, previous_text=None):
        self.notes_seen.append(revision_notes)
        return _Result(f"第{ctx.chapter}章正文（第{len(self.notes_seen)}稿）")


class _StyleIssueEditor:
    """首稿 7 分并标注文风偏离（prose 维度、『文风：』前缀），重稿放行。"""

    def __init__(self):
        self._calls = 0

    def review_chapter(self, ctx, chapter_text, attempt):
        self._calls += 1
        if self._calls == 1:
            return ReviewOutput(
                consistency=7, plot=7, continuity=7, prose=6,
                comment="文风偏离指纹",
                issues=[ReviewIssue(
                    dimension="prose", severity="minor",
                    description="文风：大段心理独白违反禁忌清单",
                    suggestion="改为动作与对话推进")],
            )
        return ReviewOutput(consistency=9, plot=9, continuity=9, prose=9,
                            issues=[], comment="合格")


class _MockStore:
    @staticmethod
    def chapter_rel_path(volume, chapter):
        return f"chapters/vol-{volume:02d}/ch-{chapter:03d}.md"

    def write(self, rel, content, metadata=None, commit_message=None):
        pass


def test_style_issue_propagation():
    w = _MockWriter()
    pipe = types.SimpleNamespace(writer=w, editor=_StyleIssueEditor(),
                                 store=_MockStore(), memory=None)
    ctx = ChapterContext(chapter=1, outline="o", style_guide=FINGERPRINT)
    rec = sch.draft_chapter(pipe, {"chapter": 1, "volume": 1, "title": "c"}, ctx)
    check(rec["attempt"] == 2 and rec["verdict"] == "pass",
          "文风问题触发局部重写后通过")
    notes = w.notes_seen[1]
    # issues_digest 格式为 [severity] description，文风信息靠『文风：』前缀传导
    check("文风：大段心理独白违反禁忌清单" in notes and "[minor]" in notes,
          "文风问题以 prose issue 传导进 revision_notes")


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="novel-style-"))
    try:
        test_context_and_prompts(tmp)
        test_generate_style_idempotent(tmp)
        test_style_issue_propagation()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("style-tests-ok | 16/16 passed")


if __name__ == "__main__":
    main()
