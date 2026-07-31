<script setup lang="ts">
import { marked } from 'marked'
import { diffLines } from 'diff'
import type {
  ChapterDetail,
  Pending,
  PendingChapter,
  QueueItem,
  StatusSnapshot,
} from '~/types/api'

const { show } = useToast()
const novelId = useNovelId()

const snap = ref<StatusSnapshot | null>(null)
const queue = ref<QueueItem[]>([])
const showFb = ref(false)
const rmode = ref<'targeted' | 'rewrite'>('targeted')
const feedback = ref('')
const showDiff = ref(false)
const submitting = ref(false)
// 队列中被点选查看的章（null = 展示当前待审稿）
const viewingCh = ref<number | null>(null)
const viewingDetail = ref<ChapterDetail | null>(null)

const quicks = [
  '节奏放慢，铺垫更充分',
  '删减心理独白',
  '强化结尾钩子',
  '对话更口语化',
  '补充感官细节',
  '精简环境描写',
]

const pending = computed<Pending | null>(() => snap.value?.pending ?? null)
const chPending = computed<PendingChapter | null>(() =>
  pending.value?.type === 'chapter_review' ? pending.value : null
)
const overall = computed(() => {
  const r = chPending.value?.review
  if (!r) return null
  return Math.round(((r.consistency + r.plot + r.continuity + r.prose) / 4) * 100) / 100
})

const draftHtml = computed(() =>
  chPending.value ? marked.parse(chPending.value.draft_text || '') : ''
)

// 行级 diff：上一稿 vs 当前稿
const diffParts = computed(() => {
  const p = chPending.value
  if (!p?.previous_draft) return []
  return diffLines(p.previous_draft, p.draft_text || '')
})

// ---------- 轮询 ----------
let timer: ReturnType<typeof setInterval> | undefined
async function poll() {
  if (!novelId.value) return
  try {
    snap.value = await backendApi<StatusSnapshot>('/pending')
    const q = await backendApi<{ queue: QueueItem[] }>('/queue')
    queue.value = q.queue
  } catch {
    /* 后端未启动时静默，顶部空态给出提示 */
  }
}
onMounted(() => {
  poll()
  timer = setInterval(poll, 3000)
})
onUnmounted(() => timer && clearInterval(timer))
watch(novelId, () => {
  snap.value = null
  viewingCh.value = null
  viewingDetail.value = null
  poll()
})

// ---------- 队列点选 ----------
async function selectQueue(ch: number) {
  if (chPending.value?.chapter === ch) {
    viewingCh.value = null
    viewingDetail.value = null
    return
  }
  viewingCh.value = ch
  try {
    viewingDetail.value = await backendApi<ChapterDetail>(`/chapters/${ch}`)
  } catch (e) {
    show(errMsg(e))
    viewingCh.value = null
  }
}

// ---------- 决策 ----------
async function decide(action: 'approve' | 'reject') {
  if (action === 'reject' && !feedback.value.trim()) {
    show('打回必须填写修改意见')
    return
  }
  submitting.value = true
  try {
    await backendApi('/decision', {
      method: 'POST',
      body: {
        action,
        feedback: feedback.value.trim(),
        revision_mode: rmode.value,
      },
    })
    show(action === 'approve' ? '✓ 已通过' : '已打回，AI 正在重稿…')
    feedback.value = ''
    showFb.value = false
    showDiff.value = false
    if (snap.value) snap.value.pending = null
    setTimeout(poll, 800)
  } catch (e) {
    show(errMsg(e))
  } finally {
    submitting.value = false
  }
}

function addQuick(q: string) {
  feedback.value = feedback.value ? `${feedback.value}；${q}` : q
}

async function resumeRun() {
  try {
    // 携带原会话的并行模式：异常后断点重新生成时保持与原生成方式一致
    await backendApi('/resume', { method: 'POST', body: { parallel: snap.value?.parallel || false } })
    show('断点续跑已启动')
    setTimeout(poll, 800)
  } catch (e) {
    show(errMsg(e))
  }
}
</script>

<template>
  <div>
    <!-- ===== 大纲审阅 ===== -->
    <div v-if="pending?.type === 'outline_review'" class="grid g-2" style="align-items:start">
      <div class="card">
        <h3 class="sec">🧭 待审大纲：《{{ pending.outline.book_title }}》</h3>
        <p class="small muted" style="margin-bottom:14px">主题：{{ pending.outline.theme }}</p>
        <div v-for="v in pending.outline.volumes" :key="v.volume" style="margin-bottom:18px">
          <h3 class="sec" style="margin-bottom:8px">📘 第 {{ v.volume }} 卷 · {{ v.title }}</h3>
          <div v-for="c in v.chapters" :key="c.chapter" class="outline-row">
            <span class="outline-no">{{ c.chapter }}</span>
            <div>
              <b>{{ c.title }}</b>
              <div class="small muted">{{ c.outline }}</div>
            </div>
          </div>
        </div>
      </div>
      <div class="card">
        <h3 class="sec">审核决定</h3>
        <button class="btn btn-green" style="width:100%;margin-bottom:8px" :disabled="submitting" @click="decide('approve')">
          ✓ 通过大纲，开始逐章创作
        </button>
        <button class="btn btn-red" style="width:100%" :disabled="submitting" @click="showFb = !showFb">✗ 打回重做</button>
        <div v-if="showFb" style="margin-top:12px">
          <textarea v-model="feedback" class="fb" placeholder="修改意见，例：主角改成女性；卷二冲突太弱..."></textarea>
          <button class="btn btn-red btn-sm" style="width:100%;margin-top:8px" :disabled="submitting" @click="decide('reject')">
            提交打回意见
          </button>
        </div>
      </div>
    </div>

    <!-- ===== 章节审稿工作台 ===== -->
    <div v-else-if="chPending" class="workbench">
      <!-- 左：待审队列 -->
      <div class="card">
        <h3 class="sec small">🕒 待审队列</h3>
        <div
          v-for="q in queue"
          :key="q.chapter"
          class="queue-item"
          :class="{ active: viewingCh === q.chapter || (viewingCh === null && q.chapter === chPending.chapter) }"
          @click="selectQueue(q.chapter)"
        >
          <span class="dot" :class="q.chapter === chPending.chapter ? 'red' : 'yellow'"></span>
          <div>
            <div>第 {{ q.chapter }} 章 · {{ q.title }}</div>
            <div class="small muted">第 {{ q.attempt ?? '?' }} 稿<template v-if="q.overall != null"> · 预评 {{ q.overall }}</template></div>
          </div>
        </div>
        <div v-if="!queue.length" class="small muted" style="padding:8px">暂无排队草稿</div>
      </div>

      <!-- 中：正文 / diff / 队列章节详情 -->
      <div class="card">
        <template v-if="viewingCh !== null && viewingDetail">
          <div style="display:flex;gap:8px;margin-bottom:10px;align-items:center">
            <b>第 {{ viewingDetail.chapter }} 章 · {{ viewingDetail.title }}（浏览）</b>
            <span class="tag">{{ viewingDetail.status === 'approved' ? '已定稿' : '草稿' }}</span>
            <span class="spacer" style="flex:1"></span>
            <button class="btn btn-ghost btn-sm" @click="viewingCh = null">↩ 回到待审稿</button>
          </div>
          <div class="chapter-body" v-html="viewingDetail.content_html"></div>
        </template>
        <template v-else>
          <div v-if="chPending.retry_exceeded" class="warn-banner">
            ⚠ 自动重试已超限，本稿强制送人审，请重点核查问题清单
          </div>
          <div style="display:flex;gap:8px;margin-bottom:10px;flex-wrap:wrap">
            <span class="tag model">🧩 {{ chPending.model || '未知模型' }}</span>
            <span class="tag">第 {{ chPending.chapter }} 章 · 第 {{ chPending.attempt }} 稿</span>
            <span v-if="chPending.used_fallback" class="tag fb">降级备用接入点</span>
            <span
              v-if="chPending.previous_draft"
              class="chip"
              :style="showDiff ? 'border-color:var(--accent);color:var(--accent)' : ''"
              @click="showDiff = !showDiff"
            >↔ 对比上一稿（第 {{ chPending.previous_attempt }} 稿）</span>
          </div>
          <div v-if="showDiff && diffParts.length" class="chapter-body">
            <template v-for="(part, i) in diffParts" :key="i">
              <span
                v-for="(line, j) in part.value.replace(/\n$/, '').split('\n')"
                :key="j"
                class="diff-line"
                :class="{ add: part.added, del: part.removed }"
              >{{ line || ' ' }}</span>
            </template>
          </div>
          <div v-else class="chapter-body" v-html="draftHtml"></div>
        </template>
      </div>

      <!-- 右：评分与决策 -->
      <div class="card">
        <h3 class="sec small">Editor 评分</h3>
        <div class="overall" :style="{ color: (overall ?? 0) >= 8 ? 'var(--green)' : 'var(--yellow)' }">
          {{ overall ?? '—' }}
        </div>
        <template v-if="chPending.review">
          <div class="score-row">
            <span>一致性</span>
            <div class="score-bar"><i :style="{ width: chPending.review.consistency * 10 + '%' }"></i></div>
            <span>{{ chPending.review.consistency }}</span>
          </div>
          <div class="score-row">
            <span>大纲契合</span>
            <div class="score-bar"><i :style="{ width: chPending.review.plot * 10 + '%' }"></i></div>
            <span>{{ chPending.review.plot }}</span>
          </div>
          <div class="score-row">
            <span>衔接</span>
            <div class="score-bar"><i :style="{ width: chPending.review.continuity * 10 + '%' }"></i></div>
            <span>{{ chPending.review.continuity }}</span>
          </div>
          <div class="score-row">
            <span>文笔</span>
            <div class="score-bar"><i :style="{ width: chPending.review.prose * 10 + '%' }"></i></div>
            <span>{{ chPending.review.prose }}</span>
          </div>
          <p class="small muted" style="margin:10px 0"><i>{{ chPending.review.comment }}</i></p>
        </template>

        <button class="btn btn-green" style="width:100%;margin-bottom:8px" :disabled="submitting" @click="decide('approve')">
          ✓ 通过
        </button>
        <button class="btn btn-red" style="width:100%" :disabled="submitting" @click="showFb = !showFb">✗ 打回</button>

        <div v-if="showFb" style="margin-top:12px">
          <div class="rmode">
            <label><input v-model="rmode" type="radio" value="targeted" /> 定向修订</label>
            <label><input v-model="rmode" type="radio" value="rewrite" /> 整体重写</label>
          </div>
          <div class="chips">
            <span v-for="q in quicks" :key="q" class="chip" @click="addQuick(q)">{{ q }}</span>
          </div>
          <textarea v-model="feedback" class="fb" placeholder="填写打回意见，或点上方常用指令..."></textarea>
          <button class="btn btn-red btn-sm" style="width:100%;margin-top:8px" :disabled="submitting" @click="decide('reject')">
            提交打回意见
          </button>
        </div>
      </div>
    </div>

    <!-- ===== 空态 ===== -->
    <div v-else class="card empty">
      <template v-if="!snap">正在连接后端（FastAPI :8000）…</template>
      <template v-else-if="snap.error">
        <div class="badge-err" style="display:inline-block;margin-bottom:12px">生成会话异常</div>
        <p class="small">{{ snap.error }}</p>
        <p class="small muted" style="margin:10px 0 14px">
          已定稿章节不受影响，可从断点重新生成（串行模式自检查点恢复，并行模式跳过已定稿章）
        </p>
        <button class="btn btn-primary" @click="resumeRun">🔁 断点重新生成</button>
      </template>
      <template v-else-if="snap.done">🎉 本书生成流程已全部完成，可到「阅读」或「工具」页导出成书</template>
      <template v-else-if="snap.started">⏳ AI 正在创作中，产出待审稿后会自动出现在这里（每 3 秒轮询）</template>
      <template v-else>
        <p style="margin-bottom:14px">当前书「{{ novelId }}」尚未启动生成会话</p>
        <div style="display:flex;gap:10px;justify-content:center">
          <NuxtLink to="/create"><button class="btn btn-primary">去创作向导发起生成</button></NuxtLink>
          <button class="btn btn-ghost" @click="resumeRun">⏯ 断点续跑</button>
        </div>
      </template>
    </div>
  </div>
</template>
