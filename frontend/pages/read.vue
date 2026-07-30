<script setup lang="ts">
import type { ChapterDetail, ChapterMeta } from '~/types/api'

const { show } = useToast()
const novelId = useNovelId()

const chapters = ref<ChapterMeta[]>([])
const readingCh = ref<number | null>(null)
const detail = ref<ChapterDetail | null>(null)
const loading = ref(false)

async function loadList() {
  if (!novelId.value) return
  try {
    const data = await backendApi<{ chapters: ChapterMeta[] }>('/chapters')
    chapters.value = data.chapters
    if (readingCh.value === null && data.chapters.length) {
      open(data.chapters[0].chapter)
    }
  } catch (e) {
    show(errMsg(e))
  }
}

async function open(n: number) {
  readingCh.value = n
  loading.value = true
  try {
    detail.value = await backendApi<ChapterDetail>(`/chapters/${n}`)
  } catch (e) {
    show(errMsg(e))
    detail.value = null
  } finally {
    loading.value = false
  }
}

onMounted(loadList)
watch(novelId, () => {
  chapters.value = []
  readingCh.value = null
  detail.value = null
  loadList()
})
</script>

<template>
  <div v-if="chapters.length" class="reader">
    <!-- 目录 -->
    <div class="card">
      <h3 class="sec small">章节目录</h3>
      <div
        v-for="c in chapters"
        :key="c.chapter"
        class="queue-item"
        :class="{ active: readingCh === c.chapter }"
        @click="open(c.chapter)"
      >
        <span class="dot" :class="c.status === 'approved' ? 'green' : 'yellow'"></span>
        <div style="flex:1">
          <div>第 {{ c.chapter }} 章 · {{ c.title }}</div>
          <div class="small muted">
            卷 {{ c.volume ?? '—' }}<template v-if="c.score != null"> · {{ c.score }} 分</template>
            <span v-if="c.used_fallback" class="tag fb">降级</span>
          </div>
        </div>
      </div>
    </div>

    <!-- 正文 -->
    <div class="card">
      <template v-if="detail">
        <div style="display:flex;gap:8px;margin-bottom:12px;flex-wrap:wrap;align-items:center">
          <b>第 {{ detail.chapter }} 章 · {{ detail.title }}</b>
          <span class="tag" :class="detail.status === 'approved' ? 'ok' : 'fb'">
            {{ detail.status === 'approved' ? '已定稿' : '草稿' }}
          </span>
          <span v-if="detail.score != null" class="tag">{{ detail.score }} 分</span>
          <span v-if="detail.model" class="tag model">🧩 {{ detail.model }}</span>
          <span v-if="detail.used_fallback" class="tag fb">降级</span>
        </div>
        <div class="chapter-body" style="max-height:none" v-html="detail.content_html"></div>
        <details v-if="detail.review_html" class="report" style="margin-top:18px">
          <summary>📋 查看 Editor 审查报告</summary>
          <div class="chapter-body" style="max-height:none;font-size:13px" v-html="detail.review_html"></div>
        </details>
      </template>
      <div v-else-if="loading" class="empty">加载中…</div>
      <div v-else class="empty">选择左侧章节开始阅读</div>
    </div>
  </div>
  <div v-else class="card empty">本书还没有章节，先到「创作向导」发起生成</div>
</template>
