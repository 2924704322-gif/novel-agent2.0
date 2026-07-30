import { proxyRequest, getRequestURL } from 'h3'

/** /api/backend/** → FastAPI /api/**（同源转发，规避 CORS；保留 query 与 body） */
export default defineEventHandler((event) => {
  const path = event.context.params?.path ?? ''
  const base = useRuntimeConfig().fastapiBase as string
  const search = getRequestURL(event).search
  return proxyRequest(event, `${base}/api/${path}${search}`)
})
