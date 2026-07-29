"""Editor：章节审查、分维度评分、问题标注；审查报告落盘 reviews/。"""

from __future__ import annotations

from src.agents.prompt_loader import render_prompt
from src.agents.schemas import ReviewOutput
from src.agents.writer import _fmt_characters, _fmt_foreshadowing, _fmt_list
from src.llm.base import ChatMessage
from src.llm.registry import ModelRegistry
from src.llm.structured import chat_structured
from src.memory.md_store import MdStore
from src.memory.memory_manager import ChapterContext
from src.utils.logger import get_logger

logger = get_logger(__name__)

ROLE = "editor"

# 分级打回阈值（D6）
PASS_THRESHOLD = 8.0
PARTIAL_THRESHOLD = 6.0


def verdict_of(score: float) -> str:
    """pass / partial_rewrite / full_rewrite"""
    if score >= PASS_THRESHOLD:
        return "pass"
    if score >= PARTIAL_THRESHOLD:
        return "partial_rewrite"
    return "full_rewrite"


class Editor:
    """Editor Agent：temperature 0 审查。"""

    def __init__(self, registry: ModelRegistry, store: MdStore):
        self._registry = registry
        self._store = store

    def review_chapter(
        self, ctx: ChapterContext, chapter_text: str, attempt: int
    ) -> ReviewOutput:
        logger.info("Editor: 审查第 %d 章（第 %d 稿）...", ctx.chapter, attempt)
        prompt = render_prompt(
            "editor_review",
            chapter=ctx.chapter,
            outline=ctx.outline,
            recent_summaries=_fmt_list(ctx.recent_summaries),
            character_states=_fmt_characters(ctx.character_states),
            worldview_rules=_fmt_list(ctx.worldview_rules),
            foreshadowing=_fmt_foreshadowing(ctx.unresolved_foreshadowing),
            chapter_text=chapter_text,
        )
        review = chat_structured(
            self._registry, ROLE, [ChatMessage("user", prompt)], ReviewOutput
        )
        logger.info(
            "Editor: 第 %d 章总分 %.1f（一致性%.1f/大纲%.1f/衔接%.1f/文笔%.1f）→ %s",
            ctx.chapter,
            review.overall,
            review.consistency,
            review.plot,
            review.continuity,
            review.prose,
            verdict_of(review.overall),
        )
        self._save_report(ctx.chapter, review, attempt)
        return review

    def _save_report(self, chapter: int, review: ReviewOutput, attempt: int) -> None:
        lines = [
            f"# 第 {chapter} 章审查报告（第 {attempt} 稿）\n",
            f"**总分：{review.overall}** → {verdict_of(review.overall)}\n",
            f"| 维度 | 得分 |\n|------|------|",
            f"| 设定一致性 | {review.consistency} |",
            f"| 大纲符合度 | {review.plot} |",
            f"| 衔接连贯性 | {review.continuity} |",
            f"| 文笔质量 | {review.prose} |",
            f"\n**总评**：{review.comment}\n",
        ]
        if review.issues:
            lines.append("## 问题标注\n")
            for i, issue in enumerate(review.issues, 1):
                lines.append(
                    f"{i}. **[{issue.severity}/{issue.dimension}]** {issue.description}\n"
                    f"   - 原文：「{issue.quote}」\n"
                    f"   - 建议：{issue.suggestion}\n"
                )
        self._store.write(
            self._store.review_rel_path(chapter),
            "\n".join(lines),
            metadata={
                "chapter": chapter,
                "attempt": attempt,
                "overall": review.overall,
                "verdict": verdict_of(review.overall),
                "scores": {
                    "consistency": review.consistency,
                    "plot": review.plot,
                    "continuity": review.continuity,
                    "prose": review.prose,
                },
            },
            commit_message=f"ch-{chapter:03d} 审查报告（第 {attempt} 稿）",
        )

    @staticmethod
    def issues_digest(review: ReviewOutput) -> str:
        """转为 Writer 重写指令文本。"""
        lines = [f"Editor 总评：{review.comment}（总分 {review.overall}）"]
        for i, issue in enumerate(review.issues, 1):
            lines.append(
                f"{i}. [{issue.severity}] {issue.description}"
                + (f"（原文「{issue.quote}」）" if issue.quote else "")
                + f" → {issue.suggestion}"
            )
        return "\n".join(lines)
