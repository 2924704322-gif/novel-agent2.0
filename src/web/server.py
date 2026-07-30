"""Web 审阅后端（M2 / T2.1）：FastAPI + 章节 MD 渲染 + 通过/打回 + 进度看板。

设计要点（D9 MD 唯一事实源 + D4 逐章人审）：
- 生成流程仍由 LangGraph 驱动，人审暂停点用 interrupt() 实现。
- Web 后端持有已编译图与线程配置，前端的通过/打回通过 Command(resume=...) 恢复图执行。
- 后端在后台线程推进生成，遇 interrupt 挂起并把待审 payload 暴露给前端轮询。
- 所有正文/评分均从 MD 事实源读取渲染，Web 不持有独立数据副本。
- 多书书架（v2.0 P4-B）：SessionHub 按 novel_id 管理多个 ReviewSession，
  各 /api/* 端点经可选 novel query 参数路由，缺省用启动时的默认书。

启动：python -m src.web.server --novel-id my-novel（--novel-id 为默认打开的书）
"""

from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Optional

import markdown as md
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

from src.config.settings import get_settings
from src.memory.md_store import MdStore
from src.utils.logger import get_logger

logger = get_logger(__name__)


# ---------- 请求体模型（须在模块级定义：from __future__ import annotations 下，
# FastAPI 无法解析函数内局部 BaseModel 的注解，会误判为 query 参数）----------

class Decision(BaseModel):
    action: str          # approve / reject
    feedback: str = ""
    revision_mode: str = "targeted"   # P3: targeted 定向修订 / rewrite 整体重写


class StartBody(BaseModel):
    brief: str
    chapters: int = 10
    parallel: bool = False
    workers: int = 0


class ResumeBody(BaseModel):
    parallel: bool = False
    workers: int = 0


class BookCreateBody(BaseModel):
    novel_id: str


# ---------- 生成会话：在后台线程驱动 LangGraph，interrupt 时挂起 ----------

class ReviewSession:
    """封装单部小说的图执行与人审暂停队列（线程安全）。"""

    def __init__(self, novel_id: str, target_words: int = 3000):
        self.novel_id = novel_id
        self.target_words = target_words
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._pending: Optional[dict] = None      # 当前待人审 payload
        self._resume: Optional[dict] = None        # 前端提交的决定
        self._worker: Optional[threading.Thread] = None
        self._done = False
        self._error: Optional[str] = None
        self._started = False
        self._parallel = False       # 并行模式（卷级并行驱动器）
        self._workers = 0            # 并行工作线程数（0=自适应）
        self._chapters: Optional[int] = None
        self._last_wave: Optional[dict] = None  # 最近一次跨卷审查概要（展示用）
        # v2.0 P2：重稿 diff 与评分趋势（会话内存态，不落盘）
        self._draft_cache: dict[int, dict] = {}    # chapter -> {attempt, text}
        self._review_history: list[dict] = []      # [{chapter, attempt, overall}]

    @property
    def novel_dir(self) -> Path:
        return get_settings().novels_dir / self.novel_id

    def store(self) -> MdStore:
        return MdStore(self.novel_dir, auto_git=False)

    # -- 后台驱动 --

    def start(self, brief: str, chapters: int, parallel: bool = False,
              workers: int = 0) -> None:
        if self._started:
            raise RuntimeError("会话已启动")
        self._started = True
        self._parallel = parallel
        self._workers = workers
        self._chapters = chapters
        self._worker = threading.Thread(
            target=self._run, args=(brief, chapters, None), daemon=True
        )
        self._worker.start()

    def resume_existing(self, parallel: bool = False, workers: int = 0) -> None:
        if self._started:
            raise RuntimeError("会话已启动")
        self._started = True
        self._parallel = parallel
        self._workers = workers
        self._worker = threading.Thread(
            target=self._run, args=(None, None, "resume"), daemon=True
        )
        self._worker.start()

    def _run(self, brief: Optional[str], chapters: Optional[int], mode: Optional[str]) -> None:
        try:
            from src.orchestrator.bootstrap import build_app

            pipe, graph = build_app(self.novel_id, target_words=self.target_words)
            pipe.registry.probe_all()

            if self._parallel:
                self._run_parallel(pipe, brief, chapters, mode)
                return

            from langgraph.types import Command

            config = {"configurable": {"thread_id": self.novel_id}, "recursion_limit": 500}

            if mode == "resume":
                result = graph.invoke(None, config)
            else:
                result = graph.invoke(
                    {
                        "novel_id": self.novel_id,
                        "brief": brief,
                        "total_chapters": chapters,
                        "target_words": self.target_words,
                    },
                    config,
                )
            while "__interrupt__" in result:
                payload = result["__interrupt__"][0].value
                decision = self._await_decision(payload)
                result = graph.invoke(Command(resume=decision), config)
            with self._cond:
                self._done = True
                self._pending = None
                self._cond.notify_all()
        except Exception as exc:  # noqa: BLE001
            logger.exception("生成会话异常")
            with self._cond:
                self._error = str(exc)
                self._cond.notify_all()

    def _run_parallel(self, pipe, brief: Optional[str], chapters: Optional[int],
                      mode: Optional[str]) -> None:
        """卷级并行驱动：人审回调复用 _await_decision（并行仅在起草阶段，人审仍串行）。"""
        from src.orchestrator.parallel_runner import load_outline, run_parallel

        if mode == "resume":
            outline = load_outline(pipe.store)
            if outline is None:
                raise RuntimeError("并行续跑要求已有大纲（settings/outline.md）")
            total = self._chapters or sum(
                len(v.get("chapters", [])) for v in outline["volumes"]
            )
            run_brief = ""
        else:
            total = chapters or 0
            run_brief = brief or ""

        run_parallel(
            pipe,
            novel_id=self.novel_id,
            brief=run_brief,
            total_chapters=total,
            outline_cb=self._await_decision,
            review_cb=self._await_decision,
            max_workers=self._workers,
            wave_report_cb=self._on_wave_report,
        )
        with self._cond:
            self._done = True
            self._pending = None
            self._cond.notify_all()

    def _on_wave_report(self, wave_no: int, volumes: list, review) -> None:
        """跨卷审查完成回调：报告已由 Editor 落盘，这里仅缓存概要供前端展示。"""
        self._last_wave = {
            "wave": wave_no,
            "volumes": list(volumes),
            "consistent": getattr(review, "consistent", None),
            "issue_count": len(getattr(review, "issues", []) or []),
        }

    def _await_decision(self, payload: dict) -> dict:
        """挂起等待前端提交决定。"""
        with self._cond:
            self._pending = self._enrich_chapter_payload(payload)
            self._resume = None
            self._cond.notify_all()
            while self._resume is None:
                self._cond.wait()
            decision = self._resume
            self._resume = None
            self._pending = None
            return decision

    def _enrich_chapter_payload(self, payload: dict) -> dict:
        """章节待审 payload 增强（P2）：附上一稿供 diff，累积评分历史。

        调用方已持锁（_cond 与 _lock 同底层锁），直接读写会话态。
        """
        if payload.get("type") != "chapter_review":
            return payload
        ch = payload.get("chapter")
        attempt = payload.get("attempt", 1)
        enriched = dict(payload)
        cached = self._draft_cache.get(ch)
        if cached and cached["attempt"] < attempt:
            enriched["previous_draft"] = cached["text"]
            enriched["previous_attempt"] = cached["attempt"]
        self._draft_cache[ch] = {"attempt": attempt,
                                 "text": payload.get("draft_text", "")}
        r = payload.get("review") or {}
        if r and all(k in r for k in ("consistency", "plot", "continuity", "prose")):
            overall = round(
                (r["consistency"] + r["plot"] + r["continuity"] + r["prose"]) / 4, 2
            )
            self._review_history.append(
                {"chapter": ch, "attempt": attempt, "overall": overall}
            )
        return enriched

    def submit_decision(self, decision: dict) -> None:
        with self._cond:
            if self._pending is None:
                raise RuntimeError("当前无待审项")
            self._resume = decision
            self._cond.notify_all()

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "novel_id": self.novel_id,
                "started": self._started,
                "done": self._done,
                "error": self._error,
                "pending": self._pending,
                "parallel": self._parallel,
                "last_wave": self._last_wave,
                "review_history": list(self._review_history),
            }


# ---------- 多书会话中枢（v2.0 P4-B）----------

_NOVEL_ID_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_-]*$")


class SessionHub:
    """按 novel_id 管理多个 ReviewSession（线程安全，多书并存）。"""

    def __init__(self, target_words: int = 3000):
        self._target_words = target_words
        self._lock = threading.Lock()
        self._sessions: dict[str, ReviewSession] = {}

    def get_or_create(self, novel_id: str) -> ReviewSession:
        if not _NOVEL_ID_RE.match(novel_id or ""):
            raise ValueError(f"非法书名标识：{novel_id!r}（仅限字母/数字/下划线/连字符）")
        with self._lock:
            if novel_id not in self._sessions:
                self._sessions[novel_id] = ReviewSession(novel_id, self._target_words)
            return self._sessions[novel_id]

    def active_ids(self) -> set[str]:
        with self._lock:
            return {nid for nid, s in self._sessions.items() if s.snapshot()["started"]}


# ---------- FastAPI 应用 ----------

def create_app(novel_id: str, target_words: int = 3000) -> FastAPI:
    app = FastAPI(title="小说审阅系统 v1.0")
    hub = SessionHub(target_words)
    session = hub.get_or_create(novel_id)   # 默认书会话（兼容既有单书用法）
    app.state.session = session
    app.state.hub = hub

    def _sess(novel: str = "") -> ReviewSession:
        """novel query 参数 → 对应书的会话；缺省用默认书。"""
        try:
            return hub.get_or_create(novel or novel_id)
        except ValueError as exc:
            raise HTTPException(400, str(exc))

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        return _INDEX_HTML.replace("__NOVEL_ID__", novel_id)

    @app.get("/api/books")
    def books() -> JSONResponse:
        """书架：枚举 novels_dir 下全部书目及进度元信息。"""
        novels_dir = get_settings().novels_dir
        active = hub.active_ids()
        items = []
        ids = set()
        if novels_dir.exists():
            ids = {p.name for p in novels_dir.iterdir()
                   if p.is_dir() and _NOVEL_ID_RE.match(p.name)}
        ids.add(novel_id)   # 默认书未落盘也展示
        for nid in sorted(ids):
            store = MdStore(novels_dir / nid, auto_git=False)
            title = nid
            if store.exists("settings/outline.md"):
                title = store.read("settings/outline.md").metadata.get("title") or nid
            chapters = store.list_chapters() if store.root.exists() else []
            approved = sum(1 for c in chapters
                           if c.metadata.get("status") == "approved")
            items.append({
                "novel_id": nid,
                "title": title,
                "chapters": len(chapters),
                "approved": approved,
                "active": nid in active,
                "is_default": nid == novel_id,
            })
        return JSONResponse({"books": items})

    @app.post("/api/books")
    def create_book(body: BookCreateBody) -> JSONResponse:
        """新建书：校验 slug 后创建空书目录骨架（后续经该书 /api/start 走 bootstrap）。"""
        nid = body.novel_id.strip()
        if not _NOVEL_ID_RE.match(nid):
            raise HTTPException(400, f"非法书名标识：{nid!r}（仅限字母/数字/下划线/连字符）")
        book_dir = get_settings().novels_dir / nid
        if book_dir.exists():
            raise HTTPException(409, f"书 {nid} 已存在")
        for sub in ("chapters", "settings", "summaries", "reviews"):
            (book_dir / sub).mkdir(parents=True, exist_ok=True)
        hub.get_or_create(nid)
        return JSONResponse({"ok": True, "novel_id": nid})

    @app.get("/api/status")
    def status(novel: str = "") -> JSONResponse:
        s = _sess(novel)
        snap = s.snapshot()
        metrics = _compute_metrics(s.store())
        return JSONResponse({**snap, "metrics": metrics})

    @app.get("/api/chapters")
    def chapters(novel: str = "") -> JSONResponse:
        store = _sess(novel).store()
        if not store.root.exists():
            return JSONResponse({"chapters": []})
        items = []
        for doc in sorted(
            store.list_chapters(), key=lambda d: d.metadata.get("chapter", 0)
        ):
            items.append(
                {
                    "chapter": doc.metadata.get("chapter"),
                    "volume": doc.metadata.get("volume"),
                    "title": doc.metadata.get("title", ""),
                    "status": doc.metadata.get("status", "draft"),
                    "score": doc.metadata.get("score"),
                    "first_review_passed": doc.metadata.get("first_review_passed"),
                    "model": doc.metadata.get("model"),
                    "used_fallback": doc.metadata.get("used_fallback", False),
                }
            )
        return JSONResponse({"chapters": items})

    @app.get("/api/chapters/{chapter}")
    def chapter_detail(chapter: int, novel: str = "") -> JSONResponse:
        store = _sess(novel).store()
        # 章节可能跨卷，遍历定位
        target = None
        for doc in store.list_chapters():
            if doc.metadata.get("chapter") == chapter:
                target = doc
                break
        if target is None:
            raise HTTPException(404, f"第 {chapter} 章不存在")
        review_html = None
        rel_review = store.review_rel_path(chapter)
        if store.exists(rel_review):
            review_html = md.markdown(
                store.read(rel_review).content, extensions=["tables", "fenced_code"]
            )
        return JSONResponse(
            {
                "chapter": chapter,
                "title": target.metadata.get("title", ""),
                "status": target.metadata.get("status", "draft"),
                "score": target.metadata.get("score"),
                "model": target.metadata.get("model"),
                "used_fallback": target.metadata.get("used_fallback", False),
                "content_html": md.markdown(target.content, extensions=["tables"]),
                "review_html": review_html,
            }
        )

    @app.get("/api/outline")
    def outline(novel: str = "") -> JSONResponse:
        store = _sess(novel).store()
        rel = "settings/outline.md"
        if not store.exists(rel):
            return JSONResponse({"html": None})
        return JSONResponse(
            {"html": md.markdown(store.read(rel).content, extensions=["tables"])}
        )

    @app.get("/api/cross-volume")
    def cross_volume(novel: str = "") -> JSONResponse:
        """跨卷一致性审查报告（并行模式 R2 产物）列表 + 渲染。"""
        store = _sess(novel).store()
        reviews_dir = store.root / "reviews"
        reports = []
        if reviews_dir.exists():
            for path in sorted(reviews_dir.glob("cross-vol-wave-*.review.md")):
                rel = path.relative_to(store.root).as_posix()
                doc = store.read(rel)
                reports.append(
                    {
                        "wave": doc.metadata.get("wave"),
                        "volumes": doc.metadata.get("volumes", []),
                        "consistent": doc.metadata.get("consistent"),
                        "issue_count": doc.metadata.get("issue_count", 0),
                        "html": md.markdown(doc.content, extensions=["tables"]),
                    }
                )
        return JSONResponse({"reports": reports})

    @app.get("/api/pending")
    def pending(novel: str = "") -> JSONResponse:
        """当前待人审项（大纲或章节）。"""
        return JSONResponse(_sess(novel).snapshot())

    @app.get("/api/queue")
    def queue(novel: str = "") -> JSONResponse:
        """待审队列（P2）：波次内已起草尚未定稿的章节（status=draft）升序。"""
        store = _sess(novel).store()
        if not store.root.exists():
            return JSONResponse({"queue": []})
        items = []
        for doc in sorted(
            store.list_chapters(), key=lambda d: d.metadata.get("chapter", 0)
        ):
            if doc.metadata.get("status") != "draft":
                continue
            ch = doc.metadata.get("chapter")
            entry = {
                "chapter": ch,
                "volume": doc.metadata.get("volume"),
                "title": doc.metadata.get("title", ""),
                "attempt": doc.metadata.get("attempt"),
            }
            rel = store.review_rel_path(ch)
            if store.exists(rel):
                entry["overall"] = store.read(rel).metadata.get("overall")
            items.append(entry)
        return JSONResponse({"queue": items})

    @app.post("/api/decision")
    def decision(body: Decision, novel: str = "") -> JSONResponse:
        payload = {"action": body.action}
        if body.action == "reject":
            payload["feedback"] = body.feedback
            payload["revision_mode"] = body.revision_mode
        try:
            _sess(novel).submit_decision(payload)
        except RuntimeError as exc:
            raise HTTPException(409, str(exc))
        return JSONResponse({"ok": True})

    @app.post("/api/start")
    def start(body: StartBody, novel: str = "") -> JSONResponse:
        try:
            _sess(novel).start(body.brief, body.chapters, body.parallel, body.workers)
        except RuntimeError as exc:
            raise HTTPException(409, str(exc))
        return JSONResponse({"ok": True})

    @app.post("/api/resume")
    def resume(body: ResumeBody = ResumeBody(), novel: str = "") -> JSONResponse:
        try:
            _sess(novel).resume_existing(body.parallel, body.workers)
        except RuntimeError as exc:
            raise HTTPException(409, str(exc))
        return JSONResponse({"ok": True})

    return app


def _compute_metrics(store: MdStore) -> dict:
    """三验收指标：一次通过率 / 伏笔回收率 / 平均分。"""
    if not store.root.exists():
        return {}
    chapters = store.list_chapters()
    approved = [c for c in chapters if c.metadata.get("status") == "approved"]
    first_pass = [c for c in approved if c.metadata.get("first_review_passed")]
    scores = [c.metadata.get("score") for c in approved if c.metadata.get("score")]
    metrics = {
        "total_chapters": len(chapters),
        "approved": len(approved),
        "first_pass_rate": round(len(first_pass) / len(approved) * 100, 1) if approved else None,
        "avg_score": round(sum(scores) / len(scores), 2) if scores else None,
    }
    if store.exists("settings/foreshadowing.md"):
        items = store.read("settings/foreshadowing.md").metadata.get("items", []) or []
        total = len(items)
        resolved = sum(1 for i in items if isinstance(i, dict) and i.get("status") == "resolved")
        metrics["foreshadow_total"] = total
        metrics["foreshadow_resolved"] = resolved
        metrics["foreshadow_rate"] = round(resolved / total * 100, 1) if total else None
    return metrics


# 前端页面在单独模块，避免本文件过长
from src.web.page import INDEX_HTML as _INDEX_HTML  # noqa: E402


def main() -> None:
    import argparse

    import uvicorn

    from src.utils.logger import setup_logging

    parser = argparse.ArgumentParser(description="小说 Web 审阅系统")
    parser.add_argument("--novel-id", required=True,
                        help="默认打开的书（书架可切换/新建其他书）")
    parser.add_argument("--words", type=int, default=3000)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    setup_logging(get_settings().log_level)
    app = create_app(args.novel_id, args.words)
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
