# v1.0 验收报告（三指标测量）

> 对应 `docs/v1.0-实施计划书.md` §7 验收指标。测量日期见 Git 提交记录。
> 代表性数据集：**full-30b**（30 章完本，卷级结构，含伏笔埋设/回收全链路）。

---

## 1. 三项验收指标结果

| 指标 | 目标 | full-30b 实测 | 结论 | 测量方式 |
|------|------|---------------|------|----------|
| 一次通过率 | ≥ 70% | **100%**（30/30） | ✅ PASS | 离线读章节 frontmatter `first_review_passed` |
| 伏笔回收率 | ≥ 90%（完本） | **100%**（41/41） | ✅ PASS | 离线读 `settings/foreshadowing.md` items status |
| 设定矛盾密度 | ≤ 3 处/万字 | **0.00 处/万字** | ✅ PASS | LLM 抽检（editor，每 5 章 1 章，共 6 章 20648 字） |

设定矛盾抽检明细（`tests/consistency_check.py full-30b 30`）：

```
ch-005: 2595字 硬冲突=0    ch-010: 3094字 硬冲突=0
ch-015: 2621字 硬冲突=0    ch-020: 3580字 硬冲突=0
ch-025: 2253字 硬冲突=0    ch-030: 6505字 硬冲突=0
综合密度=0.00 处/万字（目标≤3）→ PASS
```

---

## 2. 旁证数据集（横向参照）

| 数据集 | 章数 | 一次通过率 | 伏笔回收率 | Editor 均分 | 备注 |
|--------|------|------------|------------|-------------|------|
| full-30b | 30 | 100% | 100%（41/41） | 6.99 | 主验收数据集（完本） |
| live-e2e-10 | 10 | 100% | 92%（23/25） | 6.85 | 10 章真实链路 |
| full-30 | 30 | 100% | 50%（43/86） | 6.37 | 早期数据集，伏笔表含超期/未回收项，未达标，仅存档参照 |

> full-30 伏笔回收率偏低源于其伏笔表存在 `resolve_ch` 超出总章数的不可达条目
> 与未回收项，属早期数据；以 full-30b 为完本验收基准。

---

## 3. 复现命令

```bash
# 离线指标（一次通过率 / 伏笔回收率）
python -m src.cli.main status full-30b

# 设定矛盾密度（LLM 抽检，需 DEEPSEEK_API_KEY）
python tests/consistency_check.py full-30b 30
```

---

## 4. 真实环境验证（阶段二/三补录）

### 4.1 阶段二：本机免费验证（Ollama + Milvus）

| 验证项 | 结果 | 说明 |
|--------|------|------|
| Ollama 本地接入（场景 B） | ✅ | v0.32.5 + qwen2.5:0.5b，`live_provider_switch.py` 主备切换验证通过 |
| Milvus 端到端 | ✅ | standalone v2.4.23 Docker 部署，`live_milvus_e2e.py` 写入/检索/过滤/导出/清空全过 |
| Chroma→Milvus 迁移 | ✅ | full-30b 103 块原始向量零重嵌迁移，迁移后 count/检索召回一致 |
| prod 档验证 | ✅ | APP_ENV=prod 下 config/status/工厂真连 Milvus 三步全过 |

**真实缺陷修复**：Milvus 默认 Bounded 一致性导致 upsert 后立即 count/query 读旧快照，
`src/memory/milvus_index.py` 建集合已改为 `consistency_level="Strong"`，与 Chroma 同步语义对齐（迁移脚本同步）。

**环境约束沉淀**：服务端 v2.4.x 须配 `pymilvus~=2.4.0` + `setuptools<81`，详见 requirements.txt 注释。

### 4.2 阶段三：真实 API 并行压测（live-par3，DeepSeek）

缩小版压测：3 个零依赖独立卷 × 每卷 3 章（共 9 章，单章目标 1200 字）。

| 验证项 | 结果 | 证据 |
|--------|------|------|
| 卷级真并行 | ✅ | 3 卷同波起草，**加速比 2.27x**（串行等价 277s → 波次墙钟 122s） |
| 断点续跑 | ✅ | 4/9 章时中断，resume 精准识别已完成章节，整卷跳过只补剩余卷 |
| 人工打回重稿 | ✅ ×2 | 携人工意见重稿后均通过（ch-001 重稿 9.25 分；ch-006 第 4 稿 8.0 分） |
| 自动分级重写 | ✅ | 真实触发 partial_rewrite 与 full_rewrite（ch-008 总分 4.5 抛稿重写） |
| 跨卷一致性审查 R2 | ✅ | 抓出 4 个真实冲突（2 个 major：跨卷角色时间线矛盾），报告落盘 reviews/ |
| export Skill | ✅ | 全书 TXT 导出（9 章 / 23522 字） |
| translate Skill | ✅ | DeepSeek 真实翻译 ch-001 → 英文（ASCII 占比 99%） |
| 质量指标 | ✅ | 一次通过率 **78%**（目标 ≥70%），Editor 均分 7.58 |

---

## 5. 遗留项（非阻塞，待条件满足后执行）

| 遗留项 | 触发条件 | 操作 |
|--------|----------|------|
| image_gen 真实生图 | 配置 OpenAI 兼容生图端点后 | `dry_run=false` 为 2-3 角色生图，验证 URL 回写角色 MD（本轮按指示跳过） |
| ~~BGE-M3 中文 embedding~~ | ✅ 已完成（v2.0 P0） | 已切 openai_compat + rebuild-index（1024 维）；同义召回验证通过（"让时间倒退的能力"→"时间回溯"设定精准命中） |
| 完整规模压测 | 需验证多波次依赖调度时 | 30-50 章含 `depends_on` 链的 brief（预算 30-80 元；缩小版已证明单波次链路） |

---

## 6. 结论

full-30b 三项验收指标全部达标（100% / 100% / 0.00 处每万字），v1.0 生成质量
满足实施计划书 §7 的验收门槛。

叠加阶段二/三真实环境验证：Ollama 本地接入、Milvus prod 档（含 Strong 一致性缺陷修复）、
卷级并行（2.27x）、断点续跑、人审打回、跨卷审查、export/translate 均闭环，
v1.0 全部交付项验收完成；遗留项见 §5，均为待外部条件的非阻塞项。

---

## 7. v2.0 P4 四特性交付验收

四阶段均独立提交，零新增第三方依赖；每阶段新测试全绿 + 全量回归（最终 13 项）通过。

| 阶段 | 特性 | 提交 | 新增测试 | 关键验证点 |
|------|------|------|----------|------------|
| P4-A | 对话协商协作模式 | 5a08d5b | test_negotiation.py（23 断言） | partial_rewrite 时 Writer 逐条回应→Editor 仲裁→定向修订；全 waive 直接送人审；异常回退旧 digest；重试上限改读 `generation.max_partial_retries/max_full_retries` 配置（修复硬编码偏差）；开关 `negotiation_enabled` 默认关 |
| P4-B | 多书管理与书架 | 92198c8 | test_bookshelf.py（22 断言） | SessionHub 多会话并存（线程锁）；`GET/POST /api/books` 列举/新建；全部 `/api/*` 支持 `novel` 参数路由，缺省兼容旧行为；前端书架面板 + 顶栏切书；浏览器冒烟通过（Browser 子代理截图验证） |
| P4-C | EPUB 导出增强 | d894657 | test_export_translate 扩展至 6 场景 47 断言 | 封面自动探测/打包（meta cover + cover.xhtml spine 首项）；多卷两级 ncx 嵌套 navPoint（单卷平铺）；dc:creator 按 frontmatter 出现/省略 + dc:date；仍仅标准库 zipfile |
| P4-D | 风格一致性引擎 | 23ffcb7 | test_style.py（16 断言） | settings/style.md 文风指纹（MD 唯一事实源、人工可编辑）；大纲批准后幂等生成；Writer/Editor 提示词注入；文风偏离以 prose 维度 issue（『文风：』前缀）传导进修订指令；挂接点异常隔离不阻塞主流程 |

全量回归清单（13 项全 PASS）：test_units / e2e_mock / test_parallel_runner / test_scheduler /
test_state_board / test_web_review_ux / test_web_crossvol / test_revision / test_export_translate /
test_skills / test_negotiation / test_bookshelf / test_style。

取舍备忘：协商模式默认关闭（每次 partial_rewrite 多 2 次 LLM 调用）；Editor 评分阈值（8/6）
本期不配置化；风格指纹为「一次生成 + 人工编辑」静态模式；多书路由用 query 参数保证兼容。
