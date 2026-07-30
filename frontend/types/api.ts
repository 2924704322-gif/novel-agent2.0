/** FastAPI / Nitro BFF 接口类型（对齐 src/web/server.py 与数据字典）。
 *  后续可用 `npm run gen:api` 从 /openapi.json 自动生成补充。 */

// ---------- 书架 ----------
export interface Book {
  novel_id: string
  title: string
  chapters: number
  approved: number
  active: boolean
  is_default: boolean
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
