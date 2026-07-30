/* Novel Agent 前端交互原型 —— Vue 3 应用逻辑
   使用 CDN 版 Vue 3（无需构建）。所有数据均为演示用假数据。
   正式版将迁移为 Nuxt 3 + TS，各 view 拆分为页面组件、数据改为 useFetch 对接真实 API。 */

const { createApp, ref, reactive, computed } = Vue;

/* ---------------- 假数据 ---------------- */
const MOCK_BOOKS = [
  { novel_id: "xianxia-01", title: "剑仙不肯死", chapters: 30, approved: 24, active: true, icon: "⚔️" },
  { novel_id: "urban-love", title: "重返 2008", chapters: 20, approved: 20, active: false, icon: "🌆" },
  { novel_id: "scifi-void", title: "虚空回响", chapters: 15, approved: 7, active: false, icon: "🚀" },
  { novel_id: "demo-web", title: "演示书", chapters: 3, approved: 3, active: false, icon: "📖" },
];

const MOCK_CHAPTERS = [
  { chapter: 22, volume: 1, title: "血战黑风寨", status: "approved", score: 8.75, model: "deepseek-chat", used_fallback: false, first_review_passed: true },
  { chapter: 23, volume: 1, title: "剑冢秘辛", status: "approved", score: 9.25, model: "deepseek-chat", used_fallback: false, first_review_passed: true },
  { chapter: 24, volume: 2, title: "故人相逢", status: "approved", score: 8.0, model: "deepseek-chat", used_fallback: true, first_review_passed: false },
  { chapter: 25, volume: 2, title: "夜袭", status: "draft", score: 7.5, model: "deepseek-chat", used_fallback: false, first_review_passed: false },
];

const MOCK_QUEUE = [
  { chapter: 25, volume: 2, title: "夜袭", attempt: 2, overall: 7.5 },
  { chapter: 26, volume: 2, title: "困局", attempt: 1, overall: 6.8 },
];

const SAMPLE_BODY = `<h2>第 25 章 · 夜袭</h2>
<p>子时三刻，黑风寨的火把在夜风里明明灭灭。林尘伏在瞭望塔的阴影中，指腹摩挲着剑柄上那道熟悉的裂纹——那是三年前，师父用性命换来的痕迹。</p>
<p>"动手吧。"身后传来低语。</p>
<p>他没有回头，只是缓缓拔剑。剑身出鞘的刹那，整片夜空仿佛被这一线寒光割裂开来。第一个哨兵甚至没来得及发出惊呼，便无声倒下。</p>
<p>血腥味在空气里弥漫。林尘的目光越过重重营帐，落在最深处那顶悬着白幡的大帐上。他知道，答案就在那里。</p>`;

const MOCK_REVIEW = { consistency: 8, plot: 7, continuity: 8, prose: 7, comment: "夜袭氛围营造到位，动作节奏紧凑；但主角内心动机交代略薄，与第 23 章埋下的'复仇犹豫'伏笔衔接稍弱，建议补一句心理挣扎。" };

const QUICKS = ["把这一段节奏放慢，增加张力", "删减心理独白，用动作与对话推进", "强化结尾钩子", "对话更口语化、更贴合人物", "补充环境与感官细节", "精简冗长描写，叙事更紧凑"];

const MOCK_METRICS = { generated: 25, approved: 24, firstPass: 79, avgScore: 8.6, foreshadow: 92, fallback: 1 };
const TREND = [8.1, 7.5, 8.8, 9.0, 6.5, 8.0, 8.75, 9.25, 8.0, 7.5];

const MOCK_CROSSVOL = [
  { wave: 1, volumes: [1, 2, 3], consistent: false, issue_count: 4, summary: "卷1与卷2主角年龄时间线冲突（major）；卷3提及的信物在卷1未出现（minor）。" },
  { wave: 2, volumes: [4, 5], consistent: true, issue_count: 0, summary: "两卷设定一致，无冲突。" },
];

const MOCK_CHARACTERS = [
  { name: "林尘", role: "主角", desc: "剑修，冷峻寡言，背负灭门之仇", portrait: "🧑‍🦱" },
  { name: "苏挽月", role: "女主", desc: "医仙传人，心思缜密，与主角亦敌亦友", portrait: "👩" },
  { name: "玄机子", role: "反派", desc: "黑风寨之主，深藏不露的老谋深算者", portrait: "🧙" },
];

const MOCK_FORESHADOW = [
  { id: "F1", desc: "师父临终留下的半块玉佩", plant: 2, due: 28, status: "resolved" },
  { id: "F2", desc: "剑冢石壁上的无名剑诀", plant: 23, due: 40, status: "pending" },
  { id: "F3", desc: "苏挽月袖中反复出现的黑色药丸", plant: 18, due: 35, status: "pending" },
];

const MOCK_OUTLINE = [
  {
    volume: 1, title: "初入江湖",
    arc: "林尘遭灭门之祸，携师父遗物下山，初入江湖崭露剑道锋芒，锁定复仇线索。",
    chapters: [
      { n: 1, title: "灭门之夜", brief: "师门一夜覆灭，林尘死里逃生，立誓复仇。" },
      { n: 2, title: "半块玉佩", brief: "师父临终托付半块玉佩，埋下身世伏笔 F1。" },
      { n: 5, title: "初试锋芒", brief: "客栈遇袭，林尘首次出剑，惊艳四座。" },
      { n: 12, title: "故人之女", brief: "结识苏挽月，二人亦敌亦友，情线起点。" },
      { n: 15, title: "线索初现", brief: "查到黑风寨与灭门案的关联，剑指下一卷。" },
    ],
  },
  {
    volume: 2, title: "黑风寨风云",
    arc: "林尘潜入黑风寨追查真凶，与玄机子正面交锋，复仇之路再起波澜。",
    chapters: [
      { n: 18, title: "暗藏杀机", brief: "苏挽月袖中黑色药丸引出新谜团，埋下伏笔 F3。" },
      { n: 23, title: "剑冢秘辛", brief: "石壁无名剑诀现世，埋下伏笔 F2。" },
      { n: 25, title: "夜袭", brief: "林尘夜袭黑风寨，与玄机子首度过招。" },
      { n: 30, title: "真相前夜", brief: "复仇真相呼之欲出，本卷高潮收束。" },
    ],
  },
];

/* ---------------- 应用 ---------------- */
createApp({
  setup() {
    const nav = [
      { key: "shelf", label: "书架", ico: "📚" },
      { key: "create", label: "创作向导", ico: "✨" },
      { key: "review", label: "审稿工作台", ico: "✍️" },
      { key: "read", label: "阅读", ico: "📖" },
      { key: "dashboard", label: "数据看板", ico: "📊" },
      { key: "library", label: "资料库", ico: "🗂️" },
      { key: "tools", label: "工具", ico: "🛠️" },
    ];
    const view = ref("shelf");
    const currentBook = ref("xianxia-01");
    const books = ref(MOCK_BOOKS);
    const toast = ref("");

    const pageTitle = computed(() => nav.find(n => n.key === view.value)?.label || "");
    const activeBook = computed(() => books.value.find(b => b.novel_id === currentBook.value));

    function go(k) { view.value = k; }
    function showToast(msg) { toast.value = msg; setTimeout(() => (toast.value = ""), 2200); }
    function openBook(id) { currentBook.value = id; view.value = "review"; }

    /* 书架 */
    const newBookName = ref("");
    function createBook() {
      const n = newBookName.value.trim();
      if (!/^[a-zA-Z0-9_-]+$/.test(n)) return showToast("书名仅限字母/数字/下划线/连字符");
      books.value.push({ novel_id: n, title: n, chapters: 0, approved: 0, active: false, icon: "🆕" });
      newBookName.value = "";
      showToast("已创建新书：" + n);
    }

    /* 创作向导 */
    const form = reactive({ brief: "", chapters: 20, parallel: false, workers: 0 });
    function startCreate() {
      if (!form.brief.trim()) return showToast("请先填写创作需求 brief");
      showToast(`已发起生成：${form.chapters} 章${form.parallel ? "（并行）" : ""}`);
      view.value = "review";
    }

    /* 审稿工作台 */
    const queue = ref(MOCK_QUEUE);
    const selectedCh = ref(25);
    const body = ref(SAMPLE_BODY);
    const review = reactive({ ...MOCK_REVIEW });
    const overall = computed(() => ((review.consistency + review.plot + review.continuity + review.prose) / 4).toFixed(2));
    const quicks = QUICKS;
    const feedback = ref("");
    const rmode = ref("targeted");
    const showFb = ref(false);
    function selectQueue(ch) { selectedCh.value = ch; }
    function addQuick(q) { feedback.value = feedback.value ? feedback.value + "；" + q : q; }
    function approve() { showToast(`第 ${selectedCh.value} 章已通过 ✓`); showFb.value = false; }
    function reject() {
      if (!feedback.value.trim()) return showToast("请填写打回意见");
      showToast(`已打回第 ${selectedCh.value} 章（${rmode.value === "targeted" ? "定向修订" : "整体重写"}）`);
      feedback.value = ""; showFb.value = false;
    }

    /* 阅读 */
    const chapters = ref(MOCK_CHAPTERS);
    const readingCh = ref(23);
    const readingBody = computed(() => SAMPLE_BODY.replace("第 25 章 · 夜袭", "第 " + readingCh.value + " 章"));

    /* 看板 */
    const metrics = MOCK_METRICS;
    const trend = TREND;
    const crossvol = MOCK_CROSSVOL;

    /* 资料库 */
    const libTab = ref("outline");
    const outline = MOCK_OUTLINE;
    const characters = MOCK_CHARACTERS;
    const foreshadow = MOCK_FORESHADOW;

    /* 工具 */
    const exportFmt = ref("epub");
    const transLang = ref("English");
    function runTool(msg) { showToast(msg); }

    return {
      nav, view, go, pageTitle, currentBook, books, activeBook, openBook, toast, showToast,
      newBookName, createBook,
      form, startCreate,
      queue, selectedCh, selectQueue, body, review, overall, quicks, feedback, rmode, showFb, addQuick, approve, reject,
      chapters, readingCh, readingBody,
      metrics, trend, crossvol,
      libTab, outline, characters, foreshadow,
      exportFmt, transLang, runTool,
    };
  },
}).mount("#app");
