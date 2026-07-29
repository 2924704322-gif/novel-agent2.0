"""设定矛盾密度抽检（验收指标①，T2.5）。

计划书 §7 定义："≤3 处/万字，每 5 章人工抽检 1 章，对照世界观/角色档案逐项核对"。
本脚本以 LLM 辅助替代纯人工：对采样章节（每 5 章 1 章），把该章正文连同
世界观文档 + 出场角色档案送 editor 模型（temperature 0），令其只枚举与设定
的**硬冲突**（修为倒退、位置矛盾、物品/关系/规则前后不一致等），据此计算
每万字硬冲突数。

用法：
  conda run -n langchain1.2 --no-capture-output python tests/consistency_check.py full-30b 30
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from pydantic import BaseModel, Field  # noqa: E402

from src.config.settings import get_settings, load_models_config  # noqa: E402
from src.llm.base import ChatMessage  # noqa: E402
from src.llm.registry import ModelRegistry  # noqa: E402
from src.llm.structured import chat_structured  # noqa: E402
from src.memory.md_store import MdStore  # noqa: E402


class Contradiction(BaseModel):
    description: str = Field(description="矛盾描述")
    quote: str = Field(default="", description="正文原文片段（≤40字）")
    refuted_by: str = Field(default="", description="被哪条设定/角色档案否定")


class ConsistencyAudit(BaseModel):
    hard_contradictions: list[Contradiction] = Field(
        default_factory=list, description="与设定的硬冲突（修为/位置/物品/关系/规则）"
    )


PROMPT = """你是严苛的设定校对员。下面给出【世界观设定】【角色档案】和【某章正文】。
请**只**找出正文与已给设定之间的**硬冲突**（客观、可对照否定的矛盾，如：修为境界倒退且无解释、\
角色位置前后矛盾、已失去的物品又出现、明确关系颠倒、违反已定世界观规则）。
不要把合理的剧情推进、新信息补充、主观文笔问题算作矛盾。若无硬冲突，返回空列表。

## 世界观设定
{worldview}

## 角色档案（出场角色）
{characters}

## 第 {chapter} 章正文
{chapter_text}
"""


def _gather(store: MdStore, subdir: str, names: set[str] | None = None) -> str:
    parts = []
    for doc in store.iter_documents(subdir):
        title = doc.metadata.get("name") or Path(doc.metadata["_rel_path"]).stem
        if names is not None and title not in names:
            continue
        parts.append(f"### {title}\n{doc.content.strip()}")
    return "\n\n".join(parts) if parts else "（无）"


def main() -> None:
    novel_id = sys.argv[1] if len(sys.argv) > 1 else "full-30b"
    total_ch = int(sys.argv[2]) if len(sys.argv) > 2 else 30

    settings = get_settings()
    registry = ModelRegistry(load_models_config())
    store = MdStore(settings.novels_dir / novel_id, auto_git=False)

    worldview = _gather(store, "settings/worldview")
    sample_chs = list(range(5, total_ch + 1, 5))  # 每 5 章抽 1 章
    print(f"[consistency] 抽检章节: {sample_chs}", flush=True)

    total_hard = 0
    total_chars = 0
    rows = []
    for ch in sample_chs:
        # 定位章节文件（跨卷查找）
        doc = next(
            (c for c in store.list_chapters() if c.metadata.get("chapter") == ch), None
        )
        if doc is None:
            print(f"[consistency] 第 {ch} 章缺失，跳过", flush=True)
            continue
        present = set(doc.metadata.get("characters", []) or [])
        characters = _gather(store, "settings/characters", present)
        text = doc.content.strip()
        chars = len(text)

        audit = chat_structured(
            registry,
            "editor",
            [ChatMessage("user", PROMPT.format(
                worldview=worldview, characters=characters,
                chapter=ch, chapter_text=text))],
            ConsistencyAudit,
        )
        hard = len(audit.hard_contradictions)
        density = hard / (chars / 10000) if chars else 0
        total_hard += hard
        total_chars += chars
        rows.append((ch, chars, hard, density))
        print(f"  ch-{ch:03d}: {chars}字 硬冲突={hard} 密度={density:.2f}/万字", flush=True)
        for c in audit.hard_contradictions:
            print(f"      - {c.description}（原文「{c.quote}」/ 依据：{c.refuted_by}）", flush=True)

    overall = total_hard / (total_chars / 10000) if total_chars else 0
    print("\n=== 设定矛盾密度汇总 ===", flush=True)
    print(f"抽检章数={len(rows)} 总字数={total_chars} 总硬冲突={total_hard}", flush=True)
    print(f"综合密度={overall:.2f} 处/万字（目标≤3）→ {'PASS' if overall <= 3 else 'FAIL'}",
          flush=True)
    print("consistency-check-ok", flush=True)


if __name__ == "__main__":
    main()
