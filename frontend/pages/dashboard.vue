<script setup lang="ts">
import type { CrossVolReport, StatusSnapshot } from '~/types/api'

const { show } = useToast()
const novelId = useNovelId()

const snap = ref<StatusSnapshot | null>(null)
const reports = ref<CrossVolReport[]>([])

const m = computed(() => snap.value?.metrics ?? {})
// 评分趋势：优先用会话内评分历史；否则退化为各章定稿分
const trend = ref<{ label: string; score: number }[]>([])

async function load() {
  if (!novelId.value) return
  try {
    snap.value = await backendApi<StatusSnapshot>('/status')
    const hist = snap.value.review_history || []
    if (hist.length) {
      trend.value = hist.map((h) => ({ label: `${h.chapter}-${h.attempt}`, score: h.overall }))
    } else {
      const data = await backendApi<{ chapters: any[] }>('/chapters')
      trend.value = data.chapters
        .filter((c) => c.score != null)
        .map((c) => ({ label: String(c.chapter), score: c.score }))
    }
    const cv = await backendApi<{ reports: CrossVolReport[] }>('/cross-volume')
    reports.value = cv.reports
  } catch (e) {
    show(errMsg(e))
  }
}

let timer: ReturnType<typeof setInterval> | undefined
onMounted(() => {
  load()
  timer = setInterval(load, 8000)
})
onUnmounted(() => timer && clearInterval(timer))
watch(novelId, load)
</script>

<template>
  <div>
    <!-- 指标卡 -->
    <div class="grid g-4" style="margin-bottom:16px">
      <div class="card metric">
        <div class="num">{{ m.approved ?? 0 }}/{{ m.total_chapters ?? 0 }}</div>
        <div class="lbl">已审 / 已生成</div>
      </div>
      <div class="card metric">
        <div class="num" :class="(m.first_pass_rate ?? 0) >= 70 ? 'ok' : 'warn'">
          {{ m.first_pass_rate != null ? m.first_pass_rate + '%' : '—' }}
        </div>
        <div class="lbl">一次通过率（目标≥70%）</div>
      </div>
      <div class="card metric">
        <div class="num ok">{{ m.avg_score ?? '—' }}</div>
        <div class="lbl">Editor 平均分</div>
      </div>
      <div class="card metric">
        <div class="num" :class="(m.foreshadow_rate ?? 0) >= 90 ? 'ok' : 'warn'">
          {{ m.foreshadow_rate != null ? m.foreshadow_rate + '%' : '—' }}
        </div>
        <div class="lbl">伏笔回收率（≥90%，{{ m.foreshadow_resolved ?? 0 }}/{{ m.foreshadow_total ?? 0 }}）</div>
      </div>
    </div>

    <div class="grid g-2">
      <!-- 趋势 -->
      <div class="card">
        <h3 class="sec small">📈 评分趋势（章-稿 总分）</h3>
        <div v-if="trend.length" class="trend">
          <div
            v-for="(t, i) in trend.slice(-30)"
            :key="i"
            class="bar"
            :style="{ height: (t.score / 10) * 100 + '%' }"
            :title="`${t.label}：${t.score} 分`"
          >
            <span v-if="trend.length <= 12 || i % 5 === 0 || i === trend.slice(-30).length - 1">{{ t.label }}</span>
          </div>
        </div>
        <div v-else class="empty" style="padding:30px">暂无评分数据</div>
      </div>

      <!-- 跨卷报告 -->
      <div class="card">
        <h3 class="sec small">🔗 跨卷一致性报告</h3>
        <div v-for="r in reports" :key="r.wave ?? 0" class="card" style="margin-bottom:10px;background:var(--bg-soft)">
          <div style="display:flex;justify-content:space-between;align-items:center">
            <b>波次 {{ r.wave }} · 卷 {{ r.volumes.join('、') }}</b>
            <span :class="r.consistent ? 'tag ok' : 'tag bad'">
              {{ r.consistent ? '✓ 一致' : '⚠ ' + r.issue_count + ' 处冲突' }}
            </span>
          </div>
          <details class="report">
            <summary>查看报告全文</summary>
            <div class="chapter-body" style="max-height:300px;font-size:13px" v-html="r.html"></div>
          </details>
        </div>
        <div v-if="!reports.length" class="small muted" style="padding:8px">
          暂无报告（仅卷级并行模式产出）
        </div>
      </div>
    </div>
  </div>
</template>
