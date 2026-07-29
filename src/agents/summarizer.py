"""Summarizer：人审通过后生成结构化摘要 + 记忆更新抽取（复用 editor 角色低温模型）。"""

from __future__ import annotations

from src.agents.prompt_loader import render_prompt
from src.agents.schemas import SummaryOutput
from src.agents.writer import _fmt_foreshadowing
from src.llm.base import ChatMessage
from src.llm.registry import ModelRegistry
from src.llm.structured import chat_structured
from src.utils.logger import get_logger

logger = get_logger(__name__)

ROLE = "editor"  # 摘要要求精确低温，复用 editor 绑定


class Summarizer:
    def __init__(self, registry: ModelRegistry):
        self._registry = registry

    def summarize(
        self, chapter: int, chapter_text: str, unresolved_foreshadowing: list[dict]
    ) -> SummaryOutput:
        logger.info("Summarizer: 生成第 %d 章摘要 ...", chapter)
        prompt = render_prompt(
            "summarizer",
            chapter=chapter,
            chapter_text=chapter_text,
            foreshadowing=_fmt_foreshadowing(unresolved_foreshadowing),
        )
        out = chat_structured(
            self._registry, ROLE, [ChatMessage("user", prompt)], SummaryOutput
        )
        logger.info(
            "Summarizer: 第 %d 章摘要完成（%d 字，%d 角色更新，%d 伏笔操作）",
            chapter,
            len(out.summary),
            len(out.character_updates),
            len(out.foreshadow_ops),
        )
        return out
