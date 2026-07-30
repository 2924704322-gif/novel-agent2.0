import { basename, join } from 'node:path'

/** GET /api/summaries?novel= —— 章节摘要列表（直读 summaries/ch-NNN.md） */
export default defineEventHandler(async (event) => {
  const dir = requireNovelDir(event)
  const files = await listMdFiles(join(dir, 'summaries'))
  const summaries = []
  for (const f of files) {
    const m = basename(f).match(/ch-(\d+)/)
    if (!m) continue
    const doc = await readMd(f)
    summaries.push({
      chapter: Number(m[1]),
      excerpt: doc.content.trim(),
    })
  }
  summaries.sort((a, b) => a.chapter - b.chapter)
  return { summaries }
})
