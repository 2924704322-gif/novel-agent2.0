<script setup lang="ts">
import type { CustomSkill, ModelConfigView, ModelRole } from '~/types/api'

const { show } = useToast()
const novelId = useNovelId()

const exportFmt = ref<'txt' | 'epub'>('txt')
const includeUnapproved = ref(false)
const transLang = ref('English')

// ---------- 自定义创作 Skill（全局，创作向导可选用） ----------
const skillPanel = ref(false)
const skills = ref<CustomSkill[]>([])
const editingId = ref('')          // 非空 = 编辑既有 Skill
const confirmDeleteId = ref('')    // 两次点击确认删除
const skForm = reactive({ title: '', content: '' })
const skSaving = ref(false)

async function loadSkills() {
  try {
    const data = await backendApi<{ skills: CustomSkill[] }>('/custom-skills')
    skills.value = data.skills
  } catch (e: any) {
    show(errMsg(e))
  }
}

function toggleSkillPanel() {
  skillPanel.value = !skillPanel.value
  if (skillPanel.value) loadSkills()
}

function editSkill(s: CustomSkill) {
  editingId.value = s.skill_id
  skForm.title = s.title
  skForm.content = s.content
}

function resetSkillForm() {
  editingId.value = ''
  skForm.title = ''
  skForm.content = ''
}

async function saveSkill() {
  if (!skForm.title.trim() || !skForm.content.trim()) {
    show('请先填写 Skill 名称与约束内容')
    return
  }
  skSaving.value = true
  try {
    if (editingId.value) {
      await backendApi(`/custom-skills/${editingId.value}`, {
        method: 'PUT',
        body: { title: skForm.title.trim(), content: skForm.content.trim() },
      })
      show('Skill 已更新')
    } else {
      await backendApi('/custom-skills', {
        method: 'POST',
        body: { title: skForm.title.trim(), content: skForm.content.trim() },
      })
      show('Skill 已创建，创作向导中可直接选用')
    }
    resetSkillForm()
    await loadSkills()
  } catch (e: any) {
    show(errMsg(e))
  } finally {
    skSaving.value = false
  }
}

async function removeSkill(s: CustomSkill) {
  if (confirmDeleteId.value !== s.skill_id) {
    confirmDeleteId.value = s.skill_id
    return
  }
  try {
    await backendApi(`/custom-skills/${s.skill_id}`, { method: 'DELETE' })
    show(`已删除 Skill「${s.title}」`)
    if (editingId.value === s.skill_id) resetSkillForm()
    await loadSkills()
  } catch (e: any) {
    show(errMsg(e))
  } finally {
    confirmDeleteId.value = ''
  }
}

// ---------- Agent 模型配置（configs/models.yaml，全局跨书生效） ----------
const modelPanel = ref(false)
const modelCfg = ref<ModelConfigView | null>(null)
const roleForms = reactive<Record<string, { provider: string; model: string; temperature: number }>>({})
const roleSaving = ref('')
const editingProvider = ref('')       // 非空 = 编辑既有接入点
const confirmDelProvider = ref('')    // 两次点击确认删除
const pvForm = reactive({ name: '', type: 'openai_compat', base_url: '', api_key: '' })
const pvSaving = ref(false)

function applyModelCfg(data: ModelConfigView) {
  modelCfg.value = data
  for (const r of data.roles) {
    roleForms[r.role] = { provider: r.provider, model: r.model, temperature: r.temperature }
  }
}

async function loadModelCfg() {
  try {
    applyModelCfg(await backendApi<ModelConfigView>('/model-config'))
  } catch (e: any) {
    show(errMsg(e))
  }
}

function toggleModelPanel() {
  modelPanel.value = !modelPanel.value
  if (modelPanel.value) loadModelCfg()
}

async function saveRole(r: ModelRole) {
  const f = roleForms[r.role]
  if (!f?.provider || !f.model.trim()) {
    show('请先选择接入点并填写模型名')
    return
  }
  roleSaving.value = r.role
  try {
    const data = await backendApi<ModelConfigView>(`/model-config/roles/${r.role}`, {
      method: 'PUT',
      body: { provider: f.provider, model: f.model.trim(), temperature: Number(f.temperature) },
    })
    applyModelCfg(data)
    show(`角色 ${r.role} 已改绑 ${f.provider}/${f.model.trim()}，下次生成任务即生效`)
  } catch (e: any) {
    show(errMsg(e))
  } finally {
    roleSaving.value = ''
  }
}

function editProvider(name: string) {
  const p = modelCfg.value?.providers.find(v => v.name === name)
  if (!p) return
  editingProvider.value = name
  pvForm.name = p.name
  pvForm.type = p.type
  pvForm.base_url = p.base_url
  pvForm.api_key = p.api_key   // 掩码/占位符回传时后端保持原密钥
}

function resetProviderForm() {
  editingProvider.value = ''
  pvForm.name = ''
  pvForm.type = 'openai_compat'
  pvForm.base_url = ''
  pvForm.api_key = ''
}

async function saveProvider() {
  const name = (editingProvider.value || pvForm.name).trim()
  if (!name) {
    show('请先填写接入点名称')
    return
  }
  pvSaving.value = true
  try {
    const data = await backendApi<ModelConfigView>(`/model-config/providers/${name}`, {
      method: 'PUT',
      body: { type: pvForm.type, base_url: pvForm.base_url.trim(), api_key: pvForm.api_key.trim() || 'none' },
    })
    applyModelCfg(data)
    show(`接入点 ${name} 已保存（密钥推荐用 \${ENV_VAR} 占位符，并在 .env 中配置）`)
    resetProviderForm()
  } catch (e: any) {
    show(errMsg(e))
  } finally {
    pvSaving.value = false
  }
}

async function removeProvider(name: string) {
  if (confirmDelProvider.value !== name) {
    confirmDelProvider.value = name
    return
  }
  try {
    const data = await backendApi<ModelConfigView>(`/model-config/providers/${name}`, { method: 'DELETE' })
    applyModelCfg(data)
    show(`接入点 ${name} 已删除`)
    if (editingProvider.value === name) resetProviderForm()
  } catch (e: any) {
    show(errMsg(e))
  } finally {
    confirmDelProvider.value = ''
  }
}

/** TXT 走 BFF 直接下载；EPUB 需后端 export skill */
function runExport() {
  if (exportFmt.value === 'txt') {
    const q = new URLSearchParams({
      novel: novelId.value,
      format: 'txt',
      include_unapproved: includeUnapproved.value ? '1' : '0',
    })
    window.open(`/api/export?${q}`, '_blank')
    show('TXT 导出已开始下载')
  } else {
    show('EPUB 导出依赖后端 export skill 接口（POST /api/skills/export/run），接入后开放')
  }
}

/** 以下能力依赖设计方案第六节待新增的后端接口：先探测，未提供则明确提示 */
async function runSkill(name: string, tip: string) {
  try {
    await backendApi(`/skills/${name}/run`, { method: 'POST', body: {} })
    show(`${tip}已提交`)
  } catch (e: any) {
    if (e?.status === 404 || e?.statusCode === 404) {
      show(`后端暂未提供 /api/skills 接口（设计方案第六节·高优先级），${tip}请先用 CLI skill-run`)
    } else {
      show(errMsg(e))
    }
  }
}

async function runOps(path: string, tip: string) {
  try {
    await backendApi(path, { method: 'POST', body: {} })
    show(`${tip}已提交`)
  } catch (e: any) {
    if (e?.status === 404 || e?.statusCode === 404) {
      show(`后端暂未提供 ${path} 接口（设计方案第六节·低优先级），${tip}请先用 CLI`)
    } else {
      show(errMsg(e))
    }
  }
}
</script>

<template>
  <div>
    <div class="grid g-auto">
      <div class="card tool-card">
        <h3 class="sec small">🧩 自定义 Skill</h3>
        <p class="desc">创建创作约束类 Skill（如文风约束），创作向导选用后逐章注入写作与审查，影响整本小说</p>
        <button class="btn btn-primary btn-sm" @click="toggleSkillPanel">
          {{ skillPanel ? '收起管理面板' : '管理 Skill' }}
        </button>
      </div>

      <div class="card tool-card">
        <h3 class="sec small">📦 完本导出</h3>
        <p class="desc">合并已定稿章节为 TXT / EPUB（TXT 由前端 BFF 直读 MD 生成，即点即下）</p>
        <select v-model="exportFmt" class="book-select">
          <option value="txt">TXT 文本</option>
          <option value="epub">EPUB 电子书</option>
        </select>
        <label class="small muted" style="display:flex;align-items:center;gap:6px;cursor:pointer">
          <input v-model="includeUnapproved" type="checkbox" style="accent-color:var(--accent)" /> 含未定稿章节
        </label>
        <button class="btn btn-primary btn-sm" @click="runExport">导出</button>
      </div>

      <div class="card tool-card">
        <h3 class="sec small">🌍 章节翻译</h3>
        <p class="desc">逐章翻译为目标语言（消耗 LLM 额度），产物存 translations/&lt;语言&gt;/</p>
        <select v-model="transLang" class="book-select">
          <option>English</option>
          <option>Japanese</option>
          <option>Korean</option>
          <option>French</option>
        </select>
        <button class="btn btn-primary btn-sm" @click="runSkill('translate', `翻译为 ${transLang} `)">翻译全书定稿章</button>
      </div>

      <div class="card tool-card">
        <h3 class="sec small">🤖 Agent 模型配置</h3>
        <p class="desc">查看/修改 Architect / Writer / Editor 各角色的 API 接入点与模型（全局跨书生效）</p>
        <button class="btn btn-primary btn-sm" @click="toggleModelPanel">
          {{ modelPanel ? '收起配置面板' : '管理模型配置' }}
        </button>
      </div>

      <div class="card tool-card">
        <h3 class="sec small">🔌 模型探活</h3>
        <p class="desc">验证 Architect / Writer / Editor 各角色接入点连通性</p>
        <button class="btn btn-ghost btn-sm" @click="runOps('/probe', '探活')">运行探活</button>
      </div>

      <div class="card tool-card">
        <h3 class="sec small">🔄 重建索引</h3>
        <p class="desc">切换 embedding 模型后由 MD 事实源全量重建向量索引</p>
        <button class="btn btn-ghost btn-sm" @click="runOps('/rebuild-index', '重建索引')">重建</button>
      </div>
    </div>

    <!-- Agent 模型配置面板 -->
    <div v-if="modelPanel" class="card skill-panel">
      <h3 class="sec small">🤖 Agent 模型配置</h3>
      <p class="small muted">
        配置存于 configs/models.yaml，全局跨书生效；保存后无需重启，下次生成任务即用新配置。
        密钥推荐用 ${ENV_VAR} 占位符并在 .env 中填写（不落明文）；直填明文时展示会掩码。
      </p>

      <template v-if="modelCfg">
        <h4 class="sec small">🎭 角色绑定</h4>
        <div class="skill-list">
          <div v-for="r in modelCfg.roles" :key="r.role" class="skill-item">
            <div class="skill-item-head model-role-row">
              <span class="tag">{{ r.role }}</span>
              <select v-model="roleForms[r.role].provider" class="book-select">
                <option v-for="p in modelCfg.providers" :key="p.name" :value="p.name">{{ p.name }}</option>
              </select>
              <input v-model="roleForms[r.role].model" class="model-input" placeholder="模型名，如 deepseek-chat" />
              <label class="small muted temp-label">温度
                <input v-model.number="roleForms[r.role].temperature" type="number" step="0.1" min="0" max="2" class="temp-input" />
              </label>
              <button class="btn btn-primary btn-sm" :disabled="roleSaving === r.role" @click="saveRole(r)">保存</button>
            </div>
            <p v-if="r.fallback" class="small muted" style="margin-top:6px">
              降级接入点：{{ r.fallback.provider }}/{{ r.fallback.model }}（保存时自动保留）
            </p>
          </div>
        </div>

        <h4 class="sec small">🔌 接入点（providers）</h4>
        <div class="skill-list">
          <div v-for="p in modelCfg.providers" :key="p.name" class="skill-item">
            <div class="skill-item-head">
              <strong>{{ p.name }}</strong>
              <span class="tag">{{ p.type }}</span>
              <span v-if="p.key_env_set === false" class="tag tag-warn">⚠ 环境变量未配置</span>
              <span style="flex:1"></span>
              <button class="btn btn-ghost btn-sm" @click="editProvider(p.name)">编辑</button>
              <button class="btn btn-sm" :class="confirmDelProvider === p.name ? 'btn-red' : 'btn-ghost'" @click="removeProvider(p.name)">
                {{ confirmDelProvider === p.name ? '确认删除？' : '删除' }}
              </button>
            </div>
            <p class="skill-preview small muted">{{ p.base_url || '（官方默认地址）' }} · 密钥：{{ p.api_key }}</p>
          </div>
        </div>

        <div class="skill-form">
          <h4 class="sec small">{{ editingProvider ? `✏️ 编辑接入点（${editingProvider}）` : '➕ 新建接入点' }}</h4>
          <div class="field" v-if="!editingProvider">
            <label>接入点名称（如 my-kimi，仅限字母/数字/下划线/连字符）</label>
            <input v-model="pvForm.name" placeholder="接入点唯一标识" />
          </div>
          <div class="field">
            <label>类型</label>
            <select v-model="pvForm.type" class="book-select">
              <option value="openai_compat">openai_compat（DeepSeek / GPT / 通义 / Kimi / Ollama 等）</option>
              <option value="anthropic">anthropic（Claude）</option>
            </select>
          </div>
          <div class="field">
            <label>base_url（openai_compat 必填，如 https://api.deepseek.com/v1）</label>
            <input v-model="pvForm.base_url" placeholder="https://..." />
          </div>
          <div class="field">
            <label>api_key（推荐 ${ENV_VAR} 占位符；含 **** 时保持原密钥不变）</label>
            <input v-model="pvForm.api_key" placeholder="如 ${DEEPSEEK_API_KEY}，本地 Ollama 填 none" />
          </div>
          <div style="display:flex;gap:10px">
            <button class="btn btn-primary btn-sm" :disabled="pvSaving" @click="saveProvider">
              {{ editingProvider ? '保存修改' : '创建接入点' }}
            </button>
            <button v-if="editingProvider" class="btn btn-ghost btn-sm" :disabled="pvSaving" @click="resetProviderForm">取消编辑</button>
          </div>
        </div>
      </template>
      <p v-else class="small muted">正在加载模型配置…</p>
    </div>

    <!-- 自定义 Skill 管理面板 -->
    <div v-if="skillPanel" class="card skill-panel">
      <h3 class="sec small">🧩 自定义 Skill 管理</h3>
      <p class="small muted">
        每个 Skill 是一份创作约束（存于 data/custom_skills/，跨书复用）；
        在创作向导勾选后写入该书 settings/custom-skills.md，每章写作与审查都会严格遵循。
      </p>

      <div v-if="skills.length" class="skill-list">
        <div v-for="s in skills" :key="s.skill_id" class="skill-item">
          <div class="skill-item-head">
            <strong>{{ s.title }}</strong>
            <span class="tag">{{ s.skill_id }}</span>
            <span style="flex:1"></span>
            <button class="btn btn-ghost btn-sm" @click="editSkill(s)">编辑</button>
            <button class="btn btn-sm" :class="confirmDeleteId === s.skill_id ? 'btn-red' : 'btn-ghost'" @click="removeSkill(s)">
              {{ confirmDeleteId === s.skill_id ? '确认删除？' : '删除' }}
            </button>
          </div>
          <p class="skill-preview small muted">{{ s.content.slice(0, 120) }}{{ s.content.length > 120 ? '…' : '' }}</p>
        </div>
      </div>
      <p v-else class="small muted">暂无自定义 Skill，在下方创建第一个吧。</p>

      <div class="skill-form">
        <h4 class="sec small">{{ editingId ? `✏️ 编辑 Skill（${editingId}）` : '➕ 新建 Skill' }}</h4>
        <div class="field">
          <label>Skill 名称（如：冷峻文风约束）</label>
          <input v-model="skForm.title" placeholder="给 Skill 起个简短名称，向导中按此名选用" />
        </div>
        <div class="field">
          <label>约束内容（Markdown，将逐条注入写作提示词）</label>
          <textarea
            v-model="skForm.content"
            rows="6"
            placeholder="例：&#10;- 句式以短句为主，单句不超过 25 字&#10;- 禁止使用现代网络流行语&#10;- 对话简洁冷硬，不用感叹号"
          ></textarea>
        </div>
        <div style="display:flex;gap:10px">
          <button class="btn btn-primary btn-sm" :disabled="skSaving" @click="saveSkill">
            {{ editingId ? '保存修改' : '创建 Skill' }}
          </button>
          <button v-if="editingId" class="btn btn-ghost btn-sm" :disabled="skSaving" @click="resetSkillForm">取消编辑</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.skill-panel { margin-top: 16px; }
.skill-list { display: flex; flex-direction: column; gap: 10px; margin: 12px 0; }
.skill-item { border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; }
.skill-item-head { display: flex; align-items: center; gap: 8px; }
.skill-preview { margin-top: 6px; white-space: pre-wrap; }
.skill-form { border-top: 1px solid var(--border); margin-top: 14px; padding-top: 14px; }
.model-role-row { flex-wrap: wrap; }
.model-input { flex: 1; min-width: 160px; }
.temp-label { display: flex; align-items: center; gap: 4px; }
.temp-input { width: 64px; }
.tag-warn { color: #b45309; border-color: #b45309; }
</style>
