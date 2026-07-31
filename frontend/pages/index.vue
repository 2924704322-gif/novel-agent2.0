<script setup lang="ts">
const books = useBooks()
const { show } = useToast()
const newBookName = ref('')
const creating = ref(false)

// 书封 emoji：按书代号哈希稳定取一枚
const ICONS = ['📕', '📗', '📘', '📙', '📔', '⚔️', '✨', '🐉', '🌙', '🗡️']
function iconOf(id: string) {
  let h = 0
  for (const ch of id) h = (h * 31 + ch.charCodeAt(0)) >>> 0
  return ICONS[h % ICONS.length]
}

function openBook(id: string) {
  switchBook(id)
  navigateTo('/review')
}

// 删除：两段式确认（同 review 页“打回”模式，第一次点展开确认区，第二次才真删）
const confirmId = ref('')
const deleting = ref(false)

async function removeBook(id: string) {
  deleting.value = true
  try {
    await deleteBook(id)
    confirmId.value = ''
    show(`书「${id}」已删除`)
  } catch (e) {
    show(errMsg(e))
  } finally {
    deleting.value = false
  }
}

async function createBook() {
  const nid = newBookName.value.trim()
  if (!/^[A-Za-z0-9_][A-Za-z0-9_-]*$/.test(nid)) {
    show('书代号仅限字母/数字/下划线/连字符')
    return
  }
  creating.value = true
  try {
    await $fetch('/api/backend/books', { method: 'POST', body: { novel_id: nid } })
    newBookName.value = ''
    await refreshBooks()
    switchBook(nid)
    show(`书「${nid}」已创建，去创作向导发起生成`)
    navigateTo('/create')
  } catch (e) {
    show(errMsg(e))
  } finally {
    creating.value = false
  }
}

onMounted(() => refreshBooks().catch((e) => show(errMsg(e))))
</script>

<template>
  <div>
    <h3 class="sec">📚 我的书架（{{ books.length }} 本）</h3>
    <div class="grid g-auto">
      <div
        v-for="b in books"
        :key="b.novel_id"
        class="card book-card"
        @click="openBook(b.novel_id)"
      >
        <button
          v-if="!b.is_default && !b.active"
          class="book-del"
          title="删除这本书"
          @click.stop="confirmId = confirmId === b.novel_id ? '' : b.novel_id"
        >🗑</button>
        <div class="book-cover">{{ iconOf(b.novel_id) }}</div>
        <div class="book-title">{{ b.title }}</div>
        <div class="small muted">{{ b.novel_id }} · {{ b.approved }}/{{ b.chapters }} 章已审</div>
        <div class="progress">
          <i :style="{ width: (b.chapters ? (b.approved / b.chapters) * 100 : 0) + '%' }"></i>
        </div>
        <span v-if="b.active" class="badge-run" style="margin-top:8px;display:inline-block">● 生成中</span>
        <span v-else-if="b.finished" class="badge-done" style="margin-top:8px;display:inline-block">✅ 已完结</span>
        <span v-if="b.is_default" class="tag" style="margin-top:8px;margin-left:6px">默认书</span>

        <div v-if="confirmId === b.novel_id" class="book-del-confirm" @click.stop>
          <div class="small" style="font-weight:600">删除后正文与设定将一并清除，无法在网页端恢复。</div>
          <div style="display:flex;gap:8px;margin-top:8px">
            <button class="btn btn-red btn-sm" style="flex:1" :disabled="deleting" @click="removeBook(b.novel_id)">
              {{ deleting ? '删除中...' : '确认删除' }}
            </button>
            <button class="btn btn-ghost btn-sm" style="flex:1" :disabled="deleting" @click="confirmId = ''">取消</button>
          </div>
        </div>
      </div>

      <div class="card" style="display:flex;flex-direction:column;justify-content:center;gap:10px">
        <div class="small muted">➕ 新建一本书</div>
        <input
          v-model="newBookName"
          class="field-input"
          placeholder="书代号（字母/数字/-/_）"
          @keyup.enter="createBook"
        />
        <button class="btn btn-primary" :disabled="creating" @click="createBook">创建</button>
      </div>
    </div>
  </div>
</template>
