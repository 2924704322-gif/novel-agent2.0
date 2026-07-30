"""Writer：基于 RAG 上下文生成章节正文（自由文本，非结构化）。"""

from __future__ import annotations

from typing import Optional

from src.agents.prompt_loader import render_prompt
from src.llm.base import ChatMessage, ChatResult
from src.llm.registry import ModelRegistry
from src.memory.memory_manager import ChapterContext
from src.utils.logger import get_logger

logger = get_logger(__name__)

ROLE = "writer"
DEFAULT_TARGET_WORDS = 5000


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
                    "\n## 上一稿正文（在此基础上修改，保留未被指出问题的部分）\n"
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
