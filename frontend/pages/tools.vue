<script setup lang="ts">
const { show } = useToast()
const novelId = useNovelId()

const exportFmt = ref<'txt' | 'epub'>('txt')
const includeUnapproved = ref(false)
const transLang = ref('English')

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
  <div class="grid g-auto">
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
</template>
