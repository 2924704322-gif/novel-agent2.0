import { readFile, readdir } from 'node:fs/promises'
import { existsSync } from 'node:fs'
import { resolve, join } from 'node:path'
import type { H3Event } from 'h3'
import { createError, getQuery } from 'h3'
import YAML from 'yaml'

const NOVEL_ID_RE = /^[A-Za-z0-9_][A-Za-z0-9_-]*$/

/** MD 事实源根目录（data/novels） */
export function novelsRoot(): string {
  const dir = useRuntimeConfig().novelsDir as string
  return resolve(process.cwd(), dir)
}

/** 从 ?novel= 取书 id 并做安全校验（防路径穿越） */
export function requireNovelDir(event: H3Event): string {
  const novel = String(getQuery(event).novel || '')
  if (!NOVEL_ID_RE.test(novel)) {
    throw createError({ statusCode: 400, statusMessage: `非法书名标识：${novel}` })
  }
  const dir = join(novelsRoot(), novel)
  if (!existsSync(dir)) {
    throw createError({ statusCode: 404, statusMessage: `书 ${novel} 不存在` })
  }
  return dir
}

export interface MdDoc {
  metadata: Record<string, any>
  content: string
}

/** 解析 MD frontmatter（与 MdStore 格式一致：--- yaml --- 正文） */
export async function readMd(path: string): Promise<MdDoc> {
  const raw = await readFile(path, 'utf-8')
  const m = raw.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n?/)
  if (!m) return { metadata: {}, content: raw }
  let metadata: Record<string, any> = {}
  try {
    metadata = YAML.parse(m[1]) ?? {}
  } catch {
    metadata = {}
  }
  return { metadata, content: raw.slice(m[0].length) }
}

/** 递归列出目录下全部 .md 文件（一层子目录即可满足 chapters/vol-XX 结构） */
export async function listMdFiles(dir: string): Promise<string[]> {
  if (!existsSync(dir)) return []
  const out: string[] = []
  for (const entry of await readdir(dir, { withFileTypes: true })) {
    const full = join(dir, entry.name)
    if (entry.isDirectory()) out.push(...(await listMdFiles(full)))
    else if (entry.name.endsWith('.md')) out.push(full)
  }
  return out
}

/** 提取正文中 "## 标题" 小节内容 */
export function mdSection(content: string, heading: string): string {
  const re = new RegExp(`^##\\s*${heading}\\s*$([\\s\\S]*?)(?=^##\\s|$(?![\\s\\S]))`, 'm')
  const m = content.match(re)
  return m ? m[1].trim() : ''
}
