<script setup lang="ts">
import type { CustomSkill, DemoPayload, DemoSnapshot } from '~/types/api'

const { show } = useToast()
const novelId = useNovelId()

const form = reactive({
  brief: '',
  chapters: 10,
  parallel: false,
  workers: 0,
  skill_ids: [] as string[],
  mode: 'auto' as 'auto' | 'interactive',   // 创作模式：全自动 / 互动（剧情卡选择）
})

// 自定义创作 Skill（工具页维护，勾选后约束贯穿 Demo 与全书生成）
const skills = ref<CustomSkill[]>([])
const submitting = ref(false)

// 向导阶段：form 填需求 / generating 生成 Demo 中 / review 人工审核 Demo
const phase = ref<'form' | 'generating' | 'review'>('form')
const demo = ref<DemoPayload | null>(null)
const feedback = ref('')
let pollTimer: ReturnType<typeof setInterval> | undefined

function stopPoll() {
  if (pollTimer) clearInterval(pollTimer)
  pollTimer = undefined
}

function startPoll() {
  stopPoll()
  pollTimer = setInterval(async () => {
    try {
      const snap = await backendApi<DemoSnapshot>('/demo')
      if (snap.status === 'done' && snap.demo) {
        stopPoll()
        demo.value = snap.demo
        phase.value = 'review'
        show('设定 Demo 已生成，请审核')
      } else if (snap.status === 'error') {
        stopPoll()
        phase.value = 'form'
        show(`Demo 生成失败：${snap.error || '未知错误'}`)
      }
    } catch {
      /* 网络抖动忽略，下一轮继续 */
    }
  }, 3000)
}

// 第一步：点击「发起生成」→ 先生成一版设定 Demo
async function startCreate() {
  if (!form.brief.trim()) {
    show('请先填写创作需求 brief')
    return
  }
  if (!form.chapters || form.chapters < 1) {
    show('请填写有效的总章节数（至少 1 章）')
    return
  }
  submitting.value = true
  try {
    await backendApi('/demo', {
      method: 'POST',
      body: { brief: form.brief.trim(), chapters: form.chapters, skill_ids: form.skill_ids },
    })
    phase.value = 'generating'
    startPoll()
  } catch (e: any) {
    show(errMsg(e))
  } finally {
    submitting.value = false
  }
}

// 审核不满意：携意见重新生成
async function regenerate() {
  submitting.value = true
  try {
    await backendApi('/demo', {
      method: 'POST',
      body: { brief: form.brief.trim(), chapters: form.chapters, feedback: feedback.value.trim(), skill_ids: form.skill_ids },
    })
    feedback.value = ''
    demo.value = null
    phase.value = 'generating'
    startPoll()
  } catch (e: any) {
    show(errMsg(e))
  } finally {
    submitting.value = false
  }
}

// 审核同意：提交编辑后的 demo 写入资料库 → 按模式进入正式生成 / 互动创作
async function confirmAndStart() {
  submitting.value = true
  try {
    // 五板块均可编辑，回传用户修改后的完整 Demo，以之为准落盘
    await backendApi('/demo/confirm', { method: 'POST', body: { demo: demo.value } })
    show('设定已写入资料库')
    if (form.mode === 'interactive') {
      await backendApi('/interactive/start', { method: 'POST' })
      show(`已为「${novelId.value}」开启互动创作，即将进入选卡页`)
      navigateTo('/interactive')
      return
    }
    await backendApi('/start', { method: 'POST', body: { ...form, brief: form.brief.trim() } })
    show(`已为「${novelId.value}」发起正式生成，即将进入审稿工作台`)
    navigateTo('/review')
  } catch (e: any) {
    // 409 = 该书会话已在运行
    show(errMsg(e))
  } finally {
    submitting.value = false
  }
}

async function resumeRun() {
  submitting.value = true
  try {
    await backendApi('/resume', {
      method: 'POST',
      body: { parallel: form.parallel, workers: form.workers },
    })
    show('断点续跑已启动')
    navigateTo('/review')
  } catch (e) {
    show(errMsg(e))
  } finally {
    submitting.value = false
  }
}

// 回到页面时恢复未完成的 Demo 会话（生成中继续轮询 / 已生成直接进审核）
onMounted(async () => {
  try {
    const data = await backendApi<{ skills: CustomSkill[] }>('/custom-skills')
    skills.value = data.skills || []
  } catch {
    /* 后端未启动等场景静默 */
  }
  try {
    const snap = await backendApi<DemoSnapshot>('/demo')
    if (snap.status === 'running') {
      phase.value = 'generating'
      startPoll()
    } else if (snap.status === 'done' && snap.demo) {
      demo.value = snap.demo
      phase.value = 'review'
    }
  } catch {
    /* 后端未启动等场景静默 */
  }
})
onUnmounted(stopPoll)
</script>

<template>
  <!-- 第一步：填写创作需求 -->
  <div v-if="phase === 'form'" class="card" style="max-width:620px">
    <h3 class="sec">✨ 创作新书 —— {{ novelId }}</h3>
    <div class="field">
      <label>创作需求 brief（题材 / 基调 / 主角设定）</label>
      <textarea
        v-model="form.brief"
        rows="4"
        placeholder="例：东方玄幻，冷峻剑修主角，背负灭门之仇，热血复仇爽文"
      ></textarea>
    </div>
    <div class="field">
      <label>创作模式</label>
      <div class="mode-picks">
        <label class="mode-pick" :class="{ on: form.mode === 'auto' }">
          <input v-model="form.mode" type="radio" value="auto" />
          <span>🤖 全自动</span>
          <small class="muted">大纲驱动，逐章生成 + 人审</small>
        </label>
        <label class="mode-pick" :class="{ on: form.mode === 'interactive' }">
          <input v-model="form.mode" type="radio" value="interactive" />
          <span>🎴 互动模式</span>
          <small class="muted">每章剧情卡四选一，你定走向</small>
        </label>
      </div>
    </div>
    <div class="grid" style="grid-template-columns:1fr 1fr;gap:16px">
      <div class="field">
        <label v-if="form.mode === 'auto'">总章节数（自定义）：{{ form.chapters }} 章</label>
        <label v-else>预估体量（章，仅影响设定规模，互动模式不预设上限）</label>
        <input v-model.number="form.chapters" type="number" min="1" max="2000" placeholder="如 30" />
      </div>
      <div v-if="form.mode === 'auto'" class="field">
        <label>并行线程上限（0=自适应）</label>
        <input v-model.number="form.workers" type="number" min="0" />
      </div>
    </div>
    <div v-if="form.mode === 'auto'" class="field switch">
      <input id="par" v-model="form.parallel" type="checkbox" />
      <label for="par" style="margin:0">卷级并行模式（多卷长篇提速 2x+）</label>
    </div>
    <div v-if="skills.length" class="field">
      <label>自定义创作 Skill（可多选，约束贯穿设定 Demo 与全书正文）</label>
      <div class="skill-picks">
        <label v-for="sk in skills" :key="sk.skill_id" class="skill-pick">
          <input v-model="form.skill_ids" type="checkbox" :value="sk.skill_id" style="accent-color:var(--accent)" />
          <span>{{ sk.title }}</span>
        </label>
      </div>
      <p class="small muted" style="margin:6px 0 0">可在「工具箱 → 自定义 Skill」中创建与编辑</p>
    </div>
    <div style="display:flex;gap:10px">
      <button class="btn btn-primary" :disabled="submitting" @click="startCreate">🚀 发起生成</button>
      <button class="btn btn-ghost" :disabled="submitting" @click="resumeRun">⏯ 断点续跑</button>
    </div>
    <p class="small muted" style="margin-top:14px">
      发起后会先生成一版设定 Demo（故事梗概 / 整体概要 / 世界观 / 核心主题 / 主要人物），
      经你审核同意写入资料库后，才开始正式生成正文。
    </p>
  </div>

  <!-- 第二步：Demo 生成中 -->
  <div v-else-if="phase === 'generating'" class="card" style="max-width:620px;text-align:center">
    <h3 class="sec">⏳ 正在生成设定 Demo ...</h3>
    <p class="muted">
      Architect 正在产出故事梗概、整体概要、世界观、核心主题与主要人物，
      通常需要 1-3 分钟，请稍候（可离开本页，回来会自动恢复）。
    </p>
  </div>

  <!-- 第三步：人工审核 Demo（五板块均可编辑，确认时以编辑后版本落盘） -->
  <div v-else-if="phase === 'review' && demo" class="demo-review">
    <div class="card">
      <h3 class="sec">📋 设定 Demo 审核（可直接编辑）</h3>
      <p class="small muted">
        以下五项内容均可直接修改，同意后以你编辑后的版本写入资料库；
        也可填写意见让 AI 整体重新生成。
      </p>
      <div class="field">
        <label>书名</label>
        <input v-model="demo.book_title" type="text" />
      </div>
    </div>

    <div class="card">
      <h4 class="sec">🎯 核心主题</h4>
      <textarea v-model="demo.theme" rows="2" class="demo-edit"></textarea>
    </div>

    <div class="card">
      <h4 class="sec">📖 故事梗概</h4>
      <textarea v-model="demo.synopsis" rows="5" class="demo-edit"></textarea>
    </div>

    <div class="card">
      <h4 class="sec">🗺 整体概要</h4>
      <textarea v-model="demo.overview" rows="7" class="demo-edit"></textarea>
    </div>

    <div class="card">
      <h4 class="sec">🌍 世界观设定（{{ demo.worldview.length }} 份）</h4>
      <details v-for="doc in demo.worldview" :key="doc.filename" class="demo-doc">
        <summary>{{ doc.title }}</summary>
        <div class="field" style="margin-top:8px">
          <label>标题</label>
          <input v-model="doc.title" type="text" />
        </div>
        <div class="field">
          <label>内容</label>
          <textarea v-model="doc.content" rows="8" class="demo-edit"></textarea>
        </div>
      </details>
    </div>

    <div class="card">
      <h4 class="sec">👥 贯穿全文的主要人物（{{ demo.characters.length }} 人）</h4>
      <div v-for="c in demo.characters" :key="c.name" class="demo-char">
        <div class="grid" style="grid-template-columns:1fr 1fr 1fr;gap:10px">
          <div class="field">
            <label>姓名</label>
            <input v-model="c.name" type="text" />
          </div>
          <div class="field">
            <label>定位</label>
            <input v-model="c.role" type="text" />
          </div>
          <div class="field">
            <label>初始等级</label>
            <input v-model="c.level" type="text" />
          </div>
        </div>
        <div class="field">
          <label>性格</label>
          <textarea v-model="c.personality" rows="2" class="demo-edit"></textarea>
        </div>
        <div class="field">
          <label>背景</label>
          <textarea v-model="c.background" rows="3" class="demo-edit"></textarea>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="field">
        <label>审核意见（不满意时填写，重新生成会落实）</label>
        <textarea v-model="feedback" rows="3" placeholder="例：主角性格太单薄，反派动机不足；世界观里加入海洋势力"></textarea>
      </div>
      <div style="display:flex;gap:10px;flex-wrap:wrap">
        <button class="btn btn-primary" :disabled="submitting" @click="confirmAndStart">
          {{ form.mode === 'interactive' ? '✅ 同意，写入资料库并开始互动创作' : '✅ 同意，写入资料库并正式生成' }}
        </button>
        <button class="btn btn-ghost" :disabled="submitting" @click="regenerate">🔄 按意见重新生成</button>
        <button class="btn btn-ghost" :disabled="submitting" @click="phase = 'form'">← 返回修改需求</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.demo-review { max-width: 760px; display: flex; flex-direction: column; gap: 14px; }
.demo-text { white-space: pre-wrap; line-height: 1.7; margin: 6px 0; }
.demo-edit { width: 100%; line-height: 1.7; }
.demo-doc { margin: 8px 0; }
.demo-doc summary { cursor: pointer; font-weight: 600; padding: 4px 0; }
.demo-char { padding: 10px 0; border-bottom: 1px solid rgba(125, 125, 125, 0.15); }
.demo-char:last-child { border-bottom: none; }
.demo-char .tag { margin: 0 8px; font-size: 12px; opacity: 0.75; }
.skill-picks { display: flex; flex-wrap: wrap; gap: 8px 16px; margin-top: 4px; }
.skill-pick { display: flex; align-items: center; gap: 6px; cursor: pointer; font-size: 13px; }
.mode-picks { display: flex; gap: 12px; margin-top: 4px; }
.mode-pick {
  flex: 1; display: flex; flex-direction: column; gap: 4px; cursor: pointer;
  border: 1px solid rgba(125, 125, 125, 0.25); border-radius: 10px; padding: 10px 14px;
}
.mode-pick.on { border-color: var(--accent); box-shadow: 0 0 0 1px var(--accent); }
.mode-pick input { display: none; }
.mode-pick span { font-weight: 600; }
</style>
