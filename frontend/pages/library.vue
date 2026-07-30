<script setup lang="ts">
import type { CharacterCard, ForeshadowItem, SummaryItem } from '~/types/api'

const { show } = useToast()
const novelId = useNovelId()

const libTab = ref<'outline' | 'characters' | 'foreshadow' | 'summaries'>('outline')

interface OutlineStruct {
  title: string | null
  theme: string | null
  volumes: {
    volume: number | null
    title: string
    arc: string
    chapters: { chapter: number | null; title: string; outline: string; characters: string[] }[]
  }[]
}

const outline = ref<OutlineStruct | null>(null)
const characters = ref<CharacterCard[]>([])
const foreshadow = ref<ForeshadowItem[]>([])
const summaries = ref<SummaryItem[]>([])

const ROLE_EMOJI: Record<string, string> = {
  主角: '🗡️', 女主角: '🌸', 反派: '😈', 导师: '🧙', 配角: '👤',
}

async function load() {
  if (!novelId.value) return
  try {
    // BFF 直读 MD，一次性并发拉取三类资料
    const [o, c, f, s] = await Promise.all([
      bffApi<OutlineStruct>('/outline-struct'),
      bffApi<{ characters: CharacterCard[] }>('/characters'),
      bffApi<{ items: ForeshadowItem[] }>('/foreshadowing'),
      bffApi<{ summaries: SummaryItem[] }>('/summaries'),
    ])
    outline.value = o
    characters.value = c.characters
    foreshadow.value = f.items
    summaries.value = s.summaries
  } catch (e) {
    show(errMsg(e))
  }
}

function genPortrait(name: string) {
  show(`「${name}」立绘生成依赖后端 image_gen skill 接口（设计方案第六节），接入后开放`)
}

onMounted(load)
watch(novelId, load)
</script>

<template>
  <div>
    <div style="display:flex;gap:8px;margin-bottom:16px">
      <button class="btn btn-sm" :class="libTab === 'outline' ? 'btn-primary' : 'btn-ghost'" @click="libTab = 'outline'">大纲</button>
      <button class="btn btn-sm" :class="libTab === 'characters' ? 'btn-primary' : 'btn-ghost'" @click="libTab = 'characters'">角色档案</button>
      <button class="btn btn-sm" :class="libTab === 'foreshadow' ? 'btn-primary' : 'btn-ghost'" @click="libTab = 'foreshadow'">伏笔追踪</button>
      <button class="btn btn-sm" :class="libTab === 'summaries' ? 'btn-primary' : 'btn-ghost'" @click="libTab = 'summaries'">章节摘要</button>
    </div>

    <!-- 大纲 -->
    <div v-if="libTab === 'outline'">
      <template v-if="outline?.volumes?.length">
        <div class="card" style="margin-bottom:16px">
          <h3 class="sec">📖 《{{ outline.title }}》</h3>
          <p class="small muted">{{ outline.theme }}</p>
        </div>
        <div v-for="v in outline.volumes" :key="v.volume ?? v.title" class="card" style="margin-bottom:16px">
          <h3 class="sec">📘 第 {{ v.volume }} 卷 · {{ v.title }}</h3>
          <p v-if="v.arc" class="small muted" style="margin:-10px 0 16px">{{ v.arc }}</p>
          <div v-for="c in v.chapters" :key="c.chapter ?? c.title" class="outline-row">
            <span class="outline-no">{{ c.chapter }}</span>
            <div>
              <b>{{ c.title }}</b>
              <div class="small muted">{{ c.outline }}</div>
              <div v-if="c.characters?.length" style="margin-top:4px">
                <span v-for="n in c.characters" :key="n" class="tag" style="margin-right:5px">{{ n }}</span>
              </div>
            </div>
          </div>
        </div>
      </template>
      <div v-else class="card empty">本书还没有大纲（发起生成后由 Architect 产出）</div>
    </div>

    <!-- 角色档案 -->
    <div v-if="libTab === 'characters'" class="grid g-auto">
      <div v-for="c in characters" :key="c.name" class="card">
        <div style="display:flex;gap:12px;align-items:center">
          <img v-if="c.portrait" :src="c.portrait" class="portrait-img" :alt="c.name" />
          <div v-else class="portrait-emoji">{{ ROLE_EMOJI[c.role] ?? '👤' }}</div>
          <div>
            <b>{{ c.name }}</b>
            <div style="margin-top:4px">
              <span class="tag model">{{ c.role }}</span>
              <span v-if="c.level" class="tag" style="margin-left:5px">{{ c.level }}</span>
            </div>
          </div>
        </div>
        <p v-if="c.appearance" class="small muted" style="margin-top:10px">🎭 {{ c.appearance }}</p>
        <p v-if="c.personality" class="small muted" style="margin-top:6px">{{ c.personality }}</p>
        <button class="btn btn-ghost btn-sm" style="margin-top:10px" @click="genPortrait(c.name)">🖼️ 生成立绘</button>
      </div>
      <div v-if="!characters.length" class="card empty" style="grid-column:1/-1">暂无角色档案</div>
    </div>

    <!-- 伏笔追踪 -->
    <div v-if="libTab === 'foreshadow'" class="card">
      <table v-if="foreshadow.length" class="data">
        <thead>
          <tr><th>编号</th><th>伏笔内容</th><th>埋设章</th><th>到期章</th><th>回收章</th><th>状态</th></tr>
        </thead>
        <tbody>
          <tr v-for="f in foreshadow" :key="f.id">
            <td>{{ f.id }}</td>
            <td>{{ f.desc }}</td>
            <td>第 {{ f.planted_ch }} 章</td>
            <td>第 {{ f.resolve_ch }} 章</td>
            <td>{{ f.resolved_ch ? '第 ' + f.resolved_ch + ' 章' : '—' }}</td>
            <td>
              <span :class="f.status === 'resolved' ? 'tag ok' : 'tag fb'">
                {{ f.status === 'resolved' ? '✓ 已回收' : '待回收' }}
              </span>
            </td>
          </tr>
        </tbody>
      </table>
      <div v-else class="empty">暂无伏笔数据</div>
    </div>

    <!-- 章节摘要 -->
    <div v-if="libTab === 'summaries'">
      <div v-for="s in summaries" :key="s.chapter" class="card" style="margin-bottom:12px">
        <b class="small">第 {{ s.chapter }} 章摘要</b>
        <p class="small muted" style="margin-top:6px;white-space:pre-wrap">{{ s.excerpt }}</p>
      </div>
      <div v-if="!summaries.length" class="card empty">暂无章节摘要</div>
    </div>
  </div>
</template>
