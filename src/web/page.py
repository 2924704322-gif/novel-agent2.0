"""Web 审阅前端页面（单文件 SPA，零构建依赖）。"""

INDEX_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>小说审阅系统 · __NOVEL_ID__</title>
<style>
  :root { --bg:#0f1115; --panel:#181b22; --border:#2a2f3a; --fg:#e6e8ec;
          --muted:#8a92a3; --accent:#4f8cff; --green:#3fb950; --red:#f85149;
          --yellow:#d29922; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:"Segoe UI",system-ui,"Microsoft YaHei",sans-serif;
         background:var(--bg); color:var(--fg); }
  header { padding:14px 22px; border-bottom:1px solid var(--border);
           display:flex; align-items:center; gap:16px; background:var(--panel); }
  header h1 { font-size:17px; margin:0; font-weight:600; }
  header .id { color:var(--accent); }
  .metrics { margin-left:auto; display:flex; gap:20px; font-size:13px; }
  .metrics b { color:var(--fg); font-size:15px; }
  .metrics span { color:var(--muted); }
  .layout { display:flex; height:calc(100vh - 55px); }
  .sidebar { width:260px; border-right:1px solid var(--border); overflow-y:auto;
             background:var(--panel); }
  .ch { padding:10px 16px; border-bottom:1px solid var(--border); cursor:pointer;
        font-size:13px; display:flex; align-items:center; gap:8px; }
  .ch:hover { background:#20242e; }
  .ch.active { background:#242a36; border-left:3px solid var(--accent); }
  .dot { width:8px; height:8px; border-radius:50%; flex:none; }
  .dot.approved { background:var(--green); }
  .dot.draft { background:var(--yellow); }
  .ch .t { flex:1; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .ch .sc { color:var(--muted); font-size:12px; }
  main { flex:1; overflow-y:auto; padding:26px 40px; }
  .content { max-width:820px; line-height:1.9; font-size:15.5px; }
  .content h1,.content h2,.content h3 { line-height:1.4; }
  .review { max-width:820px; margin-top:22px; padding:16px 20px;
            background:var(--panel); border:1px solid var(--border);
            border-radius:8px; font-size:14px; }
  .review table { border-collapse:collapse; }
  .review th,.review td { border:1px solid var(--border); padding:5px 12px; }
  .pending-bar { max-width:820px; margin-bottom:20px; padding:14px 18px;
                 border-radius:8px; background:#1d2530; border:1px solid var(--accent); }
  .pending-bar h3 { margin:0 0 8px; font-size:15px; }
  button { font-family:inherit; font-size:14px; padding:8px 18px; border-radius:6px;
           border:1px solid var(--border); cursor:pointer; margin-right:10px; }
  .btn-approve { background:var(--green); color:#fff; border:none; }
  .btn-reject { background:transparent; color:var(--red); border-color:var(--red); }
  textarea { width:100%; margin-top:10px; background:#0f1115; color:var(--fg);
             border:1px solid var(--border); border-radius:6px; padding:8px;
             font-family:inherit; display:none; }
  .empty { color:var(--muted); margin-top:40px; text-align:center; }
  .badge { font-size:11px; padding:2px 8px; border-radius:10px; background:#242a36;
           color:var(--muted); }
  .badge.fb { background:#3a2a12; color:var(--yellow); border:1px solid var(--yellow); }
  .model-tag { font-size:12px; color:var(--muted); margin-left:6px; }
  .mode-badge { font-size:11px; padding:2px 10px; border-radius:10px;
                background:#1d2530; border:1px solid var(--accent); color:var(--accent); }
  .xvol { max-width:820px; margin-bottom:20px; }
  .xvol-card { padding:12px 18px; margin-bottom:12px; border-radius:8px;
               background:var(--panel); border:1px solid var(--border); }
  .xvol-card.ok { border-left:3px solid var(--green); }
  .xvol-card.bad { border-left:3px solid var(--red); }
  .xvol-card h4 { margin:0 0 6px; font-size:14px; }
  .xvol-card .tag { font-size:11px; padding:1px 8px; border-radius:8px; margin-left:8px; }
  .xvol-card .tag.ok { background:#12331c; color:var(--green); }
  .xvol-card .tag.bad { background:#3a1416; color:var(--red); }
  .xvol-body { font-size:13px; color:var(--muted); margin-top:6px; }
  .xvol-body table { border-collapse:collapse; }
  .xvol-body th,.xvol-body td { border:1px solid var(--border); padding:4px 10px; }
</style>
</head>
<body>
<header>
  <h1>📖 小说审阅系统 · <span class="id">__NOVEL_ID__</span> <span id="mode"></span></h1>
  <div class="metrics" id="metrics"></div>
</header>
<div class="layout">
  <div class="sidebar" id="sidebar"></div>
  <main>
    <div id="pending"></div>
    <div id="crossvol" class="xvol"></div>
    <div id="detail"><div class="empty">← 从左侧选择章节查看，或等待待审项出现</div></div>
  </main>
</div>
<script>
const NOVEL_ID = "__NOVEL_ID__";
let current = null;

async function api(path, opts) {
  const r = await fetch("/api" + path, opts);
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

function renderMetrics(m) {
  if (!m || !m.total_chapters) { document.getElementById("metrics").innerHTML =
      '<span>暂无数据</span>'; return; }
  const fp = m.first_pass_rate == null ? "—" : m.first_pass_rate + "%";
  const fr = m.foreshadow_rate == null ? "—" :
      m.foreshadow_resolved + "/" + m.foreshadow_total + " (" + m.foreshadow_rate + "%)";
  const av = m.avg_score == null ? "—" : m.avg_score;
  document.getElementById("metrics").innerHTML =
    `<div><b>${m.approved}/${m.total_chapters}</b><br><span>已审/总章</span></div>` +
    `<div><b>${fp}</b><br><span>一次通过率</span></div>` +
    `<div><b>${fr}</b><br><span>伏笔回收</span></div>` +
    `<div><b>${av}</b><br><span>平均分</span></div>`;
}

async function loadChapters() {
  const { chapters } = await api("/chapters");
  const sb = document.getElementById("sidebar");
  if (!chapters.length) { sb.innerHTML = '<div class="empty">尚无章节</div>'; return; }
  sb.innerHTML = chapters.map(c => `
    <div class="ch ${current===c.chapter?'active':''}" onclick="openChapter(${c.chapter})">
      <span class="dot ${c.status}"></span>
      <span class="t">第${c.chapter}章 ${c.title||''}</span>
      <span class="sc">${c.score!=null?c.score:''}</span>
    </div>`).join("");
}

async function openChapter(ch) {
  current = ch;
  await loadChapters();
  const d = await api("/chapters/" + ch);
  let html = `<div class="content"><h2>第${d.chapter}章 ${d.title||''} `
    + `<span class="badge">${d.status}</span></h2>`
    + (d.model ? `<p class="model-tag">🧩 生成模型：${d.model}`
        + (d.used_fallback ? ' <span class="badge fb">⚠ 已降级备用接入点</span>' : '') + `</p>` : '')
    + `${d.content_html}</div>`;
  if (d.review_html) html += `<div class="review"><h3>审查报告</h3>${d.review_html}</div>`;
  document.getElementById("detail").innerHTML = html;
}

function renderPending(p) {
  const el = document.getElementById("pending");
  if (!p) { el.innerHTML = ""; return; }
  let title, body = "";
  if (p.type === "outline_review") {
    title = "📋 大纲待审：《" + (p.outline.book_title||"") + "》";
    body = "<p>主题：" + (p.outline.theme||"") + "，共 " +
      (p.outline.volumes||[]).reduce((a,v)=>a+(v.chapters||[]).length,0) + " 章</p>";
  } else if (p.type === "chapter_review") {
    title = "✍ 第 " + p.chapter + " 章待审（第 " + (p.attempt||1) + " 稿）";
    if (p.model) body += `<p class="model-tag">🧩 生成模型：${p.model}`
      + (p.used_fallback ? ' <span class="badge fb">⚠ 已降级备用接入点</span>' : '') + `</p>`;
    if (p.retry_exceeded) body += '<p style="color:#f85149">⚠ 自动重试已超限</p>';
    if (p.review) { const r=p.review;
      const ov=((r.consistency+r.plot+r.continuity+r.prose)/4).toFixed(2);
      body += `<p>Editor 评分：<b>${ov}</b>（一致性${r.consistency}/大纲${r.plot}/衔接${r.continuity}/文笔${r.prose}）</p>`;
      if (r.comment) body += `<p><i>${r.comment}</i></p>`;
    }
    if (p.draft_text) openDraft(p.draft_text, p.chapter, p.attempt);
  }
  el.innerHTML = `<div class="pending-bar"><h3>${title}</h3>${body}
    <button class="btn-approve" onclick="decide('approve')">✓ 通过</button>
    <button class="btn-reject" onclick="toggleFeedback()">✗ 打回</button>
    <textarea id="fb" placeholder="请输入打回修改意见..."></textarea>
    <div id="fb-actions" style="display:none;margin-top:8px">
      <button class="btn-reject" onclick="decide('reject')">提交打回意见</button>
    </div></div>`;
}

function openDraft(text, ch, attempt) {
  document.getElementById("detail").innerHTML =
    `<div class="content"><h2>第${ch}章 · 第${attempt}稿（待审）</h2>` +
    `<div style="white-space:pre-wrap">${text.replace(/[<>&]/g,c=>({ '<':'&lt;','>':'&gt;','&':'&amp;'}[c]))}</div></div>`;
}

async function loadCrossVolume() {
  let reports = [];
  try { reports = (await api("/cross-volume")).reports || []; } catch(e) { return; }
  const el = document.getElementById("crossvol");
  if (!reports.length) { el.innerHTML = ""; return; }
  el.innerHTML = reports.map(r => {
    const ok = r.consistent !== false;
    const tag = ok ? '<span class="tag ok">一致</span>'
                   : '<span class="tag bad">存在冲突</span>';
    const vols = (r.volumes||[]).join("、");
    return `<div class="xvol-card ${ok?'ok':'bad'}">
      <h4>🔗 跨卷审查 · 波次 ${r.wave}（卷 ${vols}）${tag}
        <span class="badge">${r.issue_count||0} 处问题</span></h4>
      <div class="xvol-body">${r.html||""}</div></div>`;
  }).join("");
}

function toggleFeedback() {
  const fb=document.getElementById("fb"), fa=document.getElementById("fb-actions");
  fb.style.display = fa.style.display = "block";
  fb.focus();
}

async function decide(action) {
  const feedback = action==="reject" ? document.getElementById("fb").value : "";
  if (action==="reject" && !feedback.trim()) { alert("请填写打回意见"); return; }
  await api("/decision", {method:"POST", headers:{"Content-Type":"application/json"},
    body: JSON.stringify({action, feedback})});
  document.getElementById("pending").innerHTML = "<p style='color:#8a92a3'>已提交，生成中...</p>";
}

async function poll() {
  try {
    const s = await api("/status");
    renderMetrics(s.metrics);
    renderPending(s.pending);
    document.getElementById("mode").innerHTML =
        s.parallel ? '<span class="mode-badge">⚡ 并行模式</span>' : '';
    await loadCrossVolume();
    if (!current) await loadChapters();
    if (s.error) document.getElementById("pending").innerHTML =
        `<div class="pending-bar" style="border-color:#f85149"><b>生成异常：</b>${s.error}</div>`;
  } catch(e) { /* ignore transient */ }
}
poll();
setInterval(poll, 2500);
setInterval(loadChapters, 5000);
</script>
</body>
</html>
"""
