<script setup lang="ts">
import type { InteractiveState, PlotCard } from '~/types/api'

const { show } = useToast()
const novelId = useNovelId()

// 会话快照（轮询 /interactive/state 驱动整页状态机）
const state = ref<InteractiveState | null>(null)
const submitting = ref(false)
const started = ref(false)

// 选卡交互态
const picked = ref<string>('')          // c1/c2/c3/custom
const customText = ref('')
const redrawFeedback = ref('')

// 审核交互态
const rejectFeedback = ref('')
const revisionMode = ref<'targeted' | 'rewrite'>('targeted')

let pollTimer: ReturnType<typeof setInterval> | undefined

function stopPoll() {
  if (pollTimer) clearInterval(pollTimer)
  pollTimer = undefined
}

async function refresh() {
  try {
    state.value = await backendApi<InteractiveState>('/interactive/state')
    if (state.value.status !== 'idle') started.value = true
  } catch {
    /* 网络抖动忽略，下一轮继续 */
  }
}

function startPoll() {
  stopPoll()
  pollTimer = setInterval(refresh, 3000)
}

const status = computed(() => state.value?.status ?? 'idle')
const busy = computed(() =>
  ['generating_cards', 'writing', 'committing'].includes(status.value)
)
const review = computed(() => state.value?.draft?.review ?? null)
const overall = computed(() => {
  const r = review.value
  if (!r) return null
  return Math.round(((r.consistency + r.plot + r.continuity + r.prose) / 4) * 100) / 100
})

// 启动/断点续跑互动会话
async function start() {
  submitting.value = true
  try {
    await backendApi('/interactive/start', { method: 'POST' })
    started.value = true
    show('互动会话已启动')
    await refresh()
  } catch (e: any) {
    show(errMsg(e))
  } finally {
    submitting.value = false
  }
}

// 选卡（AI 卡或自定义卡）→ 后台写章
async function choose() {
  if (!picked.value) {
    show('请先选择一张剧情卡')
    return
  }
  if (picked.value === 'custom' && !customText.value.trim()) {
    show('自定义卡请填写本章剧情内容')
    return
  }
  submitting.value = true
  try {
    await backendApi('/interactive/choose', {
      method: 'POST',
      body: { card_id: picked.value, custom_text: customText.value.trim() },
    })
    picked.value = ''
    customText.value = ''
    await refresh()
  } catch (e: any) {
    show(errMsg(e))
  } finally {
    submitting.value = false
  }
}

// 重抽三张（可携意见）
async function redraw() {
  submitting.value = true
  try {
    await backendApi('/interactive/redraw', {
      method: 'POST',
      body: { feedback: redrawFeedback.value.trim() },
    })
    redrawFeedback.value = ''
    picked.value = ''
    await refresh()
  } catch (e: any) {
    show(errMsg(e))
  } finally {
    submitting.value = false
  }
}

// 人审裁决：approve 入库并自动进入下一章出卡；reject 携意见重写
async function decide(action: 'approve' | 'reject') {
  if (action === 'reject' && !rejectFeedback.value.trim()) {
    show('打回重写请填写修改意见')
    return
  }
  submitting.value = true
  try {
    await backendApi('/interactive/decision', {
      method: 'POST',
      body: {
        action,
        feedback: rejectFeedback.value.trim(),
        revision_mode: revisionMode.value,
      },
    })
    rejectFeedback.value = ''
    show(action === 'approve' ? '本章已入库，正在生成下一章剧情卡' : '已打回，AI 重写中')
    await refresh()
  } catch (e: any) {
    show(errMsg(e))
  } finally {
    submitting.value = false
  }
}

onMounted(async () => {
  await refresh()
  startPoll()
})
onUnmounted(stopPoll)
</script>

<template>
  <div class="interactive">
    <!-- 顶部进度条 -->
    <div class="card head">
      <h3 class="sec">🎴 互动创作 —— {{ novelId }}</h3>
      <div class="head-meta">
        <span v-if="state" class="tag">第 {{ state.chapter || '—' }} 章</span>
        <span v-if="state" class="tag">已入库 {{ state.approved_count }} 章</span>
        <span class="tag status" :class="status">{{
          {
            idle: '未启动',
            generating_cards: '⏳ 出卡中',
            awaiting_choice: '🃏 待选卡',
            writing: '✍️ 写作/审查中',
            awaiting_review: '📝 待人审',
            committing: '📦 入库中',
            error: '❌ 出错',
          }[status]
        }}</span>
      </div>
    </div>

    <!-- 未启动 / 出错：启动或断点续跑 -->
    <div v-if="status === 'idle' || status === 'error'" class="card">
      <p v-if="status === 'error'" class="err">
        会话异常：{{ state?.error }}
      </p>
      <p class="muted small">
        互动模式：每章由 AI 生成 3 张剧情卡 + 1 张自定义卡，你选卡定走向，
        AI 写章后经你审核通过才入库。启动前请先在「创作向导」以互动模式确认世界观设定。
      </p>
      <button class="btn btn-primary" :disabled="submitting" @click="start">
        {{ status === 'error' ? '🔁 断点续跑' : '🚀 启动互动创作' }}
      </button>
    </div>

    <!-- 生成中（出卡/写章/入库） -->
    <div v-else-if="busy" class="card" style="text-align:center">
      <h3 class="sec">
        {{
          status === 'generating_cards'
            ? '⏳ AI 正在结合资料库生成本章剧情卡 ...'
            : status === 'writing'
              ? '✍️ AI 正在创作本章正文并审查 ...'
              : '📦 正在定稿入库（摘要 / 记忆回写）...'
        }}
      </h3>
      <p class="muted small">通常需要 1-3 分钟，可离开本页，回来会自动恢复。</p>
    </div>

    <!-- 选卡阶段：3 张 AI 卡 + 1 张自定义卡 -->
    <template v-else-if="status === 'awaiting_choice' && state">
      <div class="cards-grid">
        <div
          v-for="c in state.cards"
          :key="c.card_id"
          class="plot-card"
          :class="{ picked: picked === c.card_id }"
          @click="picked = c.card_id"
        >
          <div class="pc-head">
            <span class="pc-tag">{{ c.tag }}</span>
            <strong>{{ c.title }}</strong>
          </div>
          <p class="pc-outline">{{ c.outline }}</p>
          <p class="pc-hook small">🪝 {{ c.hook }}</p>
          <p class="pc-chars small muted">👥 {{ c.characters.join('、') }}</p>
        </div>

        <div
          class="plot-card custom"
          :class="{ picked: picked === 'custom' }"
          @click="picked = 'custom'"
        >
          <div class="pc-head">
            <span class="pc-tag">自定义</span>
            <strong>我的剧情卡</strong>
          </div>
          <textarea
            v-model="customText"
            rows="7"
            placeholder="自拟本章剧情走向（首行会作为章名候选）"
            @click.stop="picked = 'custom'"
          ></textarea>
        </div>
      </div>

      <div class="card">
        <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end">
          <button class="btn btn-primary" :disabled="submitting" @click="choose">
            ✅ 就用这张卡，开始写本章
          </button>
          <div class="field" style="flex:1;min-width:220px;margin:0">
            <input
              v-model="redrawFeedback"
              type="text"
              placeholder="重抽意见（可空），例：三张都太平淡，来点大冲突"
            />
          </div>
          <button class="btn btn-ghost" :disabled="submitting" @click="redraw">
            🔄 重抽三张
          </button>
        </div>
        <p v-if="state.error" class="err small" style="margin-top:8px">{{ state.error }}</p>
      </div>
    </template>

    <!-- 审核阶段：正文预览 + Editor 审查报告 + 裁决 -->
    <template v-else-if="status === 'awaiting_review' && state?.draft">
      <div class="card">
        <h4 class="sec">
          📄 第 {{ state.chapter }} 章草稿（第 {{ state.draft.attempt }} 稿）
          <span v-if="state.draft.model" class="small muted">· {{ state.draft.model }}</span>
        </h4>
        <pre class="draft">{{ state.draft.draft_text }}</pre>
      </div>

      <div v-if="review" class="card">
        <h4 class="sec">🔍 Editor 审查报告（仅供参考，裁决权在你）</h4>
        <div class="scores">
          <span class="tag">一致性 {{ review.consistency }}</span>
          <span class="tag">情节 {{ review.plot }}</span>
          <span class="tag">连贯性 {{ review.continuity }}</span>
          <span class="tag">文笔 {{ review.prose }}</span>
          <span v-if="overall !== null" class="tag total">综合 {{ overall }}</span>
        </div>
        <ul v-if="review.issues?.length" class="issues small">
          <li v-for="(it, i) in review.issues" :key="i">
            [{{ it.severity }}] {{ it.dimension }}：{{ it.description }}
          </li>
        </ul>
        <p v-if="review.comment" class="small muted">{{ review.comment }}</p>
      </div>

      <div class="card">
        <div class="field">
          <label>打回意见（打回重写时必填）</label>
          <textarea
            v-model="rejectFeedback"
            rows="3"
            placeholder="例：中段节奏拖沓，删减回忆桥段；结尾钩子改成主角受伤"
          ></textarea>
        </div>
        <div class="field switch">
          <input id="rw" v-model="revisionMode" type="checkbox" true-value="rewrite" false-value="targeted" />
          <label for="rw" style="margin:0">整体重写（默认定向修订，只改意见涉及部分）</label>
        </div>
        <div style="display:flex;gap:10px;flex-wrap:wrap">
          <button class="btn btn-primary" :disabled="submitting" @click="decide('approve')">
            ✅ 通过入库，进入下一章选卡
          </button>
          <button class="btn btn-ghost" :disabled="submitting" @click="decide('reject')">
            🔄 打回重写
          </button>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.interactive { max-width: 980px; display: flex; flex-direction: column; gap: 14px; }
.head-meta { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 6px; }
.tag {
  font-size: 12px; padding: 3px 10px; border-radius: 999px;
  background: rgba(125, 125, 125, 0.12);
}
.tag.total { background: var(--accent); color: #fff; }
.err { color: #e5484d; }

.cards-grid {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px;
}
.plot-card {
  border: 1px solid rgba(125, 125, 125, 0.25); border-radius: 12px;
  padding: 14px; cursor: pointer; background: var(--card, transparent);
  display: flex; flex-direction: column; gap: 8px; transition: border-color 0.15s;
}
.plot-card:hover { border-color: var(--accent); }
.plot-card.picked { border-color: var(--accent); box-shadow: 0 0 0 2px var(--accent); }
.pc-head { display: flex; align-items: center; gap: 8px; }
.pc-tag {
  font-size: 11px; padding: 2px 8px; border-radius: 999px;
  background: var(--accent); color: #fff; white-space: nowrap;
}
.pc-outline { line-height: 1.65; margin: 0; white-space: pre-wrap; }
.pc-hook, .pc-chars { margin: 0; }
.plot-card.custom textarea { flex: 1; width: 100%; resize: vertical; }

.draft {
  white-space: pre-wrap; line-height: 1.8; font-family: inherit;
  max-height: 480px; overflow: auto; margin: 0;
}
.scores { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
.issues { margin: 6px 0; padding-left: 18px; line-height: 1.7; }
</style>
