"""Writer：基于 RAG 上下文生成章节正文（自由文本，非结构化）。"""

from __future__ import annotations

from typing import Optional

from src.agents.prompt_loader import render_prompt
from src.agents.schemas import NegotiationOutput, ReviewOutput
from src.llm.base import ChatMessage, ChatResult
from src.llm.registry import ModelRegistry
from src.llm.structured import chat_structured
from src.memory.memory_manager import ChapterContext
from src.utils.logger import get_logger

logger = get_logger(__name__)

ROLE = "writer"
DEFAULT_TARGET_WORDS = 5000

# 人工打回意见固定前缀（供编排层复用；下游断言依赖此文本）
HUMAN_REVISION_HEADER = "【人工审阅打回意见，必须逐条落实】"


def human_revision_notes(feedback: str, mode: str = "targeted") -> str:
    """把人工自然语言意见组装成 Writer 重写指令（P3）。

    mode="targeted"（定向修订，默认）：严格保留未提及内容，只改意见涉及之处；
    mode="rewrite"（整体重写）：允许对全章大幅调整以落实意见。
    """
    if mode == "rewrite":
        directive = (
            "\n\n【修订模式：整体重写】可对全章结构与措辞大幅调整以落实上述意见，"
            "但须保持本章大纲核心事件、结尾钩子与既有设定不变。"
        )
    else:  # targeted
        directive = (
            "\n\n【修订模式：定向修订】只修改上述意见明确涉及之处；"
            "未被提及的段落必须逐字保留，不得改写、删减或调整其措辞与情节。"
        )
    return f"{HUMAN_REVISION_HEADER}\n{feedback}{directive}"


def _fmt_list(items: list[str], empty: str = "（无）") -> str:
    return "\n\n".join(items) if items else empty


def _fmt_characters(states: dict[str, str]) -> str:
    if not states:
        return "（无）"
    return "\n\n".join(f"### {name}\n{state}" for name, state in states.items())


def _fmt_foreshadowing(items: list[dict]) -> str:
    if not items:
        return "（无）"
    return "\n".join(
        f"- [{i.get('id')}] {i.get('desc')}（埋设于第{i.get('planted_ch')}章，"
        f"预期第{i.get('resolve_ch')}章回收）"
        for i in items
    )


def _fmt_state_board(items: list[dict]) -> str:
    if not items:
        return "（无）"
    return "\n".join(
        f"- 【{i.get('entity')}】{i.get('fact')}（第{i.get('chapter')}章确立）"
        for i in items
    )


def fmt_review_issues(review: ReviewOutput) -> str:
    """审查问题清单 → 带序号的文本（协商/仲裁提示词共用，序号与 index 对齐）。"""
    lines = [
        f"{i}. [{issue.severity}/{issue.dimension}] {issue.description}"
        + (f"（原文「{issue.quote}」）" if issue.quote else "")
        + f" → 建议：{issue.suggestion}"
        for i, issue in enumerate(review.issues, 1)
    ]
    return "\n".join(lines) if lines else "（无）"


class Writer:
    """章节正文生成；支持携带 Editor 问题清单 / 人工意见的重写。"""

    def __init__(self, registry: ModelRegistry, target_words: int = DEFAULT_TARGET_WORDS):
        self._registry = registry
        self._target_words = target_words

    def write_chapter(
        self,
        ctx: ChapterContext,
        revision_notes: Optional[str] = None,
        previous_text: Optional[str] = None,
    ) -> ChatResult:
        """生成/重写章节。revision_notes 非空时为重写模式。"""
        revision_section = ""
        if revision_notes:
            revision_section = (
                "## 重写指令（必须逐条落实）\n"
                f"{revision_notes}\n"
            )
            if previous_text:
                revision_section += (
                    "\n## 上一稿正文（在此基础上按上述修订指令修改）\n"
                    f"{previous_text}\n"
                )
        prompt = render_prompt(
            "writer_chapter",
            target_words=self._target_words,
            revision_section=revision_section,
            chapter=ctx.chapter,
            outline=ctx.outline,
            recent_summaries=_fmt_list(ctx.recent_summaries),
            related_summaries=_fmt_list(ctx.related_summaries),
            character_states=_fmt_characters(ctx.character_states),
            foreshadowing=_fmt_foreshadowing(ctx.unresolved_foreshadowing),
            due_foreshadowing=_fmt_foreshadowing(ctx.due_foreshadowing),
            worldview_rules=_fmt_list(ctx.worldview_rules),
            state_board=_fmt_state_board(ctx.state_board),
            style_guide=ctx.style_guide.strip() or "（无）",
            custom_constraints=ctx.custom_constraints.strip() or "（无）",
        )
        mode = "重写" if revision_notes else "初稿"
        logger.info("Writer: 第 %d 章%s生成中 ...", ctx.chapter, mode)
        result = self._registry.chat_as(ROLE, [ChatMessage("user", prompt)])
        logger.info(
            "Writer: 第 %d 章%s完成（%d 字，tokens=%s）",
            ctx.chapter,
            mode,
            len(result.content),
            result.usage.get("completion_tokens", "?"),
        )
        return result

    def respond_issues(
        self, ctx: ChapterContext, review: ReviewOutput, chapter_text: str
    ) -> NegotiationOutput:
        """对话协商（P4-A）：对 Editor 问题清单逐条回应（采纳/申辩）。"""
        prompt = render_prompt(
            "writer_negotiate",
            chapter=ctx.chapter,
            outline=ctx.outline,
            issues=fmt_review_issues(review),
            comment=review.comment or "（无）",
            chapter_text=chapter_text,
        )
        logger.info(
            "Writer: 第 %d 章对 %d 条审查问题逐条回应（协商）...",
            ctx.chapter, len(review.issues),
        )
        return chat_structured(
            self._registry, ROLE, [ChatMessage("user", prompt)], NegotiationOutput
        )
