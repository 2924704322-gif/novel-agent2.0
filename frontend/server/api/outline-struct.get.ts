import { join } from 'node:path'
import { existsSync } from 'node:fs'

/** GET /api/outline-struct?novel= —— 结构化大纲（直读 settings/outline.md frontmatter，
 *  支撑资料库「分卷×章节」视图；FastAPI /api/outline 仅返回渲染 HTML） */
export default defineEventHandler(async (event) => {
  const dir = requireNovelDir(event)
  const path = join(dir, 'settings', 'outline.md')
  if (!existsSync(path)) return { title: null, theme: null, volumes: [] }
  const doc = await readMd(path)
  const meta = doc.metadata
  const volumes = (meta.volumes || []).map((v: any) => ({
    volume: v.volume ?? null,
    title: v.title ?? '',
    arc: v.arc ?? v.main_arc ?? '',
    depends_on: v.depends_on ?? [],
    chapters: (v.chapters || []).map((c: any) => ({
      chapter: c.chapter ?? null,
      title: c.title ?? '',
      outline: c.outline ?? '',
      characters: c.characters ?? [],
    })),
  }))
  return { title: meta.title ?? null, theme: meta.theme ?? null, volumes }
})
