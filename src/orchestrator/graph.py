"""LangGraph 状态图：大纲阶段 → 大纲人审 → 章节循环（生成/审查/分级打回/逐章人审/回写）。

- 人审暂停点用 interrupt() 实现，CLI 以 Command(resume=...) 恢复。
- 全流程状态由 SqliteSaver 持久化，支持断点续写（D4 / R7）。
- 局部/整章重写各计上限 2 次，超限强制携带标注送人审（D6）。
"""

from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from src.agents.architect import Architect
from src.agents.editor import Editor, verdict_of
from src.agents.schemas import OutlineOutput, ReviewOutput
from src.agents.summarizer import Summarizer
from src.agents.writer import Writer
from src.llm.registry import ModelRegistry
from src.memory.md_store import MdStore
from src.memory.memory_manager import ChapterContext, MemoryManager
from src.orchestrator.state import NovelState, plan_for_chapter
from src.utils.logger import get_logger

logger = get_logger(__name__)

MAX_PARTIAL_RETRIES = 2
MAX_FULL_RETRIES = 2


@dataclass
class Pipeline:
    """节点共享的运行时依赖。"""

    registry: ModelRegistry
    store: MdStore
    memory: MemoryManager
    architect: Architect
    writer: Writer
    editor: Editor
    summarizer: Summarizer


def build_graph(pipe: Pipeline, checkpoint_db: Path):
    """构建并编译核心生成流程状态图。"""

    # ---------- 节点 ----------

    def architect_node(state: NovelState) -> dict:
        feedback = state.get("outline_feedback", "")
        brief = state["brief"]
        if feedback:
            brief = f"{brief}\n\n【人工审阅打回意见，必须落实】\n{feedback}"
        outline = pipe.architect.generate_settings(brief, state["total_chapters"])
        # 设定落盘后全量建立索引
        pipe.memory.rebuild_index()
        return {"outline": outline.model_dump(), "outline_feedback": ""}

    def outline_review_node(state: NovelState) -> dict:
        decision = interrupt(
            {
                "type": "outline_review",
                "outline": state["outline"],
            }
        )
        if decision.get("action") == "approve":
            logger.info("大纲人审通过，进入章节循环")
            return {
                "outline_feedback": "",
                "current_chapter": 1,
            }
        logger.info("大纲被人工打回：%s", decision.get("feedback", ""))
        return {"outline_feedback": decision.get("feedback", "请改进大纲")}

    def assemble_context_node(state: NovelState) -> dict:
        chapter = state["current_chapter"]
        plan = plan_for_chapter(state, chapter)
        if plan is None:
            raise RuntimeError(f"大纲中不存在第 {chapter} 章的计划")
        # 人工可能直接编辑过设定/摘要 MD：检测并重嵌入
        pipe.memory.sync_changed()
        total = state["total_chapters"]
        ctx = pipe.memory.retrieve_context(
            chapter=chapter,
            chapter_outline=f"《{plan['title']}》{plan['outline']}",
            characters=plan.get("characters", []),
            total_chapters=total,
            is_finale=chapter >= total,
        )
        logger.info(
            "第 %d 章上下文组装完成（近期摘要%d/远期%d/角色%d/伏笔%d/世界观%d）",
            chapter,
            len(ctx.recent_summaries),
            len(ctx.related_summaries),
            len(ctx.character_states),
            len(ctx.unresolved_foreshadowing),
            len(ctx.worldview_rules),
        )
        return {
            "chapter_ctx": asdict(ctx),
            "current_volume": plan["volume"],
            "attempt": 0,
            "partial_retries": 0,
            "full_retries": 0,
            "retry_exceeded": False,
            "revision_notes": None,
            "first_review_passed": None,
            "draft_text": "",
        }

    def writer_node(state: NovelState) -> dict:
        ctx = ChapterContext(**state["chapter_ctx"])
        revision_notes = state.get("revision_notes")
        result = pipe.writer.write_chapter(
            ctx,
            revision_notes=revision_notes,
            previous_text=state.get("draft_text") or None,
        )
        attempt = state.get("attempt", 0) + 1
        # 每稿即落盘（人工可随时查看），状态 draft
        plan = plan_for_chapter(state, ctx.chapter) or {}
        rel = pipe.store.chapter_rel_path(state["current_volume"], ctx.chapter)
        pipe.store.write(
            rel,
            result.content,
            metadata={
                "chapter": ctx.chapter,
                "volume": state["current_volume"],
                "title": plan.get("title", ""),
                "characters": plan.get("characters", []),
                "status": "draft",
                "attempt": attempt,
                "model": f"{result.provider_name}/{result.model}",
            },
            commit_message=f"ch-{ctx.chapter:03d} 第 {attempt} 稿",
        )
        return {"draft_text": result.content, "attempt": attempt, "revision_notes": None}

    def editor_node(state: NovelState) -> dict:
        ctx = ChapterContext(**state["chapter_ctx"])
        review = pipe.editor.review_chapter(ctx, state["draft_text"], state["attempt"])
        verdict = verdict_of(review.overall)
        updates: dict = {"review": review.model_dump(), "verdict": verdict}

        if verdict == "partial_rewrite":
            if state.get("partial_retries", 0) < MAX_PARTIAL_RETRIES:
                updates["partial_retries"] = state.get("partial_retries", 0) + 1
                updates["revision_notes"] = (
                    "【局部重写】" + Editor.issues_digest(review)
                )
            else:
                updates["retry_exceeded"] = True
        elif verdict == "full_rewrite":
            if state.get("full_retries", 0) < MAX_FULL_RETRIES:
                updates["full_retries"] = state.get("full_retries", 0) + 1
                updates["revision_notes"] = (
                    "【整章重写】上一稿总分过低，请抛弃原稿结构重新创作。问题清单：\n"
                    + Editor.issues_digest(review)
                )
                updates["draft_text"] = ""  # 整章重写不携带上一稿
            else:
                updates["retry_exceeded"] = True
        return updates

    def route_after_editor(state: NovelState) -> str:
        if state["verdict"] == "pass" or state.get("retry_exceeded"):
            if state.get("retry_exceeded"):
                logger.warning(
                    "第 %d 章自动重试超限，携带问题标注强制送人审",
                    state["current_chapter"],
                )
            return "human_review"
        return "writer"

    def human_review_node(state: NovelState) -> dict:
        first_time = state.get("first_review_passed") is None
        decision = interrupt(
            {
                "type": "chapter_review",
                "chapter": state["current_chapter"],
                "volume": state["current_volume"],
                "draft_text": state["draft_text"],
                "review": state.get("review", {}),
                "retry_exceeded": state.get("retry_exceeded", False),
                "attempt": state.get("attempt", 1),
            }
        )
        if decision.get("action") == "approve":
            logger.info("第 %d 章人审通过", state["current_chapter"])
            return {
                "first_review_passed": True if first_time else state["first_review_passed"],
            }
        feedback = decision.get("feedback", "")
        logger.info("第 %d 章被人工打回：%s", state["current_chapter"], feedback)
        return {
            "first_review_passed": False if first_time else state["first_review_passed"],
            "revision_notes": f"【人工审阅打回意见，必须逐条落实】\n{feedback}",
            # 人工打回重置自动重试计数，给 Writer 完整的修改窗口
            "partial_retries": 0,
            "full_retries": 0,
            "retry_exceeded": False,
        }

    def route_after_human(state: NovelState) -> str:
        return "writer" if state.get("revision_notes") else "writeback"

    def writeback_node(state: NovelState) -> dict:
        chapter = state["current_chapter"]
        volume = state["current_volume"]
        ctx = ChapterContext(**state["chapter_ctx"])
        summary = pipe.summarizer.summarize(
            chapter, state["draft_text"], ctx.unresolved_foreshadowing,
            total_chapters=state["total_chapters"],
            is_finale=chapter >= state["total_chapters"],
        )
        pipe.memory.writeback_chapter(
            chapter=chapter,
            volume=volume,
            summary_content=summary.summary,
            character_updates={u.name: u.updates for u in summary.character_updates},
            foreshadow_ops=[op.model_dump() for op in summary.foreshadow_ops],
            total_chapters=state["total_chapters"],
        )
        # 章节 frontmatter 终态更新
        review = ReviewOutput.model_validate(state["review"]) if state.get("review") else None
        rel = pipe.store.chapter_rel_path(volume, chapter)
        pipe.store.update_metadata(
            rel,
            {
                "status": "approved",
                "characters": summary.characters_present,
                "score": review.overall if review else None,
                "first_review_passed": state.get("first_review_passed"),
                "foreshadow_planted": [
                    op.desc for op in summary.foreshadow_ops if op.action == "plant"
                ],
                "foreshadow_resolved": [
                    op.id for op in summary.foreshadow_ops if op.action == "resolve"
                ],
            },
            commit_message=f"ch-{chapter:03d} 人审通过，记忆回写",
        )
        logger.info("第 %d 章完成（%d/%d）", chapter, chapter, state["total_chapters"])
        if chapter >= state["total_chapters"]:
            return {"done": True}
        return {"current_chapter": chapter + 1, "done": False}

    def route_after_writeback(state: NovelState) -> str:
        return END if state.get("done") else "assemble_context"

    def route_after_outline(state: NovelState) -> str:
        return "architect" if state.get("outline_feedback") else "assemble_context"

    # ---------- 图装配 ----------

    graph = StateGraph(NovelState)
    graph.add_node("architect", architect_node)
    graph.add_node("outline_review", outline_review_node)
    graph.add_node("assemble_context", assemble_context_node)
    graph.add_node("writer", writer_node)
    graph.add_node("editor", editor_node)
    graph.add_node("human_review", human_review_node)
    graph.add_node("writeback", writeback_node)

    graph.add_edge(START, "architect")
    graph.add_edge("architect", "outline_review")
    graph.add_conditional_edges(
        "outline_review", route_after_outline, ["architect", "assemble_context"]
    )
    graph.add_edge("assemble_context", "writer")
    graph.add_edge("writer", "editor")
    graph.add_conditional_edges("editor", route_after_editor, ["writer", "human_review"])
    graph.add_conditional_edges(
        "human_review", route_after_human, ["writer", "writeback"]
    )
    graph.add_conditional_edges(
        "writeback", route_after_writeback, ["assemble_context", END]
    )

    checkpoint_db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(checkpoint_db), check_same_thread=False)
    return graph.compile(checkpointer=SqliteSaver(conn))
