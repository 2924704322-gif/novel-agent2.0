import { basename, join } from 'node:path'

/** GET /api/characters?novel= —— 角色档案列表（设计方案第六节·中优先级接口） */
export default defineEventHandler(async (event) => {
  const dir = requireNovelDir(event)
  const files = await listMdFiles(join(dir, 'settings', 'characters'))
  const characters = []
  for (const f of files) {
    const doc = await readMd(f)
    const meta = doc.metadata
    const name = meta.title || basename(f, '.md')
    characters.push({
      name,
      role: meta.role || mdSection(doc.content, '定位') || '未知',
      appearance: mdSection(doc.content, '外貌') || meta.appearance || '',
      personality: mdSection(doc.content, '性格') || '',
      background: mdSection(doc.content, '背景') || '',
      portrait: meta.portrait || null,
      level: meta.level || '',
      status: meta.status || '',
    })
  }
  // 主角优先，其余按名称排序
  characters.sort((a, b) =>
    (a.role === '主角' ? -1 : 1) - (b.role === '主角' ? -1 : 1) ||
    String(a.name).localeCompare(String(b.name), 'zh')
  )
  return { characters }
})
