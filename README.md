# Novel Agent 2.0 — 多 Agent 长篇小说生成系统

基于 **LangGraph** 的多 Agent 协作小说生成系统：Architect（大纲）→ Writer（写作）→ Editor（审校）→ Summarizer（摘要）流水线，人工审核关卡贯穿全程，配备 **Nuxt 3 主编工作台** 网页端。支持**全自动**与**互动创作（剧情卡选择）**两种创作模式。所有设定与正文以 **Markdown 为唯一事实源**，向量索引等运行时数据均可由 MD 重建。

## ✨ 核心特性

- **多 Agent 流水线**：大纲 → 逐章草稿 → 四维评分审校（不达标自动重写）→ 章节摘要 → 伏笔追踪
- **互动创作模式**：需求 → 世界观 Demo 逐字段编辑审核 → 确认入库 → 每章 3 张 AI 剧情卡 + 1 张自定义卡四选一 → AI 写章 → 人审通过才入库 → 自动进入下一章（Plotter Agent + 独立会话状态机，新角色隔离约束保障设定一致）
- **人审关卡**：大纲与每章草稿均可人工通过/打回（附意见），支持定向修改或整章重写
- **卷级并行**：多卷长篇按依赖分层调度、波次并行生成，跨卷一致性审查（提速 2x+）
- **断点续跑**：LangGraph SQLite checkpoint，中断后随时恢复；互动模式从 MD 事实源自证恢复选卡/审核断点
- **记忆层**：Chroma / Milvus 向量检索 + BM25 混合召回（jieba 中文分词），支撑长程上下文一致性
- **MD 唯一事实源**：章节、大纲、角色卡、伏笔台账、摘要、剧情卡全部为带 frontmatter 的 Markdown
- **Skill 扩展框架**：完本导出（TXT/EPUB）、章节翻译、角色立绘生图等；支持用户自定义创作约束 Skill（注入 Writer/Editor 提示词）
- **多模型接入**：OpenAI 兼容 / Anthropic 接入点按角色绑定（`configs/models.yaml`），支持 fallback

## 🖥️ 网页端（Nuxt 3 主编工作台）

8 个页面：书架 · 创作向导 · 互动创作 · 审稿工作台 · 阅读 · 数据看板 · 资料库 · 工具。

- 创作向导：创作模式选择（全自动/互动），世界观 Demo 五板块可编辑审核（书名/梗概/概要/主题/世界观/人物卡），同意后才写入资料库
- 互动创作：剧情卡四选一（可携意见重抽）、写作进度、章节审核（正文 + Editor 四维评分参考）、通过入库/打回重写
- 审稿工作台：轮询待审项，大纲分卷审阅、章节四维评分、与上一稿行级 diff、快捷意见
- Nitro BFF 代理 FastAPI（免 CORS），并直读 MD 事实源补齐角色/伏笔/摘要/导出接口

## 🚀 快速开始

### 环境要求

- Python 3.12+（依赖见 `requirements.txt`）
- Node.js 18+（网页端）
- 复制 `.env.example` 为 `.env`，填入模型 API Key

### 安装

```powershell
pip install -r requirements.txt
cd frontend
npm install            # 国内网络建议加 --registry=https://registry.npmmirror.com
```

### 一键启动网页端（Windows）

双击 `启动网页端.bat`：自动清理残留端口 → 后端 FastAPI（:8000）+ 前端 Nuxt（:3000）→ 自动打开浏览器。

手动启动：

```powershell
python -m src.web.server --novel-id demo-web --port 8000   # 后端
cd frontend; npm run dev                                    # 前端 http://localhost:3000
```

### CLI 用法

```powershell
python -m src.cli.main probe                       # 探活：验证各角色模型接入点
python -m src.cli.main create my-novel --brief "东方玄幻，冷峻剑修主角……"
python -m src.cli.main resume my-novel             # 断点续跑
python -m src.cli.main status my-novel             # 进度 / 伏笔回收率 / 一次通过率
python -m src.cli.main schedule my-novel           # 卷级并行调度计划
python -m src.cli.main rebuild-index my-novel      # 由 MD 全量重建向量索引
python -m src.cli.main skills my-novel             # 列出已注册 Skill
python -m src.cli.main skill-run my-novel export   # 运行 Skill（导出/翻译等）
```

## 📁 项目结构

```
├── configs/            # 分层配置（base/dev/prod 继承 + models.yaml 模型绑定）
├── data/novels/<id>/   # 每本书的 MD 事实源（用户数据，不入主仓库）
│   ├── settings/       #   大纲 outline.md、角色卡 characters/、伏笔 foreshadowing.md
│   ├── chapters/       #   分卷章节正文（frontmatter 含评分/状态/模型）
│   ├── interactive/    #   互动模式剧情卡与用户选择记录
│   ├── summaries/      #   章节摘要
│   └── reviews/        #   审查报告
├── data/custom_skills/ # 用户自定义创作约束 Skill（用户数据，不入主仓库）
├── src/
│   ├── agents/         # Architect / Writer / Editor / Summarizer / Plotter + 提示词
│   ├── orchestrator/   # LangGraph 图、卷级并行调度、断点恢复、互动模式驱动器
│   ├── memory/         # MD 存储、向量索引（Chroma/Milvus）、混合检索
│   ├── llm/            # 多提供商接入与结构化输出
│   ├── skills/         # 导出 / 翻译 / 生图 / 自定义约束 扩展
│   ├── web/            # FastAPI 网页后端（含互动会话状态机）
│   └── cli/            # Typer CLI
├── frontend/           # Nuxt 3 + TypeScript 主编工作台
├── docs/               # 实施计划书、前端设计方案、验收报告等
└── tests/              # 单测 + 冒烟 + live E2E
```

> 用户创作数据（`data/novels/`、`data/custom_skills/`）不随仓库分发；
> 每本小说目录内自动初始化独立 Git 仓库承担写作历史。

## ⚙️ 配置说明

- `configs/base.yaml` + `dev.yaml` / `prod.yaml`：分层继承（Deep Merge + Fail-Fast 校验），`APP_ENV` 切换
- `configs/models.yaml`：按 Agent 角色绑定模型接入点，支持多提供商与 fallback
- 向量后端：dev 档 ChromaDB（零部署）；prod 档 Milvus（版本约束见 `requirements.txt` 注释）

## 🧪 测试

```powershell
pytest tests/ -k "not live"      # 单测（不消耗 API 额度）
python tests/e2e_mock.py         # Mock 全链路
python tests/live_api_smoke.py   # 真实 API 冒烟（消耗额度）
```

## 📄 License

私人项目，未附加开源许可证。
