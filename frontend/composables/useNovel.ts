import type { Book } from '~/types/api'

/** 当前选中的书（novel_id），全局共享，持久化到 localStorage */
export function useNovelId() {
  return useState<string>('novelId', () => '')
}

/** 书架列表（全局共享，切书选择器与书架页共用） */
export function useBooks() {
  return useState<Book[]>('books', () => [])
}

/** 刷新书架；首次进入时确定默认书 */
export async function refreshBooks(): Promise<Book[]> {
  const books = useBooks()
  const novelId = useNovelId()
  const data = await $fetch<{ books: Book[] }>('/api/backend/books')
  books.value = data.books
  if (!novelId.value) {
    const saved = import.meta.client ? localStorage.getItem('novelId') : null
    const pick =
      (saved && data.books.find((b) => b.novel_id === saved)) ||
      data.books.find((b) => b.is_default) ||
      data.books[0]
    if (pick) novelId.value = pick.novel_id
  }
  return data.books
}

/** 切换当前书并持久化 */
export function switchBook(id: string) {
  const novelId = useNovelId()
  novelId.value = id
  if (import.meta.client) localStorage.setItem('novelId', id)
}

/** 删除一本书；若删的是当前选中书则重置选择并按默认规则重选 */
export async function deleteBook(id: string): Promise<void> {
  await $fetch(`/api/backend/books/${id}`, { method: 'DELETE' })
  const novelId = useNovelId()
  if (novelId.value === id) {
    novelId.value = ''
    if (import.meta.client) localStorage.removeItem('novelId')
  }
  await refreshBooks()
}

/** 调用 FastAPI（经 Nitro 代理），自动携带 ?novel=当前书 */
export function backendApi<T>(path: string, opts: Record<string, any> = {}): Promise<T> {
  const novelId = useNovelId()
  return $fetch<T>(`/api/backend${path}`, {
    ...opts,
    query: { novel: novelId.value, ...(opts.query || {}) },
  })
}

/** 调用 Nitro BFF（直读 MD），自动携带 ?novel=当前书 */
export function bffApi<T>(path: string, opts: Record<string, any> = {}): Promise<T> {
  const novelId = useNovelId()
  return $fetch<T>(`/api${path}`, {
    ...opts,
    query: { novel: novelId.value, ...(opts.query || {}) },
  })
}

/** 全局 Toast */
export function useToast() {
  const msg = useState<string>('toast', () => '')
  let timer: ReturnType<typeof setTimeout> | undefined
  function show(text: string, ms = 2600) {
    msg.value = text
    if (import.meta.client) {
      if (timer) clearTimeout(timer)
      timer = setTimeout(() => (msg.value = ''), ms)
    }
  }
  return { msg, show }
}

/** 从接口错误中提取可读信息（FastAPI detail 优先） */
export function errMsg(e: any): string {
  return e?.data?.detail || e?.data?.message || e?.message || String(e)
}
