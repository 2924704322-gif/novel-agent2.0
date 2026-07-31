<script setup lang="ts">
const route = useRoute()
const novelId = useNovelId()
const books = useBooks()
const { msg } = useToast()

const nav = [
  { to: '/', ico: '📚', label: '书架' },
  { to: '/create', ico: '✨', label: '创作向导' },
  { to: '/interactive', ico: '🎴', label: '互动创作' },
  { to: '/review', ico: '📝', label: '审稿工作台' },
  { to: '/read', ico: '📖', label: '阅读' },
  { to: '/dashboard', ico: '📊', label: '数据看板' },
  { to: '/library', ico: '🗂️', label: '资料库' },
  { to: '/tools', ico: '🧰', label: '工具' },
]

const pageTitle = computed(
  () => nav.find((n) => n.to === route.path)?.label ?? 'Novel Agent'
)
const activeBook = computed(() =>
  books.value.find((b) => b.novel_id === novelId.value)
)

function onSwitch(e: Event) {
  switchBook((e.target as HTMLSelectElement).value)
}

// 首次进入拉书架确定默认书；之后每 10s 轻量刷新“生成中”徽标
onMounted(() => {
  refreshBooks().catch(() => {})
  const t = setInterval(() => refreshBooks().catch(() => {}), 10000)
  onUnmounted(() => clearInterval(t))
})
</script>

<template>
  <div class="app">
    <aside class="sidebar">
      <div class="brand">📖 Novel Agent<small>主编工作台 · Nuxt 3</small></div>
      <NuxtLink
        v-for="n in nav"
        :key="n.to"
        :to="n.to"
        class="nav-item"
        :class="{ active: route.path === n.to }"
      >
        <span class="ico">{{ n.ico }}</span>{{ n.label }}
      </NuxtLink>
      <div class="nav-sep"></div>
      <div class="nav-foot">
        MD 唯一事实源<br />FastAPI :8000 · Nuxt :3000
      </div>
    </aside>

    <div class="main">
      <div class="topbar">
        <h2>{{ pageTitle }}</h2>
        <span class="spacer"></span>
        <span v-if="activeBook?.active" class="badge-run">● 生成中</span>
        <span v-else-if="activeBook?.finished" class="badge-done">✅ 已完结</span>
        <select class="book-select" :value="novelId" @change="onSwitch">
          <option v-for="b in books" :key="b.novel_id" :value="b.novel_id">
            {{ b.title }}（{{ b.novel_id }}）
          </option>
        </select>
      </div>
      <div class="content">
        <slot />
      </div>
    </div>

    <Transition>
      <div v-if="msg" class="toast">{{ msg }}</div>
    </Transition>
  </div>
</template>
