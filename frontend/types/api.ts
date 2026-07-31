/** FastAPI / Nitro BFF 接口类型（对齐 src/web/server.py 与数据字典）。
 *  后续可用 `npm run gen:api` 从 /openapi.json 自动生成补充。 */

// ---------- 书架 ----------
export interface Book {
  novel_id: string
  title: string
  chapters: number
  approved: number
  active: boolean
  finished: boolean
  interactive: boolean
  is_default: boolean
}

// ---------- 设定 Demo（创作向导先审后入库） ----------
export interface DemoWorldviewDoc {
  filename: string
  title: string
  content: string
}

export interface DemoCharacter {
  name: string
  role: string
  appearance: string
  personality: string
  background: string
  level: string
  location: string
  items: string[]
  relations: Record<string, string>
}

export interface DemoPayload {
  book_title: string
  synopsis: string
  overview: string
  theme: string
  worldview: DemoWorldviewDoc[]
  characters: DemoCharacter[]
}

export interface DemoSnapshot {
  status: 'idle' | 'running' | 'done' | 'confirmed' | 'error'
  error: string | null
  demo: DemoPayload | null
}

// ---------- 自定义创作 Skill（全局，跨书复用） ----------
export interface CustomSkill {
  skill_id: string
  title: string
  content: string
}

// ---------- Agent 模型接入配置（configs/models.yaml，全局） ----------
export interface ModelProvider {
  name: string
  type: string                    // openai_compat / anthropic
  base_url: string
  api_key: string                 // ${ENV_VAR} 占位符 / none / 掩码后明文
  key_env_set: boolean | null     // 占位符对应环境变量是否已配置（非占位符为 null）
}

export interface ModelRole {
  role: string                    // architect / writer / editor
  provider: string
  model: string
  temperature: number
  max_tokens: number | null
  fallback: { provider: string; model: string } | null
}

export interface ModelConfigView {
  providers: ModelProvider[]
  roles: ModelRole[]
  path: string
}

// ---------- 章节 ----------
export interface ChapterMeta {
  chapter: number
  volume: number | null
  title: string
  status: 'approved' | 'draft'
  score: number | null
  first_review_passed: boolean | null
  model: string | null
  used_fallback: boolean
}

export interface ChapterDetail {
  chapter: number
  title: string
  status: 'approved' | 'draft'
  score: number | null
  model: string | null
  used_fallback: boolean
  content_html: string
  review_html: string | null
}

// ---------- Editor 评分 ----------
export interface Review {
  consistency: number
  plot: number
  continuity: number
  prose: number
  issues?: { dimension: string; severity: string; description: string }[]
  comment?: string
}

// ---------- 待审项 ----------
export interface OutlineChapterPlan {
  chapter: number
  title: string
  outline: string
  characters: string[]
}

export interface OutlineVolume {
  volume: number
  title: string
  depends_on?: number[]
  chapters: OutlineChapterPlan[]
}

export interface OutlinePayload {
  book_title: string
  theme: string
  volumes: OutlineVolume[]
  foreshadowing?: { id?: string; desc?: string }[]
}

export interface PendingOutline {
  type: 'outline_review'
  outline: OutlinePayload
}

export interface PendingChapter {
  type: 'chapter_review'
  chapter: number
  volume: number
  draft_text: string
  review: Review
  retry_exceeded: boolean
  attempt: number
  model: string | null
  used_fallback?: boolean
  previous_draft?: string
  previous_attempt?: number
}

export type Pending = PendingOutline | PendingChapter

// ---------- 状态快照 ----------
export interface Metrics {
  total_chapters?: number
  approved?: number
  first_pass_rate?: number | null
  avg_score?: number | null
  foreshadow_total?: number
  foreshadow_resolved?: number
  foreshadow_rate?: number | null
}

export interface StatusSnapshot {
  novel_id: string
  started: boolean
  done: boolean
  error: string | null
  pending: Pending | null
  parallel: boolean
  last_wave: { wave: number; volumes: number[]; consistent: boolean | null; issue_count: number } | null
  review_history: { chapter: number; attempt: number; overall: number }[]
  metrics?: Metrics
}

// ---------- 队列 / 跨卷 ----------
export interface QueueItem {
  chapter: number
  volume: number | null
  title: string
  attempt: number | null
  overall?: number | null
}

export interface CrossVolReport {
  wave: number | null
  volumes: number[]
  consistent: boolean | null
  issue_count: number
  html: string
}

// ---------- Nitro BFF（直读 MD）----------
export interface CharacterCard {
  name: string
  role: string
  appearance: string
  personality: string
  background: string
  portrait: string | null
  level?: string
  status?: string
}

export interface ForeshadowItem {
  id: string
  desc: string
  planted_ch: number | null
  resolve_ch: number | null
  resolved_ch: number | null
  status: 'open' | 'resolved'
}

export interface SummaryItem {
  chapter: number
  excerpt: string
}

// ---------- 互动创作模式（剧情卡选择） ----------
export interface PlotCard {
  card_id: string               // c1/c2/c3
  title: string
  tag: string                   // 主线推进/冲突爆发/伏笔支线 等
  outline: string
  hook: string
  characters: string[]
}

export interface InteractiveDraft {
  draft_text: string
  attempt: number
  review: Review | null
  model?: string | null
  title?: string
}

export interface InteractiveState {
  novel_id: string
  status:
    | 'idle'
    | 'generating_cards'
    | 'awaiting_choice'
    | 'writing'
    | 'awaiting_review'
    | 'committing'
    | 'error'
  chapter: number
  cards: PlotCard[]
  draft: InteractiveDraft | null
  approved_count: number
  error: string | null
}
