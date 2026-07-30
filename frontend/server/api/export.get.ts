import { join } from 'node:path'
import { getQuery, setResponseHeaders, createError } from 'h3'

/** GET /api/export?novel=&format=txt&include_unapproved=0
 *  TXT 导出由 BFF 直读定稿章节实现（设计方案第六节·高优先级"导出下载端点"）；
 *  EPUB 依赖 Python export skill，返回 501 提示走后端接口。 */
export default defineEventHandler(async (event) => {
  const q = getQuery(event)
  const format = String(q.format || 'txt')
  if (format !== 'txt') {
    throw createError({
      statusCode: 501,
      statusMessage: 'EPUB 导出依赖后端 export skill（POST /api/skills/export/run），后端接入后开放',
    })
  }
  const includeUnapproved = q.include_unapproved === '1'
  const dir = requireNovelDir(event)
  const novel = String(q.novel)

  const files = await listMdFiles(join(dir, 'chapters'))
  const chapters = []
  for (const f of files) {
    const doc = await readMd(f)
    const meta = doc.metadata
    if (!includeUnapproved && meta.status !== 'approved') continue
    chapters.push({
      n: meta.chapter ?? 0,
      title: meta.title ?? '',
      text: doc.content.trim(),
    })
  }
  if (!chapters.length) {
    throw createError({ statusCode: 404, statusMessage: '没有可导出的定稿章节' })
  }
  chapters.sort((a, b) => a.n - b.n)

  // 书名取大纲标题
  let bookTitle = novel
  const outlinePath = join(dir, 'settings', 'outline.md')
  try {
    bookTitle = (await readMd(outlinePath)).metadata.title || novel
  } catch { /* 无大纲则用书代号 */ }

  const body =
    `《${bookTitle}》\n\n` +
    chapters.map((c) => `第 ${c.n} 章 ${c.title}\n\n${c.text}`).join('\n\n\n')

  setResponseHeaders(event, {
    'Content-Type': 'text/plain; charset=utf-8',
    'Content-Disposition': `attachment; filename="${encodeURIComponent(bookTitle)}.txt"`,
  })
  return body
})
