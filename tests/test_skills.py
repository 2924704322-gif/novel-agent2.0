"""Skill 扩展框架 + 立绘 Skill 单元测试（T3.3 / T3.4）。

不依赖真实生图 API（dry_run 产占位 URL）：
- 注册器：内置 image_gen 已注册；重名注册 Fail-Fast；未注册路由抛错。
- SkillRegistry：默认 disabled 不激活；配置 enabled 后激活并可 dispatch。
- ImageGenSkill：外貌抽取（frontmatter / 正文小节）→ 占位 URL → portrait 回写。
- 记忆总线：订阅/发布、异常隔离、auto_on_update 事件驱动补图。
"""

import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import src.skills as skills
from src.memory.md_store import MdStore
from src.skills.base import Skill, SkillContext, SkillSettings
from src.skills.image_gen import ImageGenSkill
from src.skills.memory_bus import EVENT_CHARACTER_UPDATED, MemoryBus
from src.skills.registry import SkillRegistry, register


def _ctx(tmp: Path) -> tuple[SkillContext, MdStore]:
    store = MdStore(tmp / "novel", auto_git=False)
    return SkillContext(novel_id="skill-test", store=store, memory=None, registry=None), store


def _seed_char(store: MdStore, name: str, appearance_in_meta: bool) -> None:
    meta = {"title": name, "role": "主角"}
    if appearance_in_meta:
        meta["appearance"] = "银发红瞳的少年剑客"
        content = f"# {name}\n\n## 定位\n主角"
    else:
        content = f"# {name}\n\n## 定位\n主角\n\n## 外貌\n十五岁，黑发束起，青色长袍。\n\n## 能力\n剑法"
    store.write(f"settings/characters/{name}.md", content, metadata=meta)


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="novel-skill-"))
    try:
        # 1) 内置注册
        assert "image_gen" in skills.registered_names(), "image_gen 未自动注册"

        # 2) 重名注册 Fail-Fast
        try:
            @register
            class Dup(Skill):
                name = "image_gen"

                def run(self, **kw):
                    return {}
            raise AssertionError("重名注册未 Fail-Fast")
        except ValueError:
            pass

        ctx, store = _ctx(tmp)

        # 3) 默认 disabled → 不激活
        reg = SkillRegistry(ctx).build_enabled({})
        assert "image_gen" not in reg.active_names(), "默认应未启用"

        # 4) 未启用路由 → 抛错
        try:
            reg.dispatch("image_gen")
            raise AssertionError("未启用 dispatch 未抛错")
        except KeyError:
            pass

        # 5) 启用后激活 + dispatch（dry_run 占位 URL）
        _seed_char(store, "林风", appearance_in_meta=False)
        _seed_char(store, "柳青", appearance_in_meta=True)
        reg2 = SkillRegistry(ctx).build_enabled({"image_gen": {"enabled": True}})
        assert "image_gen" in reg2.active_names()
        out = reg2.dispatch("image_gen", character="林风")
        assert out["count"] == 1, out
        url = store.read("settings/characters/林风.md").metadata.get("portrait")
        assert url and url.startswith("placeholder://portrait/"), f"portrait 未回写: {url}"

        # 6) 外貌抽取：frontmatter 优先
        assert ImageGenSkill._extract_appearance({"appearance": "X"}, "## 外貌\nY") == "X"
        assert "十五岁" in ImageGenSkill._extract_appearance({}, "## 外貌\n十五岁，黑发\n\n## 能力\n剑")

        # 7) 全量：run() 无参扫描全部角色
        out_all = reg2.dispatch("image_gen")
        assert out_all["requested"] == 2 and out_all["count"] == 2, out_all

        # 8) 记忆总线：异常隔离 + auto_on_update 订阅驱动
        bus = MemoryBus()
        hit = {"n": 0}

        def boom(ev, pl):
            raise RuntimeError("skill 爆炸")

        def ok(ev, pl):
            hit["n"] += 1

        bus.subscribe("e", boom)
        bus.subscribe("e", ok)
        bus.publish("e", {})  # boom 被隔离，ok 仍执行
        assert hit["n"] == 1, "异常未隔离或后续订阅被中断"

        reg3 = SkillRegistry(ctx).build_enabled(
            {"image_gen": {"enabled": True, "auto_on_update": True}})
        assert reg3.bus.subscriber_count(EVENT_CHARACTER_UPDATED) == 1, "auto_on_update 未订阅"

        print("skills-ok")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
