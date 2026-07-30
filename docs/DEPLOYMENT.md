# 多环境部署指南（v1.0 / M3 交付物）

多 Agent 小说生成系统的 DEV / PROD 双环境部署说明。对应实施计划书 §300
「M3 结束时 DEV/PROD 双环境部署验证通过」。

---

## 1. 环境准备

- Python 3.12 / 3.13（开发环境使用 conda env `langchain1.2`）
- 安装依赖：

```bash
pip install -r requirements.txt
```

可选增强：

| 能力 | 依赖 | 说明 |
|------|------|------|
| 本地中文嵌入 BGE-M3 | `pip install FlagEmbedding` | `embedding.type=local_bge` 时必需 |
| PROD 向量库 Milvus | `pip install pymilvus` | `vector_store.type=milvus` 时必需 |

---

## 2. 密钥与 .env

复制 `.env.example` 为 `.env`，填入真实密钥（`.env` 不入库）：

```bash
cp .env.example .env
```

支持任意 OpenAI 兼容 API（DeepSeek / GPT / 通义 / Kimi / 智谱 / 硅基流动 / Ollama 等）。
模型档位在 `configs/models.yaml` 中配置，密钥用 `${ENV_VAR}` 占位符从环境注入。

> **降级容错（fallback）**：`roles.<角色>.fallback` 可选配置独立的备用接入点
> （携带自身 `provider` / `model` / 可选 `temperature` / `max_tokens`），主接入点
> 调用抛 `ProviderError` 时自动切换；主备双失败则抛合并错误。启动探活对主接入点
> **Fail-Fast**、对 fallback 仅 **warn-only**（备用点不通仍可启动）。fallback 的
> `provider` 必须已在 `providers` 中定义，否则配置校验 Fail-Fast。
>
> **可追溯性**：每章草稿 frontmatter 记录实际生成的 `model`（`provider/model` 格式）
> 与 `used_fallback` 标记；一旦触发降级，Web 审阅页与 CLI 人审/`status` 均以醒目标识
> 提示「已降级备用接入点」，便于人工复核降级章节质量。
>
> **多 provider 冒烟**：`tests/live_provider_switch.py` 覆盖两个场景——
> 场景 A（需 `DEEPSEEK_API_KEY`，始终运行）构造「不可达主接入点 + DeepSeek 备用」，
> 断言自动降级且 `used_fallback is True`；场景 B（真实第二 provider，可选）在本机
> Ollama 可用时以 `ollama` 直出并断言 `used_fallback is False`，不可用则优雅跳过。
> 启用场景 B 的前置：安装并启动 Ollama（默认 `http://localhost:11434`）→
> `ollama pull qwen2.5:0.5b`（或用 `OLLAMA_MODEL` 覆盖，`OLLAMA_HOST`/`OLLAMA_PORT`
> 覆盖端点）→ 重跑脚本；Ollama 以 OpenAI 兼容端点 `http://localhost:11434/v1` 接入，
> 对应 `models.yaml` 中 `providers.ollama.type: openai_compat`。

> **Embedding 默认档**：`configs/models.yaml` 的 `embedding` 默认使用硅基流动
> `BAAI/bge-m3`（`openai_compat`，中文优化），需在 `.env` 配置 `EMBEDDING_API_KEY`。
> 离线/无 key 时可将 `embedding.type` 改回 `chroma_default`（零依赖）或 `local_bge`
> （本地推理，需 `pip install FlagEmbedding`）。切换 embedding 模型后须执行
> `rebuild-index` 全量重建向量索引。

---

## 3. 分层配置体系（T3.1）

配置加载顺序（`src/config/app_config.py`）：

1. 读取 `configs/base.yaml`（公共基线，含 `version`）。
2. 由环境变量 `APP_ENV`（`dev` / `prod`，默认 `dev`）选择 `configs/<env>.yaml` 覆盖层。
3. Deep Merge：字典递归合并，标量/列表整体覆盖。
4. 解析 `${ENV_VAR}` 占位符（未设置的变量保留原文，在探活/构造期暴露）。
5. pydantic schema 校验（**Fail-Fast**：字段缺失/类型错误/环境非法立即抛错）。

| 环境 | 向量库 | 日志级别 | 用途 |
|------|--------|----------|------|
| `dev`（默认） | ChromaDB（本地持久化 `data/runtime/chroma`） | DEBUG | 开发调试 |
| `prod` | Milvus（`host`/`port` 从环境变量注入） | WARNING | 生产部署 |

查看当前生效配置：

```bash
python -m src.cli.main config              # 默认 dev
$env:APP_ENV="prod"; python -m src.cli.main config   # PowerShell 切 prod
```

---

## 4. DEV 环境部署（ChromaDB）

DEV 为默认环境，零外部依赖，向量库落地本地目录。

```bash
# 1) 探活模型可用性
python -m src.cli.main probe

# 2) 创建小说 → 大纲确认 → 逐章生成审阅（CLI）
python -m src.cli.main create --novel-id my-novel --chapters 30

# 3) 断点续写
python -m src.cli.main resume --novel-id my-novel

# 4) 指标查看（伏笔回收率 / 一次通过率）
python -m src.cli.main status --novel-id my-novel

# 5) Web 审阅系统（T2.1）
python -m src.web.server --novel-id my-novel --host 127.0.0.1 --port 8000
```

> Web 服务为前台阻塞进程；测试/演示结束后请 Ctrl+C 终止并确认端口释放。

DEV 部署自检：

```bash
python tests/deploy_verify.py        # 输出 deploy-verify-ok
```

---

## 4b. 卷级并行模式（T2.2）与 Skill 扩展（T3.3）

### 卷级并行

对多卷长篇（如 30 章），可用 `--parallel` 启用卷级并行：大纲阶段后按卷依赖
（`depends_on`）拓扑分波，同一波次内互不依赖的卷并行起草（writer→editor 自动
分级重写），合并后按章节号升序**逐章人审**（D4 不妥协），波次含多卷时执行
**跨卷一致性合并审查**（R2，报告落盘 `reviews/cross-vol-wave-NN.review.md`）。

```bash
# 并行创建（大纲人审 → 波次并行起草 → 逐章人审 → 跨卷审查）
python -m src.cli.main create my-novel --brief "..." --chapters 30 --parallel

# 并行续跑（以 MD 事实源自证断点：status=approved 章节跳过、既有大纲/跨卷报告复用）
python -m src.cli.main resume my-novel --parallel

# 预览调度波次（不执行生成）
python -m src.cli.main schedule my-novel
```

并行模式不依赖 LangGraph 检查点，中断后重跑同一命令即恢复。`--workers N`
可指定并行线程上限（默认按波次卷数自适应）。

### Skill 扩展

Skill 以插件式接入，不侵入核心生成流程；在 `configs/<env>.yaml` 的 `skills`
段以 `enabled: true` 启用，并通过记忆总线事件（章节定稿 / 角色更新）自动触发。

```bash
# 列出已注册 Skill 及启用状态
python -m src.cli.main skills my-novel

# 手动执行指定 Skill（如为角色生成立绘）
python -m src.cli.main skill-run my-novel image_gen --args '{"name": "林尘"}'

# 完本导出（TXT/EPUB，纯本地零依赖，基线默认启用）
python -m src.cli.main skill-run my-novel export --args '{"format": "epub"}'

# 章节翻译（走 chat_as 复用降级容错，有 LLM 成本，基线默认关闭）
python -m src.cli.main skill-run my-novel translate --args '{"chapter": 1, "target_lang": "English"}'
```

内置扩展 Skill 详见 `docs/SKILL_GUIDE.md`：`export`（合并定稿章节为 TXT/EPUB）、
`translate`（逐章翻译落盘 `translations/<lang>/`）。
---


## 5. PROD 环境部署（Milvus）

### 5.1 前置

- 一台可达的 Milvus 服务（standalone 或集群）。
- 安装 `pip install pymilvus`（未安装时后端构造会抛出明确的前置依赖 RuntimeError）。
- 注入连接环境变量：

```bash
export APP_ENV=prod
export MILVUS_HOST=milvus.prod.internal
export MILVUS_PORT=19530
```

`configs/prod.yaml` 中 `host: ${MILVUS_HOST}` / `port: ${MILVUS_PORT}` 会在配置加载期解析。
若变量缺失，占位符保留原文，构造 Milvus 客户端时报错（不静默兜底）。

### 5.2 数据迁移（ChromaDB → Milvus）

从 DEV 的 ChromaDB 迁移已嵌入向量到 PROD 的 Milvus，**不重新嵌入**，保真向量与元数据：

```bash
python scripts/migrate_chroma_to_milvus.py --novel-id my-novel
```

### 5.3 后端切换原理

`src/memory/vector_factory.build_vector_index()` 依据 `vector_store.type` 选择
`VectorIndex`(ChromaDB) 或 `MilvusIndex`(Milvus)。两者接口完全一致
（`upsert_document` / `delete_document` / `clear` / `query` / `get_corpus` / `count`），
故上层 `MemoryManager` 及编排链路**零改动**即可切换。

---

## 6. 部署验证

`tests/deploy_verify.py` 覆盖双环境部署验证（离线自证）：

- **DEV**：分层配置解析（version/environment/vector_store=chroma）→ 工厂构造
  `VectorIndex` → ChromaDB upsert/query 往返成功。
- **PROD**：未注入环境变量时占位符保留原文；注入后 `${ENV_VAR}` 正确解析为
  milvus host/port；工厂正确路由到 Milvus（未装 pymilvus 时给出明确前置依赖报错）。
- **非法 `APP_ENV`** → Fail-Fast（ValueError）。

真实 Milvus 端到端读写需在具备 Milvus 服务 + `pymilvus` 的 PROD 主机上，
执行 §5.2 迁移后运行 `status` 验证检索命中，或直接跑 `tests/live_milvus_e2e.py`
（见§7）——此为外部基础设施，不在本机沙箱内。

### 全量回归

```bash
python tests/test_units.py
python tests/test_foreshadowing.py
python tests/test_skills.py
python tests/test_vector_backend.py
python tests/test_app_config.py
python tests/test_hybrid.py
python tests/test_scheduler.py
python tests/test_parallel_runner.py
python tests/test_fallback.py
python tests/test_export_translate.py
python tests/test_web_crossvol.py
python tests/e2e_mock.py
python tests/smoke_graph.py
python tests/smoke_memory.py
python tests/deploy_verify.py
```

全部输出 `*-ok` 且退出码 0 视为回归通过。

---

## 7. v1.0 遗留验证项（Milvus 端到端 / 并行压测 / Ollama 场景 B）

以下三项**代码已实现、回归已 Mock 覆盖，但依赖外部基础设施（Milvus 服务 /
真实 API 成本 / 本地 Ollama）尚未真实验证**，为 v1.0 收尾的正式遗留项
（对应实施计划书 §10.2）。相关脚本均在前置未满足时优雅跳过（退出码 0）。

前置条件总览：

| # | 遗留项 | 前置条件 | 成本 | 验证入口 |
|---|--------|----------|------|----------|
| 1 | Milvus 端到端 + 迁移 | Docker（Milvus standalone，端口 19530）+ `pip install pymilvus` | 免费 | `tests/live_milvus_e2e.py`，见 §7.1 |
| 2 | 大规模并行压测 | 真实 `DEEPSEEK_API_KEY` + `EMBEDDING_API_KEY`，多独立卷大纲 | 约 50-150 元 API 费 | `create --parallel`，见 §7.2 |
| 3 | Ollama 本地直出（场景 B） | 安装 Ollama + `ollama pull qwen2.5:0.5b`（端口 11434） | 免费 | `tests/live_provider_switch.py`，见 §7.3 |

### 7.1 Milvus 端到端冒烟

1. 安装依赖：`pip install pymilvus`（已在 `requirements.txt` 以可选注释列出）。
2. 启动 Milvus（standalone / docker-compose，默认监听 `localhost:19530`）。
3. 跑冒烟：`python tests/live_milvus_e2e.py`（可用 `MILVUS_HOST`/`MILVUS_PORT` 覆盖端点）。
   - 脚本用零依赖 `ChromaDefaultEmbedder`（无需 `EMBEDDING_API_KEY`）对真实 `MilvusIndex`
     做 upsert→query→max_chapter 过滤→get_corpus→clear 往返，输出 `milvus-e2e-ok`。
4. 生产数据迁移：`APP_ENV=prod` + 注入 `MILVUS_HOST`/`MILVUS_PORT` 后，用
   `scripts/migrate_chroma_to_milvus.py --novel-id <id>` 将 dev 档 Chroma 向量零重嵌迁入，
   再以 `APP_ENV=prod` 跑 CLI `status` 抽检检索命中。

### 7.2 大规模并行压测

并行机制已由 `tests/test_scheduler.py` / `tests/test_parallel_runner.py` 以 Mock 全覆盖
（拓扑分波、卷间并行、断点续跑、打回重稿）。真实 API 压测需真实 `DEEPSEEK_API_KEY`
与 embedding key，步骤：

1. 大纲需含多个 `depends_on` 上彼此独立的卷（同一波次才能真并行）。
2. 无人值守：以自动通过回调驱动（参考 `tests/live_e2e_run.py` 的 `_auto_decision`，
   作为 `run_parallel` 的 `outline_cb`/`review_cb` 传入）。
3. 并发度：CLI `create --parallel --workers N`（`--workers 0` = 自适应取 `min(卷数, 4)`）；
   真实并行度又受同一波次独立卷数限制（见 `scheduler.parallel_draft_wave`）。
4. 落盘经 `store_lock` 串行化（Git 提交非线程安全），LLM 调用仍并行；瓶颈在 LLM，
   锁开销可忽略。采集每波耗时与总时长（`run_parallel` 提供 `wave_report_cb`）评估加速比。

### 7.3 Ollama 本地模型直出（多 provider 场景 B）

验证 D3 "本地模型（Ollama 等）可挂载"承诺：以 Ollama 作为主接入点直出
（断言 `used_fallback is False`，即非降级路径）。前置步骤与端点配置详见
§2 「多 provider 冒烟」：安装并启动 Ollama → `ollama pull qwen2.5:0.5b` →
`python tests/live_provider_switch.py`。场景 A（构造降级）不依赖 Ollama，
始终随脚本运行。
