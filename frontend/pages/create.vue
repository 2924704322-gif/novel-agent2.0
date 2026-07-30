<script setup lang="ts">
const { show } = useToast()
const novelId = useNovelId()

const form = reactive({
  brief: '',
  chapters: 10,
  parallel: false,
  workers: 0,
})
const submitting = ref(false)

async function startCreate() {
  if (!form.brief.trim()) {
    show('请先填写创作需求 brief')
    return
  }
  submitting.value = true
  try {
    await backendApi('/start', { method: 'POST', body: { ...form, brief: form.brief.trim() } })
    show(`已为「${novelId.value}」发起生成，即将进入审稿工作台`)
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
</script>

<template>
  <div class="card" style="max-width:620px">
    <h3 class="sec">✨ 创作新书 —— {{ novelId }}</h3>
    <div class="field">
      <label>创作需求 brief（题材 / 基调 / 主角设定）</label>
      <textarea
        v-model="form.brief"
        rows="4"
        placeholder="例：东方玄幻，冷峻剑修主角，背负灭门之仇，热血复仇爽文"
      ></textarea>
    </div>
    <div class="grid" style="grid-template-columns:1fr 1fr;gap:16px">
      <div class="field">
        <label>总章节数：{{ form.chapters }} 章</label>
        <input v-model.number="form.chapters" type="range" min="3" max="100" />
      </div>
      <div class="field">
        <label>并行线程上限（0=自适应）</label>
        <input v-model.number="form.workers" type="number" min="0" />
      </div>
    </div>
    <div class="field switch">
      <input id="par" v-model="form.parallel" type="checkbox" />
      <label for="par" style="margin:0">卷级并行模式（多卷长篇提速 2x+）</label>
    </div>
    <div style="display:flex;gap:10px">
      <button class="btn btn-primary" :disabled="submitting" @click="startCreate">🚀 发起生成</button>
      <button class="btn btn-ghost" :disabled="submitting" @click="resumeRun">⏯ 断点续跑</button>
    </div>
    <p class="small muted" style="margin-top:14px">
      发起后 Architect 先产出大纲，请到「审稿工作台」审核；若该书已在运行会提示冲突（409）。
    </p>
  </div>
</template>
