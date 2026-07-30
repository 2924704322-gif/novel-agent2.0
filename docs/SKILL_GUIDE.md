# Skill 扩展开发指南（v1.0 / M3 交付物）

Skill 扩展框架（T3.3）让新功能（立绘、翻译、导出、TTS 等）以**插件式**接入，
不侵入核心生成流程。本指南说明如何开发、注册、配置与联动一个 Skill，
并以内置的 `ImageGenSkill`（T3.4 立绘）为范例。

---

## 1. 架构总览

| 组件 | 文件 | 职责 |
|------|------|------|
| `Skill` | `src/skills/base.py` | 抽象基类：声明 `name` / `SettingsModel` / 实现 `run()` |
| `SkillSettings` | `src/skills/base.py` | 配置基类（pydantic 校验，内置 `enabled` 开关） |
| `SkillContext` | `src/skills/base.py` | 注入运行时依赖：`novel_id` / `store` / `memory` / `registry` |
| `register` / `_REGISTRY` | `src/skills/registry.py` | 类装饰器登记 + name→类 路由表（重名 Fail-Fast） |
| `SkillRegistry` | `src/skills/registry.py` | 构造已启用实例 + 绑定记忆总线 + `dispatch()` 路由 |
| `MemoryBus` | `src/skills/memory_bus.py` | 事件总线：`subscribe` / `publish`（回调异常隔离） |

内置 Skill 在 `src/skills/__init__.py` 导入时通过 `@register` 自动登记。

---

## 2. 开发一个 Skill（四步）

### 2.1 定义配置

继承 `SkillSettings`，追加自有字段（pydantic 自动校验，Fail-Fast）：

```python
from src.skills.base import SkillSettings

class TranslateSettings(SkillSettings):
    enabled: bool = False       # 可选扩展建议默认关闭
    target_lang: str = "en"
    model: str = "gpt-4o-mini"
```

### 2.2 实现 Skill 并注册

```python
from typing import Any, ClassVar
from src.skills.base import Skill, SkillContext
from src.skills.registry import register

@register
class TranslateSkill(Skill):
    name: ClassVar[str] = "translate"          # 全局唯一，重名注册抛 ValueError
    SettingsModel: ClassVar[type] = TranslateSettings

    def run(self, chapter: int, **kwargs: Any) -> dict:
        doc = self.context.store.read(f"chapters/ch-{chapter:03d}.md")
        # ... 调用 self.context.registry 取模型翻译 ...
        return {"chapter": chapter, "translated": True}
```

要点：
- `name` 必填且全局唯一（`register` 对重名 Fail-Fast）。
- `run(**kwargs)` 返回结构化 `dict`。
- 通过 `self.context` 访问 MD 存储 / 记忆 / 模型注册表；`self.settings` 读配置。

### 2.3 触发注册

在 `src/skills/__init__.py` 追加副作用导入，使模块加载即登记：

```python
from src.skills import translate  # noqa: F401
```

### 2.4 配置启用

Skill 默认按 `enabled` 开关决定是否激活。装配时传入配置字典：

```python
from src.skills.registry import SkillRegistry

reg = SkillRegistry(context).build_enabled({
    "translate": {"enabled": True, "target_lang": "en"},
})
result = reg.dispatch("translate", chapter=1)   # 未启用/未注册 → KeyError
```

### 2.5 运行时装配与 CLI

实际运行时无需手动构造：`src/orchestrator/bootstrap.build_pipeline()` 会创建
`MemoryBus`，读取 `configs/<env>.yaml` 的 `skills` 段调用 `build_enabled()`，
并把 `bus` / `skills` 注入 `Pipeline`。章节定稿（`finalize_chapter`）与大纲确认
时由编排层 `publish` 事件，已启用且订阅的 Skill 被自动回调。

`configs/<env>.yaml` 示例：

```yaml
skills:
  image_gen:
    enabled: true       # base.yaml 基线为 false；dev.yaml 开启
    dry_run: true
    auto_on_update: true   # 订阅 character_updated，角色更新自动补图
```

CLI 直接查看/执行：

```bash
python -m src.cli.main skills my-novel                              # 列出注册与启用状态
python -m src.cli.main skill-run my-novel image_gen --args '{"name": "林尘"}'
```

---

## 3. 记忆总线联动（可选）

Skill 可订阅记忆事件，实现「章节提交 / 角色更新 / 大纲确认」后自动触发。

内置事件常量（`src/skills/memory_bus.py`）：

| 常量 | 值 | 触发时机 |
|------|-----|----------|
| `EVENT_CHAPTER_COMMITTED` | `chapter_committed` | 章节人审通过并回写后 |
| `EVENT_CHARACTER_UPDATED` | `character_updated` | 角色档案更新后 |
| `EVENT_OUTLINE_APPROVED` | `outline_approved` | 大纲确认后 |

在 Skill 中声明订阅并处理：

```python
from src.skills.memory_bus import EVENT_CHARACTER_UPDATED

class TranslateSkill(Skill):
    def subscribed_events(self) -> list[str]:
        return [EVENT_CHARACTER_UPDATED] if self.settings.enabled else []

    def handle_event(self, event: str, payload: dict) -> None:
        name = payload.get("name")
        # ... 收到事件后的处理 ...
```

`SkillRegistry.build_enabled()` 会把 `subscribed_events()` 自动挂到总线。
发布方（编排/记忆层）调用 `reg.bus.publish(EVENT_CHARACTER_UPDATED, {"name": "林风"})` 即触发。
**回调异常被总线隔离**：一个订阅者抛错不影响其余订阅者与主流程。

---

## 4. 范例：ImageGenSkill 立绘（T3.4）

`src/skills/image_gen.py`，`name = "image_gen"`，演示完整能力：

- **外貌抽取**：优先角色 frontmatter 的 `appearance` / `外貌` / `portrait_prompt` 字段，
  缺失则回退正则解析正文「## 外貌」小节。
- **生图**：OpenAI 兼容 images API（DALL·E / SD-WebUI / 硅基流动等）；
  默认 `dry_run=True` 产占位 URL，无需真实 API 即可演示与测试。
- **回写**：将 URL 写入角色 MD 的 `portrait` frontmatter 字段。
- **事件驱动**：配置 `auto_on_update=True` 时订阅 `character_updated`，角色更新自动补图。

调用示例：

```python
reg = SkillRegistry(ctx).build_enabled({
    "image_gen": {"enabled": True, "dry_run": True},
})
reg.dispatch("image_gen", character="林风")   # 单个角色
reg.dispatch("image_gen")                       # 全量扫描 settings/characters
```

真实生图配置（`ImageGenSettings`）：`base_url` / `api_key` / `model` / `size` /
`style_suffix` / `dry_run=False`。

---

## 5. 内置扩展 Skill：导出与翻译（C 阶段）

C 阶段随框架附带两个开箱即用的 Skill，示范「零依赖本地产物」与「消费
ModelRegistry」两类典型接入方式。

### 5.1 ExportSkill 完本导出（`src/skills/export.py`，`name = "export"`）

将 `status=approved` 的章节按 `(volume, chapter)` frontmatter 升序合并导出为
**TXT** 或 **EPUB**。书名取 `settings/outline.md` 的 `title`（缺失回退 novel_id），
正文自动剥离首个 Markdown 标题避免与章节标题重复。**EPUB 仅用标准库 `zipfile`
构造合法 EPUB 2.0.1（mimetype/container/opf/ncx/xhtml），无第三方依赖**。

EPUB 增强（v2.0 P4-C）：

- **封面**：`cover_path` 显式指定（相对路径基于小说根目录），缺省自动探测
  `settings/cover.jpg|.jpeg|.png`。存在时打包 `OEBPS/images/cover.*`，opf 加
  `<meta name="cover" .../>` 与 cover.xhtml 封面页（spine 首项）；不存在则跳过不阻塞。
- **卷级目录**：多卷书 toc.ncx 生成两级 navPoint（卷节点 → 章节点），卷名取
  `settings/outline.md` frontmatter `volumes` 数组的标题，缺失回退「第 N 卷」；
  全书仅 1 卷时维持平铺。
- **元数据**：opf 增加 `<dc:creator>`（outline frontmatter `author`，缺省省略该标签）
  与 `<dc:date>`。

配置（`ExportSettings`，`base.yaml` 基线默认启用，纯本地零成本）：

```yaml
skills:
  export:
    enabled: true
    format: txt              # 默认格式：txt / epub
    include_unapproved: false # 是否纳入未定稿章节
    auto_export_on_finale: false # 订阅记忆总线：末章定稿时自动全书导出
    # cover_path: null        # 封面图路径；缺省自动探测 settings/cover.jpg|.png
    # output_dir: null        # 缺省为小说根目录下 exports/
```

```bash
# 导出为 EPUB（run 参数覆盖配置默认值）
python -m src.cli.main skill-run my-novel export --args '{"format": "epub"}'
```

`run(format=None, output_path=None, include_unapproved=None)` 返回
`{format, path, title, chapters, words}`；产物默认落 `exports/<novel_id>.<fmt>`。

**记忆总线联动**：设 `auto_export_on_finale: true` 后订阅 `chapter_committed`，
仅当末章（`is_finale`）定稿时自动触发一次全书导出，避免逐章重复导出。

### 5.2 TranslateSkill 章节翻译（`src/skills/translate.py`，`name = "translate"`）

逐章调用 `SkillContext.registry.chat_as(role)` 翻译为目标语言（**复用 C1 降级
容错**），保留分段结构，结果写入 `translations/<slugify(lang)>/ch-NNN.md`。因产生
LLM 调用成本，`enabled` 基线默认关闭。

配置（`TranslateSettings`）：

```yaml
skills:
  translate:
    enabled: false
    target_lang: English     # 自然语言名，直接进提示词
    role: editor             # 使用的模型角色（editor 温度低、忠实度高）
    output_subdir: translations
    include_unapproved: false
    auto_on_commit: false    # 订阅记忆总线：章节定稿后自动翻译该章（需 enabled=true）
```

```bash
# 翻译指定章节（未指定 chapter/chapters 时翻译全部已定稿章节）
python -m src.cli.main skill-run my-novel translate --args '{"chapter": 1, "target_lang": "English"}'
```

`run(chapter=None, chapters=None, target_lang=None, include_unapproved=None)` 返回
`{target_lang, output_dir, translated_chapters, count}`。

**记忆总线联动**：同时设 `enabled: true` 与 `auto_on_commit: true` 后订阅
`chapter_committed`，每章定稿后自动翻译该章（有 LLM 成本，因此需显式双开）。

---

## 6. 测试

`tests/test_skills.py` 覆盖：注册 / 重名 Fail-Fast / 默认 disabled 不激活 /
未启用 dispatch 抛错 / 启用后占位 URL 回写 / 外貌抽取（frontmatter 优先与正文回退） /
全量扫描 / 记忆总线异常隔离 / `auto_on_update` 事件订阅。

```bash
python tests/test_skills.py     # 输出 skills-ok
```

`tests/test_export_translate.py` 覆盖导出/翻译两个扩展 Skill（6 场景 47 断言）：TXT 排除未定稿并剥离
标题 / EPUB `mimetype` 为首个 `ZIP_STORED` 条目且 spine 完整 / `include_unapproved`
纳入全部章节 / 翻译走 `chat_as` 并按语言分目录落盘（用 FakeRegistry，零 API 成本）/
**记忆总线订阅**（auto 开关控制订阅、非末章仅翻译、末章触发全书导出、回调异常隔离）/
**EPUB 增强（P4-C）**：封面打包与 meta cover、spine 首项 cover.xhtml、多卷嵌套 navPoint
与卷名回退、单卷平铺、dc:creator 按 frontmatter 出现/省略、dc:date 存在。

```bash
python tests/test_export_translate.py   # 输出 export-translate-tests-ok
```

新增 Skill 时建议照此模式补充单元测试（用 `dry_run` / stub 避免真实 API 成本）。
