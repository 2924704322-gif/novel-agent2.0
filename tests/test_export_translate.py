"""导出/翻译 Skill 测试（C2）。

覆盖：
  export TXT  —— 合并已定稿章节，剥离正文标题，排除未定稿
  export EPUB —— 产出合法 EPUB（mimetype 为首个 STORED 条目 + opf/ncx/xhtml 齐备）
  export 过滤 —— include_unapproved=True 纳入未定稿
  translate   —— 走假 registry 逐章翻译落盘，复用 chat_as

运行：
  $env:PYTHONUTF8="1"; $env:PYTHONIOENCODING="utf-8"
  conda run --no-capture-output -n langchain1.2 python tests/test_export_translate.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.llm.base import ChatResult
from src.memory.md_store import MdStore
from src.skills.base import SkillContext
from src.skills.export import ExportSkill
from src.skills.translate import TranslateSkill


class _FakeRegistry:
    """假模型注册器：翻译返回带前缀的可校验文本，记录调用次数。"""

    def __init__(self):
        self.calls = 0

    def chat_as(self, role, messages, **kwargs):
        self.calls += 1
        src_text = messages[-1].content
        return ChatResult(content=f"[EN]{src_text}", model="fake", provider_name="fake")


passed = 0


def check(cond: bool, label: str) -> None:
    global passed
    assert cond, f"断言失败: {label}"
    passed += 1


def _seed_store(root: Path) -> MdStore:
    store = MdStore(root, auto_git=False)
    store.write("settings/outline.md", "大纲正文", {"title": "测试之书", "theme": "测试"})
    store.write(
        MdStore.chapter_rel_path(1, 1),
        "# 第1章 开端\n\n第一段内容。\n\n第二段内容。",
        {"chapter": 1, "title": "开端", "volume": 1, "status": "approved"},
    )
    store.write(
        MdStore.chapter_rel_path(1, 2),
        "# 第2章 发展\n\n发展正文。",
        {"chapter": 2, "title": "发展", "volume": 1, "status": "approved"},
    )
    store.write(
        MdStore.chapter_rel_path(2, 3),
        "# 第3章 草稿\n\n未定稿正文。",
        {"chapter": 3, "title": "草稿", "volume": 2, "status": "draft"},
    )
    return store


def _ctx(store: MdStore, registry=None) -> SkillContext:
    return SkillContext(novel_id="unit-book", store=store, memory=None, registry=registry)


def scenario_export_txt(root: Path):
    store = _seed_store(root / "txt")
    skill = ExportSkill.build({"enabled": True}, _ctx(store))
    res = skill.run(format="txt")
    check(res["format"] == "txt", "格式为 txt")
    check(res["chapters"] == 2, "仅导出 2 章已定稿（排除 draft）")
    text = Path(res["path"]).read_text(encoding="utf-8")
    check("测试之书" in text, "含书名")
    check("第1章 开端" in text, "含第1章标题行")
    check("第一段内容。" in text, "含正文")
    check("# 第1章" not in text, "TXT 已剥离正文 Markdown 标题")
    check("草稿" not in text, "未定稿章节不出现")


def scenario_export_epub(root: Path):
    store = _seed_store(root / "epub")
    skill = ExportSkill.build({"enabled": True}, _ctx(store))
    res = skill.run(format="epub")
    check(res["path"].endswith(".epub"), "输出 .epub")
    path = Path(res["path"])
    check(path.exists(), "EPUB 文件已生成")
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        check(names[0] == "mimetype", "mimetype 为首个条目")
        info = zf.getinfo("mimetype")
        check(info.compress_type == zipfile.ZIP_STORED, "mimetype 未压缩存储")
        check(zf.read("mimetype") == b"application/epub+zip", "mimetype 内容正确")
        check("META-INF/container.xml" in names, "含 container.xml")
        check("OEBPS/content.opf" in names, "含 content.opf")
        check("OEBPS/toc.ncx" in names, "含 toc.ncx")
        opf = zf.read("OEBPS/content.opf").decode("utf-8")
        check(opf.count("<itemref") == 2, "spine 含 2 章")
        check("测试之书" in opf, "opf 含书名")


def scenario_export_include_unapproved(root: Path):
    store = _seed_store(root / "inc")
    skill = ExportSkill.build({"enabled": True}, _ctx(store))
    res = skill.run(format="txt", include_unapproved=True)
    check(res["chapters"] == 3, "纳入未定稿后共 3 章")
    text = Path(res["path"]).read_text(encoding="utf-8")
    check("第3章 草稿" in text, "未定稿章节被纳入")


def scenario_translate(root: Path):
    store = _seed_store(root / "tr")
    reg = _FakeRegistry()
    skill = TranslateSkill.build({"enabled": True, "target_lang": "English"}, _ctx(store, reg))
    res = skill.run(chapters=[1, 2])
    check(res["count"] == 2, "翻译 2 章")
    check(reg.calls == 2, "chat_as 被调用 2 次")
    check(res["output_dir"] == "translations/English", "输出目录按语言分")
    doc = store.read("translations/English/ch-001.md")
    check(doc.content.startswith("[EN]"), "译文由 registry 产出并落盘")
    check(doc.metadata.get("lang") == "English", "译文 frontmatter 记录语言")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        scenario_export_txt(root)
        scenario_export_epub(root)
        scenario_export_include_unapproved(root)
        scenario_translate(root)
    print(f"export-translate-tests-ok | 4 scenarios, {passed} assertions passed")


if __name__ == "__main__":
    main()
