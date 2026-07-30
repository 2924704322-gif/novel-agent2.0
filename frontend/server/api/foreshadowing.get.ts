import { join } from 'node:path'
import { existsSync } from 'node:fs'

/** GET /api/foreshadowing?novel= —— 伏笔追踪表（直读 settings/foreshadowing.md frontmatter） */
export default defineEventHandler(async (event) => {
  const dir = requireNovelDir(event)
  const path = join(dir, 'settings', 'foreshadowing.md')
  if (!existsSync(path)) return { items: [] }
  const doc = await readMd(path)
  const items = (doc.metadata.items || []).map((i: any) => ({
    id: i.id ?? '',
    desc: i.desc ?? '',
    planted_ch: i.planted_ch ?? null,
    resolve_ch: i.resolve_ch ?? null,
    resolved_ch: i.resolved_ch ?? null,
    status: i.status === 'resolved' ? 'resolved' : 'open',
  }))
  return { items }
})
