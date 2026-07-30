// Novel Agent 主编工作台（Nuxt 3 + TS）
// - /api/backend/** 经 Nitro 代理转发到 FastAPI（默认 127.0.0.1:8000），规避 CORS
// - /api/characters|foreshadowing|summaries|outline-struct|export 由 Nitro BFF 直读 MD 事实源
export default defineNuxtConfig({
  compatibilityDate: '2026-07-01',
  telemetry: false,
  devtools: { enabled: false },
  css: ['~/assets/css/main.css'],
  app: {
    head: {
      title: 'Novel Agent · 主编工作台',
      htmlAttrs: { lang: 'zh-CN' },
      meta: [{ name: 'viewport', content: 'width=device-width, initial-scale=1.0' }],
    },
  },
  runtimeConfig: {
    // FastAPI 后端地址（可用环境变量 NUXT_FASTAPI_BASE 覆盖）
    fastapiBase: 'http://127.0.0.1:8000',
    // MD 事实源根目录（相对 frontend/ 运行目录；NUXT_NOVELS_DIR 覆盖）
    novelsDir: '../data/novels',
  },
})
