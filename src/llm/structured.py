"""结构化输出：JSON mode 优先，能力不足时降级为提示词约束 + 解析重试（R4）。"""

from __future__ import annotations

import json
import re
from typing import Optional, Type, TypeVar

from pydantic import BaseModel, ValidationError

from src.llm.base import ChatMessage
from src.llm.registry import ModelRegistry
from src.utils.logger import get_logger

logger = get_logger(__name__)

T = TypeVar("T", bound=BaseModel)

_JSON_BLOCK_PATTERN = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


class StructuredOutputError(RuntimeError):
    """结构化输出多次解析失败。"""


def extract_json(text: str) -> dict:
    """从模型输出中尽力提取 JSON 对象。"""
    text = text.strip()
    # 1) 直接解析
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    # 2) ```json 代码块
    m = _JSON_BLOCK_PATTERN.search(text)
    if m:
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            pass
    # 3) 首个 { 到最后一个 } 的最大范围
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        return json.loads(text[start : end + 1])
    raise json.JSONDecodeError("未找到可解析的 JSON 对象", text, 0)


def chat_structured(
    registry: ModelRegistry,
    role: str,
    messages: list[ChatMessage],
    schema: Type[T],
    max_parse_retries: int = 2,
    temperature: Optional[float] = None,
) -> T:
    """以指定角色调用模型并解析为 pydantic 模型。

    流程：附加 schema 约束提示 → json_mode 调用 → 提取解析 →
    失败则携带错误信息重试（上限 max_parse_retries 次）。
    """
    schema_hint = (
        "\n\n【输出格式要求】只输出一个 JSON 对象，不要输出任何其他文字。"
        f"JSON Schema 如下：\n{json.dumps(schema.model_json_schema(), ensure_ascii=False)}"
    )
    work_messages = list(messages)
    work_messages[-1] = ChatMessage(
        role=work_messages[-1].role, content=work_messages[-1].content + schema_hint
    )

    last_error = ""
    for attempt in range(max_parse_retries + 1):
        result = registry.chat_as(
            role, work_messages, json_mode=True, temperature=temperature
        )
        try:
            data = extract_json(result.content)
            return schema.model_validate(data)
        except (json.JSONDecodeError, ValidationError) as e:
            last_error = str(e)
            logger.warning(
                "角色[%s]结构化输出解析失败（第 %d 次）: %s",
                role,
                attempt + 1,
                last_error[:200],
            )
            # 携带错误信息追加重试
            work_messages = work_messages + [
                ChatMessage(role="assistant", content=result.content),
                ChatMessage(
                    role="user",
                    content=(
                        f"你上面的输出无法解析为符合 Schema 的 JSON，错误：{last_error[:500]}\n"
                        "请重新只输出一个符合 Schema 的 JSON 对象，不要任何其他文字。"
                    ),
                ),
            ]
    raise StructuredOutputError(
        f"角色[{role}]结构化输出连续 {max_parse_retries + 1} 次解析失败: {last_error[:500]}"
    )
