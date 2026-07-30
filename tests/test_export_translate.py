"""导出/翻译 Skill 测试（C2）。

覆盖：
  export TXT  —— 合并已定稿章节，剥离正文标题，排除未定稿
  export EPUB —— 产出合法 EPUB（mimetype 为首个 STORED 条目 + opf/ncx/xhtml 齐备）
  export EPUB 增强（P4-C）—— 封面 meta/spine 首项、多卷嵌套 ncx、dc:creator/dc:date
  export 过滤 —— include_unapproved=True 纳入未定稿
  translate   —— 走假 registry 逐章翻译落盘，复用 chat_as

运行：
  $env:PYTHONUTF8="1"; $env:PYTHONIOENCODING="utf-8"
  conda run --no-capture-output -n langchain1.2 python tests/test_export_translate.py
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.llm.base import ChatResult
from src.memory.md_store import MdStore
from src.skills.base import SkillContext
from src.skills.export import ExportSkill
from src.skills.memory_bus import EVENT_CHAPTER_COMMITTED, MemoryBus
from src.skills.registry import SkillRegistry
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
        # P4-C：无封面/无 author 时相应标签省略，dc:date 始终存在
        check('<meta name="cover"' not in opf, "无封面时 opf 不含 meta cover")
        check("<dc:creator>" not in opf, "frontmatter 无 author 时省略 dc:creator")
        check("<dc:date>" in opf, "opf 含 dc:date")
        # 仅导出已定稿（均在卷 1）→ 单卷平铺，无卷级节点
        ncx = zf.read("OEBPS/toc.ncx").decode("utf-8")
        check('id="v' not in ncx, "单卷书 ncx 维持平铺（无卷节点）")


def _seed_multivol_store(root: Path) -> MdStore:
    """两卷均有定稿章 + author/卷名 frontmatter + 封面图（P4-C）。"""
    store = MdStore(root, auto_git=False)
    store.write("settings/outline.md", "大纲正文", {
        "title": "多卷之书", "author": "测试作者",
        "volumes": [{"volume": 1, "title": "风起"}, {"volume": 2, "title": "云涌"}],
    })
    store.write(MdStore.chapter_rel_path(1, 1), "# 第1章 开端\n\n正文一。",
                {"chapter": 1, "title": "开端", "volume": 1, "status": "approved"})
    store.write(MdStore.chapter_rel_path(2, 2), "# 第2章 转折\n\n正文二。",
                {"chapter": 2, "title": "转折", "volume": 2, "status": "approved"})
    cover = store.root / "settings" / "cover.png"
    cover.parent.mkdir(parents=True, exist_ok=True)
    cover.write_bytes(b"\x89PNG\r\n\x1a\nfakepng")
    return store


def scenario_export_epub_enhanced(root: Path):
    """P4-C：封面 + 多卷嵌套目录 + 作者元数据。"""
    store = _seed_multivol_store(root / "epub2")
    skill = ExportSkill.build({"enabled": True}, _ctx(store))
    res = skill.run(format="epub")
    with zipfile.ZipFile(Path(res["path"])) as zf:
        names = zf.namelist()
        check(names[0] == "mimetype", "增强后 mimetype 仍为首个条目")
        # ② 封面：opf 含 meta cover，spine 首项为 cover.xhtml
        check("OEBPS/images/cover.png" in names, "封面图打包进 images/")
        check("OEBPS/cover.xhtml" in names, "cover.xhtml 已生成")
        opf = zf.read("OEBPS/content.opf").decode("utf-8")
        check('<meta name="cover" content="cover-image"/>' in opf,
              "opf 含 meta cover 声明")
        spine_refs = re.findall(r'<itemref idref="([^"]+)"/>', opf)
        check(spine_refs and spine_refs[0] == "cover-page",
              "spine 首项为封面页")
        # ⑤ 元数据：dc:creator 按 frontmatter 出现
        check("<dc:creator>测试作者</dc:creator>" in opf, "dc:creator 取 author")
        check("<dc:date>" in opf, "增强 EPUB 含 dc:date")
        # ③ 多卷：ncx 两级嵌套 navPoint，卷名取 frontmatter
        ncx = zf.read("OEBPS/toc.ncx").decode("utf-8")
        check('<navPoint id="v1"' in ncx and '<navPoint id="v2"' in ncx,
              "ncx 含两个卷节点")
        check("风起" in ncx and "云涌" in ncx, "卷名取大纲 volumes 标题")
        v1 = ncx.index('<navPoint id="v1"')
        v1_end = ncx.index("</navPoint>", ncx.index("第1章", v1))
        check('<navPoint id="n' in ncx[v1:v1_end], "卷节点内嵌套章节点")
        orders = [int(m) for m in re.findall(r'playOrder="(\d+)"', ncx)]
        check(orders == sorted(orders) and len(set(orders)) == len(orders),
              "playOrder 全局递增不重复")

    # 卷名缺失回退「第 N 卷」：去掉 volumes 标题后重导
    store.write("settings/outline.md", "大纲正文",
                {"title": "多卷之书", "author": "测试作者", "volumes": []})
    res2 = skill.run(format="epub")
    with zipfile.ZipFile(Path(res2["path"])) as zf:
        ncx = zf.read("OEBPS/toc.ncx").decode("utf-8")
        check("第1卷" in ncx and "第2卷" in ncx, "卷名缺失回退「第 N 卷」")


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


def scenario_bus_subscription(root: Path):
    """记忆总线订阅（P1a）：开关控制订阅 + chapter_committed 驱动自动翻译/导出。"""
    # 1) 默认不开关 -> 不订阅
    store = _seed_store(root / "bus")
    reg = _FakeRegistry()
    ctx = _ctx(store, reg)
    r0 = SkillRegistry(ctx, bus=MemoryBus()).build_enabled(
        {"export": {"enabled": True}, "translate": {"enabled": True}})
    check(r0.bus.subscriber_count(EVENT_CHAPTER_COMMITTED) == 0,
          "未开启 auto 时无人订阅 chapter_committed")

    # 2) 开启 auto -> 两个 Skill 均订阅
    r1 = SkillRegistry(ctx, bus=MemoryBus()).build_enabled({
        "export": {"enabled": True, "auto_export_on_finale": True},
        "translate": {"enabled": True, "auto_on_commit": True},
    })
    check(r1.bus.subscriber_count(EVENT_CHAPTER_COMMITTED) == 2,
          "export+translate 开启 auto 后各订阅一次")

    # 3) 非末章定稿：自动翻译触发、全书导出不触发
    r1.bus.publish(EVENT_CHAPTER_COMMITTED,
                   {"chapter": 1, "volume": 1, "total_chapters": 2, "is_finale": False})
    check(reg.calls == 1, "非末章 committed 触发自动翻译该章（chat_as 1 次）")
    check(store.exists("translations/English/ch-001.md"), "自动翻译落盘")
    check(not (store.root / "exports").exists(), "非末章不触发全书导出")

    # 4) 末章定稿：全书自动导出触发
    r1.bus.publish(EVENT_CHAPTER_COMMITTED,
                   {"chapter": 2, "volume": 1, "total_chapters": 2, "is_finale": True})
    check((store.root / "exports" / "unit-book.txt").exists(), "末章触发全书导出落盘")

    # 5) 异常隔离：若翻译 registry 报错，总线不得向上抛
    class _BoomRegistry:
        def chat_as(self, *a, **k):
            raise RuntimeError("模拟翻译失败")

    store2 = _seed_store(root / "bus2")
    r2 = SkillRegistry(_ctx(store2, _BoomRegistry()), bus=MemoryBus()).build_enabled(
        {"translate": {"enabled": True, "auto_on_commit": True}})
    r2.bus.publish(EVENT_CHAPTER_COMMITTED,
                   {"chapter": 1, "volume": 1, "total_chapters": 2, "is_finale": False})
    check(True, "Skill 回调异常被记忆总线隔离（publish 未抛出）")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        scenario_export_txt(root)
        scenario_export_epub(root)
        scenario_export_epub_enhanced(root)
        scenario_export_include_unapproved(root)
        scenario_translate(root)
        scenario_bus_subscription(root)
    print(f"export-translate-tests-ok | 6 scenarios, {passed} assertions passed")


if __name__ == "__main__":
    main()
