# Novel Agent 2.0 — 多 Agent 长篇小说生成系统

基于 **LangGraph** 的多 Agent 协作小说生成系统：Architect（大纲）→ Writer（写作）→ Editor（审校）→ Summarizer（摘要）流水线，人工审核关卡贯穿全程，配备 **Nuxt 3 主编工作台** 网页端。所有设定与正文以 **Markdown 为唯一事实源**，向量索引等运行时数据均可由 MD 重建。

## ✨ 核心特性

- **多 Agent 流水线**：大纲 → 逐章草稿 → 四维评分审校（不达标自动重写）→ 章节摘要 → 伏笔追踪
- **人审关卡**：大纲与每章草稿均可人工通过/打回（附意见），支持定向修改或整章重写
- **卷级并行**：多卷长篇按依赖分层调度、波次并行生成，跨卷一致性审查（提速 2x+）
- **断点续跑**：LangGraph SQLite checkpoint，中断后随时恢复
- **记忆层**：Chroma / Milvus 向量检索 + BM25 混合召回（jieba 中文分词），支撑长程上下文一致性
- **MD 唯一事实源**：章节、大纲、角色卡、伏笔台账、摘要全部为带 frontmatter 的 Markdown
- **Skill 扩展框架**：完本导出（TXT）、章节翻译、角色立绘生图等
- **多模型接入**：OpenAI 兼容 / Anthropic 接入点按角色绑定（`configs/models.yaml`），支持 fallback

## 🖥️ 网页端（Nuxt 3 主编工作台）

7 个页面：书架 · 创作向导 · 审稿工作台 · 阅读 · 数据看板 · 资料库 · 工具。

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
├── data/novels/<id>/   # 每本书的 MD 事实源
│   ├── settings/       #   大纲 outline.md、角色卡 characters/、伏笔 foreshadowing.md
│   ├── chapters/       #   分卷章节正文（frontmatter 含评分/状态/模型）
│   ├── summaries/      #   章节摘要
│   └── reviews/        #   审查报告
├── src/
│   ├── agents/         # Architect / Writer / Editor / Summarizer + 提示词
│   ├── orchestrator/   # LangGraph 图、卷级并行调度、断点恢复
│   ├── memory/         # MD 存储、向量索引（Chroma/Milvus）、混合检索
│   ├── llm/            # 多提供商接入与结构化输出
│   ├── skills/         # 导出 / 翻译 / 生图 扩展
│   ├── web/            # FastAPI 网页后端
│   └── cli/            # Typer CLI
├── frontend/           # Nuxt 3 + TypeScript 主编工作台
├── docs/               # 实施计划书、前端设计方案、验收报告等
└── tests/              # 单测 + 冒烟 + live E2E
```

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
